"""Journeys for room entry lines, who sets them off, and a sneaking arrival (#5422, #5697).

A staff-authored entry line (#2471) fires when a character walks into a room and tells the
bystanders something. Expected behavior comes from ADR-0228 and the owner's rule, not from what
the code prints:

- Arrivals always announce, but sneaking hides who. A line that identifies the arriver, by her
  name or by her deeds (a deed points at who she is), stays silent for the bystanders while the
  arriver sneaks.
- A line that identifies nobody may still fire for a sneaking arrival.
- The same naming line fires, with the arriver's name, for an arrival who is not sneaking, and
  a deeds line fires with her deeds.
- The arriver's own line is addressed to the arriver, so it still reaches her.
- A line whose slot has nothing to fill it is not sent at all (#5422).
- A line's conditions decide who sets it off (#2471): a species, a public distinction, a
  resonance or a fame tier (as a society sees it, when one is named), or a well-known deed,
  joined by "and" or "or". A line with no condition is private atmosphere for the arriver.
- A line about fame or deeds is filed as renown. A line waits out its cooldown in the room it
  fired in, and a line with no chance to fire never does.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from django.test import tag
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.magic.factories import CharacterResonanceFactory, ResonanceFactory
from world.narrative.ambient_triggers import resync_room_ambient_triggers
from world.narrative.constants import ConditionConnector, ConditionType, NarrativeCategory
from world.narrative.factories import AmbientEmoteConditionFactory, AmbientEmoteLineFactory
from world.narrative.models import NarrativeMessageDelivery
from world.scenes.services import active_persona_for_sheet
from world.societies.constants import FameTier
from world.societies.factories import LegendEntryFactory, LegendSpreadFactory, SocietyFactory
from world.species.factories import SpeciesFactory
from world.stealth.services import is_sneaking, start_sneaking
from world.traits.factories import CheckOutcomeFactory


class EntryLinesAndSneakingArrivals(JourneyCase):
    """Ysmay waits in the taproom; Hobb walks in, sneaking or not."""

    def setUp(self) -> None:
        super().setUp()
        CheckTypeFactory(name="Stealth")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        ConditionTemplateFactory(name="Concealed", category=category)
        self.street = self.make_room("The Test Street")
        self.taproom = self.make_room("The Test Taproom")
        self.taproom_profile = RoomProfileFactory(objectdb=self.taproom)
        self.ysmay = self.make_player("Ysmay", room=self.taproom)
        self.hobb = self.make_player("Hobb", room=self.street)
        persona = active_persona_for_sheet(self.hobb.character_sheet)
        self.hobb_name = persona.display_ic()
        persona.fame_tier = FameTier.CELEBRITY
        persona.save(update_fields=["fame_tier"])
        deed = LegendEntryFactory(
            persona=persona, base_value=10, is_active=True, title="Slew the Emperor"
        )
        LegendSpreadFactory(legend_entry=deed, value_added=40)

    def author_line(
        self,
        *,
        bystander_body: str = "",
        arriver_body: str = "",
        conditions: Sequence[dict] = (),
        **fields: Any,
    ) -> None:
        line = AmbientEmoteLineFactory(
            room_profile=self.taproom_profile,
            bystander_body=bystander_body,
            arriver_body=arriver_body,
            **fields,
        )
        for condition in conditions:
            AmbientEmoteConditionFactory(line=line, **{"species": None, **condition})
        # The room's trigger handler drops its cache on commit, so the commit has to run.
        with self.captureOnCommitCallbacks(execute=True):
            resync_room_ambient_triggers(self.taproom_profile)

    def walks_in(self, character: ObjectDB) -> None:
        """Into the taproom from the street, with nobody sneaking."""
        with self.captureOnCommitCallbacks(execute=True):
            character.move_to(self.street, quiet=True)
            character.move_to(self.taproom)

    def hobb_walks_in(self, *, sneaking: bool) -> None:
        if sneaking:
            self.assertTrue(start_sneaking(self.hobb))
            self.assertTrue(is_sneaking(self.hobb))
        self.watch(self.ysmay, self.hobb)
        outcome = CheckOutcomeFactory(name="<Unseen>", success_level=1)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            self.hobb.move_to(self.taproom)
        if sneaking:
            self.assertTrue(is_sneaking(self.hobb))

    @staticmethod
    def lines_given(character: ObjectDB) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=character.character_sheet
            ).values_list("message__body", flat=True)
        )

    def lines_ysmay_was_given(self) -> list[str]:
        return self.lines_given(self.ysmay)

    @tag("regression")
    def test_a_line_naming_the_arriver_stays_silent_when_she_sneaks_in(self) -> None:
        """Regression for the entry-line sneak leak (found under #5422).

        Hobb sneaks into the taproom and its entry line names whoever walks in. Ysmay, who
        waits there, must neither be sent the line nor be told his name.
        """
        self.author_line(bystander_body="{name} ducks in out of the rain.")

        self.hobb_walks_in(sneaking=True)

        self.assertEqual(self.lines_ysmay_was_given(), [])
        self.assertNotTold(self.ysmay, self.hobb_name)

    @tag("regression")
    def test_a_line_giving_only_the_arrivers_deeds_stays_silent_when_she_sneaks_in(self) -> None:
        """Regression for the entry-line sneak leak (found under #5422).

        A deed points at who she is, so a line that gives her deeds and never her name is as
        identifying as one that names her.
        """
        self.author_line(bystander_body="A hush falls: {deeds}.")

        self.hobb_walks_in(sneaking=True)

        self.assertEqual(self.lines_ysmay_was_given(), [])
        self.assertNotTold(self.ysmay, "Slew the Emperor")

    def test_a_line_giving_only_the_arrivers_deeds_fires_when_she_does_not_sneak(self) -> None:
        self.author_line(bystander_body="A hush falls: {deeds}.")

        self.hobb_walks_in(sneaking=False)

        self.assertEqual(self.lines_ysmay_was_given(), ["A hush falls: Slew the Emperor."])

    def test_a_line_naming_nobody_still_fires_for_a_sneaking_arrival(self) -> None:
        self.author_line(bystander_body="A draught stirs the lamps.")

        self.hobb_walks_in(sneaking=True)

        self.assertEqual(self.lines_ysmay_was_given(), ["A draught stirs the lamps."])

    def test_a_line_naming_the_arriver_fires_with_his_name_when_he_does_not_sneak(self) -> None:
        self.author_line(bystander_body="{name} ducks in out of the rain.")

        self.hobb_walks_in(sneaking=False)

        self.assertEqual(
            self.lines_ysmay_was_given(), [f"{self.hobb_name} ducks in out of the rain."]
        )

    def test_the_arrivers_own_line_still_reaches_a_sneaking_arrival(self) -> None:
        self.author_line(bystander_body="{name} ducks in.", arriver_body="The taproom hums.")

        self.hobb_walks_in(sneaking=True)

        hobbs = list(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=self.hobb.character_sheet
            ).values_list("message__body", flat=True)
        )
        self.assertEqual(hobbs, ["The taproom hums."])
        self.assertEqual(self.lines_ysmay_was_given(), [])

    @tag("regression")
    def test_a_deeds_line_is_not_sent_for_an_arrival_with_no_deeds(self) -> None:
        """Regression for #5422: a line was sent with its unfilled slot left empty or raw.

        A line fires only when its conditions are really met, and nothing is sent in its
        place (the owner's rule). Wren has no deeds. The taproom's line gives the arriver's
        deeds, so Ysmay is sent nothing when Wren walks in.
        """
        wren = self.make_player("Wren", room=self.street)
        self.author_line(bystander_body="A hush falls: {deeds}.")

        self.watch(self.ysmay, wren)
        with self.captureOnCommitCallbacks(execute=True):
            wren.move_to(self.taproom)

        self.assertEqual(self.lines_ysmay_was_given(), [])

    def test_a_line_with_no_condition_is_the_arrivers_alone(self) -> None:
        self.author_line(arriver_body="The taproom feels still.")

        self.hobb_walks_in(sneaking=False)

        self.assertEqual(self.lines_given(self.hobb), ["The taproom feels still."])
        self.assertEqual(self.lines_ysmay_was_given(), [])

    def test_each_condition_lets_in_the_one_who_meets_it_and_nobody_else(self) -> None:
        """Hobb is an Infernal celebrity with a public distinction, a well-known deed and a
        resonance he has earned 50 of; Wren is none of these. The Hermits see fame one tier
        lower than it is, so to them Hobb is no celebrity."""
        infernal, human = SpeciesFactory(name="Infernal"), SpeciesFactory(name="Human")
        wren = self.make_player("Wren", room=self.street)
        for character, species in ((self.hobb, infernal), (wren, human)):
            character.sheet_data.species = species
            character.sheet_data.save(update_fields=["species"])
        duelist = DistinctionFactory(name="Iron Duelist", slug="iron-duelist")
        CharacterDistinctionFactory(character=self.hobb.sheet_data, distinction=duelist)
        resonance = ResonanceFactory(name="<Umbra>")
        CharacterResonanceFactory(
            character_sheet=self.hobb.sheet_data, resonance=resonance, lifetime_earned=50
        )
        celebrity = {
            "condition_type": ConditionType.RENOWN_MIN,
            "min_fame_tier": FameTier.CELEBRITY,
        }
        hermits = SocietyFactory(name="The Hermits", fame_perception_offset=-1)
        is_infernal = {"condition_type": ConditionType.SPECIES, "species": infernal}
        is_human = {"condition_type": ConditionType.SPECIES, "species": human}

        def earned(minimum: int) -> dict:
            return {
                "condition_type": ConditionType.RESONANCE_MIN,
                "resonance": resonance,
                "minimum_value": minimum,
            }

        either, both = ConditionConnector.OR, ConditionConnector.AND
        for body, conditions, connector in (
            ("species", [is_infernal], both),
            ("distinction", [{"condition_type": "distinction", "distinction": duelist}], both),
            ("fifty", [earned(50)], both),
            ("fifty-one", [earned(51)], both),
            ("fame", [celebrity], both),
            ("fame to the hermits", [{**celebrity, "perceiving_society": hermits}], both),
            ("deeds", [{"condition_type": ConditionType.LEGEND_DEED}], both),
            ("all of them", [is_infernal, earned(50)], both),
            ("not all of them", [is_infernal, earned(51)], both),
            ("any of them", [is_human, earned(50)], either),
        ):
            self.author_line(
                bystander_body=f"<{body}>", conditions=conditions, condition_connector=connector
            )

        self.walks_in(self.hobb)

        met = {"species", "distinction", "fifty", "fame", "deeds", "all of them", "any of them"}
        self.assertEqual(set(self.lines_ysmay_was_given()), {f"<{body}>" for body in met})
        self.assertEqual(
            set(
                NarrativeMessageDelivery.objects.filter(
                    recipient_character_sheet=self.ysmay.sheet_data,
                    message__category=NarrativeCategory.RENOWN,
                ).values_list("message__body", flat=True)
            ),
            {"<fame>", "<deeds>"},
        )

        NarrativeMessageDelivery.objects.all().delete()
        self.walks_in(wren)
        self.assertEqual(self.lines_ysmay_was_given(), ["<any of them>"])

    def test_two_and_three_deeds_read_as_a_sentence(self) -> None:
        """The best-known deed comes first, and at most three are told."""
        persona = active_persona_for_sheet(self.hobb.character_sheet)
        self.author_line(bystander_body="A hush falls: {deeds}.")
        for title, spread, told in (
            ("Broke the Seal", 41, "Broke the Seal and Slew the Emperor"),
            ("Crossed the Ice", 42, "Crossed the Ice, Broke the Seal, and Slew the Emperor"),
            ("Sang Until Dawn", 43, "Sang Until Dawn, Crossed the Ice, and Broke the Seal"),
        ):
            with self.subTest(title):
                deed = LegendEntryFactory(
                    persona=persona, base_value=10, is_active=True, title=title
                )
                LegendSpreadFactory(legend_entry=deed, value_added=spread)
                NarrativeMessageDelivery.objects.all().delete()
                # The deeds are cached on the persona until a real deed or telling clears them.
                persona.clear_cached_properties()
                self.walks_in(self.hobb)
                self.assertEqual(self.lines_ysmay_was_given(), [f"A hush falls: {told}."])

    def test_a_line_waits_out_its_cooldown_and_one_with_no_chance_never_fires(self) -> None:
        # Each of the two is its own group: a group of lines sends one of them.
        self.author_line(arriver_body="The lamps gutter.", cooldown_minutes=60)
        self.author_line(
            bystander_body="Never.",
            fire_chance=0,
            conditions=[{"condition_type": ConditionType.LEGEND_DEED}],
        )

        for _ in range(3):
            self.walks_in(self.hobb)

        self.assertEqual(self.lines_given(self.hobb), ["The lamps gutter."])
        self.assertEqual(self.lines_ysmay_was_given(), [])

    def test_something_with_no_sheet_sets_off_no_line(self) -> None:
        self.author_line(bystander_body="A draught stirs the lamps.")
        stray = CharacterFactory(db_key="a stray dog", location=self.street)

        self.walks_in(stray)

        self.assertEqual(self.lines_ysmay_was_given(), [])
