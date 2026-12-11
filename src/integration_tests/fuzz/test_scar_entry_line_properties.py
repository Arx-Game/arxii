"""Fuzz: what a Mage Scar's entry line may tell a room, and how often (#5422).

The rules, from the issue's talk-throughs and the approved spec's inferences:

    2026-12-10: "A line that names nobody still fires when the bearer sneaks in. A line that
    uses {name} or {deeds} stays silent while she sneaks." (ADR-0228: sneaking hides who.)
    2026-12-04: "unless the conditions are met for it triggering we don't want to force it",
    so a line whose slot cannot be filled sends nothing, never the raw slot.
    PR #5505, 2026-12-11: the room records in memory when its lines fired, so a line waits in
    the room it fired in, and nowhere else. Her several scars send one line per arrival.
    Inference 2: a line needs someone there to read it.
    Inference 10: a scar whose condition is suppressed sends no line.

The oracle below is written from those rules, never read back from the code. Every line
reaches the room through a real move.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition
from world.magic.factories import MagicalAlterationTemplateFactory
from world.narrative.ambient_triggers import resync_scar_line_triggers
from world.narrative.constants import EntryLineParent
from world.narrative.factories import AmbientEmoteLineFactory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.services import active_persona_for_sheet, set_active_persona
from world.societies.factories import LegendEntryFactory, LegendSpreadFactory
from world.stealth.services import start_sneaking
from world.traits.factories import CheckOutcomeFactory

WAIT_MINUTES = 60
DEED_TITLE = "Slew the Emperor"

line_texts = st.lists(
    st.sampled_from(
        ["The candles gutter", "{name} steps in", "a hush: {deeds}", "frost on the glass", "."]
    ),
    min_size=1,
    max_size=4,
).map(" ".join)


def _concealment() -> None:
    CheckTypeFactory(name="Stealth")
    category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
    ConditionTemplateFactory(name="Concealed", category=category)


def _scar_with_line(body: str, *, arriver_body: str = "", cooldown: int = WAIT_MINUTES):
    scar = MagicalAlterationTemplateFactory()
    AmbientEmoteLineFactory(
        parent_type=EntryLineParent.SCAR,
        room_profile=None,
        scar=scar,
        bystander_body=body,
        arriver_body=arriver_body,
        cooldown_minutes=cooldown,
    )
    resync_scar_line_triggers(scar)
    return scar


def _bodies_for(sheet) -> list[str]:
    return list(
        NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet).values_list(
            "message__body", flat=True
        )
    )


class ScarLinesNeverIdentifyASneakingBearer(HypothesisTestCase):
    """Whatever the line, the face and the deeds, a sneaking bearer is not named."""

    def _walk(self, character, room) -> None:
        outcome = CheckOutcomeFactory(name="<Unseen>", success_level=1)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            character.move_to(room)

    @settings(max_examples=25, deadline=None)
    @given(
        room_line=line_texts,
        own_line=st.one_of(st.just(""), line_texts),
        masked=st.booleans(),
        has_deeds=st.booleans(),
        sneaking=st.booleans(),
    )
    def test_no_name_or_deed_for_a_sneak_and_no_raw_slot_for_anyone(
        self, room_line: str, own_line: str, masked: bool, has_deeds: bool, sneaking: bool
    ) -> None:
        _concealment()
        street, taproom = JourneyCase.make_room("Street"), JourneyCase.make_room("Taproom")
        ysmay = JourneyCase.make_player("Ysmay", room=taproom)
        rook = JourneyCase.make_player("Rook", room=street)
        sheet = rook.sheet_data
        if masked:
            mask = PersonaFactory(
                character_sheet=sheet,
                name="The Grey Stranger",
                persona_type=PersonaType.TEMPORARY,
                is_fake_name=True,
            )
            set_active_persona(sheet, mask)
        persona = active_persona_for_sheet(sheet)
        if has_deeds:
            deed = LegendEntryFactory(
                persona=persona, base_value=10, is_active=True, title=DEED_TITLE
            )
            LegendSpreadFactory(legend_entry=deed, value_added=40)
        scar = _scar_with_line(room_line, arriver_body=own_line)
        with self.captureOnCommitCallbacks(execute=True):
            assert apply_condition(rook, scar.condition_template).success
        if sneaking:
            assert start_sneaking(rook)

        self._walk(rook, taproom)

        name = persona.display_ic()

        def filled(template: str) -> list[str]:
            """What a reader is sent for this template: nothing when a slot has no filler."""
            if not template or ("{deeds}" in template and not has_deeds):
                return []
            return [template.replace("{name}", name).replace("{deeds}", DEED_TITLE)]

        seen = _bodies_for(ysmay.sheet_data)
        identifying = "{name}" in room_line or "{deeds}" in room_line
        assert seen == ([] if sneaking and identifying else filled(room_line))
        # The bearer's own line is addressed to her, sneaking or not.
        assert _bodies_for(sheet) == filled(own_line)
        for body in seen + _bodies_for(sheet):
            assert "{" not in body
            assert "}" not in body
        if sneaking:
            for body in seen:
                assert name not in body
                assert DEED_TITLE not in body


@dataclass(frozen=True)
class Step:
    """One thing that happens: a bearer walks somewhere, a scar is suppressed, time passes."""

    bearer: int
    room: int
    minutes: int
    suppress: int | None


steps = st.lists(
    st.builds(
        Step,
        bearer=st.integers(0, 1),
        room=st.integers(0, 2),
        minutes=st.integers(0, 90),
        suppress=st.one_of(st.none(), st.integers(0, 1)),
    ),
    min_size=1,
    max_size=10,
)


class OneScarLinePerWaitInEachRoom(HypothesisTestCase):
    """Bearers with several scars walk through empty and occupied rooms as the clock runs.

    Each line is sent when, and only when, its conditions are met: a reader in the room, an
    active scar whose line is not waiting in that room, and the bearer not waiting there.
    """

    @settings(max_examples=15, deadline=None)
    @given(plan=steps)
    def test_a_line_fires_exactly_when_it_is_due_in_that_room(self, plan: list[Step]) -> None:
        _concealment()
        empty = JourneyCase.make_room("Empty Hall")
        taproom = JourneyCase.make_room("Taproom")
        library = JourneyCase.make_room("Library")
        rooms = [empty, taproom, library]
        JourneyCase.make_player("Ysmay", room=taproom)
        JourneyCase.make_player("Wren", room=library)
        start = JourneyCase.make_room("Street")
        bearers = [JourneyCase.make_player(name, room=start) for name in ("Rook", "Hobb")]
        scars = [_scar_with_line("The candles gutter."), _scar_with_line("Frost on the glass.")]
        instances = {}
        for bearer in bearers:
            for index, scar in enumerate(scars):
                with self.captureOnCommitCallbacks(execute=True):
                    result = apply_condition(bearer, scar.condition_template)
                assert result.success
                instances[(bearer.pk, index)] = result.instance

        clock = timezone.now()
        wait = timedelta(minutes=WAIT_MINUTES)
        # When each wait ends: (room, scar index) for a line, (room, bearer) for a bearer.
        line_ends: dict[tuple[int, int], object] = {}
        bearer_ends: dict[tuple[int, int], object] = {}
        suppressed: set[tuple[int, int]] = set()
        outcome = CheckOutcomeFactory(name="<Unseen>", success_level=1)
        for step in plan:
            clock += timedelta(minutes=step.minutes)
            bearer = bearers[step.bearer]
            if step.suppress is not None:
                instance = instances[(bearer.pk, step.suppress)]
                instance.is_suppressed = True
                instance.suppressed_until = None
                instance.save(update_fields=["is_suppressed", "suppressed_until"])
                bearer.conditions.invalidate()
                suppressed.add((bearer.pk, step.suppress))
            room = rooms[step.room]
            if bearer.location == room:
                room = start
            readers = [obj for obj in room.contents if obj.character_sheet is not None]
            ready = [
                index
                for index in range(len(scars))
                if (bearer.pk, index) not in suppressed
                and clock >= line_ends.get((room.pk, index), clock)
            ]
            due = (
                bool(readers)
                and bool(ready)
                and clock >= bearer_ends.get((room.pk, bearer.pk), clock)
            )
            before = NarrativeMessage.objects.count()
            with (
                patch("django.utils.timezone.now", return_value=clock),
                self.captureOnCommitCallbacks(execute=True),
                force_check_outcome(outcome),
            ):
                bearer.move_to(room)
            new = list(NarrativeMessage.objects.order_by("pk")[before:])
            assert bool(new) == due
            if new:
                index = _assert_a_rightful_line(new, readers, bearer, scars, ready)
                line_ends[(room.pk, index)] = clock + wait
                bearer_ends[(room.pk, bearer.pk)] = clock + wait


def _assert_a_rightful_line(new: list, readers: list, bearer, scars: list, ready: list) -> int:
    """One line, sent to a room with a reader in it, from a scar whose line was ready there.

    Returns the index of the scar that sent it.
    """
    assert readers
    assert len(new) == 1
    note = new[0].ooc_note
    assert f"borne by {bearer.key} (#{bearer.pk})" in note
    [index] = [index for index, scar in enumerate(scars) if f"(#{scar.pk})" in note]
    assert index in ready
    return index
