"""Journeys: a card keeps a fading condition on its holder (#5579).

Spotless is the look of someone freshly bathed and dressed for the evening. The owner's
rules, from the issue and the conversation behind it (2026-12-18):

    "a distinction makes a normally fading Condition permanent."

    "I would have spotless just fade after 3 daily IC crons, so someone logging in and
    bathing once a day would stay spotless."

    The issue: "A card that gives -100 on Spotless's fade rate keeps Spotless on its
    holder." Staff enter "a modifier category named ``condition_fade_percent``", "a
    modifier target in that category with 'Target condition' set to the condition", and
    "on the card, an effect on that target. Somehow Always Spotless takes -100."

Ysmay holds the card Somehow Always Spotless. Corvin does not, and takes a bath.

The seams: staff save the lever's target through the stock admin page, signed in. Ysmay
gains the card through ``grant_distinction``, the one way a character gains a card, and
the card gives her Spotless. Each day's fade runs through the scheduler's own tick,
``run_due_tasks``, with every other task switched off.
"""

from __future__ import annotations

from datetime import timedelta

from django.urls import reverse

from integration_tests.harness import JourneyCase
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.game_clock.models import ScheduledTaskRecord
from world.game_clock.task_registry import clear_registry, get_registered_tasks, run_due_tasks
from world.game_clock.tasks import register_all_tasks
from world.mechanics.constants import CONDITION_FADE_PERCENT_CATEGORY_NAME
from world.mechanics.factories import ModifierCategoryFactory
from world.mechanics.models import ModifierTarget

FADE_TASK = "conditions.decay_daily"
#: How strongly a bath leaves someone Spotless: three days of fading at 1 a day.
BATHED = 3


class SomehowAlwaysSpotless(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)
        hall = self.make_room("The Long Gallery")
        self.ysmay = self.make_player("Ysmay", room=hall)
        self.corvin = self.make_player("Corvin", room=hall)
        self.spotless = ConditionTemplateFactory(
            name="Spotless",
            is_negative=False,
            default_duration_type=DurationType.PERMANENT,
            default_duration_value=0,
            passive_decay_per_day=1,
        )
        self.fade_category = ModifierCategoryFactory(name=CONDITION_FADE_PERCENT_CATEGORY_NAME)
        self.sign_in_staff()
        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()
        # The tick runs every task that is due; this journey is about one of them.
        for task in get_registered_tasks():
            ScheduledTaskRecord.objects.create(
                task_key=task.task_key, enabled=task.task_key == FADE_TASK
            )

    # -- what staff and the game do -------------------------------------------

    def staff_save_a_target(self, *, category_id: int, name: str):
        """Staff fill in the Modifier target page and press Save."""
        return self.client.post(
            reverse("admin:arxii_modifiertarget_add"),
            {
                "name": name,
                "category": category_id,
                "display_order": 0,
                "is_active": "on",
                "target_condition": self.spotless.pk,
            },
        )

    def staff_author_the_card(self):
        """The fade target saved through the admin, and the card that gives -100 on it."""
        response = self.staff_save_a_target(category_id=self.fade_category.pk, name="spotless fade")
        self.assertEqual(response.status_code, 302)
        target = ModifierTarget.objects.get(
            category=self.fade_category, target_condition=self.spotless
        )
        card = DistinctionFactory(name="Somehow Always Spotless", granted_condition=self.spotless)
        DistinctionEffectFactory(distinction=card, target=target, value_per_rank=-100)
        return card

    def a_day_passes(self) -> list[str]:
        """A real day goes by and the scheduler ticks, as ``GameTickScript`` does."""
        record = ScheduledTaskRecord.objects.get(task_key=FADE_TASK)
        if record.last_run_at is not None:
            record.last_run_at -= timedelta(hours=24)
            record.save(update_fields=["last_run_at"])
        return run_due_tasks()

    def spotless_on(self, character) -> int | None:
        """How Spotless ``character`` is, or None once it has gone."""
        held = ConditionInstance.objects.filter(
            target=character, condition=self.spotless, resolved_at__isnull=True
        ).first()
        return None if held is None else held.severity

    # -- the journeys ---------------------------------------------------------

    def test_the_holder_stays_spotless_while_a_bath_wears_off_in_three_days(self) -> None:
        card = self.staff_author_the_card()
        grant_distinction(self.ysmay.sheet_data, card, origin=DistinctionOrigin.GM_AWARD)
        apply_condition(self.corvin, self.spotless, severity=BATHED)
        self.assertEqual(self.spotless_on(self.ysmay), 1)
        self.assertEqual(self.spotless_on(self.corvin), 3)

        self.assertEqual(self.a_day_passes(), [FADE_TASK])
        self.assertEqual(self.spotless_on(self.ysmay), 1)
        self.assertEqual(self.spotless_on(self.corvin), 2)

        self.a_day_passes()
        self.assertEqual(self.spotless_on(self.corvin), 1)

        self.a_day_passes()
        self.assertIsNone(self.spotless_on(self.corvin))
        self.assertEqual(self.spotless_on(self.ysmay), 1)

    def test_a_bath_each_day_keeps_someone_without_the_card_spotless(self) -> None:
        self.staff_author_the_card()
        for _ in range(4):
            apply_condition(self.corvin, self.spotless, severity=BATHED)
            self.a_day_passes()
            self.assertEqual(self.spotless_on(self.corvin), 2)

    def test_without_the_card_spotless_fades_on_ysmay_too(self) -> None:
        self.staff_author_the_card()
        apply_condition(self.ysmay, self.spotless, severity=BATHED)

        self.a_day_passes()

        self.assertEqual(self.spotless_on(self.ysmay), 2)

    def test_the_fade_job_does_not_run_twice_in_one_day(self) -> None:
        apply_condition(self.corvin, self.spotless, severity=BATHED)
        self.a_day_passes()

        self.assertEqual(run_due_tasks(), [])

        self.assertEqual(self.spotless_on(self.corvin), 2)

    def test_the_admin_refuses_a_condition_on_a_target_in_another_category(self) -> None:
        """Only the condition percent categories name a condition; fade is now one."""
        other = ModifierCategoryFactory(name="roll_modifier")

        response = self.staff_save_a_target(category_id=other.pk, name="spotless roll")

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Only a condition build rate, control, fade or penalty target names a condition.",
        )
        self.assertFalse(ModifierTarget.objects.filter(name="spotless roll").exists())
