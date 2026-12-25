"""The lift a reverie buys, at each place a roll carries it (#5381).

The owner's rulings:

    36. "One reverie can be spent on a roll. It lifts the final result one tier."
    37. "Two tiers are added above Critical Success: Spectacular Success, then Inhumanly
        Successful."

It is the final result, so what is kept of the roll afterwards is the lifted one. A lift "of 0
or less, or no outcome," leaves the result alone. The seven tiers are few, so each is checked;
``test_outcome_tier_properties`` and ``test_reverie_properties`` hold the general statements.
"""

from __future__ import annotations

from django.test import TestCase

from actions.constants import Pipeline
from actions.factories import ActionTemplateFactory
from actions.services import start_action_resolution
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_tiers import lifted_outcome, tiers_needing_a_row
from world.checks.services import perform_check, perform_check_with_modifiers
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult, ResolutionContext
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.societies.constants import RenownRisk
from world.societies.models import LegendContribution
from world.stories.factories import BeatFactory
from world.stories.models import StakeContractActivation
from world.traits.factories import ResultChartFactory, ResultChartOutcomeFactory
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome

#: Worst to best, with the level each sits at.
ROLLED = {
    "Critical Failure": -2,
    "Failure": -1,
    "Partial Success": 0,
    "Success": 1,
    "Critical Success": 2,
}
LADDER = {**ROLLED, "Spectacular Success": 3, "Inhumanly Successful": 4}
NAMES = tuple(LADDER)


class ALiftOnARoll(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        for name in LADDER:
            ensure_canonical_check_outcome(name)

    def setUp(self) -> None:
        self.character = CharacterSheetFactory().character
        self.check_type = CheckTypeFactory()

    @staticmethod
    def _tier(name: str) -> CheckOutcome:
        return CheckOutcome.objects.get(name=name)

    def _rolled(self, name: str, **lift: int) -> CheckResult:
        with force_check_outcome(self._tier(name)):
            return perform_check(self.character, self.check_type, **lift)

    def test_each_tier_goes_up_one_step_for_each_lift_and_stops_at_the_top(self) -> None:
        for lift in (1, 5):
            for index, name in enumerate(NAMES):
                with self.subTest(rolled=name, lift=lift):
                    higher = NAMES[min(index + lift, len(NAMES) - 1)]

                    result = self._rolled(name, outcome_lift=lift)

                    assert result.outcome == self._tier(higher)
                    assert result.success_level == LADDER[higher]
                    assert lifted_outcome(self._tier(name), lift) == self._tier(higher)

    def test_a_roll_with_no_lift_stays_where_it_landed(self) -> None:
        for name in NAMES:
            with self.subTest(rolled=name):
                assert self._rolled(name).outcome == self._tier(name)
                for lift in (0, -1):
                    assert self._rolled(name, outcome_lift=lift).outcome == self._tier(name)
        # A roll on no chart has no result to lift.
        assert lifted_outcome(None, 1) is None

    def test_the_roll_that_gathers_her_modifiers_is_lifted_too(self) -> None:
        with force_check_outcome(self._tier("Success")):
            result = perform_check_with_modifiers(self.character, self.check_type, outcome_lift=1)

        assert result.outcome == self._tier("Critical Success")

    def test_an_actions_main_check_takes_the_lift_and_keeps_it_for_a_resume(self) -> None:
        template = ActionTemplateFactory(
            pipeline=Pipeline.SINGLE, check_type=self.check_type, consequence_pool=None
        )
        for lift, landed in (({}, "Success"), ({"outcome_lift": 1}, "Critical Success")):
            with self.subTest(lift=lift), force_check_outcome(self._tier("Success")):
                pending = start_action_resolution(
                    self.character,
                    template,
                    10,
                    ResolutionContext(character=self.character),
                    **lift,
                )

                assert pending.main_result.check_result.outcome == self._tier(landed)
                assert pending.outcome_lift == len(lift)

    def test_a_table_covers_every_result_without_a_row_for_the_two_higher_tiers(self) -> None:
        # Staff may write a chart that rolls one; it still reads a lower tier's row.
        ResultChartOutcomeFactory(
            chart=ResultChartFactory(rank_difference=40),
            outcome=self._tier("Spectacular Success"),
            min_roll=1,
            max_roll=100,
        )

        assert set(tiers_needing_a_row().values_list("name", flat=True)) == set(ROLLED)

    def test_the_legend_of_a_staked_scene_counts_the_lifted_result(self) -> None:
        room_profile = RoomProfileFactory()
        self.character.location = room_profile.objectdb
        beat = BeatFactory()
        SceneFactory(location=room_profile, running_beat=beat)
        invalidate_active_scene_cache(room_profile.objectdb)
        StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=1,
            declared_risk=RenownRisk.EXTREME,
            effective_risk=RenownRisk.EXTREME,
            is_ready=True,
        )

        self._rolled("Success", outcome_lift=1)

        assert LegendContribution.objects.get().success_level == LADDER["Critical Success"]


class ALiftWhereTheTwoHigherTiersWereNeverWritten(TestCase):
    def test_critical_success_is_the_top(self) -> None:
        for name in ROLLED:
            ensure_canonical_check_outcome(name)
        critical = CheckOutcome.objects.get(name="Critical Success")

        with force_check_outcome(critical):
            result = perform_check(
                CharacterSheetFactory().character, CheckTypeFactory(), outcome_lift=1
            )

        assert result.outcome == critical
        assert lifted_outcome(critical, 1) == critical
