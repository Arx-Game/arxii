"""Terminal-path integration tests for the Mission→Beat seam.

When ``_finish_terminal`` fires (the single chokepoint for SOLO and JOINT
terminal completion), ``on_mission_complete_for_beat`` runs. With
``source_beat`` set we expect exactly one trigger record per termination
and a ``BeatCompletion``; with ``source_beat=None`` we expect none.
"""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.types import CheckResult
from world.missions.constants import (
    ConflictMode,
    JointCombine,
    OptionKind,
    OptionSource,
)
from world.missions.factories import (
    MissionInstanceFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.models import (
    MissionGroupBallot,
    MissionInstance,
    MissionNode,
    MissionOption,
    MissionOptionRoute,
)
from world.missions.services import beat as beat_service, resolve_group_node, resolve_option
from world.stories.constants import BeatOutcome, BeatPredicateType
from world.stories.factories import BeatFactory, StoryProgressFactory
from world.stories.models import Beat, BeatCompletion
from world.traits.factories import CheckOutcomeFactory

_PERFORM_CHECK = "world.missions.services.resolution.perform_check"


def _result_for(check_type: object, outcome: object) -> CheckResult:
    """A minimal deterministic CheckResult (no dice) for patched checks.

    Mirrors the helper in :mod:`world.missions.tests.test_services_multiplayer`.
    """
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


class SoloTerminalBeatSeamTests(TestCase):
    """SOLO ``_finish_terminal`` → exactly one trigger when beat-bound, zero
    otherwise."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory().character
        CharacterSheetFactory(character=cls.character)
        cls.template = MissionTemplateFactory(name="beat-seam-solo-tmpl", risk_tier=2)

    def setUp(self) -> None:
        beat_service.clear_triggers()

    def _beat(self, *, predicate_type: str = BeatPredicateType.GM_MARKED) -> Beat:
        """A Beat with an active StoryProgress wired for its story (shared setup)."""
        beat = BeatFactory(predicate_type=predicate_type)
        story = beat.episode.chapter.story
        sheet = self.character.sheet_data
        story.character_sheet = sheet
        story.save()
        StoryProgressFactory(story=story, character_sheet=sheet)
        return beat

    def _make_terminal_run(
        self,
        *,
        source_beat: Beat | None,
    ) -> tuple[MissionInstance, MissionNode, object, MissionOption]:
        instance = MissionInstanceFactory(template=self.template, source_beat=source_beat)
        entry = MissionNodeFactory(template=self.template, key="entry", is_entry=True)
        actor = MissionParticipantFactory(
            instance=instance,
            character=self.character.sheet_data,
            is_contract_holder=True,
        )
        option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.BRANCH,
            source_kind=OptionSource.AUTHORED,
        )
        # Null-tier terminal route (#3565): lets tests read/override its
        # authored beat_outcome via MissionOptionRoute.objects.get(...).
        MissionOptionRouteFactory(option=option, outcome_tier=None, target_node=None)
        return instance, entry, actor, option

    def test_solo_terminal_of_beat_bound_records_one_trigger(self) -> None:
        beat = BeatFactory()
        # The beat needs an active StoryProgress for its story to complete.
        story = beat.episode.chapter.story
        sheet = self.character.sheet_data
        story.character_sheet = sheet
        story.save()
        StoryProgressFactory(story=story, character_sheet=sheet)
        instance, entry, actor, option = self._make_terminal_run(source_beat=beat)

        # BRANCH option with no branch_target / null-tier route → terminal.
        resolve_option(instance, entry, option, actor)

        triggers = beat_service.get_triggers()
        self.assertEqual(len(triggers), 1)
        self.assertEqual(triggers[0].instance_pk, instance.pk)
        self.assertEqual(triggers[0].beat_pk, beat.pk)
        # BRANCH terminal → GM_MARKED beat resolved as SUCCESS.
        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.SUCCESS)
        self.assertTrue(BeatCompletion.objects.filter(beat=beat).exists())

    def test_solo_terminal_of_free_instance_records_no_trigger(self) -> None:
        instance, entry, actor, option = self._make_terminal_run(source_beat=None)

        resolve_option(instance, entry, option, actor)

        self.assertEqual(beat_service.get_triggers(), ())

    def test_branch_terminal_with_authored_failure_records_failure_and_key(self) -> None:
        beat = self._beat(predicate_type=BeatPredicateType.OUTCOME_TIER)
        instance, entry, actor, option = self._make_terminal_run(source_beat=beat)
        route = MissionOptionRoute.objects.get(option=option, outcome_tier__isnull=True)
        route.beat_outcome = BeatOutcome.FAILURE
        route.save()

        resolve_option(instance, entry, option, actor)

        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.FAILURE)
        self.assertEqual(beat.outcome_key, option.key)

    def test_branch_terminal_defaults_to_success_on_outcome_tier_beat(self) -> None:
        beat = self._beat(predicate_type=BeatPredicateType.OUTCOME_TIER)
        instance, entry, actor, option = self._make_terminal_run(source_beat=beat)

        resolve_option(instance, entry, option, actor)

        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.SUCCESS)
        self.assertEqual(beat.outcome_key, option.key)

    def test_tier_route_still_derives_from_success_level(self) -> None:
        # A CHECK option whose failure-tier route is terminal; the check is
        # forced to fail (pattern mirrors JointTerminalBeatSeamTests below,
        # which forces success via the same _PERFORM_CHECK patch).
        beat = self._beat(predicate_type=BeatPredicateType.OUTCOME_TIER)
        instance, entry, actor, _unused_option = self._make_terminal_run(source_beat=beat)
        check_type = CheckTypeFactory(name="BeatSoloFailCheck")
        failure = CheckOutcomeFactory(name="BeatSoloFailure", success_level=-2)
        option = MissionOptionFactory(
            node=entry,
            order=1,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=check_type,
        )
        MissionOptionRouteFactory(option=option, outcome_tier=failure, target_node=None)

        with patch(_PERFORM_CHECK, return_value=_result_for(check_type, failure)):
            resolve_option(instance, entry, option, actor)

        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.FAILURE)
        self.assertEqual(beat.outcome_key, option.key)


class JointTerminalBeatSeamTests(TestCase):
    """JOINT ``_finish_terminal`` runs exactly once (Phase 4 invariant) — so
    the seam fires exactly once even though there are N participants."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.char_h = CharacterFactory()
        cls.char_2 = CharacterFactory()
        CharacterSheetFactory(character=cls.char_h)
        CharacterSheetFactory(character=cls.char_2)
        cls.template = MissionTemplateFactory(name="beat-seam-joint-tmpl", risk_tier=2)
        cls.success = CheckOutcomeFactory(name="BeatJSuccess", success_level=3)
        cls.sneak = CheckTypeFactory(name="BeatJSneak")

    def setUp(self) -> None:
        beat_service.clear_triggers()

    def _setup_joint_run(
        self,
        source_beat: Beat,
    ) -> tuple[MissionInstance, MissionNode, dict]:
        instance = MissionInstanceFactory(template=self.template, source_beat=source_beat)
        node = MissionNodeFactory(
            template=self.template,
            key="entry",
            is_entry=True,
            conflict_mode=ConflictMode.JOINT,
            joint_combine=JointCombine.ANY,
        )
        holder = MissionParticipantFactory(
            instance=instance,
            character=self.char_h.sheet_data,
            is_contract_holder=True,
        )
        p2 = MissionParticipantFactory(instance=instance, character=self.char_2.sheet_data)

        option = MissionOptionFactory(
            node=node,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=self.sneak,
        )
        # Terminal route on holder pick's success — _combined_route routes
        # by combined bucket via the holder's authored route-set.
        # _combined_route also requires a non-empty failure pool to exist
        # only when combined result is failure; here we force all-success.
        MissionOptionRouteFactory(
            option=option,
            outcome_tier=self.success,
            target_node=None,  # terminal
        )

        picks = {holder: option, p2: option}
        return instance, node, picks

    def test_joint_terminal_of_beat_bound_records_one_trigger(self) -> None:
        # OUTCOME_TIER beat: the JOINT CHECK terminal has a graded outcome_tier.
        beat = BeatFactory(predicate_type=BeatPredicateType.OUTCOME_TIER)
        story = beat.episode.chapter.story
        sheet = self.char_h.sheet_data
        story.character_sheet = sheet
        story.save()
        StoryProgressFactory(story=story, character_sheet=sheet)
        instance, node, picks = self._setup_joint_run(source_beat=beat)
        instance.current_node = node
        instance.save(update_fields=["current_node"])

        # Every per-attempt perform_check returns success → JointCombine.ANY
        # ⇒ combined success ⇒ terminal route via _combined_route.
        for participant, picked in picks.items():
            MissionGroupBallot.objects.create(
                instance=instance, node=node, participant=participant, picked_option=picked
            )
        with patch(
            _PERFORM_CHECK,
            return_value=_result_for(self.sneak, self.success),
        ):
            resolve_group_node(instance, node)

        triggers = beat_service.get_triggers()
        self.assertEqual(len(triggers), 1)
        self.assertEqual(triggers[0].instance_pk, instance.pk)
        self.assertEqual(triggers[0].beat_pk, beat.pk)
        # Graded tier (success_level=3) → OUTCOME_TIER beat resolved as SUCCESS.
        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.SUCCESS)
        completion = BeatCompletion.objects.get(beat=beat)
        self.assertEqual(completion.outcome_tier, self.success)
