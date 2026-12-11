"""Journeys for room entry lines and a sneaking arrival (found under #5422).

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
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.narrative.ambient_triggers import resync_room_ambient_triggers
from world.narrative.factories import AmbientEmoteLineFactory
from world.narrative.models import NarrativeMessageDelivery
from world.scenes.models import Persona
from world.scenes.services import active_persona_for_sheet
from world.societies.constants import FameTier
from world.societies.factories import LegendEntryFactory, LegendSpreadFactory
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

    def author_line(self, *, bystander_body: str, arriver_body: str = "") -> None:
        AmbientEmoteLineFactory(
            room_profile=self.taproom_profile,
            bystander_body=bystander_body,
            arriver_body=arriver_body,
        )
        # The room's trigger handler drops its cache on commit, so the commit has to run.
        with self.captureOnCommitCallbacks(execute=True):
            resync_room_ambient_triggers(self.taproom_profile)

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

    def lines_ysmay_was_given(self) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=self.ysmay.character_sheet
            ).values_list("message__body", flat=True)
        )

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


class EntryLinesWithASlotThatCannotBeFilled(EntryLinesAndSneakingArrivals):
    """An entry line whose slot has nothing to fill it is not sent at all (#5422).

    The owner's rule: a line fires only when its conditions are really met, and nothing is
    sent in its place. A half-filled line ("A hush falls: .") or a raw slot ("{name}") is
    neither the line staff wrote nor silence.
    """

    @tag("regression")
    def test_a_deeds_line_is_not_sent_for_an_arrival_with_no_deeds(self) -> None:
        """Regression for #5422: a line was sent with its unfilled slot left empty or raw.

        Wren has no deeds. The taproom's line gives the arriver's deeds, so Ysmay is sent
        nothing when Wren walks in.
        """
        wren = self.make_player("Wren", room=self.street)
        self.author_line(bystander_body="A hush falls: {deeds}.")

        self.watch(self.ysmay, wren)
        with self.captureOnCommitCallbacks(execute=True):
            wren.move_to(self.taproom)

        self.assertEqual(self.lines_ysmay_was_given(), [])

    @tag("regression")
    def test_a_naming_line_is_not_sent_raw_for_an_arrival_with_no_persona(self) -> None:
        """Regression for #5422: a line was sent with the raw {name} when no persona was found.

        Wren's sheet has lost its faces (a broken invariant the delivery must not leak). Ysmay
        is never sent the template's raw slot.
        """
        wren = self.make_player("Wren", room=self.street)
        Persona.objects.filter(character_sheet=wren.character_sheet).delete()
        wren.character_sheet.__dict__.pop("primary_persona", None)
        self.author_line(bystander_body="{name} ducks in out of the rain.")

        self.watch(self.ysmay, wren)
        with self.captureOnCommitCallbacks(execute=True):
            wren.move_to(self.taproom)

        self.assertEqual(self.lines_ysmay_was_given(), [])
