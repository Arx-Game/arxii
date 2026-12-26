"""Journeys for a Mage Scar's entry line (#5422).

A Mage Scar can carry an entry line: the line the room reads when the scar's bearer walks
in, and, if its writer wants, a line the bearer reads herself. Expected behavior comes from
the owner's rules and the approved spec's inferences, never from what the code prints:

- Whoever wrote the scar writes its line. A player writes it in the same form, while she
  resolves a pending scar from scratch; staff write it in the admin.
- The line names the face the bearer wears.
- A line that uses {name} or {deeds} stays silent while she sneaks in. A line that names
  nobody still fires.
- A line waits in the room it fired in, and only there (owner ruling on PR #5505: the room
  records in memory when lines fired). Another room reads it on her arrival; a second bearer
  of the same library scar sends it in another room; it fires again in the first room once
  its wait has passed. Her several scars send one line per arrival between them.
- A line needs someone there to read it, so walking through an empty room does not start a
  wait. Nothing is sent for someone else's arrival.

Rook is the bearer. Ysmay waits in the taproom and Wren in the library.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.services import apply_condition
from world.magic.constants import (
    MIN_ALTERATION_DESCRIPTION_LENGTH,
    SCAR_ENTRY_LINE_WAIT_MINUTES,
    AlterationTier,
    PendingAlterationStatus,
)
from world.magic.factories import (
    AffinityFactory,
    MagicalAlterationTemplateFactory,
    PendingAlterationFactory,
    ResonanceFactory,
)
from world.magic.models import MagicalAlterationTemplate, PendingAlteration
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.services import active_persona_for_sheet, set_active_persona
from world.stealth.services import is_sneaking, start_sneaking
from world.traits.factories import CheckOutcomeFactory

BRACES_LINE = "Braces are reserved for keywords. Valid keywords: {name}, {deeds}"
OWN_LINE_ALONE = "The bearer's line needs a room entry line too."
LIBRARY_KEEPS_ITS_LINE = "This Mage Scar cannot have a custom entry line."
CANDLES = "The candles gutter as {name} steps in."


class ScarEntryLineScenario(JourneyCase):
    """The rooms, the three characters and Rook's open pending scar, built once."""

    street_pk: int
    hall_pk: int
    taproom_pk: int
    library_pk: int
    ysmay_pk: int
    wren_pk: int
    rook_pk: int
    pending_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckTypeFactory(name="Stealth")
        concealed = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        ConditionTemplateFactory(name="Concealed", category=concealed)
        street = cls.make_room("The Test Street")
        cls.street_pk = street.pk
        cls.hall_pk = cls.make_room("The Empty Hall").pk
        taproom = cls.make_room("The Test Taproom")
        library = cls.make_room("The Test Library")
        cls.taproom_pk, cls.library_pk = taproom.pk, library.pk
        cls.ysmay_pk = cls.make_player("Ysmay", room=taproom).pk
        cls.wren_pk = cls.make_player("Wren", room=library).pk
        rook = cls.make_player("Rook", room=street)
        cls.rook_pk = rook.pk
        affinity = AffinityFactory(name="Primal")
        cls.pending_pk = PendingAlterationFactory(
            character=rook.sheet_data,
            tier=AlterationTier.MARKED,
            origin_affinity=affinity,
            origin_resonance=ResonanceFactory(name="Wrath", affinity=affinity),
        ).pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    @property
    def street(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.street_pk)

    @property
    def hall(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hall_pk)

    @property
    def taproom(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.taproom_pk)

    @property
    def library(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.library_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    @property
    def rook(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.rook_pk)

    @property
    def pending(self) -> PendingAlteration:
        return PendingAlteration.objects.get(pk=self.pending_pk)

    # -- what the players do ---------------------------------------------------

    def resolve(self, character=None, **extra):
        """Resolve the pending scar from scratch through web dispatch."""
        fields = {
            "pending_id": self.pending.pk,
            "name": "Candle Ward",
            "player_description": "A" * MIN_ALTERATION_DESCRIPTION_LENGTH,
            "observer_description": "B" * MIN_ALTERATION_DESCRIPTION_LENGTH,
            **extra,
        }
        with self.captureOnCommitCallbacks(execute=True):
            return self.web(character or self.rook, "resolve_alteration", **fields).detail

    def setUp(self) -> None:
        super().setUp()
        # The game's clock for this journey: every walk happens at it, and a wait passes by
        # moving it on. The rooms remember when their lines fired against it.
        self.clock = timezone.now()

    def walk(self, character, room, *, sneaking: bool = False) -> None:
        """Walk ``character`` into ``room`` with a real move; a sneak always passes."""
        if sneaking and not is_sneaking(character):
            self.assertTrue(start_sneaking(character))
        outcome = CheckOutcomeFactory(name="<Unseen>", success_level=1)
        with (
            patch("django.utils.timezone.now", return_value=self.clock),
            self.captureOnCommitCallbacks(execute=True),
            force_check_outcome(outcome),
        ):
            character.move_to(room)

    def let_the_wait_pass(self) -> None:
        """Move the clock on past a scar line's wait."""
        self.clock += timedelta(minutes=SCAR_ENTRY_LINE_WAIT_MINUTES + 1)

    # -- what the game sent ------------------------------------------------------

    @staticmethod
    def lines_for(character) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=character.sheet_data)
            .order_by("pk")
            .values_list("message__body", flat=True)
        )

    def library_scar(self, body: str = ""):
        """A staff-written library scar whose entry line is ``body``."""
        return MagicalAlterationTemplateFactory(is_library_entry=True, entry_line=body)

    def bear(self, character, scar) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(apply_condition(character, scar.condition_template).success)


class ScarEntryLineJourneys(ScarEntryLineScenario):
    def test_she_writes_her_scars_line_and_the_room_reads_it_under_her_mask(self) -> None:
        mask = PersonaFactory(
            character_sheet=self.rook.sheet_data,
            name="The Grey Stranger",
            persona_type=PersonaType.TEMPORARY,
            is_fake_name=True,
        )
        set_active_persona(self.rook.sheet_data, mask)

        resolved = self.resolve(entry_line=CANDLES, own_entry_line="The flames lean toward you.")
        self.assertTrue(resolved.success, resolved.message)
        self.assertEqual(resolved.message, "You resolve the Mage Scar 'Candle Ward'.")
        self.walk(self.rook, self.taproom)

        self.assertEqual(
            self.lines_for(self.ysmay), ["The candles gutter as The Grey Stranger steps in."]
        )
        self.assertEqual(self.lines_for(self.rook), ["The flames lean toward you."])
        self.assertNotIn("Rook", self.lines_for(self.ysmay)[0])

    def test_a_naming_line_is_silent_while_she_sneaks_and_a_nameless_one_still_fires(
        self,
    ) -> None:
        self.assertTrue(self.resolve(entry_line=CANDLES).success)
        self.bear(self.rook, self.library_scar("Every flame in the room bows low."))
        rook_name = active_persona_for_sheet(self.rook.sheet_data).display_ic()
        self.watch(self.ysmay)

        self.walk(self.rook, self.taproom, sneaking=True)

        self.assertEqual(self.lines_for(self.ysmay), ["Every flame in the room bows low."])
        self.assertNotTold(self.ysmay, rook_name)

    def test_the_line_waits_in_the_room_it_fired_in_and_fires_again_after(self) -> None:
        self.assertTrue(self.resolve(entry_line=CANDLES).success)
        rook_name = active_persona_for_sheet(self.rook.sheet_data).display_ic()
        sent = f"The candles gutter as {rook_name} steps in."

        self.walk(self.rook, self.hall)
        self.walk(self.rook, self.taproom)
        self.walk(self.rook, self.library)
        self.walk(self.rook, self.taproom)

        # The empty hall started no wait; each room with a reader read the line once.
        self.assertEqual(self.lines_for(self.ysmay), [sent])
        self.assertEqual(self.lines_for(self.wren), [sent])

        self.let_the_wait_pass()
        self.walk(self.rook, self.hall)
        self.walk(self.rook, self.taproom)
        self.assertEqual(self.lines_for(self.ysmay), [sent, sent])

    def test_two_bearers_of_one_library_scar_wait_per_room(self) -> None:
        scar = self.library_scar("A hush of wax and smoke follows {name}.")
        hobb = self.make_player("Hobb", room=self.street)
        self.bear(self.rook, scar)
        self.bear(hobb, scar)
        rook_name = active_persona_for_sheet(self.rook.sheet_data).display_ic()
        hobb_name = active_persona_for_sheet(hobb.sheet_data).display_ic()

        self.walk(self.rook, self.taproom)
        self.walk(hobb, self.library)

        self.assertEqual(
            self.lines_for(self.ysmay), [f"A hush of wax and smoke follows {rook_name}."]
        )
        self.assertEqual(
            self.lines_for(self.wren), [f"A hush of wax and smoke follows {hobb_name}."]
        )

        # The line is still waiting in the taproom, so Hobb walking in there sends nothing.
        self.walk(hobb, self.taproom)
        self.assertEqual(len(self.lines_for(self.ysmay)), 1)

    def test_someone_elses_arrival_does_not_set_off_her_line(self) -> None:
        self.assertTrue(self.resolve(entry_line=CANDLES).success)
        rook_name = active_persona_for_sheet(self.rook.sheet_data).display_ic()
        self.walk(self.rook, self.library)
        sent = [f"The candles gutter as {rook_name} steps in."]
        self.assertEqual(self.lines_for(self.wren), sent)
        self.let_the_wait_pass()

        self.walk(self.ysmay, self.library)

        self.assertEqual(self.lines_for(self.wren), sent)
        self.assertEqual(self.lines_for(self.ysmay), [])

    def test_three_cosmetic_scars_send_one_line_per_arrival(self) -> None:
        for body in ("The candles gutter.", "Frost feathers the window.", "A bell hums once."):
            self.bear(self.rook, self.library_scar(body))

        self.walk(self.rook, self.taproom)
        self.walk(self.rook, self.library)

        self.assertEqual(len(self.lines_for(self.ysmay)), 1)
        self.assertEqual(len(self.lines_for(self.wren)), 1)

    def test_refusals_write_nothing_and_telnet_writes_the_line(self) -> None:
        for extra, refusal in (
            ({"entry_line": "The candles gutter as {they} step in."}, BRACES_LINE),
            ({"entry_line": "{name.key} steps in."}, BRACES_LINE),
            ({"own_entry_line": "The flames lean toward you."}, OWN_LINE_ALONE),
            ({"entry_line": "w" * 501}, "An entry line holds at most 500 characters."),
        ):
            with self.subTest(extra=extra):
                refused = self.resolve(**extra)
                self.assertFalse(refused.success)
                self.assertIn(refusal, refused.message)
        library = MagicalAlterationTemplateFactory(
            is_library_entry=True,
            tier=self.pending.tier,
            origin_affinity=self.pending.origin_affinity,
            origin_resonance=self.pending.origin_resonance,
        )
        with self.captureOnCommitCallbacks(execute=True):
            picked = self.web(
                self.rook,
                "resolve_alteration",
                pending_id=self.pending.pk,
                library_template_id=library.pk,
                entry_line=CANDLES,
            ).detail
        self.assertFalse(picked.success)
        self.assertIn(LIBRARY_KEEPS_ITS_LINE, picked.message)
        self.assertFalse(MagicalAlterationTemplate.objects.exclude(entry_line="").exists())
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, PendingAlterationStatus.OPEN)

        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(
                self.rook,
                f"scar resolve {self.pending.pk} scratch name=Candle Ward "
                f"player={'warm wax ' * 6}observer={'guttering flame ' * 4}"
                f"entry={CANDLES}",
            )

        self.assertIn("You resolve the Mage Scar 'Candle Ward'.", told)
        scar = MagicalAlterationTemplate.objects.get(condition_template__name="Candle Ward")
        self.assertEqual(scar.entry_line, CANDLES)
        self.walk(self.rook, self.taproom)
        self.assertEqual(len(self.lines_for(self.ysmay)), 1)


class ScarTelnetJourneys(ScarEntryLineScenario):
    """Rook types the lines of ``scar`` for her pending Mage Scar."""

    def test_the_list_names_her_pending_scar_and_is_empty_once_it_is_resolved(self) -> None:
        DamageTypeFactory(name="fire")
        for line in ("scar", "scar list"):
            self.assertIn(f"[#{self.pending_pk}] Tier", self.telnet(self.rook, line))
        self.assertIn("Primal/Wrath", self.telnet(self.rook, "scar"))
        self.assertIn(
            "You resolve the Mage Scar 'Candle Ward'.",
            self.telnet(
                self.rook,
                f"scar resolve {self.pending_pk} name=Candle Ward "
                f"player={'warm wax ' * 6}observer={'guttering flame ' * 4}"
                "weakness=fire weaksize=1 bonus=1 reactivity=0 visible=yes spot=left arm",
            ),
        )
        self.assertIn("You have no pending Mage Scars.", self.telnet(self.rook, "scar"))
        scar = MagicalAlterationTemplate.objects.get(condition_template__name="Candle Ward")
        self.assertTrue(scar.is_visible_at_rest)
        self.assertEqual(scar.weakness_damage_type.name, "fire")

    def test_a_library_scar_is_found_by_its_name_or_number(self) -> None:
        library = MagicalAlterationTemplateFactory(
            condition_template=ConditionTemplateFactory(
                name="Library Ward",
                player_description="Player sees this.",
                observer_description="Observer sees this.",
            ),
            tier=self.pending.tier,
            origin_affinity=self.pending.origin_affinity,
            origin_resonance=self.pending.origin_resonance,
            is_library_entry=True,
        )
        self.assertIn(
            "'Nothing' not found.",
            self.telnet(self.rook, f"scar resolve {self.pending_pk} template=Nothing"),
        )
        self.assertIn(
            "You resolve the Mage Scar 'Library Ward'.",
            self.telnet(self.rook, f"scar resolve {self.pending_pk} template={library.pk}"),
        )

    def test_a_scratch_scar_takes_its_weakness_by_number_and_a_parent_by_number(self) -> None:
        fire = DamageTypeFactory(name="fire")
        parent = MagicalAlterationTemplateFactory()
        words = (
            f"scar resolve {self.pending_pk} name=Candle Ward "
            f"player={'warm wax ' * 6}observer={'guttering flame ' * 4}"
        )
        self.assertIn("'void' not found.", self.telnet(self.rook, f"{words}weakness=void"))
        self.assertIn("'99999' not found.", self.telnet(self.rook, f"{words}parent=99999"))
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, PendingAlterationStatus.OPEN)

        told = self.telnet(
            self.rook,
            f"{words}weakness={fire.pk} weaksize=1 bonus=1 reactivity=0 parent={parent.pk}",
        )

        self.assertIn("You resolve the Mage Scar 'Candle Ward'.", told)
        scar = MagicalAlterationTemplate.objects.get(condition_template__name="Candle Ward")
        self.assertEqual(scar.weakness_damage_type, fire)
        self.assertEqual(scar.parent_template, parent)

    def test_the_list_holds_only_the_callers_open_scars(self) -> None:
        PendingAlterationFactory(
            character=self.wren.sheet_data,
            tier=AlterationTier.MARKED,
            origin_affinity=self.pending.origin_affinity,
            origin_resonance=ResonanceFactory(name="Dread", affinity=self.pending.origin_affinity),
        )
        told = self.telnet(self.rook, "scar")
        self.assertIn("Primal/Wrath", told)
        self.assertNotIn("Dread", told)
        self.pending.status = PendingAlterationStatus.RESOLVED
        self.pending.save(update_fields=["status"])
        self.assertIn("You have no pending Mage Scars.", self.telnet(self.rook, "scar"))

    def test_a_pending_scar_not_hers_and_missing_fields_are_refused(self) -> None:
        self.assertIn("'999999' not found.", self.telnet(self.rook, "scar resolve 999999 name=X"))
        self.assertIn(
            "To write your own Mage Scar, also give: observer, player.",
            self.telnet(self.rook, f"scar resolve {self.pending_pk} name=Candle Ward"),
        )
        self.assertIn("scar resolve <pending>", self.telnet(self.rook, "scar resolve"))
        self.assertIn("scar list", self.telnet(self.rook, "scar whenever"))
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, PendingAlterationStatus.OPEN)


class StaffAndAScarEntryLine(AdminJourneyCase, ScarEntryLineScenario):
    """Staff write a library scar's line on its admin page and correct a reported one."""

    def test_staff_write_a_line_correct_a_reported_one_and_trace_a_delivered_line(self) -> None:
        scar = self.library_scar()
        self.bear(self.rook, scar)
        url = reverse("admin:arxii_magicalalterationtemplate_change", args=[scar.pk])
        posted = self.change_post(url)
        posted["entry_line"] = "The torches flare as {name} enters."
        saved = self.client.post(url, posted)
        self.assertEqual(saved.status_code, 302, saved.content[:2000])

        self.walk(self.rook, self.taproom)
        rook_name = active_persona_for_sheet(self.rook.sheet_data).display_ic()
        self.assertEqual(self.lines_for(self.ysmay), [f"The torches flare as {rook_name} enters."])
        [note] = NarrativeMessage.objects.filter(
            deliveries__recipient_character_sheet=self.ysmay.sheet_data
        ).values_list("ooc_note", flat=True)
        self.assertIn(scar.condition_template.name, note)
        self.assertIn("Rook", note)

        # Staff's own brace check on the admin page is the shared one.
        refused = self.change_post(url)
        refused["entry_line"] = "The torches flare as {who} enters."
        page = self.client.post(url, refused)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, BRACES_LINE)

        # Rook writes a line for a scar of her own; it is reported, and staff rewrite it.
        self.assertTrue(self.resolve(entry_line="<reported line> {name}.").success)
        reported = MagicalAlterationTemplate.objects.get(entry_line="<reported line> {name}.")
        reported_url = reverse("admin:arxii_magicalalterationtemplate_change", args=[reported.pk])
        corrected = self.change_post(reported_url)
        corrected["entry_line"] = "A guttering hush follows {name}."
        self.assertEqual(self.client.post(reported_url, corrected).status_code, 302)

        self.let_the_wait_pass()
        self.walk(self.rook, self.street)
        self.walk(self.rook, self.library)
        [read] = self.lines_for(self.wren)
        self.assertIn(
            read,
            [f"A guttering hush follows {rook_name}.", f"The torches flare as {rook_name} enters."],
        )
        self.assertNotIn("<reported line>", read)
