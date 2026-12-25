"""Journeys: two conditions meet on one character (#5854).

Staff author a row on Empowered that names Weakened and, for two outcomes, Steadied as the
result. Ravenna, a GM, marks Ysmay with both, and Ysmay reads her conditions the way the
web client does. The expected conditions come from the issue's "What it should do".
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.urls import reverse
from django.utils import timezone

from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import (
    ConditionInteractionOutcome as Outcome,
    ConditionInteractionTrigger as Trigger,
    DurationType,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionDamageInteractionFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionConditionInteraction, ConditionInstance
from world.conditions.services import (
    apply_condition,
    bulk_apply_conditions,
    decay_condition_severity,
    process_damage_interactions,
)
from world.conditions.types import BulkConditionApplication
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.factories import ItemInstanceFactory
from world.mechanics.factories import PropertyFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals

EMPOWERED = "Empowered"
WEAKENED = "Weakened"
STEADIED = "Steadied"


@tag("regression")
class TwoConditionsMeet(JourneyCase):
    """Regression for #5854."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Proving Floor")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.JUNIOR)
        scene = SceneFactory(room=self.room)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.ravenna), is_gm=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.ysmay))
        self.empowered = ConditionTemplateFactory(name=EMPOWERED)
        self.weakened = ConditionTemplateFactory(name=WEAKENED)
        self.steadied = ConditionTemplateFactory(
            name=STEADIED, player_description="You feel steady.", default_duration_value=9
        )
        self.watch(self.ysmay)

    def author(self, outcome: Outcome, trigger: Trigger) -> None:
        result = self.steadied if outcome in (Outcome.MERGE, Outcome.TRANSFORM_SELF) else None
        ConditionConditionInteractionFactory(
            condition=self.empowered,
            other_condition=self.weakened,
            outcome=outcome,
            trigger=trigger,
            result_condition=result,
        )

    def mark(self, name: str, severity: int = 1) -> str:
        with self.captureOnCommitCallbacks(execute=True):
            return self.telnet(
                self.ravenna, f"gm condition Ysmay condition={name} severity={severity}"
            )

    def she_reads(self) -> dict[str, int]:
        """Her own conditions list, as the web client asks for it: name to severity."""
        response = self.api_as(self.ysmay).get("/api/conditions/character/")
        self.assertEqual(response.status_code, 200)
        return {row["name"]: row["severity"] for row in response.data}

    def test_remove_both_when_the_other_is_applied(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.REMOVE_BOTH, Trigger.ON_OTHER_APPLIED)
        self.mark(EMPOWERED)
        self.assertEqual(set(self.she_reads()), {EMPOWERED})
        told = self.mark(WEAKENED)
        self.assertEqual(self.she_reads(), {})
        self.assertIn(
            "Weakened was not applied (Empowered and Weakened cancelled each other out).", told
        )

    def test_remove_both_when_this_one_is_applied(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.REMOVE_BOTH, Trigger.ON_SELF_APPLIED)
        self.mark(WEAKENED)
        self.mark(EMPOWERED)
        self.assertEqual(self.she_reads(), {})

    def test_merge_leaves_the_result_at_the_higher_severity(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.MERGE, Trigger.ON_OTHER_APPLIED)
        self.mark(EMPOWERED, severity=5)
        told = self.mark(WEAKENED, severity=2)
        self.assertEqual(self.she_reads(), {STEADIED: 5})
        self.assertTold(self.ysmay, "You feel steady.")
        self.assertIn("Weakened was not applied (it became part of Steadied).", told)
        instance = ConditionInstance.objects.get(target=self.ysmay, condition=self.steadied)
        self.assertEqual(instance.source_character, self.ravenna)
        self.assertEqual(instance.rounds_remaining, 9)

    def test_merge_when_this_one_is_applied(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.MERGE, Trigger.ON_SELF_APPLIED)
        self.mark(WEAKENED, severity=2)
        self.mark(EMPOWERED, severity=4)
        self.assertEqual(self.she_reads(), {STEADIED: 4})

    def test_transform_replaces_this_one_and_keeps_the_other(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.TRANSFORM_SELF, Trigger.ON_OTHER_APPLIED)
        self.mark(EMPOWERED, severity=3)
        self.mark(WEAKENED)
        self.assertEqual(self.she_reads(), {WEAKENED: 1, STEADIED: 3})

    def test_while_both_are_present_fires_on_whichever_comes_second(self) -> None:
        """Regression for #5854."""
        self.author(Outcome.MERGE, Trigger.WHILE_BOTH_PRESENT)
        self.mark(EMPOWERED)
        self.mark(WEAKENED)
        self.assertEqual(set(self.she_reads()), {STEADIED})
        other = self.make_player("Hobb", room=self.room)
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ravenna, "gm condition Hobb condition=Weakened")
            self.telnet(self.ravenna, "gm condition Hobb condition=Empowered")
        self.assertEqual(
            list(
                ConditionInstance.objects.filter(target=other).values_list(
                    "condition__name", flat=True
                )
            ),
            [STEADIED],
        )

    def test_a_death_held_back_by_the_one_taken_off_comes_due(self) -> None:
        """Regression for #5854. A row takes a condition off like any other removal does."""
        self.empowered.properties.add(PropertyFactory(name="death_deferred"))
        self.mark(EMPOWERED)
        vitals = CharacterVitals.objects.create(
            character_sheet=self.ysmay.sheet_data, death_certain_pending=True
        )
        ConditionConditionInteractionFactory(
            condition=self.weakened,
            other_condition=self.empowered,
            outcome=Outcome.REMOVE_OTHER,
            trigger=Trigger.ON_SELF_APPLIED,
        )
        self.mark(WEAKENED)
        self.assertEqual(set(self.she_reads()), {WEAKENED})
        vitals.refresh_from_db()
        self.assertEqual(vitals.life_state, CharacterLifeState.DEAD)

    def test_a_death_held_back_by_the_one_a_blow_ends_comes_due(self) -> None:
        """Regression for #5854. A blow takes a condition off like any other removal does.

        Every source of damage asks this service first, so it is asked as they do.
        """
        self.empowered.properties.add(PropertyFactory(name="death_deferred"))
        fire = DamageTypeFactory(name="Fire")
        ConditionDamageInteractionFactory(
            condition=self.empowered,
            damage_type=fire,
            removes_condition=True,
            applies_condition=self.weakened,
        )
        self.mark(EMPOWERED)
        vitals = CharacterVitals.objects.create(
            character_sheet=self.ysmay.sheet_data, death_certain_pending=True
        )
        process_damage_interactions(self.ysmay, fire)
        self.assertEqual(set(self.she_reads()), {WEAKENED})
        vitals.refresh_from_db()
        self.assertEqual(vitals.life_state, CharacterLifeState.DEAD)

    def test_one_that_has_run_out_neither_keeps_another_off_nor_meets_it(self) -> None:
        """Regression for #5854. A timed condition past its end is not on her any more."""
        self.author(Outcome.MERGE, Trigger.ON_OTHER_APPLIED)
        self.author(Outcome.PREVENT_OTHER, Trigger.WHILE_BOTH_PRESENT)
        self.empowered.default_duration_type = DurationType.INGAME_TIME
        self.empowered.save()
        self.mark(EMPOWERED)
        held = ConditionInstance.objects.get(target=self.ysmay, condition=self.empowered)
        held.expires_at = timezone.now() - timedelta(minutes=1)
        held.save()
        self.mark(WEAKENED)
        self.assertEqual(set(self.she_reads()), {WEAKENED})

    def test_one_that_has_faded_to_nothing_meets_nothing(self) -> None:
        """Regression for #5854. A condition worn down to nothing is not on her any more."""
        self.author(Outcome.REMOVE_BOTH, Trigger.ON_OTHER_APPLIED)
        self.mark(EMPOWERED)
        faded = ConditionInstance.objects.get(target=self.ysmay, condition=self.empowered)
        decay_condition_severity(faded, faded.severity)
        told = self.mark(WEAKENED)
        self.assertIn(WEAKENED, self.she_reads())
        self.assertNotIn("cancelled each other out", told)

    def test_one_that_worn_gear_gives_does_not_merge(self) -> None:
        """Regression for #5854. The ring still gives it, and taking the ring off ends it."""
        for outcome in (Outcome.MERGE, Outcome.TRANSFORM_SELF):
            ConditionConditionInteraction.objects.all().delete()
            ConditionInstance.objects.filter(target=self.ysmay).delete()
            self.author(outcome, Trigger.WHILE_BOTH_PRESENT)
            ring = ItemInstanceFactory()
            with self.subTest(outcome=outcome, first="the ring"):
                apply_condition(self.ysmay, self.empowered, source_item=ring)
                self.mark(WEAKENED)
                self.assertEqual(set(self.she_reads()), {EMPOWERED, WEAKENED})
            ConditionInstance.objects.filter(target=self.ysmay).delete()
            with self.subTest(outcome=outcome, first="the other"):
                self.mark(WEAKENED)
                apply_condition(self.ysmay, self.empowered, source_item=ring)
                self.assertEqual(set(self.she_reads()), {EMPOWERED, WEAKENED})

    def test_a_result_that_would_fire_its_own_row_again_ends_there(self) -> None:
        """Regression for #5854. Each row fires once for one arrival."""
        ConditionConditionInteractionFactory(
            condition=self.empowered,
            other_condition=self.weakened,
            outcome=Outcome.TRANSFORM_SELF,
            trigger=Trigger.WHILE_BOTH_PRESENT,
            result_condition=self.empowered,
        )
        self.mark(EMPOWERED, severity=3)
        self.mark(WEAKENED)
        self.assertEqual(self.she_reads(), {WEAKENED: 1, EMPOWERED: 3})

    def test_a_resisted_arrival_meets_nothing(self) -> None:
        """Regression for #5854. A result of a row gets a resist roll of its own."""
        self.author(Outcome.MERGE, Trigger.ON_OTHER_APPLIED)
        self.mark(EMPOWERED)
        composure = CheckTypeFactory(name="Composure")
        self.weakened.resist_check_type = composure
        self.weakened.save()
        success = CheckOutcomeFactory(name="Success", success_level=1)
        with force_check_outcome(success):
            self.mark(WEAKENED)
        self.assertEqual(set(self.she_reads()), {EMPOWERED})
        self.weakened.resist_check_type = None
        self.weakened.save()
        self.steadied.resist_check_type = composure
        self.steadied.save()
        with force_check_outcome(success) as rolled:
            told = self.mark(WEAKENED)
        self.assertEqual([call.check_type for call in rolled.calls], [composure])
        self.assertEqual(self.she_reads(), {})
        self.assertIn("Weakened was not applied (Steadied did not take hold in its place).", told)

    def test_a_result_that_goes_on_to_merge_again_is_not_said_to_have_failed(self) -> None:
        """Regression for #5854."""
        rallied = ConditionTemplateFactory(name="Rallied")
        kindled = ConditionTemplateFactory(name="Kindled")
        self.author(Outcome.MERGE, Trigger.ON_OTHER_APPLIED)
        ConditionConditionInteractionFactory(
            condition=rallied,
            other_condition=self.steadied,
            outcome=Outcome.MERGE,
            trigger=Trigger.ON_OTHER_APPLIED,
            result_condition=kindled,
        )
        self.mark(EMPOWERED)
        self.mark("Rallied")
        told = self.mark(WEAKENED)
        self.assertEqual(set(self.she_reads()), {"Kindled"})
        self.assertIn("Weakened was not applied (it became part of Steadied).", told)

    def test_a_later_part_of_one_batch_may_take_a_result_away(self) -> None:
        """Regression for #5854.

        A cast lands its rows in one batch, so the batch is driven as the cast drives it.
        """
        fading = ConditionTemplateFactory(name="Fading")
        self.author(Outcome.MERGE, Trigger.ON_OTHER_APPLIED)
        ConditionConditionInteractionFactory(
            condition=fading,
            other_condition=self.steadied,
            outcome=Outcome.REMOVE_OTHER,
            trigger=Trigger.ON_SELF_APPLIED,
        )
        self.mark(EMPOWERED)
        results = bulk_apply_conditions(
            [
                BulkConditionApplication(target=self.ysmay, template=self.weakened),
                BulkConditionApplication(target=self.ysmay, template=fading),
            ]
        )
        self.assertEqual(set(self.she_reads()), {"Fading"})
        self.assertEqual(results[0].applied_conditions, [])


@tag("regression")
class AuthoringARowWithNoResult(AdminJourneyCase):
    """Regression for #5854."""

    def test_the_page_refuses_merge_and_transform_without_a_result(self) -> None:
        """Regression for #5854."""
        empowered = ConditionTemplateFactory(name=EMPOWERED)
        weakened = ConditionTemplateFactory(name=WEAKENED)
        url = reverse("admin:arxii_conditionconditioninteraction_add")
        for outcome in (Outcome.MERGE, Outcome.TRANSFORM_SELF):
            response = self.client.post(
                url,
                {
                    "condition": empowered.pk,
                    "other_condition": weakened.pk,
                    "trigger": Trigger.ON_OTHER_APPLIED,
                    "outcome": outcome,
                    "priority": 0,
                },
            )
            self.assertContains(response, "Choose a result condition, or pick a different outcome.")
        self.assertFalse(ConditionConditionInteraction.objects.exists())
