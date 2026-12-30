"""Fuzz: a roll about a goal, a like or a struggle, on every path a player rolls by (#5697).

The maintainer's rules, from #5381 and ``docs/systems/quirks.md``:

    22. The player "says that the check and its interaction are about one goal, one like or
        struggle, or both."
    28. "A roll succeeds when its final result is Success or better and fails when it is
        Failure or worse. A Partial Success neither earns nor costs."
    30. "Every check a player chooses to make carries that list: a scene action, a plain
        roll, a mission step, a combat action and a cast."
    35, 36. "A reverie is spent before the roll." "It lifts the final result one tier."
    38, 40. The first success about a like, and about a struggle, pays a reverie; "a success
        bought with a reverie also counts".
    44. "The bonus on a check is the points of the one goal the player names."
    89. "Nothing is stored in an ephemeral scene", and the roll still counts there.
    95. A tag with no roll "earns nothing and costs nothing".

    A stored action: "The result exists only after the target's player has answered", so
    nothing is taken until the roll; one stored action is one tagged check; "a new declaration
    replaces the whole action"; an entry set aside before the roll "is dropped without a
    refusal"; a roll that was stopped gives back the reverie and the day's bonus.

    "The difficulty step is one band (15 points) for each tier of the lever
    tagged_check_tier / like or struggle, read for the kind of the quirk named."

The combat path is ``test_tagged_check_journeys.ACombatActionWaitsForTheRound``. Results are
forced to a tier, so nothing here depends on a chart or on the dice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import patch

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.scene_checks import SceneSelfCheckAction
from core.table_cache import forget_all_table_reads
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, create_social_action_templates
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome, make_check_result, seed_doubling_ladder
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.services import goal_bonuses_used_today
from world.magic.factories import CharacterAnimaFactory
from world.magic.models import Technique
from world.mechanics.constants import (
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionInstanceFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionOption, MissionParticipant
from world.missions.services import resolve_option
from world.narrative.models import NarrativeMessageDelivery
from world.progression.seeds import seed_social_engagement_kudos_category
from world.quirks.check_context import (
    check_context_from_ids,
    open_check_context,
    open_stored_check_context,
    release_check_context,
    settle_check_context,
    store_check_context,
    tag_interaction,
)
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.factories import QuirkFactory
from world.quirks.models import StoredCheckContext, TaggedCheck
from world.quirks.services import reveries_held
from world.quirks.tests.roll_setup import hold, make_player, make_room, outcome_tiers
from world.quirks.types import CheckContext, QuirkError
from world.scenes.action_constants import ConsentDecision
from world.scenes.action_services import create_action_request, respond_to_action_request
from world.scenes.cast_services import request_technique_cast
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneActionRequestFactory,
    SceneFactory,
)
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.tests.cast_test_helpers import grant_technique, make_benign_castable_technique
from world.seeds.consent import seed_social_consent_categories
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.models import CharacterVitals

GOAL_POINTS = 10
#: 10% of a rank at level 1, which the doubling ladder makes 20 points wide (#6099).
GOAL_BONUS = 2
#: The result tiers worst to best, and the level each sits at (ruling 37).
LADDER = (
    "Critical Failure",
    "Failure",
    "Partial Success",
    "Success",
    "Critical Success",
    "Spectacular Success",
    "Inhumanly Successful",
)
FAILURE, PARTIAL, SUCCESS = 1, 2, 3

PLAIN, SCENE_ACTION, CAST, MISSION = "plain roll", "scene action", "cast", "mission step"
EPHEMERAL, POSE = "ephemeral scene", "pose with no roll"


@dataclass(frozen=True)
class Roll:
    """One roll as a player makes it: what it is about, and the tier it lands on."""

    path: str
    about_goal: bool
    quirk_kind: str | None
    asks_reverie: bool
    holds: int
    landed: int


rolls = st.builds(
    Roll,
    path=st.sampled_from([PLAIN, SCENE_ACTION, CAST, MISSION, EPHEMERAL, POSE]),
    about_goal=st.booleans(),
    quirk_kind=st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]),
    asks_reverie=st.booleans(),
    holds=st.integers(0, 2),
    landed=st.integers(0, len(LADDER) - 1),
)


def _flush() -> None:
    flush_cache()
    forget_all_table_reads()


class EveryPathCarriesTheContext(HypothesisTestCase):
    """The same roll about the same things comes to the same end by any path."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_social_engagement_kudos_category()
        CheckSystemSetupFactory.create()
        outcome_tiers()
        create_social_action_templates()
        seed_doubling_ladder()
        seed_social_consent_categories()
        room = make_room("The Test Room")
        ysmay = make_player("Ysmay", room=room)
        sheet = ysmay.sheet_data
        cls.sheet_id = sheet.pk
        cls.scene_id = SceneFactory(room=room).pk
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        technique = make_benign_castable_technique()
        grant_technique(sheet.primary_persona, technique)
        cls.technique_id = technique.pk
        hobb = PersonaFactory()
        hobb.character_sheet.character.db_account = AccountFactory()
        hobb.character_sheet.character.save(update_fields=["db_account"])
        cls.hobb_id = hobb.pk
        check = CheckTypeFactory(name="<Test check>")
        cls.check_id = check.pk
        template = MissionTemplateFactory(name="tagged-step", risk_tier=4)
        node = MissionNodeFactory(template=template, key="entry", is_entry=True)
        actor = MissionParticipantFactory(
            instance=MissionInstanceFactory(template=template),
            character=sheet,
            is_contract_holder=True,
        )
        option = MissionOptionFactory(
            node=node,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=check,
        )
        for tier in outcome_tiers().values():
            MissionOptionRouteFactory(option=option, outcome_tier=tier, target_node=None)
        cls.actor_id, cls.option_id = actor.pk, option.pk
        _flush()

    # -- the paths ----------------------------------------------------------------

    def _roll(self, roll: Roll, context: CheckContext, tiers: dict) -> tuple[Any, int]:
        """Make ``roll`` by its path. Returns the tier it ended on and the bonus it carried."""
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        persona = sheet.primary_persona
        scene = Scene.objects.get(pk=self.scene_id)
        given = None if context.is_empty else context
        with force_check_outcome(tiers[LADDER[roll.landed]]) as capture:
            if roll.path == PLAIN:
                result = SceneSelfCheckAction().run(
                    actor=sheet.character,
                    check_type_ref=self.check_id,
                    difficulty="normal",
                    tag_goal_id=context.goal.pk if context.goal else None,
                    tag_quirk_id=context.quirk.pk if context.quirk else None,
                    spend_reverie=context.spend_reverie,
                )
                self.assertTrue(result.success, result.message)
                ended = self._stored_result(sheet)
            elif roll.path == CAST:
                cast = request_technique_cast(
                    scene=scene,
                    initiator_persona=persona,
                    technique=Technique.objects.get(pk=self.technique_id),
                    check_context=given,
                )
                ended = cast.result.action_resolution.main_result.check_result.outcome
                self.cast_line_id = cast.outcome_interaction.pk
            elif roll.path == MISSION:
                actor = MissionParticipant.objects.get(pk=self.actor_id)
                option = MissionOption.objects.get(pk=self.option_id)
                ended = resolve_option(
                    actor.instance, option.node, option, actor, check_context=given
                ).outcome
            else:
                request = create_action_request(
                    scene=scene,
                    initiator_persona=persona,
                    target_persona=Persona.objects.get(pk=self.hobb_id),
                    action_key="intimidate",
                    check_context=given,
                )
                # Declared, and nothing is taken until Hobb's player answers.
                self.assertEqual(reveries_held(sheet), roll.holds)
                self.assertEqual(goal_bonuses_used_today(sheet), 0)
                self.assertFalse(TaggedCheck.objects.exists())
                answered = respond_to_action_request(
                    action_request=request, decision=ConsentDecision.ACCEPT
                )
                ended = answered.action_resolution.main_result.check_result.outcome
        return ended, capture.calls[-1].extra_modifiers

    @staticmethod
    def _stored_result(sheet: CharacterSheet) -> Any:
        return ConsequenceOutcome.objects.filter(character=sheet).latest("pk").outcome

    @settings(max_examples=30, deadline=None)
    @given(roll=rolls)
    @example(roll=Roll(PLAIN, True, QuirkKind.LIKE, True, 1, SUCCESS))
    @example(roll=Roll(SCENE_ACTION, True, QuirkKind.STRUGGLE, True, 1, FAILURE))
    @example(roll=Roll(SCENE_ACTION, False, QuirkKind.LIKE, False, 0, SUCCESS))
    @example(roll=Roll(SCENE_ACTION, False, None, False, 0, SUCCESS))
    @example(roll=Roll(PLAIN, False, None, False, 0, SUCCESS))
    @example(roll=Roll(SCENE_ACTION, False, QuirkKind.STRUGGLE, True, 0, FAILURE))
    @example(roll=Roll(CAST, True, QuirkKind.LIKE, True, 1, SUCCESS))
    @example(roll=Roll(CAST, False, QuirkKind.STRUGGLE, False, 0, FAILURE))
    @example(roll=Roll(CAST, False, None, False, 0, SUCCESS))
    @example(roll=Roll(MISSION, True, QuirkKind.LIKE, True, 1, SUCCESS))
    @example(roll=Roll(MISSION, False, QuirkKind.STRUGGLE, False, 0, FAILURE))
    @example(roll=Roll(MISSION, False, None, False, 0, SUCCESS))
    @example(roll=Roll(EPHEMERAL, True, QuirkKind.STRUGGLE, False, 0, FAILURE))
    @example(roll=Roll(EPHEMERAL, False, QuirkKind.LIKE, True, 1, PARTIAL))
    @example(roll=Roll(PLAIN, False, None, True, 1, FAILURE))
    # Lifted from the worst tier she still fails, about nothing: recorded, and no crashout.
    @example(roll=Roll(PLAIN, False, None, True, 1, 0))
    @example(roll=Roll(POSE, True, QuirkKind.LIKE, True, 1, SUCCESS))
    @example(roll=Roll(PLAIN, False, None, True, 0, SUCCESS))
    # The worst tier is a failure like any other.
    @example(roll=Roll(PLAIN, False, QuirkKind.STRUGGLE, False, 0, 0))
    def test_the_goal_adds_the_reverie_lifts_and_the_end_result_pays_or_costs(
        self, roll: Roll
    ) -> None:
        _flush()
        tiers = outcome_tiers()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        goal = CharacterGoalFactory(character=sheet, points=GOAL_POINTS)
        quirk = (
            QuirkFactory(character=sheet, kind=roll.quirk_kind)
            if roll.quirk_kind is not None
            else None
        )
        context = CheckContext(
            goal=goal if roll.about_goal else None, quirk=quirk, spend_reverie=roll.asks_reverie
        )
        hold(sheet, roll.holds)

        with (
            patch("world.scenes.action_services.accrue"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            if roll.path == POSE:
                pose = InteractionFactory(persona=sheet.primary_persona)
                tag_interaction(sheet, context, pose)
            elif roll.path == EPHEMERAL:
                self._settle_where_nothing_is_kept(sheet, roll, context, tiers)
            else:
                ended, bonus = self._roll(roll, context, tiers)

        rolled = roll.path != POSE
        spent = rolled and roll.asks_reverie and roll.holds > 0
        final = min(roll.landed + (1 if spent else 0), len(LADDER) - 1)
        tagged = roll.about_goal or quirk is not None
        if roll.path in (PLAIN, SCENE_ACTION, CAST, MISSION):
            self.assertEqual(ended, tiers[LADDER[final]])
            self.assertEqual(bonus, GOAL_BONUS if roll.about_goal else 0)
        self.assertEqual(goal_bonuses_used_today(sheet), 1 if rolled and roll.about_goal else 0)

        # Spent before the roll; earned by a success about a like or a struggle, and by
        # nothing about a goal.
        earned = rolled and quirk is not None and final >= SUCCESS
        self.assertEqual(reveries_held(sheet), roll.holds - int(spent) + int(earned))
        # A failure about something crashes out once; anything better, or a roll about
        # nothing, does not.
        crashed = rolled and tagged and final <= FAILURE
        self.assertEqual(self._crashouts(sheet), 1 if crashed else 0)

        self.assertFalse(StoredCheckContext.objects.exists())
        self._check_the_record(roll, context, tiers[LADDER[final]], spent=spent)

    def _settle_where_nothing_is_kept(
        self, sheet: CharacterSheet, roll: Roll, context: CheckContext, tiers: dict
    ) -> None:
        """A roll in an ephemeral scene, on the seam its path calls: the lift is the path's."""
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        unstored = Interaction.unstored(persona=sheet.primary_persona, scene=scene, content="")
        opened = open_check_context(sheet, context, check_type=None)
        level = tiers[LADDER[roll.landed]].success_level + opened.outcome_lift
        record = settle_check_context(opened, make_check_result(level), interaction=unstored)
        self.assertIsNone(record)
        self.assertIsNone(tag_interaction(sheet, context, unstored))

    def _crashouts(self, sheet: CharacterSheet) -> int:
        """How many times her player was told the crashout's one line (ruling 26)."""
        return NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=sheet, message__body__contains="ly fatigued."
        ).count()

    def _check_the_record(
        self, roll: Roll, context: CheckContext, final: Any, *, spent: bool
    ) -> None:
        tagged = context.goal is not None or context.quirk is not None
        if roll.path == EPHEMERAL or not (tagged or spent):
            self.assertFalse(TaggedCheck.objects.exists())
            return
        record = TaggedCheck.objects.get()
        rolled = roll.path != POSE
        self.assertEqual((record.goal, record.quirk), (context.goal, context.quirk))
        self.assertEqual(record.goal_bonus, GOAL_BONUS if rolled and context.goal else 0)
        self.assertEqual(record.reverie_spent, spent)
        self.assertEqual(record.outcome, final if rolled else None)
        self.assertEqual(record.note, "")
        # A mission step has no line in a scene to hang on; every other path has.
        self.assertEqual(record.interaction_id is None, roll.path == MISSION)
        # The record points at the roll that was stored, where the path stores one, and at
        # the line that roll printed.
        if roll.path in (PLAIN, SCENE_ACTION):
            stored = ConsequenceOutcome.objects.latest("pk")
            self.assertEqual(record.consequence_outcome, stored)
            self.assertEqual(record.interaction_id, stored.action_interaction_id)
        else:
            self.assertIsNone(record.consequence_outcome)
        if roll.path == CAST:
            self.assertEqual(record.interaction_id, self.cast_line_id)


class WhichEntryMayBeNamed(HypothesisTestCase):
    """Only the roller's own active entries, however the request spells the id."""

    @settings(max_examples=30, deadline=None)
    @given(
        names_goal=st.booleans(),
        own=st.booleans(),
        active=st.booleans(),
        as_text=st.booleans(),
    )
    @example(names_goal=True, own=False, active=True, as_text=False)
    @example(names_goal=False, own=False, active=True, as_text=False)
    @example(names_goal=True, own=True, active=False, as_text=False)
    @example(names_goal=False, own=True, active=False, as_text=False)
    @example(names_goal=True, own=True, active=True, as_text=True)
    def test_a_strangers_or_an_inactive_entry_is_refused(
        self, names_goal: bool, own: bool, active: bool, as_text: bool
    ) -> None:
        roller = CharacterSheetFactory()
        holder = roller if own else CharacterSheetFactory()
        if names_goal:
            status = GoalStatus.ACTIVE if active else GoalStatus.INACTIVE
            entry = CharacterGoalFactory(character=holder, status=status)
            context = CheckContext(goal=entry)
            unknown, inactive = "No such goal found.", "That goal is not active."
        else:
            status = QuirkStatus.ACTIVE if active else QuirkStatus.HIDDEN
            entry = QuirkFactory(character=holder, status=status)
            context = CheckContext(quirk=entry)
            unknown = "No such like or struggle found."
            inactive = "That like or struggle is not active."
        field = "goal_id" if names_goal else "quirk_id"
        raw = str(entry.pk) if as_text else entry.pk

        if own and active:
            self.assertEqual(check_context_from_ids(roller, **{field: raw}), context)
        else:
            with self.assertRaises(QuirkError) as asked:
                check_context_from_ids(roller, **{field: raw})
            # The roll asks again, for a caller that built the context itself.
            with self.assertRaises(QuirkError) as opened:
                open_check_context(roller, context, check_type=None)
            for refusal in (asked, opened):
                self.assertEqual(refusal.exception.user_message, inactive if own else unknown)
        with self.assertRaises(QuirkError):
            check_context_from_ids(roller, **{field: "the first one"})
        self.assertIsNone(check_context_from_ids(roller, goal_id="", quirk_id=None))


class TheDifficultyStep(HypothesisTestCase):
    @settings(max_examples=30, deadline=None)
    @given(
        like=st.integers(-3, 3),
        struggle=st.integers(-3, 3),
        kind=st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]),
    )
    @example(like=-1, struggle=2, kind=QuirkKind.LIKE)
    @example(like=-1, struggle=2, kind=QuirkKind.STRUGGLE)
    @example(like=-1, struggle=2, kind=None)
    def test_a_quirk_moves_it_fifteen_a_tier_by_its_own_kinds_cards(
        self, like: int, struggle: int, kind: str | None
    ) -> None:
        sheet = CharacterSheetFactory()
        for target, tiers in (
            (TAGGED_CHECK_TIER_LIKE_TARGET_NAME, like),
            (TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME, struggle),
        ):
            if tiers:
                grant_lever(sheet, TAGGED_CHECK_TIER_CATEGORY_NAME, target, tiers)
        context = CheckContext(
            goal=CharacterGoalFactory(character=sheet, points=GOAL_POINTS),
            quirk=QuirkFactory(character=sheet, kind=kind) if kind is not None else None,
        )
        opened = open_check_context(sheet, context, check_type=None)
        tiers = {None: 0, QuirkKind.LIKE: like, QuirkKind.STRUGGLE: struggle}[kind]
        self.assertEqual(opened.difficulty_shift, 15 * tiers)


DECLARE, CLEAR, ROLL, STOP, SPEND_ELSEWHERE, RETIRE = (
    "declare",
    "declare about nothing",
    "roll",
    "stopped roll",
    "spend a reverie elsewhere",
    "set the like aside",
)
_steps = st.lists(
    st.tuples(
        st.sampled_from([DECLARE, CLEAR, ROLL, STOP, SPEND_ELSEWHERE, RETIRE]),
        st.booleans(),
        st.booleans(),
        st.booleans(),
    ),
    min_size=1,
    max_size=9,
)


class AnActionThatWaits(HypothesisTestCase):
    """Whatever happens between declaring an action and rolling it, the roll takes what is
    there when it is made, once."""

    @settings(max_examples=30, deadline=None)
    @given(steps=_steps, holds=st.integers(0, 2))
    @example(steps=[(DECLARE, True, True, True), (ROLL, False, False, False)], holds=1)
    @example(
        steps=[
            (DECLARE, True, True, True),
            (STOP, False, False, False),
            (ROLL, False, False, False),
        ],
        holds=1,
    )
    @example(
        steps=[
            (DECLARE, False, True, True),
            (SPEND_ELSEWHERE, False, False, False),
            (STOP, False, False, False),
        ],
        holds=1,
    )
    @example(
        steps=[
            (DECLARE, True, True, False),
            (RETIRE, False, False, False),
            (ROLL, False, False, False),
            (ROLL, False, False, False),
        ],
        holds=0,
    )
    @example(
        steps=[
            (DECLARE, True, False, True),
            (DECLARE, False, True, False),
            (CLEAR, False, False, False),
        ],
        holds=0,
    )
    @example(
        steps=[
            (DECLARE, True, False, False),
            (ROLL, False, False, False),
            (DECLARE, True, False, False),
            (STOP, False, False, False),
        ],
        holds=0,
    )
    def test_a_stored_context_is_opened_once_and_given_back_when_nothing_rolled(
        self, steps: list[tuple[str, bool, bool, bool]], holds: int
    ) -> None:
        seed_doubling_ladder()
        sheet = CharacterSheetFactory()
        goal = CharacterGoalFactory(character=sheet, points=GOAL_POINTS)
        like = QuirkFactory(character=sheet, kind=QuirkKind.LIKE)
        request = SceneActionRequestFactory(initiator_persona=PersonaFactory(character_sheet=sheet))
        hold(sheet, holds)

        # The oracle: what waits on the action, what she holds, whether the day's one goal
        # bonus has been used.
        waiting: tuple[bool, bool, bool] | None = None
        held, bonus_used, like_active = holds, False, True

        for step, about_goal, about_like, asks in steps:
            if step == DECLARE:
                context = CheckContext(
                    goal=goal if about_goal else None,
                    quirk=like if about_like else None,
                    spend_reverie=asks,
                )
                store_check_context(context, scene_action_request=request)
                # A declaration replaces the whole action.
                waiting = (
                    (about_goal, about_like, asks) if any((about_goal, about_like, asks)) else None
                )
            elif step == CLEAR:
                store_check_context(None, scene_action_request=request)
                waiting = None
            elif step == SPEND_ELSEWHERE:
                open_check_context(sheet, CheckContext(spend_reverie=True), check_type=None)
                held = max(0, held - 1)
            elif step == RETIRE:
                like.status = QuirkStatus.INACTIVE
                like.save()
                like_active = False
            else:
                opened = open_stored_check_context(
                    sheet, check_type=None, scene_action_request=request
                )
                self.assertFalse(StoredCheckContext.objects.exists())
                if waiting is not None:
                    # An entry set aside is dropped without a refusal.
                    waiting = (waiting[0], waiting[1] and like_active, waiting[2])
                if waiting is None or not any(waiting):
                    self.assertIsNone(opened)
                    waiting = None
                    continue
                on_goal, on_like, wants = waiting
                spent = wants and held > 0
                bonus = GOAL_BONUS if on_goal and not bonus_used else 0
                self.assertEqual(
                    (opened.goal, opened.quirk),
                    (
                        goal if on_goal else None,
                        like if on_like else None,
                    ),
                )
                self.assertEqual(
                    (opened.goal_bonus, opened.reverie_spent, opened.outcome_lift),
                    (bonus, spent, int(spent)),
                )
                self.assertEqual(reveries_held(sheet), held - int(spent))
                self.assertEqual(goal_bonuses_used_today(sheet), int(bonus_used or bonus > 0))
                if step == STOP:
                    # Nothing rolled: all of it goes back, and the action keeps what it asked.
                    release_check_context(opened, scene_action_request=request)
                else:
                    waiting = None
                    held -= int(spent)
                    bonus_used = bonus_used or bonus > 0

            self.assertEqual(reveries_held(sheet), held)
            self.assertEqual(goal_bonuses_used_today(sheet), int(bonus_used))
            stored = StoredCheckContext.objects.filter(scene_action_request=request).first()
            self.assertEqual(
                (stored.goal_id is not None, stored.quirk_id is not None, stored.spend_reverie)
                if stored
                else None,
                waiting,
            )
        self.assertFalse(TaggedCheck.objects.exists())
