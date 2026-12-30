"""Fuzz: the day's budget of goal bonuses is counted from use (#5381).

The maintainer's rules, from the issue and his answer of 2026-12-06:

    44. "The bonus on a check is the points of the one goal the player names."
    92. "A goal's bonus can be drawn once a day, and that is one draw for the character
        across all goals ... A goal tagged after the day's bonus is used still counts as
        tagged. It adds no bonus." A card may add draws to the day.

    "The goal limit should not be tied to the fact it is in an interaction, but that a
    check was done using it. It is bad to have that counter be in the interaction for
    exactly this reason- what if someone also just did a free form goal check elsewhere?
    No, we need to care about it being used, even if the interaction is not recorded."

So a bonus is used when a check is rolled with it, wherever the roll is made, and an
action that never rolls has used none. The oracle below is written from those sentences,
never read back from the code: it walks the day's rolls in order and hands the bonus to
the first ones the budget covers.
"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import make_check_result, seed_doubling_ladder
from world.goals.factories import CharacterGoalFactory
from world.goals.services import goal_bonuses_used_today
from world.mechanics.constants import (
    GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
    GOAL_POINTS_CATEGORY_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.check_context import (
    open_check_context,
    open_stored_check_context,
    release_check_context,
    settle_check_context,
    store_check_context,
)
from world.quirks.models import TaggedCheck
from world.quirks.types import CheckContext, OpenedCheckContext
from world.scenes.constants import InteractionVisibility, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneActionRequestFactory,
    SceneFactory,
)
from world.scenes.models import Interaction, Persona, Scene

BASE_DRAWS_A_DAY = 1
GOAL_POINTS = (5, 10)
#: What each is worth at level 1 on the doubling ladder, whose first rank is 20 points wide:
#: 5% and 10% of it (#6099).
GOAL_BONUSES = (1, 2)

#: Where a roll is made. The first three store an interaction or nothing at all; an
#: ephemeral scene stores nothing of the roll.
STORED, VERY_PRIVATE, NO_INTERACTION, EPHEMERAL = "stored", "very private", "none", "ephemeral"
#: An action declared on a target and rolled when the target answers.
WAITED_THEN_ROLLED = "waited then rolled"
#: An action declared on a target who refuses or never answers: no check is rolled.
NEVER_ROLLED = "never rolled"
#: A roll that was about to be made and was stopped before it was.
STOPPED = "stopped"

ROLLED = (STORED, VERY_PRIVATE, NO_INTERACTION, EPHEMERAL, WAITED_THEN_ROLLED)
KEEPS_A_RECORD = (STORED, VERY_PRIVATE, NO_INTERACTION, WAITED_THEN_ROLLED)


@dataclass(frozen=True)
class Step:
    """One thing a player does with a goal named on it."""

    kind: str
    goal_index: int
    success_level: int


steps = st.lists(
    st.builds(
        Step,
        kind=st.sampled_from([*ROLLED, NEVER_ROLLED, STOPPED]),
        goal_index=st.integers(0, len(GOAL_POINTS) - 1),
        success_level=st.integers(-1, 2),
    ),
    max_size=10,
)


def _settle(
    step: Step,
    opened: OpenedCheckContext,
    persona: Persona,
    scene: Scene,
    ephemeral_scene: Scene,
) -> TaggedCheck | None:
    """Land ``step``'s roll where the step says it is made, and return its record."""
    result = make_check_result(step.success_level)
    if step.kind == EPHEMERAL:
        unstored = Interaction.unstored(persona=persona, scene=ephemeral_scene, content="")
        record = settle_check_context(opened, result, interaction=unstored)
        assert record is None
        return None
    if step.kind == NO_INTERACTION:
        return settle_check_context(opened, result)
    interaction = InteractionFactory(
        persona=persona,
        scene=scene,
        visibility=(
            InteractionVisibility.VERY_PRIVATE
            if step.kind == VERY_PRIVATE
            else InteractionVisibility.DEFAULT
        ),
    )
    return settle_check_context(opened, result, interaction=interaction)


class TheDaysGoalBonusesNeverExceedTheBudget(HypothesisTestCase):
    @settings(max_examples=30, deadline=None)
    @given(steps=steps, extra_draws=st.integers(-1, 3))
    @example(steps=[Step(NO_INTERACTION, 0, 1), Step(NO_INTERACTION, 1, 1)], extra_draws=0)
    @example(steps=[Step(NO_INTERACTION, 0, 1)] * 3, extra_draws=1)
    @example(steps=[Step(STORED, 0, 1)] * 3, extra_draws=1)
    def test_the_first_rolls_the_budget_covers_get_the_bonus_wherever_they_are_made(
        self, steps: list[Step], extra_draws: int
    ) -> None:
        seed_doubling_ladder()
        sheet = CharacterSheetFactory()
        persona = PersonaFactory(character_sheet=sheet)
        goals = [
            CharacterGoalFactory(character=sheet, points=points, ordinal=number)
            for number, points in enumerate(GOAL_POINTS, start=1)
        ]
        if extra_draws:
            grant_lever(
                sheet,
                GOAL_POINTS_CATEGORY_NAME,
                GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
                extra_draws,
            )
        budget = max(0, BASE_DRAWS_A_DAY + extra_draws)
        scene = SceneFactory()
        ephemeral_scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)

        # How many rolls have been made with a goal's bonus so far today.
        used = 0
        for step in steps:
            goal = goals[step.goal_index]
            context = CheckContext(goal=goal)
            # The oracle: the bonus goes to a roll while the day has a draw left.
            owed = GOAL_BONUSES[step.goal_index] if used < budget else 0

            if step.kind == NEVER_ROLLED:
                store_check_context(
                    context,
                    scene_action_request=SceneActionRequestFactory(initiator_persona=persona),
                )
                assert goal_bonuses_used_today(sheet) == used, step
                continue

            if step.kind == WAITED_THEN_ROLLED:
                request = SceneActionRequestFactory(initiator_persona=persona)
                store_check_context(context, scene_action_request=request)
                # Declaring uses nothing: the target has not answered.
                assert goal_bonuses_used_today(sheet) == used, step
                opened = open_stored_check_context(
                    sheet, check_type=None, scene_action_request=request
                )
            else:
                opened = open_check_context(sheet, context, check_type=None)
            assert opened is not None
            assert opened.goal_bonus == owed, (step, used, budget)
            assert opened.goal == goal

            if step.kind == STOPPED:
                # No check was rolled, so the day's draw is whole again.
                release_check_context(opened)
                assert goal_bonuses_used_today(sheet) == used, step
                continue

            record = _settle(step, opened, persona, scene, ephemeral_scene)
            if step.kind in KEEPS_A_RECORD:
                # What the stored roll received is on its own record, 0 past the budget.
                assert record is not None
                assert (record.goal, record.goal_bonus) == (goal, owed), step

            if owed:
                used += 1
            assert goal_bonuses_used_today(sheet) == used, step

        # The rolls that got a bonus are the first ones the budget covers, and no more.
        assert used <= budget
        assert used == min(budget, sum(1 for step in steps if step.kind in ROLLED))
        # The stored records alone would miss every roll an ephemeral scene made.
        assert TaggedCheck.objects.filter(character=sheet, goal_bonus__gt=0).count() <= used
