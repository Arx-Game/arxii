"""The lift a reverie buys, and the rule for a table with no row at a lifted tier (#5381).

The owner's rulings these read from:

    36. "One reverie can be spent on a roll. It lifts the final result one tier."
    37. "Two tiers are added above Critical Success: Spectacular Success, then Inhumanly
        Successful."

and the rule the spec sets for every table keyed on a tier: "a tier with no row reads the
nearest lower tier that has one." The spec's own check: "With the test rig forcing a
Failure, tick the reverie and roll. Expect Partial Success ... Force a Critical Success and
expect the new tier above it."
"""

from itertools import pairwise
from unittest.mock import MagicMock, patch

from django.test import TestCase, tag

from actions.constants import Pipeline
from actions.factories import ActionTemplateFactory
from actions.services import start_action_resolution
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.consequence_resolution import select_consequence_from_result
from world.checks.factories import CheckTypeFactory
from world.checks.models import Consequence
from world.checks.outcome_tiers import (
    level_read_by,
    lifted_outcome,
    nearest_tier_row,
    tier_read_by,
    tiers_needing_a_row,
)
from world.checks.services import perform_check, perform_check_with_modifiers
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.checks.types import ResolutionContext
from world.seeds.checks import seed_check_resolution_tables
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.models import CheckOutcome, ResultChart, ResultChartOutcome
from world.traits.services import ensure_canonical_check_outcome

LADDER = (
    "Critical Failure",
    "Failure",
    "Partial Success",
    "Success",
    "Critical Success",
    "Spectacular Success",
    "Inhumanly Successful",
)


class TheTwoTiers(TestCase):
    def test_they_sit_above_critical_success_under_the_owners_names(self) -> None:
        assert LIFTED_OUTCOME_LEVELS == {"Spectacular Success": 3, "Inhumanly Successful": 4}
        assert max(CANONICAL_OUTCOME_LEVELS.values()) == 2

    def test_the_checks_seed_creates_them_and_puts_them_on_no_chart(self) -> None:
        seed_check_resolution_tables()

        levels = dict(CheckOutcome.objects.values_list("name", "success_level"))
        assert [levels[name] for name in LADDER] == [-2, -1, 0, 1, 2, 3, 4]
        for name in LIFTED_OUTCOME_LEVELS:
            assert not CheckOutcome.objects.get(name=name).resultchartoutcome_set.exists()

    def test_a_drifted_row_is_put_back_at_its_level(self) -> None:
        CheckOutcome.objects.create(name="Spectacular Success", success_level=9)

        assert ensure_canonical_check_outcome("Spectacular Success").success_level == 3


class LiftedOutcome(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.tiers = {name: ensure_canonical_check_outcome(name) for name in LADDER}

    def test_one_tier_up_from_each_tier(self) -> None:
        for lower, higher in pairwise(LADDER):
            assert lifted_outcome(self.tiers[lower], 1) == self.tiers[higher], lower

    def test_the_top_tier_stays_where_it_is(self) -> None:
        top = self.tiers["Inhumanly Successful"]

        assert lifted_outcome(top, 1) == top
        assert lifted_outcome(self.tiers["Critical Success"], 5) == top

    def test_no_lift_and_no_outcome_run_no_query(self) -> None:
        with self.assertNumQueries(0):
            assert lifted_outcome(self.tiers["Success"], 0) == self.tiers["Success"]
            assert lifted_outcome(self.tiers["Success"], -1) == self.tiers["Success"]
            assert lifted_outcome(None, 1) is None

    def test_another_systems_row_at_the_same_level_is_not_taken(self) -> None:
        # A clash's own level 3 row sorts before "Spectacular Success" by name.
        CheckOutcome.objects.create(name="Clash: Critical Success", success_level=3)

        assert (
            lifted_outcome(self.tiers["Critical Success"], 1) == self.tiers["Spectacular Success"]
        )

    def test_a_row_above_the_top_tier_is_never_reached(self) -> None:
        CheckOutcome.objects.create(name="Beyond", success_level=7)

        top = self.tiers["Inhumanly Successful"]
        assert lifted_outcome(top, 1) == top


class LiftedOutcomeWithoutTheTwoTiers(TestCase):
    def test_a_database_without_them_leaves_critical_success_as_the_top(self) -> None:
        for name in CANONICAL_OUTCOME_LEVELS:
            ensure_canonical_check_outcome(name)
        critical = CheckOutcome.objects.get(name="Critical Success")

        assert lifted_outcome(critical, 1) == critical


class PerformCheckLift(TestCase):
    """``perform_check(outcome_lift=...)`` on the forced-outcome and the rolled path."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        cls.tiers = {name: CheckOutcome.objects.get(name=name) for name in LADDER}
        cls.check_type = CheckTypeFactory(name="lift_test_check")
        cls.sheet = CharacterSheetFactory()

    def _forced(self, name: str, **kwargs: object):
        with force_check_outcome(self.tiers[name]):
            return perform_check(self.sheet.character, self.check_type, **kwargs)

    def test_a_forced_failure_lifted_once_is_a_partial_success(self) -> None:
        assert self._forced("Failure", outcome_lift=1).outcome == self.tiers["Partial Success"]

    def test_a_forced_critical_success_lifted_once_is_the_tier_above_it(self) -> None:
        result = self._forced("Critical Success", outcome_lift=1)

        assert result.outcome == self.tiers["Spectacular Success"]
        assert result.success_level == 3

    def test_the_top_tier_lifted_stays_the_top_tier(self) -> None:
        result = self._forced("Inhumanly Successful", outcome_lift=1)

        assert result.outcome == self.tiers["Inhumanly Successful"]

    def test_no_lift_returns_the_forced_tier(self) -> None:
        for name in LADDER:
            assert self._forced(name).outcome == self.tiers[name]
            assert self._forced(name, outcome_lift=0).outcome == self.tiers[name]

    def test_the_lift_comes_after_the_floor_guarantees(self) -> None:
        # A character who cannot botch: a forced Critical Failure is floored to Failure,
        # and the lift then moves that Failure to Partial Success. Lifting first would
        # leave a Failure.
        with patch("world.checks.services._niche_botch_immune", return_value=True):
            result = self._forced("Critical Failure", outcome_lift=1)

        assert result.outcome == self.tiers["Partial Success"]

    def test_what_follows_the_roll_sees_the_lifted_result(self) -> None:
        with patch("world.checks.services._record_legend_contribution") as record:
            result = self._forced("Success", outcome_lift=1)

        recorded = record.call_args.args[2]
        assert recorded is result
        assert recorded.outcome == self.tiers["Critical Success"]

    def test_a_rolled_result_is_lifted_one_tier(self) -> None:
        with patch("world.checks.services.random.randint", return_value=100):
            plain = perform_check(self.sheet.character, self.check_type)
            lifted = perform_check(self.sheet.character, self.check_type, outcome_lift=1)

        # An even match's best roll is a Critical Success on the seeded chart.
        assert plain.outcome == self.tiers["Critical Success"]
        assert lifted.outcome == self.tiers["Spectacular Success"]
        assert lifted.effective_roll == plain.effective_roll == 100
        assert lifted.chart == plain.chart

    def test_a_rolled_failure_is_lifted_one_tier(self) -> None:
        with patch("world.checks.services.random.randint", return_value=1):
            plain = perform_check(self.sheet.character, self.check_type)
            lifted = perform_check(self.sheet.character, self.check_type, outcome_lift=1)

        assert plain.outcome is not None
        assert lifted.outcome == lifted_outcome(plain.outcome, 1)
        assert lifted.success_level > plain.success_level

    def test_the_wrapper_passes_the_lift_through(self) -> None:
        with force_check_outcome(self.tiers["Success"]):
            result = perform_check_with_modifiers(
                self.sheet.character, self.check_type, outcome_lift=1
            )

        assert result.outcome == self.tiers["Critical Success"]


class ActionResolutionLift(TestCase):
    """``start_action_resolution`` hands the lift to the main check and keeps it for a
    resume."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.check_type = CheckTypeFactory(name="lift_action_check")
        cls.template = ActionTemplateFactory(
            name="Lift Test Template",
            pipeline=Pipeline.SINGLE,
            check_type=cls.check_type,
            consequence_pool=None,
        )

    def _resolve(self, **kwargs: object):
        character = MagicMock()
        character.pk = 1
        context = MagicMock(spec=ResolutionContext)
        context.challenge_instance = None
        with patch("actions.services.perform_check") as roll:
            roll.return_value = make_check_result(0, check_type=self.check_type).with_outcome(None)
            pending = start_action_resolution(character, self.template, 10, context, **kwargs)
        return pending, roll.call_args.kwargs

    def test_a_lift_reaches_the_main_check_and_the_pending_record(self) -> None:
        pending, kwargs = self._resolve(outcome_lift=1)

        assert kwargs["outcome_lift"] == 1
        assert pending.outcome_lift == 1

    def test_a_caller_that_names_no_lift_lifts_nothing(self) -> None:
        pending, kwargs = self._resolve()

        assert kwargs["outcome_lift"] == 0
        assert pending.outcome_lift == 0


class TheNearestLowerTierRule(TestCase):
    """A tier above Critical Success with no row reads the nearest lower success tier."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.tiers = {name: ensure_canonical_check_outcome(name) for name in LADDER}

    def _row(self, tier_name: str, label: str) -> Consequence:
        return Consequence.objects.create(outcome_tier=self.tiers[tier_name], label=label)

    def test_a_tier_with_its_own_row_reads_it(self) -> None:
        self._row("Critical Success", "crit")
        own = self._row("Spectacular Success", "spectacular")

        found = nearest_tier_row(Consequence.objects.all(), self.tiers["Spectacular Success"])
        assert found == own

    def test_a_lifted_tier_with_no_row_reads_the_nearest_lower_success_tier(self) -> None:
        self._row("Success", "success")
        crit = self._row("Critical Success", "crit")
        rows = Consequence.objects.all()

        assert nearest_tier_row(rows, self.tiers["Spectacular Success"]) == crit
        assert nearest_tier_row(rows, self.tiers["Inhumanly Successful"]) == crit

    def test_it_reads_the_nearest_one_not_the_lowest(self) -> None:
        self._row("Success", "success")
        spectacular = self._row("Spectacular Success", "spectacular")

        found = nearest_tier_row(Consequence.objects.all(), self.tiers["Inhumanly Successful"])
        assert found == spectacular

    def test_it_never_reads_a_higher_tier(self) -> None:
        self._row("Inhumanly Successful", "inhuman")

        found = nearest_tier_row(Consequence.objects.all(), self.tiers["Spectacular Success"])
        assert found is None

    def test_it_never_crosses_to_a_failure_or_a_partial_success(self) -> None:
        self._row("Partial Success", "partial")
        self._row("Failure", "failure")
        self._row("Critical Failure", "botch")

        found = nearest_tier_row(Consequence.objects.all(), self.tiers["Spectacular Success"])
        assert found is None

    def test_a_tier_at_or_below_critical_success_reads_only_its_own_row(self) -> None:
        self._row("Success", "success")
        self._row("Critical Failure", "botch")
        rows = Consequence.objects.all()

        # A table that leaves Critical Success out still gives a Critical Success nothing,
        # and no failure reads a worse failure's row.
        for name in ("Critical Success", "Partial Success", "Failure"):
            assert nearest_tier_row(rows, self.tiers[name]) is None, name

    def test_an_exact_lookup_costs_the_one_query_it_always_did(self) -> None:
        self._row("Success", "success")
        rows = Consequence.objects.all()

        with self.assertNumQueries(1):
            nearest_tier_row(rows, self.tiers["Success"])
        with self.assertNumQueries(1):
            nearest_tier_row(rows, self.tiers["Critical Success"])

    def test_the_same_rule_over_tiers_held_in_memory(self) -> None:
        held = [self.tiers["Failure"], self.tiers["Success"], self.tiers["Critical Success"]]

        assert tier_read_by(self.tiers["Success"], held) == self.tiers["Success"]
        assert (
            tier_read_by(self.tiers["Inhumanly Successful"], held)
            == (self.tiers["Critical Success"])
        )
        assert tier_read_by(self.tiers["Partial Success"], held) is None
        assert tier_read_by(self.tiers["Spectacular Success"], [self.tiers["Failure"]]) is None

    def test_the_same_rule_over_bare_success_levels(self) -> None:
        assert level_read_by(2, {1, 2}) == 2
        assert level_read_by(4, {1, 2}) == 2
        assert level_read_by(3, {1, 4}) == 1
        assert level_read_by(3, {0, -1}) is None
        assert level_read_by(2, {1}) is None
        assert level_read_by(-2, {-1}) is None

    def test_a_table_is_asked_to_cover_critical_success_and_below(self) -> None:
        names = set(tiers_needing_a_row().values_list("name", flat=True))

        assert names == set(CANONICAL_OUTCOME_LEVELS)

    @tag("regression")
    def test_a_tier_no_roll_lands_on_needs_no_row(self) -> None:
        """Regression for #5660.

        The issue: "The function now returns the five named results, and any other result a
        chart can roll. A result that no roll reaches needs no award." A volatile object's
        "Detonation" goes off with no roll; staff put "Glancing" on a chart.
        """
        CheckOutcome.objects.create(name="Detonation", success_level=0)
        glancing = CheckOutcome.objects.create(name="Glancing", success_level=0)
        chart = ResultChart.objects.create(rank_difference=40, name="Trivial")
        for low, high in ((1, 50), (51, 100)):
            ResultChartOutcome.objects.create(
                chart=chart, outcome=glancing, min_roll=low, max_roll=high
            )

        names = list(tiers_needing_a_row().values_list("name", flat=True))

        assert sorted(names) == sorted([*CANONICAL_OUTCOME_LEVELS, "Glancing"])


class TheResolverReadsALowerTier(TestCase):
    """``select_consequence_from_result``, the one place a roll's consequence is drawn."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.tiers = {name: ensure_canonical_check_outcome(name) for name in LADDER}
        cls.character = CharacterSheetFactory().character

    def _row(self, tier_name: str) -> Consequence:
        return Consequence.objects.create(outcome_tier=self.tiers[tier_name], label=tier_name)

    def _select(self, landed: str, rows: list[Consequence]):
        result = make_check_result(self.tiers[landed].success_level, outcome=self.tiers[landed])
        return select_consequence_from_result(self.character, result, rows)

    def test_a_lifted_tier_with_no_rows_draws_from_the_nearest_lower_success_tier(self) -> None:
        rows = [self._row("Failure"), self._row("Success"), self._row("Critical Success")]

        pending = self._select("Spectacular Success", rows)

        assert pending.selected_consequence.consequence == rows[2]
        # The roll was a Spectacular Success and stays one; only its consequence is read
        # from the lower tier.
        assert pending.check_result.outcome == self.tiers["Spectacular Success"]

    def test_a_lifted_tier_with_its_own_rows_draws_from_them(self) -> None:
        rows = [self._row("Critical Success"), self._row("Spectacular Success")]

        pending = self._select("Spectacular Success", rows)

        assert pending.selected_consequence.consequence == rows[1]

    def test_a_lifted_tier_never_draws_a_failures_consequence(self) -> None:
        rows = [self._row("Failure"), self._row("Partial Success")]

        pending = self._select("Inhumanly Successful", rows)

        assert pending.selected_consequence.pk is None
        assert pending.selected_consequence.label == "Inhumanly Successful"

    def test_a_critical_success_with_no_rows_still_draws_nothing(self) -> None:
        rows = [self._row("Success")]

        pending = self._select("Critical Success", rows)

        assert pending.selected_consequence.pk is None
        assert pending.check_result.outcome == self.tiers["Critical Success"]
