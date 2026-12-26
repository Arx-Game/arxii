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
from world.narrative.models import AmbientEmoteLine, NarrativeMessageDelivery
from world.scenes.services import active_persona_for_sheet
from world.societies.constants import FameTier
from world.societies.factories import LegendEntryFactory, LegendSpreadFactory, SocietyFactory
from world.species.factories import SpeciesFactory
from world.species.models import Species
from world.stealth.services import is_sneaking, start_sneaking
from world.traits.factories import CheckOutcomeFactory

#: Lines whose conditions compile to the same filter share one draw. The line that must stay
#: silent weighs this much, so if its condition were lost it would win the draw every time.
HEAVY = 10_000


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
        """Anybody sets it off: Hobb with his fame and deeds, and Wren with neither."""
        self.author_line(arriver_body="The taproom feels still.")
        wren = self.make_player("Wren", room=self.street)

        for arriver in (self.hobb, wren):
            self.walks_in(arriver)
            self.assertEqual(self.lines_given(arriver), ["The taproom feels still."])
        self.assertEqual(self.lines_ysmay_was_given(), [])

    def make_wren(self) -> ObjectDB:
        """Wren waits in the street: a Human nobody has heard of, with no deeds."""
        wren = self.make_player("Wren", room=self.street)
        self.make_species(wren, "Human")
        return wren

    @staticmethod
    def make_species(character: ObjectDB, name: str) -> Species:
        character.sheet_data.species = SpeciesFactory(name=name)
        character.sheet_data.save(update_fields=["species"])
        return character.sheet_data.species

    def author_conditional(self, body: str, *conditions: dict, **fields: Any) -> None:
        self.author_line(bystander_body=f"<{body}>", conditions=conditions, **fields)

    def assert_sets_off(self, character: ObjectDB, *bodies: str) -> None:
        """``character`` walks in, and Ysmay is given exactly these lines."""
        NarrativeMessageDelivery.objects.all().delete()
        self.walks_in(character)
        self.assertEqual(sorted(self.lines_ysmay_was_given()), sorted(f"<{b}>" for b in bodies))

    def test_a_line_for_one_species_is_set_off_by_that_species_alone(self) -> None:
        wren = self.make_wren()
        infernal, human = self.make_species(self.hobb, "Infernal"), wren.sheet_data.species
        self.author_conditional(
            "fire", {"condition_type": ConditionType.SPECIES, "species": human}, weight=HEAVY
        )
        self.author_conditional(
            "brimstone", {"condition_type": ConditionType.SPECIES, "species": infernal}
        )

        self.assert_sets_off(self.hobb, "brimstone")
        self.assert_sets_off(wren, "fire")

    def test_a_line_for_a_distinction_is_set_off_by_whoever_is_known_for_it(self) -> None:
        duelist, oathbreaker = (
            DistinctionFactory(name=name, slug=slug)
            for name, slug in (("Iron Duelist", "iron-duelist"), ("Oathbreaker", "oathbreaker"))
        )
        CharacterDistinctionFactory(character=self.hobb.sheet_data, distinction=duelist)
        for distinction, weight in ((duelist, 1), (oathbreaker, HEAVY)):
            self.author_conditional(
                distinction.slug,
                {"condition_type": ConditionType.DISTINCTION, "distinction": distinction},
                weight=weight,
            )

        self.assert_sets_off(self.hobb, "iron-duelist")
        self.assert_sets_off(self.make_wren())

    def test_a_line_for_the_famous_is_set_off_by_fame_as_the_society_named_sees_it(self) -> None:
        """Hobb is a celebrity. The Hermits see fame one tier lower than it is, so to them he
        is none. A line about fame is filed as renown, and one about looks is not."""
        celebrity = {
            "condition_type": ConditionType.RENOWN_MIN,
            "min_fame_tier": FameTier.CELEBRITY,
        }
        hermits = SocietyFactory(name="The Hermits", fame_perception_offset=-1)
        self.author_conditional("fame", celebrity)
        household = {**celebrity, "min_fame_tier": FameTier.HOUSEHOLD_NAME}
        self.author_conditional("household", household, weight=HEAVY)
        self.author_conditional(
            "hermits", {**celebrity, "perceiving_society": hermits}, weight=HEAVY
        )
        infernal = self.make_species(self.hobb, "Infernal")
        self.author_conditional(
            "horns", {"condition_type": ConditionType.SPECIES, "species": infernal}
        )

        self.assert_sets_off(self.hobb, "fame", "horns")
        self.assertEqual(self.renown_ysmay_was_given(), ["<fame>"])
        self.assert_sets_off(self.make_wren())

    def renown_ysmay_was_given(self) -> list[str]:
        """What of it is filed as renown."""
        return list(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=self.ysmay.sheet_data,
                message__category=NarrativeCategory.RENOWN,
            ).values_list("message__body", flat=True)
        )

    def test_a_murmur_tells_the_deeds_of_whoever_has_any(self) -> None:
        """The second line has no slot, so only its condition can hold it back for Wren."""
        well_known = {"condition_type": ConditionType.LEGEND_DEED}
        self.author_conditional("{name}: {deeds}", well_known)
        self.assert_sets_off(self.hobb, f"{self.hobb_name}: Slew the Emperor")
        self.assertEqual(self.renown_ysmay_was_given(), [f"<{self.hobb_name}: Slew the Emperor>"])

        AmbientEmoteLine.objects.all().delete()
        self.author_conditional("a hero", well_known)
        self.assert_sets_off(self.hobb, "a hero")
        self.assert_sets_off(self.make_wren())

    def test_two_conditions_are_joined_by_and_or_by_or(self) -> None:
        """Hobb is an Infernal who has earned 50 of the resonance; Wren is a Human with none."""
        wren = self.make_wren()
        infernal, human = self.make_species(self.hobb, "Infernal"), wren.sheet_data.species
        resonance = ResonanceFactory(name="<Umbra>")
        CharacterResonanceFactory(
            character_sheet=self.hobb.sheet_data, resonance=resonance, lifetime_earned=50
        )
        is_infernal, is_human = (
            {"condition_type": ConditionType.SPECIES, "species": species}
            for species in (infernal, human)
        )
        fifty, fifty_one = (
            {
                "condition_type": ConditionType.RESONANCE_MIN,
                "resonance": resonance,
                "minimum_value": minimum,
            }
            for minimum in (50, 51)
        )
        self.author_conditional("both hold", is_infernal, fifty)
        self.author_conditional("one of two holds", is_infernal, fifty_one, weight=HEAVY)
        either = {"condition_connector": ConditionConnector.OR}
        self.author_conditional("either", is_human, fifty, **either)
        self.author_conditional("too few", is_human, fifty_one, weight=HEAVY, **either)

        self.assert_sets_off(self.hobb, "both hold", "either")
        self.assert_sets_off(wren, "either", "too few")

    def test_a_line_he_does_not_set_off_is_never_picked_in_place_of_his(self) -> None:
        """A room picks by weight among the lines he sets off, however heavy the others are."""
        self.make_species(self.hobb, "Infernal")
        human = self.make_wren().sheet_data.species
        self.author_line(arriver_body="For anybody.")
        self.author_line(
            arriver_body="For a Human.",
            conditions=[{"condition_type": ConditionType.SPECIES, "species": human}],
            weight=HEAVY,
        )

        self.walks_in(self.hobb)

        self.assertEqual(self.lines_given(self.hobb), ["For anybody."])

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
