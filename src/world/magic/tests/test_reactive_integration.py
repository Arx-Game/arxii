"""Integration tests for reactive event emission in magic services.

All scenarios exercise the unified-dispatch model: ``emit_event(name, payload,
location)`` gathers triggers from the room and its contents, sorts by priority
desc, and dispatches on a single FlowStack. Self-targeting is expressed as a
filter (``SELF_FILTER``) rather than an old PERSONAL scope.

Tests verify:
- TECHNIQUE_PRE_CAST emitted before resolution
- TECHNIQUE_PRE_CAST cancellation prevents cast (no resolution, anima not deducted)
- TECHNIQUE_CAST emitted after successful resolution
- TECHNIQUE_AFFECTED emitted per target when targets provided
- TECHNIQUE_AFFECTED has correct target and effect
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.events.payloads import (
    TechniqueAffectedPayload,
    TechniqueCastPayload,
    TechniquePreCastPayload,
)
from flows.factories import FlowDefinitionFactory, FlowStepDefinitionFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import ReactiveConditionFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    TechniqueFactory,
)
from world.magic.services import use_technique
from world.mechanics.factories import CharacterEngagementFactory

# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------


SELF_FILTER = {"path": "caster", "op": "==", "value": "self"}


def _create_room(key: str = "TestRoom") -> ObjectDB:
    return ObjectDBFactory(
        db_key=key,
        db_typeclass_path="typeclasses.rooms.Room",
    )


def _make_cancel_flow():
    """Return a FlowDefinition with a single CANCEL_EVENT step."""
    flow = FlowDefinitionFactory()
    FlowStepDefinitionFactory(
        flow=flow,
        parent_id=None,
        action=FlowActionChoices.CANCEL_EVENT,
        parameters={},
    )
    return flow


def _setup_caster(room=None):
    """Return (character, anima) with a controlled technique ready."""
    anima = CharacterAnimaFactory(current=20, maximum=20)
    char = anima.character.character
    CharacterEngagementFactory(character=anima.character)
    if room is not None:
        char.location = room
    return char, anima


# ---------------------------------------------------------------------------
# TECHNIQUE_PRE_CAST / TECHNIQUE_CAST emission
# ---------------------------------------------------------------------------


class TechniquePreCastEmissionTest(TestCase):
    """use_technique emits TECHNIQUE_PRE_CAST then TECHNIQUE_CAST."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(intensity=5, control=10, anima_cost=3)

    def setUp(self) -> None:
        self.room = _create_room()
        self.char, self.anima = _setup_caster(room=self.room)

    def test_pre_cast_emitted(self) -> None:
        captured: list[tuple[str, object]] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            captured.append((name, payload))
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
            )
        finally:
            svc_mod.emit_event = original

        names = [n for n, _ in captured]
        self.assertIn(EventName.TECHNIQUE_PRE_CAST, names)

    def test_pre_cast_payload_correct(self) -> None:
        captured: list[TechniquePreCastPayload] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_PRE_CAST:
                captured.append(payload)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(len(captured), 1)
        p = captured[0]
        self.assertIsInstance(p, TechniquePreCastPayload)
        self.assertIs(p.caster, self.char)
        self.assertIs(p.technique, self.technique)

    def test_pre_cast_then_cast_order(self) -> None:
        order: list[str] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def ordering(name, payload, **kw):
            if name in (EventName.TECHNIQUE_PRE_CAST, EventName.TECHNIQUE_CAST):
                order.append(name)
            return original(name, payload, **kw)

        svc_mod.emit_event = ordering
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
            )
        finally:
            svc_mod.emit_event = original

        self.assertIn(EventName.TECHNIQUE_PRE_CAST, order)
        self.assertIn(EventName.TECHNIQUE_CAST, order)
        self.assertLess(
            order.index(EventName.TECHNIQUE_PRE_CAST),
            order.index(EventName.TECHNIQUE_CAST),
        )

    def test_cast_payload_has_result(self) -> None:
        captured: list[TechniqueCastPayload] = []
        mock_result = MagicMock(return_value="cast_result")

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_CAST:
                captured.append(payload)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=mock_result,
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(len(captured), 1)
        p = captured[0]
        self.assertIsInstance(p, TechniqueCastPayload)
        self.assertIs(p.caster, self.char)
        self.assertIs(p.technique, self.technique)
        self.assertIsNotNone(p.result)


# ---------------------------------------------------------------------------
# PRE cancellation
# ---------------------------------------------------------------------------


class TechniquePreCastCancellationTest(TestCase):
    """Cancelling TECHNIQUE_PRE_CAST prevents cast (no anima deducted, no resolution).

    The trigger is attached to the caster and filters on ``caster == self`` so
    it fires only when this specific caster is the one using a technique.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(intensity=5, control=10, anima_cost=3)

    def setUp(self) -> None:
        self.room = _create_room()
        self.char, self.anima = _setup_caster(room=self.room)

    def test_cancel_returns_not_confirmed(self) -> None:
        cancel_flow = _make_cancel_flow()
        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=cancel_flow,
            target=self.char,
        )

        mock_resolve = MagicMock(return_value="result")
        result = use_technique(
            character=self.char,
            technique=self.technique,
            resolve_fn=mock_resolve,
        )

        self.assertFalse(result.confirmed)
        mock_resolve.assert_not_called()

    def test_cancel_does_not_deduct_anima(self) -> None:
        cancel_flow = _make_cancel_flow()
        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=cancel_flow,
            target=self.char,
        )
        initial_anima = self.anima.current

        use_technique(
            character=self.char,
            technique=self.technique,
            resolve_fn=MagicMock(return_value="result"),
        )

        self.anima.refresh_from_db()
        self.assertEqual(self.anima.current, initial_anima)

    def test_technique_cast_not_emitted_on_cancel(self) -> None:
        cancel_flow = _make_cancel_flow()
        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=cancel_flow,
            target=self.char,
        )
        cast_fired: list[bool] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_CAST:
                cast_fired.append(True)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(cast_fired, [])


# ---------------------------------------------------------------------------
# TECHNIQUE_AFFECTED per-target emission
# ---------------------------------------------------------------------------


class TechniqueAffectedEmissionTest(TestCase):
    """use_technique emits TECHNIQUE_AFFECTED for each target when targets provided."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(intensity=5, control=10, anima_cost=3)

    def setUp(self) -> None:
        self.room = _create_room()
        self.char, self.anima = _setup_caster(room=self.room)
        self.target1 = CharacterFactory()
        self.target1.location = self.room
        self.target2 = CharacterFactory()
        self.target2.location = self.room

    def test_affected_emitted_per_target(self) -> None:
        captured: list[TechniqueAffectedPayload] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_AFFECTED:
                captured.append(payload)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
                targets=[self.target1, self.target2],
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(len(captured), 2)

    def test_affected_payload_has_correct_targets(self) -> None:
        captured: list[TechniqueAffectedPayload] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_AFFECTED:
                captured.append(payload)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
                targets=[self.target1, self.target2],
            )
        finally:
            svc_mod.emit_event = original

        captured_targets = {p.target for p in captured}
        self.assertIn(self.target1, captured_targets)
        self.assertIn(self.target2, captured_targets)

    def test_affected_not_emitted_without_targets(self) -> None:
        """When no targets passed, TECHNIQUE_AFFECTED is not emitted."""
        fired: list[bool] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_AFFECTED:
                fired.append(True)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(fired, [])

    def test_affected_payload_has_caster_and_technique(self) -> None:
        captured: list[TechniqueAffectedPayload] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_AFFECTED:
                captured.append(payload)
            return original(name, payload, **kw)

        svc_mod.emit_event = capturing
        try:
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=MagicMock(return_value="result"),
                targets=[self.target1],
            )
        finally:
            svc_mod.emit_event = original

        self.assertEqual(len(captured), 1)
        p = captured[0]
        self.assertIs(p.caster, self.char)
        self.assertIs(p.technique, self.technique)
        self.assertIs(p.target, self.target1)


# ---------------------------------------------------------------------------
# check_result extractor — combat-shape resolution_result
# ---------------------------------------------------------------------------


class TechniqueCheckResultExtractorTest(TestCase):
    """use_technique extracts check_result from a resolution_result that
    exposes .check_result directly (combat shape), not just from
    .main_result.check_result (social shape)."""

    @classmethod
    def setUpTestData(cls) -> None:
        # intensity > control to force mishap pool selection — that path
        # only fires if check_result is non-None, so it doubles as the
        # extractor assertion.
        cls.technique = TechniqueFactory(intensity=10, control=2, anima_cost=1)

    def setUp(self) -> None:
        self.room = _create_room()
        self.char, self.anima = _setup_caster(room=self.room)

    def test_extractor_reads_top_level_check_result(self) -> None:
        """When resolve_fn returns a result with top-level .check_result, the
        extractor finds it and passes it to soulfray/mishap downstream."""
        from dataclasses import dataclass

        from world.checks.types import CheckResult

        @dataclass
        class CombatShapeResolution:
            check_result: CheckResult

        # fake check_result + control_deficit > 0 should trigger _resolve_mishap
        # if the extractor finds it.
        fake_check = make_check_result(0)
        resolution = CombatShapeResolution(check_result=fake_check)

        captured: list = []

        import world.magic.services.techniques as svc_mod

        original_resolve_mishap = svc_mod._resolve_mishap

        def capturing(character, pool, check_result, surplus):
            captured.append(check_result)
            return original_resolve_mishap(character, pool, check_result, surplus)

        # select_mishap_pool returns a truthy pool so _resolve_mishap fires;
        # patch.object guarantees both are restored on exit.
        with (
            patch.object(svc_mod, "_resolve_mishap", side_effect=capturing),
            patch.object(svc_mod, "select_mishap_pool", return_value=MagicMock()),
        ):
            use_technique(
                character=self.char,
                technique=self.technique,
                resolve_fn=lambda *, power, ledger, extra_modifiers=0: resolution,  # noqa: ARG005
            )

        # The extractor must have found .check_result and passed it through.
        self.assertEqual(len(captured), 1)
        self.assertIs(captured[0], fake_check)


# ---------------------------------------------------------------------------
# Stage 6 (REACTIVE): pre-cast power edits land as a REACTIVE ledger entry
# ---------------------------------------------------------------------------


class ReactivePowerLedgerStageTest(TestCase):
    """A pre-cast MODIFY_PAYLOAD on ``power`` reconciles the PowerLedger.

    When a TECHNIQUE_PRE_CAST trigger edits ``payload.power``, ``use_technique``
    records the signed delta as a single ``PowerStage.REACTIVE`` ledger entry
    whose running total matches the post-hook power. This is the power-side
    (intensity) family only — anima cost / mishap selection / Soulfray severity
    are control/intensity-derived and must be untouched by a power edit.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(intensity=5, control=10, anima_cost=3)

    def setUp(self) -> None:
        self.room = _create_room()
        self.char, self.anima = _setup_caster(room=self.room)

    def _make_power_add_flow(self, delta: int):
        """Return a FlowDefinition that adds ``delta`` to payload.power."""
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            parent_id=None,
            action=FlowActionChoices.MODIFY_PAYLOAD,
            parameters={"field": "power", "op": "add", "value": delta},
        )
        return flow

    def _run_capturing_cast(self, technique):
        """Run a cast capturing the resolve_fn ledger and TECHNIQUE_CAST payload."""
        captured_resolve: dict[str, object] = {}
        captured_cast: list[TechniqueCastPayload] = []

        import world.magic.services.techniques as svc_mod

        original = svc_mod.emit_event

        def capturing(name, payload, **kw):
            if name == EventName.TECHNIQUE_CAST:
                captured_cast.append(payload)
            return original(name, payload, **kw)

        def resolve_fn(*, power, ledger, extra_modifiers=0):
            captured_resolve["power"] = power
            captured_resolve["ledger"] = ledger
            return MagicMock(check_result=None)

        svc_mod.emit_event = capturing
        try:
            result = use_technique(
                character=self.char,
                technique=technique,
                resolve_fn=resolve_fn,
            )
        finally:
            svc_mod.emit_event = original
        return result, captured_resolve, captured_cast

    def test_reactive_entry_records_signed_delta(self) -> None:
        from world.magic.constants import PowerStage

        delta = 4
        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=self._make_power_add_flow(delta),
            target=self.char,
        )

        _, captured_resolve, captured_cast = self._run_capturing_cast(self.technique)

        ledger = captured_resolve["ledger"]
        effective_power = captured_resolve["power"]

        # The reconciled ledger total tracks the post-hook power.
        self.assertEqual(ledger.total, effective_power)

        reactive_entries = [e for e in ledger.entries if e.stage == PowerStage.REACTIVE]
        self.assertEqual(len(reactive_entries), 1)
        entry = reactive_entries[0]
        self.assertEqual(entry.amount, delta)  # signed delta of the edit
        self.assertEqual(entry.running_total, effective_power)

        # The cast payload carries the same reconciled ledger.
        self.assertEqual(len(captured_cast), 1)
        self.assertIs(captured_cast[0].ledger, ledger)
        self.assertEqual(captured_cast[0].power, effective_power)

    def test_negative_delta_is_signed(self) -> None:
        from world.magic.constants import PowerStage

        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=self._make_power_add_flow(-2),
            target=self.char,
        )

        _, captured_resolve, _ = self._run_capturing_cast(self.technique)
        ledger = captured_resolve["ledger"]
        reactive = [e for e in ledger.entries if e.stage == PowerStage.REACTIVE]
        self.assertEqual(len(reactive), 1)
        self.assertEqual(reactive[0].amount, -2)
        self.assertEqual(ledger.total, captured_resolve["power"])

    def test_no_trigger_has_no_reactive_entry(self) -> None:
        from world.magic.constants import PowerStage

        _, captured_resolve, _ = self._run_capturing_cast(self.technique)
        ledger = captured_resolve["ledger"]
        self.assertFalse(any(e.stage == PowerStage.REACTIVE for e in ledger.entries))

    def test_power_edit_does_not_touch_intensity_family(self) -> None:
        """Power edits must leave anima cost / mishap / Soulfray identical.

        Control run (no trigger) vs. a +4 power edit: the caster-side outcomes
        (anima cost, mishap, Soulfray) are intensity/control-derived and must be
        invariant under a pure power edit.
        """
        # Control: no pre-cast trigger.
        control_result, _, _ = self._run_capturing_cast(self.technique)
        self.anima.refresh_from_db()
        self.anima.current = self.anima.maximum
        self.anima.save()

        # Treatment: a fresh caster (clean anima) with a +4 power edit.
        treat_char, _ = _setup_caster(room=self.room)
        ReactiveConditionFactory(
            event_name=EventName.TECHNIQUE_PRE_CAST,
            filter_condition=SELF_FILTER,
            flow_definition=self._make_power_add_flow(4),
            target=treat_char,
        )

        def resolve_fn(*, power, ledger, extra_modifiers=0):
            return MagicMock(check_result=None)

        treat_result = use_technique(
            character=treat_char,
            technique=self.technique,
            resolve_fn=resolve_fn,
        )

        # Intensity-side family is unchanged by the power edit.
        self.assertEqual(
            treat_result.anima_cost.effective_cost,
            control_result.anima_cost.effective_cost,
        )
        self.assertEqual(treat_result.mishap, control_result.mishap)
        self.assertEqual(treat_result.soulfray_result, control_result.soulfray_result)
