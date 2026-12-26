"""Fuzz: what calling on a god in danger brings, and who pays (#5697).

The rules come from ``docs/systems/worship.md`` ("Divine intervention is one graded roll",
#4349, ADR-4349) and the docstring of ``world.worship.intervention_services``:

    "Critical Failure: a backfire drawn from the being's intervention pool, landing on the one
        praying. Failure: unanswered ... Partial Success: a lesser answer drawn from the pool,
        landing on the one in danger. Success: a rescue ... Critical Success: the bigger miracle,
        with the Success-tier miracle then a lesser answer as fallbacks."
    "The one praying pays": INTERVENTION_SPEND "rescue and bigger miracle only",
        INTERVENTION_DEBT "added to owed_favor" and INTERVENTION_WAIT_HOURS, with
        ``cooldown_hours`` (24) "when no row".
    "owed favor and the wait are cut by debt_softening_low_percent/debt_softening_high_percent"
        (25 and 50) "at the Devotion config's favor ease thresholds" (30 and 60), "read before
        the spend, rounded up".
    A lesser answer in place of a miracle is "costed by the rolled tier's debt and wait rows,
        with nothing spent".
    No roll while "the cooldown condition is on", "owed_favor is above 0, favor is below 0" or
        "below prayer_favor_gate" (20).
    Near death is ``health_percentage <= KNOCKOUT_HEALTH_THRESHOLD``, which is 0.20 in
        ``docs/systems/vitals.md`` and ``world/vitals/CLAUDE.md``.
    Intercession: "the Chosen patron among the beings at or above favor_threshold" (80), "else
        the highest favor".
"""

from __future__ import annotations

from math import ceil

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.fuzz.worship_rows import TIERS, forget_rows, make_tiers, tier
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals
from world.worship.constants import FavorAwardKind, InterventionStatus, MiracleTrigger
from world.worship.factories import (
    DevotionConfigFactory,
    FavorOutcomeAwardFactory,
    MiracleFactory,
    WorshippedBeingFactory,
    make_chosen,
)
from world.worship.models import (
    DevotionStanding,
    MiracleAppliedCondition,
    MiraclePerformance,
    WorshippedBeing,
)
from world.worship.prayer_services import pray
from world.worship.services import maybe_fire_divine_intervention

#: The cost rows of these properties, by result. A pair left out has no row.
SPEND = {"Success": 20, "Critical Success": 10}
DEBT = {"Success": 10, "Partial Success": 15}
WAIT = {"Success": 72, "Partial Success": 48, "Critical Failure": 168}
BACKFIRE, LESSER, RESCUE, BIGGER = "Brand", "Respite", "Mending", "Sky-touched"
COOLDOWN = "Divine Intervention Cooldown"


def _less(amount: int, favor: int) -> int:
    """``amount`` softened by high favor: half off from 60, a quarter from 30."""
    keeps = 50 if favor >= 60 else 75 if favor >= 30 else 100
    return ceil(amount * keeps / 100)


def _conditions(sheet: CharacterSheet) -> set[str]:
    rows = ConditionInstance.objects.filter(target_id=sheet.pk, resolved_at__isnull=True)
    return set(rows.values_list("condition__name", flat=True)) - {COOLDOWN}


def _waits(sheet: CharacterSheet) -> bool:
    return ConditionInstance.objects.filter(target_id=sheet.pk, condition__name=COOLDOWN).exists()


class CallingOnAGodInDanger(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        make_tiers()
        DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="Invocation"))
        ConditionTemplateFactory(name=COOLDOWN)
        room = ObjectDBFactory(db_key="Field", db_typeclass_path="typeclasses.rooms.Room")
        RoomProfileFactory(objectdb=room)
        people = [CharacterSheetFactory() for _ in range(2)]
        for sheet in people:
            sheet.character.db_location = room
            sheet.character.save(update_fields=["db_location"])
            CharacterVitalsFactory(character_sheet=sheet, health=100, max_health=100)
        cls.praying, cls.fallen = (sheet.pk for sheet in people)

        pool = ConsequencePoolFactory(name="The Answers")
        for result, condition in (("Critical Failure", BACKFIRE), ("Partial Success", LESSER)):
            row = ConsequenceFactory(outcome_tier=tier(result), label=condition)
            ConsequenceEffectFactory(
                consequence=row,
                condition_template=ConditionTemplateFactory(name=condition),
                target="self",
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=row)
        being = WorshippedBeingFactory(resonance_pool=500, intervention_pool=pool)
        cls.being = being.pk
        for name, least, order in ((RESCUE, None, 0), (BIGGER, "Critical Success", 5)):
            miracle = MiracleFactory(
                being=being,
                name=name,
                resonance_pool_cost=100,
                intervention_trigger=MiracleTrigger.NEAR_DEATH,
                favor_threshold=0,
                min_outcome_tier=tier(least) if least else None,
                sort_order=order,
            )
            MiracleAppliedCondition.objects.create(
                miracle=miracle,
                condition=ConditionTemplateFactory(name=name),
                base_severity=1,
                base_duration_rounds=5,
            )

    def _hurt(self, pk: int, health: int) -> None:
        vitals = CharacterVitals.objects.get(character_sheet_id=pk)
        vitals.health = health
        vitals.save(update_fields=["health"])

    @staticmethod
    def _price_the_results() -> None:
        for kind, amounts in (
            (FavorAwardKind.INTERVENTION_SPEND, SPEND),
            (FavorAwardKind.INTERVENTION_DEBT, DEBT),
            (FavorAwardKind.INTERVENTION_WAIT_HOURS, WAIT),
        ):
            for name, amount in amounts.items():
                FavorOutcomeAwardFactory(kind=kind, outcome_tier=tier(name), amount=amount)

    @settings(max_examples=30)
    @given(
        result=st.sampled_from(TIERS),
        favor=st.integers(-5, 100),
        owed=st.sampled_from([0, 0, 0, 4]),
        for_another=st.booleans(),
        pool=st.sampled_from([500, 500, 10]),
        bigger=st.booleans(),
        priced=st.sampled_from([True, True, False]),
    )
    @example("Success", 75, 0, True, 500, True, True)
    @example("Success", 75, 0, True, 10, True, True)
    @example("Success", 75, 0, False, 500, False, False)
    @example("Success", 30, 0, False, 500, False, True)
    @example("Critical Success", 60, 0, True, 500, True, True)
    @example("Critical Success", 59, 0, False, 500, False, True)
    @example("Partial Success", 75, 0, True, 500, False, True)
    @example("Partial Success", 29, 0, False, 500, False, True)
    @example("Failure", 75, 0, True, 500, True, True)
    @example("Critical Failure", 75, 0, True, 500, True, True)
    @example("Success", 19, 0, True, 500, True, True)
    @example("Success", 20, 0, True, 500, True, True)
    @example("Success", -1, 0, False, 500, True, True)
    @example("Success", 75, 4, False, 500, True, True)
    def test_the_result_decides_what_lands_on_whom_and_what_it_costs(  # noqa: PLR0913 - one roll's whole situation
        self,
        result: str,
        favor: int,
        owed: int,
        for_another: bool,
        pool: int,
        bigger: bool,
        priced: bool,
    ) -> None:
        forget_rows()
        praying = CharacterSheet.objects.get(pk=self.praying)
        target = CharacterSheet.objects.get(pk=self.fallen) if for_another else praying
        being = WorshippedBeing.objects.get(pk=self.being)
        being.resonance_pool = pool
        being.save(update_fields=["resonance_pool"])
        if not bigger:
            greater = being.miracles.get(name=BIGGER)
            greater.is_active = False
            greater.save(update_fields=["is_active"])
        if priced:
            self._price_the_results()
        DevotionStanding.objects.create(
            character_sheet=praying, being=being, favor=favor, owed_favor=owed
        )
        self._hurt(target.pk, 5)

        def call():
            with force_check_outcome(tier(result)):
                return pray(praying, being, "[words]", on_behalf_of=target if for_another else None)

        prayed = call()
        answer = prayed.intervention
        assert prayed.dire_straits.kind == "near_death"
        refused = (
            InterventionStatus.OWED
            if owed
            else InterventionStatus.BELOW_ZERO
            if favor < 0
            else InterventionStatus.BELOW_GATE
            if favor < 20
            else None
        )
        if refused is not None:
            assert (answer.status, answer.rolled) == (refused, False)
            self._holds(favor, owed)
            assert not _waits(praying)
            assert not MiraclePerformance.objects.exists()
            return

        miracle = None
        if result in {"Success", "Critical Success"} and pool >= 100:
            miracle = BIGGER if bigger and result == "Critical Success" else RESCUE
        lesser = result == "Partial Success" or (
            result in {"Success", "Critical Success"} and miracle is None
        )
        costs = priced and (miracle is not None or lesser)
        spent = SPEND[result] if miracle and priced else 0
        debt = _less(DEBT.get(result, 0), favor) if costs else 0
        wait = _less(WAIT[result], favor) if priced and result in WAIT else 24
        cost = answer.cost
        assert (cost.favor_spent, cost.favor_owed, cost.wait_hours) == (spent, debt, wait)
        self._holds(favor - spent, debt)

        self._lands(
            praying,
            target,
            on_target={miracle} if miracle else {LESSER} if lesser else set(),
            on_praying={BACKFIRE} if result == "Critical Failure" else set(),
        )
        if result == "Failure":
            assert not prayed.answered

        stored = WorshippedBeing.objects.filter(pk=being.pk)
        assert stored.values_list("resonance_pool", flat=True).get() == pool - (
            100 if miracle else 0
        )
        performed = MiraclePerformance.objects.values_list(
            "miracle__name",
            "target_character",
            "outcome_tier__name",
            "trigger_event",
            "resonance_spent",
        )
        assert list(performed) == (
            [(miracle, target.pk, result, "prayer_near_death", 100)] if miracle else []
        )

        assert (prayed.prayer.intervention_id is not None) == bool(miracle)

        # Whatever it did, the being does not consider her again until the wait is over.
        assert _waits(praying)
        again = call().intervention
        assert (again.status, again.rolled) == (InterventionStatus.WAITING, False)
        self._holds(favor - spent, debt)

    @staticmethod
    def _lands(
        praying: CharacterSheet, target: CharacterSheet, *, on_target: set, on_praying: set
    ) -> None:
        if praying.pk == target.pk:
            assert _conditions(praying) == on_target | on_praying
            return
        assert _conditions(target) == on_target
        assert _conditions(praying) == on_praying
        # The one who was prayed for owes and spends nothing.
        assert not DevotionStanding.objects.filter(character_sheet=target).exists()

    def _holds(self, favor: int, owed: int) -> None:
        standing = DevotionStanding.objects.filter(character_sheet=self.praying, being=self.being)
        assert standing.values_list("favor", "owed_favor").get() == (favor, owed)

    @settings(max_examples=25)
    @given(health=st.integers(1, 100))
    @example(health=20)
    @example(health=21)
    @example(health=100)
    def test_only_a_prayer_near_death_calls_on_the_being(self, health: int) -> None:
        forget_rows()
        self._hurt(self.praying, health)

        prayed = pray(
            CharacterSheet.objects.get(pk=self.praying),
            WorshippedBeing.objects.get(pk=self.being),
            "[words]",
        )

        assert prayed.dire_straits.kind == ("near_death" if health <= 20 else "")
        assert prayed.prayer.dire_straits == prayed.dire_straits.kind  # as staff read it
        assert (prayed.intervention is not None) == (health <= 20)

    @settings(max_examples=25)
    @given(
        favors=st.lists(st.integers(60, 110), max_size=3, unique=True),
        patron=st.integers(0, 2),
    )
    @example(favors=[79], patron=2)
    @example(favors=[80], patron=2)
    @example(favors=[90, 100], patron=0)
    @example(favors=[79, 100], patron=0)
    def test_a_being_steps_in_by_itself_for_who_it_favors_most(
        self, favors: list[int], patron: int
    ) -> None:
        forget_rows()
        fallen = CharacterSheet.objects.get(pk=self.fallen)
        beings = []
        for index, favor in enumerate(favors):
            being = WorshippedBeingFactory(resonance_pool=500)
            MiracleFactory(being=being, favor_threshold=0)
            if index == patron:
                make_chosen(fallen, being, favor=favor)
            else:
                DevotionStanding.objects.create(character_sheet=fallen, being=being, favor=favor)
            beings.append((favor, being.pk, index == patron))
        self._price_the_results()
        near = [row for row in beings if row[0] >= 80]
        expected = max(near, key=lambda row: (row[2], row[0]))[1] if near else None

        with force_check_outcome(tier("Success")):
            maybe_fire_divine_intervention(fallen.character)

        performed = MiraclePerformance.objects.values_list("being", "target_character")
        assert list(performed) == ([(expected, self.fallen)] if expected else [])
        # She pays for it as for a prayer of her own.
        held = dict(
            DevotionStanding.objects.filter(character_sheet=fallen).values_list("being", "favor")
        )
        assert held == {
            pk: favor - (SPEND["Success"] if pk == expected else 0) for favor, pk, _ in beings
        }
