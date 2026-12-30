"""Journey: staff see a missing level row on the tuning dashboard before a roll reaches it (#5350).

A level with no row is an error, so the dashboard's required-content panel is where staff
find the gap. Its check level dependency lists each level the lane lacks a row for, up to the
highest level a capability can be lifted to (a capability's innate level plus the largest
effect a condition gives it) and the row above the highest level a character holds (an attack's
rating is turned into a level from her own level up), each GM difficulty word that has no rank
at the highest authored level, and the largest damage resistance a condition authors when a
level 1 holder's ladder ends before it. Staff author rows past the
highest reachable level, and there is no setting that names that level, so the panel reads the
authored rows alone.

The rows are the doubling ladder (10, 30, 70, ... 10230), so the first case has three rows and
the other two have all ten.

``JourneyCase`` is tagged ``postgres`` and the fast tier skips it, so the same assertions run
again in a plain ``TestCase`` (``TheProbeOnTheFastTier``) that the SQLite tier runs.
"""

from __future__ import annotations

import re

from django.test import TestCase
from django.urls import reverse

from integration_tests.harness import JourneyCase
from world.checks.constants import ModifierLane
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.test_helpers import seed_doubling_ladder
from world.classes.factories import CharacterClassLevelFactory
from world.combat.factories import CombatOpponentFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCheckModifierFactory,
    ConditionResistanceModifierFactory,
)

_DEPENDENCY = "Modifier level baselines (check lane)"


class _ProbeAssertions:
    """The three cases, read off the page's row for the check level dependency."""

    client: object

    def _check_level_row(self) -> str:
        """The dashboard's table row for the check lane's level baselines, as text."""
        page = self.client.get(reverse("admin_ops_required_content")).content.decode()  # ty: ignore[unresolved-attribute]
        start = page.index(_DEPENDENCY)
        row = page[start : page.index("</tr>", start)]
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", row))

    def _keep_only_levels(self, *kept: int) -> None:
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK).exclude(
            level__in=kept
        ).delete()

    def case_a_gap_in_the_levels_is_listed(self) -> None:
        seed_doubling_ladder()
        self._keep_only_levels(1, 2, 4)

        row = self._check_level_row()

        assert "level 3" in row, row

    def case_words_that_run_past_the_levels_are_listed(self) -> None:
        seed_doubling_ladder()

        row = self._check_level_row()

        assert "Harrowing above level 5" in row, row
        assert "Daunting above level 7" in row, row
        assert "Hard above level 9" in row, row
        for word in ("Trivial", "Easy", "Normal"):
            assert f"{word} above level" not in row, row

    def case_a_full_ladder_lists_no_level(self) -> None:
        seed_doubling_ladder()

        row = self._check_level_row()

        assert "level 3" not in row, row

    def case_a_level_a_capability_can_be_lifted_to_is_listed(self) -> None:
        seed_doubling_ladder()
        movement = CapabilityTypeFactory(name="movement", innate_level_tenths=10)
        ConditionCapabilityEffectFactory(capability=movement, level_tenths=105)
        ConditionCapabilityEffectFactory(capability=movement, level_tenths=-40)

        row = self._check_level_row()

        # 10 + 105 tenths is level 11.5: the walk from level 11 to 12 needs row 12.
        assert "level 11" in row, row
        assert "level 12" in row, row
        assert "level 13" not in row, row

    def case_a_capability_the_ladder_covers_lists_no_level(self) -> None:
        seed_doubling_ladder()
        movement = CapabilityTypeFactory(name="movement", innate_level_tenths=10)
        ConditionCapabilityEffectFactory(capability=movement, level_tenths=90)

        row = self._check_level_row()

        assert "level 11" not in row, row

    def case_a_resistance_past_the_ladders_top_is_listed(self) -> None:
        seed_doubling_ladder()
        # A level 1 holder stands on 10 points and the ladder ends at 10230, so it places
        # up to 10220 points of resistance: one more reaches past the top.
        ConditionResistanceModifierFactory(modifier_value=10221)

        row = self._check_level_row()

        assert "10221 points" in row, row

    def case_a_resistance_the_ladder_places_lists_nothing(self) -> None:
        seed_doubling_ladder()
        ConditionResistanceModifierFactory(modifier_value=10220)
        ConditionResistanceModifierFactory(modifier_value=-10220)

        row = self._check_level_row()

        assert "points" not in row, row

    def case_a_soak_past_the_ladders_top_is_listed(self) -> None:
        seed_doubling_ladder()
        # A level 1 holder stands on 10 points and the ladder ends at 10230: an opponent's soak
        # of 10221 points reaches past the top.
        CombatOpponentFactory(soak_value=10221)

        row = self._check_level_row()

        assert "soak 10221 points" in row, row

    def case_a_condition_on_the_toughness_check_past_the_ladders_top_is_listed(self) -> None:
        seed_doubling_ladder()
        # 11 tenths is 1.1 ranks. From level 1 that is level 2.05. From level 9 (5110 points, and
        # a rank there costs 5120) it is 10742 points, and the ladder ends at 10230.
        ConditionCheckModifierFactory(
            check_type=CheckTypeFactory(name="Toughness"), modifier_value=11
        )

        assert "toughness" not in self._check_level_row()

        CombatOpponentFactory(level=9)
        row = self._check_level_row()

        assert "toughness 11 tenths at level 9" in row, row

    def case_the_row_above_the_highest_held_level_is_listed(self) -> None:
        seed_doubling_ladder()
        # An attack is rated in points and turned into a level from her own baseline up, which
        # needs the next row for the step's width: a level 10 holder on a ladder of ten rows
        # has none.
        CharacterClassLevelFactory(level=10)

        row = self._check_level_row()

        assert "level 11" in row, row

    def case_a_ladder_that_reaches_past_every_held_level_lists_nothing(self) -> None:
        seed_doubling_ladder()
        CharacterClassLevelFactory(level=9)

        row = self._check_level_row()

        assert "No check-lane ModifierLevelBaseline row" not in row, row


class StaffSeeMissingLevelRows(_ProbeAssertions, JourneyCase):
    """On the tuning dashboard, as a superuser."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()

    def test_a_gap_in_the_levels_is_listed(self) -> None:
        self.case_a_gap_in_the_levels_is_listed()

    def test_words_that_run_past_the_levels_are_listed(self) -> None:
        self.case_words_that_run_past_the_levels_are_listed()

    def test_a_full_ladder_lists_no_level(self) -> None:
        self.case_a_full_ladder_lists_no_level()

    def test_a_level_a_capability_can_be_lifted_to_is_listed(self) -> None:
        self.case_a_level_a_capability_can_be_lifted_to_is_listed()

    def test_a_capability_the_ladder_covers_lists_no_level(self) -> None:
        self.case_a_capability_the_ladder_covers_lists_no_level()

    def test_a_resistance_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_resistance_past_the_ladders_top_is_listed()

    def test_a_resistance_the_ladder_places_lists_nothing(self) -> None:
        self.case_a_resistance_the_ladder_places_lists_nothing()

    def test_a_soak_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_soak_past_the_ladders_top_is_listed()

    def test_a_condition_on_the_toughness_check_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_condition_on_the_toughness_check_past_the_ladders_top_is_listed()

    def test_the_row_above_the_highest_held_level_is_listed(self) -> None:
        self.case_the_row_above_the_highest_held_level_is_listed()

    def test_a_ladder_that_reaches_past_every_held_level_lists_nothing(self) -> None:
        self.case_a_ladder_that_reaches_past_every_held_level_lists_nothing()


class TheProbeOnTheFastTier(_ProbeAssertions, TestCase):
    """The same cases without the ``postgres`` tag, so the SQLite tier runs them."""

    def setUp(self) -> None:
        super().setUp()
        from django.contrib.auth import get_user_model

        staff = get_user_model().objects.create_user(
            username="warden",
            password="pw",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff)

    def test_a_gap_in_the_levels_is_listed(self) -> None:
        self.case_a_gap_in_the_levels_is_listed()

    def test_words_that_run_past_the_levels_are_listed(self) -> None:
        self.case_words_that_run_past_the_levels_are_listed()

    def test_a_full_ladder_lists_no_level(self) -> None:
        self.case_a_full_ladder_lists_no_level()

    def test_a_level_a_capability_can_be_lifted_to_is_listed(self) -> None:
        self.case_a_level_a_capability_can_be_lifted_to_is_listed()

    def test_a_capability_the_ladder_covers_lists_no_level(self) -> None:
        self.case_a_capability_the_ladder_covers_lists_no_level()

    def test_a_resistance_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_resistance_past_the_ladders_top_is_listed()

    def test_a_resistance_the_ladder_places_lists_nothing(self) -> None:
        self.case_a_resistance_the_ladder_places_lists_nothing()

    def test_a_soak_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_soak_past_the_ladders_top_is_listed()

    def test_a_condition_on_the_toughness_check_past_the_ladders_top_is_listed(self) -> None:
        self.case_a_condition_on_the_toughness_check_past_the_ladders_top_is_listed()

    def test_the_row_above_the_highest_held_level_is_listed(self) -> None:
        self.case_the_row_above_the_highest_held_level_is_listed()

    def test_a_ladder_that_reaches_past_every_held_level_lists_nothing(self) -> None:
        self.case_a_ladder_that_reaches_past_every_held_level_lists_nothing()
