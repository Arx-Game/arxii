"""Soulfray stage draws build a reveal and deliver it through the one wheel function."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import transaction
from django.test import TestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.models import Consequence
from world.checks.types import CheckResult
from world.conditions.factories import (
    ConditionStageFactory,
    SoulfrayTemplateFactory,
)
from world.magic.factories import SoulfrayConfigFactory
from world.magic.services.soulfray import (
    _fire_stage_consequence_pool,
    accumulate_soulfray,
    deliver_soulfray_reveal,
)
from world.magic.types import SoulfrayResult, SoulfrayReveal
from world.traits.factories import CheckOutcomeFactory

_PAYLOAD_KEYS = {
    "title",
    "roll_id",
    "interaction_id",
    "roller_persona_id",
    "roller_name",
    "check_name",
    "difficulty_word",
    "rank_gap",
    "levels",
    "landed_level",
    "landed_outcome_index",
    "revealed_label",
    "discovery",
}


def _check_result(outcome, check_type=None) -> CheckResult:
    """A resolved roll with no chart, as the Soulfray stage draw reads it."""
    return CheckResult(
        check_type=check_type,
        outcome=outcome,
        chart=None,
        roller_rank=None,
        target_rank=None,
        rank_difference=0,
        trait_points=0,
        aspect_bonus=0,
        total_points=0,
    )


def _titles_of(call_list) -> list[str]:
    """The wheel titles a recorded ``deliver_wheel`` was called with, in order."""
    return [call.kwargs["title"] for call in call_list]


class SoulfrayRevealTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.botch = CheckOutcomeFactory(name="Critical Failure", success_level=-3)
        cls.config = SoulfrayConfigFactory(
            resilience_check_type=CheckTypeFactory(name="Magical Endurance")
        )
        cls.template = SoulfrayTemplateFactory(has_progression=True)

    def _stage(self, *rows: Consequence):
        pool = ConsequencePoolFactory()
        for row in rows:
            ConsequencePoolEntryFactory(pool=pool, consequence=row)
        return ConditionStageFactory(
            condition=self.template, stage_order=5, name="Unravelling", consequence_pool=pool
        )

    def _row(self, label: str, **flags) -> Consequence:
        return ConsequenceFactory(outcome_tier=self.botch, label=label, **flags)

    def _draw(self, stage, *, lethal: bool, character=None):
        character = character or CharacterFactory()  # no CharacterSheet: death seam skips it
        with patch(
            "world.checks.services.perform_check_with_modifiers",
            return_value=_check_result(self.botch, self.config.resilience_check_type),
        ):
            _check, _applied, reveal = _fire_stage_consequence_pool(
                character=character,
                current_stage=stage,
                soulfray_config=self.config,
                technique_check_result=None,
                lethal=lethal,
            )
        return character, reveal

    def test_a_ticked_row_reveals(self) -> None:
        _character, reveal = self._draw(
            self._stage(self._row("PLACEHOLDER scar", theater=True)), lethal=True
        )
        self.assertIsNotNone(reveal)
        self.assertEqual(reveal.selected.label, "PLACEHOLDER scar")
        self.assertEqual(reveal.title, "Magical Endurance")
        self.assertEqual(reveal.check_result.outcome, self.botch)

    def test_a_can_kill_row_reveals(self) -> None:
        _character, reveal = self._draw(
            self._stage(self._row("PLACEHOLDER death", character_loss=True)), lethal=True
        )
        self.assertIsNotNone(reveal)
        self.assertTrue(reveal.selected.character_loss)

    def test_a_plain_row_builds_a_reveal_that_does_not_spin(self) -> None:
        character, reveal = self._draw(
            self._stage(self._row("PLACEHOLDER ache"), self._row("PLACEHOLDER chill")),
            lethal=True,
        )
        self.assertIsNotNone(reveal)
        with (
            patch.object(character, "msg") as msg,
            self.captureOnCommitCallbacks(execute=True),
        ):
            deliver_soulfray_reveal(character, reveal)
        msg.assert_not_called()

    def test_a_nonlethal_draw_selects_a_row_without_character_loss(self) -> None:
        stage = self._stage(
            self._row("PLACEHOLDER death", character_loss=True, weight=1000),
            self._row("PLACEHOLDER wound", weight=1),
        )
        for _ in range(5):  # weight 1000 would land on death every time if it were drawable
            _character, reveal = self._draw(stage, lethal=False)
            self.assertIsNotNone(reveal)
            labels = [row.label for row in reveal.rows]
            self.assertIn("PLACEHOLDER death", labels)
            self.assertEqual(reveal.selected.label, "PLACEHOLDER wound")
            self.assertFalse(reveal.selected.character_loss)

    def test_a_positive_rollmod_draw_selects_the_sibling_row(self) -> None:
        """A positive rollmod turns a drawn Can kill row into its worst non-loss sibling
        (filter_character_loss). The reveal carries both rows and selects the sibling."""
        sheet = CharacterSheetFactory()
        sheet.rollmod = 10
        sheet.save(update_fields=["rollmod"])
        stage = self._stage(
            self._row("PLACEHOLDER death", character_loss=True, weight=1000),
            self._row("PLACEHOLDER wound", weight=1),
        )
        with patch("world.vitals.services.defer_or_apply_certain_death") as seam:
            _character, reveal = self._draw(stage, lethal=True, character=sheet.character)
        seam.assert_not_called()
        self.assertIsNotNone(reveal)
        self.assertIn("PLACEHOLDER death", [row.label for row in reveal.rows])
        self.assertEqual(reveal.selected.label, "PLACEHOLDER wound")

    def test_delivery_sends_the_two_level_payload_to_the_caster(self) -> None:
        stage = self._stage(
            self._row("PLACEHOLDER death", character_loss=True),
            self._row("PLACEHOLDER wound"),
        )
        character, reveal = self._draw(stage, lethal=False)
        with (
            patch.object(character, "msg") as msg,
            self.captureOnCommitCallbacks(execute=True),
        ):
            deliver_soulfray_reveal(character, reveal)
        payload = msg.call_args.kwargs["roulette_result"][1]
        self.assertEqual(set(payload), _PAYLOAD_KEYS)
        self.assertEqual(payload["title"], "Magical Endurance")
        self.assertEqual(payload["landed_level"], -3)
        level = next(item for item in payload["levels"] if item["success_level"] == -3)
        self.assertEqual(
            [outcome["label"] for outcome in level["outcomes"]],
            ["PLACEHOLDER death", "PLACEHOLDER wound"],
        )
        self.assertEqual(payload["landed_outcome_index"], 1)

    def test_a_tier_emptied_by_filtering_sends_no_wheel(self) -> None:
        _character, reveal = self._draw(
            self._stage(self._row("PLACEHOLDER death", character_loss=True)), lethal=False
        )
        self.assertIsNone(reveal)


class NonSoulfrayCallersUnchangedTests(TestCase):
    """select_consequence_from_result sends nothing by itself."""

    def test_select_consequence_from_result_never_spins(self) -> None:
        from actions.types import WeightedConsequence
        from world.checks.consequence_resolution import (
            select_consequence_from_result,
        )

        tier = CheckOutcomeFactory(name="Failure", success_level=-1)
        row = ConsequenceFactory(outcome_tier=tier, label="PLACEHOLDER mishap", theater=True)
        character = CharacterFactory()
        with patch.object(character, "msg") as msg:
            pending = select_consequence_from_result(
                character,
                _check_result(tier),
                [WeightedConsequence(consequence=row, weight=1, character_loss=False)],
            )
        self.assertEqual(pending.selected_consequence.consequence, row)
        msg.assert_not_called()


class SoulfrayRevealDeliveryTests(TestCase):
    """Delivery happens on commit, and the scene path plays it after the action's own wheel."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.botch = CheckOutcomeFactory(name="Critical Failure", success_level=-3)

    def _reveal(self) -> SoulfrayReveal:
        from actions.types import WeightedConsequence

        row = ConsequenceFactory(
            outcome_tier=self.botch, label="PLACEHOLDER scar", weight=1, theater=True
        )
        weighted = WeightedConsequence(consequence=row, weight=1, character_loss=False)
        return SoulfrayReveal(
            title="Soulfray Tearing",
            check_result=_check_result(self.botch),
            rows=(weighted,),
            selected=weighted,
            hidden_ids=frozenset(),
        )

    # --- accumulate_soulfray: default on-commit delivery, deferral, rollback -------------

    def _accumulate(self, character, *, defer_reveal: bool) -> SoulfrayResult | None:
        held = SoulfrayResult(
            severity_added=3, stage_name="Tearing", stage_advanced=True, reveal=self._reveal()
        )
        with (
            patch("world.magic.services.soulfray.calculate_soulfray_severity", return_value=3),
            patch(
                "world.magic.services.soulfray._handle_soulfray_accumulation",
                return_value=held,
            ),
        ):
            return accumulate_soulfray(
                character=character,
                anima=MagicMock(),
                deficit=5,
                soulfray_config=MagicMock(),
                check_result=None,
                defer_reveal=defer_reveal,
            )

    def test_accumulate_delivers_the_reveal_on_commit_by_default(self) -> None:
        character = CharacterFactory()
        with patch.object(character, "msg") as msg:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                self._accumulate(character, defer_reveal=False)
            msg.assert_not_called()  # nothing reaches the client before commit
            for callback in callbacks:
                callback()
        self.assertEqual(len(msg.call_args_list), 1)
        payload = msg.call_args.kwargs["roulette_result"][1]
        self.assertEqual(payload["title"], "Soulfray Tearing")

    def test_a_rolled_back_cast_never_spins(self) -> None:
        character = CharacterFactory()
        with (
            patch.object(character, "msg") as msg,
            self.captureOnCommitCallbacks(execute=True) as callbacks,
        ):
            try:
                with transaction.atomic():
                    self._accumulate(character, defer_reveal=False)
                    raise RuntimeError
            except RuntimeError:
                pass
        self.assertEqual(callbacks, [])
        msg.assert_not_called()

    def test_a_deferred_reveal_is_held_on_the_result_not_sent(self) -> None:
        character = CharacterFactory()
        with (
            patch.object(character, "msg") as msg,
            self.captureOnCommitCallbacks(execute=True) as callbacks,
        ):
            result = self._accumulate(character, defer_reveal=True)
        self.assertEqual(callbacks, [])
        msg.assert_not_called()
        self.assertIsNotNone(result.reveal)

    # --- the scene path plays the held reveal ------------------------------------------

    def _schedule(self, *, roller, target, **kwargs) -> tuple[MagicMock, MagicMock]:
        """Run the scene path with both wheel functions recorded; return the two recorders."""
        from world.scenes.action_services import (
            _schedule_check_outcome_theater,
        )

        request = SimpleNamespace(action_template_id=None, action_key="flirt")
        interaction = MagicMock()
        calls = MagicMock()
        with (
            patch("world.scenes.action_services.deliver_wheel", calls.action_wheel),
            patch("world.checks.theater.deliver_wheel", calls.soulfray_wheel),
        ):
            _schedule_check_outcome_theater(
                action_request=request,
                initiator_character=roller,
                target_character=target,
                interaction=interaction,
                soulfray_reveal=self._reveal(),
                **kwargs,
            )
        self.interaction = interaction
        return calls.action_wheel, calls.soulfray_wheel

    def test_scene_theater_plays_the_soulfray_reveal_after_the_action_wheel(self) -> None:
        roller = CharacterFactory()
        target = CharacterFactory()
        check_type = CheckTypeFactory(name="<Flirt check>")
        action_wheel, soulfray_wheel = self._schedule(
            roller=roller, target=target, check_result=_check_result(self.botch, check_type)
        )
        # The request has no action template, so the wheel is titled by its check.
        self.assertEqual(_titles_of(action_wheel.call_args_list), ["<Flirt check>"])
        self.assertEqual(_titles_of(soulfray_wheel.call_args_list), ["Soulfray Tearing"])
        reveal_call = soulfray_wheel.call_args
        self.assertEqual(reveal_call.kwargs["roller"], roller)
        self.assertIs(reveal_call.kwargs["interaction"], self.interaction)

    def test_the_held_reveal_plays_when_the_action_has_no_wheel_of_its_own(self) -> None:
        """The action rolled no check: it spins nothing, the backlash still plays."""
        roller = CharacterFactory()
        action_wheel, soulfray_wheel = self._schedule(
            roller=roller,
            target=None,
            check_result=None,
            resolution=SimpleNamespace(gate_results=[], main_result=None),
        )
        self.assertEqual(action_wheel.call_args_list, [])
        self.assertEqual(_titles_of(soulfray_wheel.call_args_list), ["Soulfray Tearing"])

    def test_the_enhanced_scene_action_defers_and_hands_the_reveal_on(self) -> None:
        """The one route that defers (_resolve_enhanced_action) asks use_technique to hold
        the reveal, and _soulfray_reveal_of reads it back off the result it returns."""
        from world.scenes.action_services import (
            _resolve_enhanced_action,
            _soulfray_reveal_of,
        )

        reveal = self._reveal()
        technique_result = MagicMock()
        technique_result.soulfray_result = SoulfrayResult(
            severity_added=1, stage_name="Tearing", stage_advanced=True, reveal=reveal
        )
        with (
            patch(
                "world.magic.services.use_technique", return_value=technique_result
            ) as use_technique,
            patch("world.magic.services.cast_threads.applicable_threads_for_cast", return_value=[]),
            patch("world.magic.services.fury.fury_cast_for", return_value=None),
        ):
            result = _resolve_enhanced_action(
                character=MagicMock(),
                technique=MagicMock(),
                action_template=MagicMock(),
                action_key="flirt",
                difficulty=10,
                context=MagicMock(),
            )
        self.assertIs(use_technique.call_args.kwargs["defer_soulfray_reveal"], True)
        self.assertIs(_soulfray_reveal_of(result), reveal)
