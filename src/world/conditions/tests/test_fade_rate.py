"""A card's percent on how fast one condition fades on its holder (#5579).

The owner's rules, from the issue and the conversation behind it (2026-12-18):

    "a distinction makes a normally fading Condition permanent."

    "I would have spotless just fade after 3 daily IC crons, so someone logging in and
    bathing once a day would stay spotless."

    The issue: "A card that gives -100 on Spotless's fade rate keeps Spotless on its
    holder. A card that gives +100 on a condition's fade rate makes that condition fade
    twice as fast." and "Only the daily fade job reads the new lever. A rally, a
    treatment, a cure and every other way of reducing a condition work as they do now."

Every expected number below is worked out from those sentences. The job is run through
its scheduler entry point, ``decay_all_conditions_tick``. The journey
(``integration_tests.test_always_spotless_journeys``) carries the card through the admin
page and the scheduler's tick over three days; these are the variations it does not make.
"""

from unittest.mock import patch

from django.test import TestCase, override_settings

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.constants import DurationType, TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import (
    _passive_fade,
    decay_all_conditions_tick,
    decay_condition_severity,
    get_condition_fade_percent_modifier,
    perform_treatment,
)
from world.magic.factories import SoulfrayContentFactory
from world.mechanics.constants import (
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.models import ModifierTarget
from world.mechanics.test_helpers import grant_condition_percent
from world.scenes.factories import SceneFactory
from world.traits.factories import CheckOutcomeFactory

FADE = CONDITION_FADE_PERCENT_CATEGORY_NAME


def fading_condition(name: str, *, per_day: int) -> ConditionTemplate:
    """A condition with no stages that lasts until removed and fades ``per_day`` a day."""
    return ConditionTemplateFactory(
        name=name,
        default_duration_type=DurationType.PERMANENT,
        default_duration_value=0,
        passive_decay_per_day=per_day,
    )


class FadeRateCase(TestCase):
    """The card's holder and one other character, both Spotless at severity 3.

    Spotless fades by 1 a day, so three runs of the daily job end it.
    """

    def setUp(self) -> None:
        # The lever map is a class-level cache; a row from a rolled-back test must not
        # answer for this one.
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)
        self.holder = CharacterSheetFactory()
        self.other = CharacterSheetFactory()
        self.spotless = fading_condition("Spotless", per_day=1)
        self.holders = self.bear(self.holder.character, self.spotless, 3)
        self.others = self.bear(self.other.character, self.spotless, 3)

    def bear(self, target, condition: ConditionTemplate, severity: int) -> ConditionInstance:
        return ConditionInstanceFactory(target=target, condition=condition, severity=severity)

    def severity_of(self, instance: ConditionInstance) -> int:
        instance.refresh_from_db()
        return instance.severity


class AlwaysSpotlessTests(FadeRateCase):
    def test_minus_100_keeps_it_on_the_holder_while_it_fades_on_everyone_else(self) -> None:
        grant_condition_percent(self.holder, FADE, self.spotless, -100)

        summary = decay_all_conditions_tick()

        self.assertEqual(self.severity_of(self.holders), 3)
        self.assertEqual(self.severity_of(self.others), 2)
        self.assertEqual(summary.examined, 2)
        self.assertEqual(summary.ticked, 1)
        self.assertEqual(summary.fade_held, 1)

    def test_the_card_holds_only_the_condition_its_target_names(self) -> None:
        """The lever is the link to the condition, so her other conditions still fade."""
        grant_condition_percent(self.holder, FADE, self.spotless, -100)
        dismay = fading_condition("Dismay", per_day=10)
        hers = self.bear(self.holder.character, dismay, 40)

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(hers), 30)
        self.assertEqual(self.severity_of(self.holders), 3)

    def test_a_build_rate_card_on_the_same_condition_does_not_slow_its_fade(self) -> None:
        grant_condition_percent(
            self.holder, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, self.spotless, -100
        )

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(self.holders), 2)

    def test_a_bearer_with_no_sheet_fades_whatever_cards_exist(self) -> None:
        grant_condition_percent(self.holder, FADE, self.spotless, -100)
        statue = self.bear(ObjectDBFactory(db_key="A statue"), self.spotless, 3)

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(statue), 2)


class FasterAndSlowerFadeTests(FadeRateCase):
    def setUp(self) -> None:
        super().setUp()
        self.dismay = fading_condition("Dismay", per_day=10)
        self.holders_dismay = self.bear(self.holder.character, self.dismay, 50)
        self.others_dismay = self.bear(self.other.character, self.dismay, 50)

    def test_plus_100_fades_twice_as_fast(self) -> None:
        grant_condition_percent(self.holder, FADE, self.dismay, 100)

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(self.holders_dismay), 30)
        self.assertEqual(self.severity_of(self.others_dismay), 40)

    def test_minus_50_fades_half_as_fast(self) -> None:
        grant_condition_percent(self.holder, FADE, self.dismay, -50)

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(self.holders_dismay), 45)

    def test_two_cards_add(self) -> None:
        """-100 and +50 total -50: the fade comes back at half."""
        grant_condition_percent(self.holder, FADE, self.dismay, -100)
        grant_condition_percent(self.holder, FADE, self.dismay, 50)

        self.assertEqual(get_condition_fade_percent_modifier(self.holder, self.dismay), -50)
        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(self.holders_dismay), 45)


class OnlyTheDailyFadeTests(FadeRateCase):
    def test_a_deliberate_reduction_is_not_slowed_by_the_card(self) -> None:
        """A rally, a treatment or a cure calls ``decay_condition_severity`` itself."""
        grant_condition_percent(self.holder, FADE, self.spotless, -100)

        decay_condition_severity(self.holders, 2)

        self.assertEqual(self.severity_of(self.holders), 1)

    def test_a_treatment_still_eases_the_condition_on_the_cards_holder(self) -> None:
        """The issue: "A rally, a treatment, a cure ... work as they do now."

        The treatment eases Spotless by 2 on a success, so the holder's 3 becomes 1
        whatever her card says about the daily fade. Only the roll is replaced.
        """
        grant_condition_percent(self.holder, FADE, self.spotless, -100)
        treatment = TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.spotless,
            scene_required=False,
            reduction_on_success=2,
            check_type=CheckTypeFactory(),
        )
        success = make_check_result(
            1, outcome=CheckOutcomeFactory(name="Fade rate test success", success_level=1)
        )

        with patch("world.checks.services.perform_check", return_value=success):
            outcome = perform_treatment(
                helper_sheet=self.other,
                target_sheet=self.holder,
                scene=SceneFactory(is_active=True),
                treatment=treatment,
                target_effect=self.holders,
            )

        self.assertEqual(outcome.severity_reduced, 2)
        self.assertEqual(self.severity_of(self.holders), 1)

    @override_settings(SEED_SAMPLE_CONTENT=True)  # SoulfrayContentFactory gates on #2698
    def test_soulfray_still_fades_by_its_daily_amount_on_the_cards_holder(self) -> None:
        """Soulfray has no fade target, so the job takes its authored 1 a day.

        The seeded Soulfray fades by 1 a day while its severity is under the second
        stage's threshold. The holder's card names Spotless only.
        """
        grant_condition_percent(self.holder, FADE, self.spotless, -100)
        content = SoulfrayContentFactory()
        self.assertEqual(content.template.passive_decay_per_day, 1)
        frayed = ConditionInstanceFactory(
            target=self.holder.character,
            condition=content.template,
            severity=3,
            current_stage=content.stages[0],
        )

        decay_all_conditions_tick()

        self.assertEqual(self.severity_of(frayed), 2)
        self.assertEqual(self.severity_of(self.holders), 3)

    def test_a_condition_nobody_authored_a_fade_target_for_costs_no_query(self) -> None:
        ModifierTarget.get_for_condition(FADE, self.spotless.pk)  # builds the cached map

        with self.assertNumQueries(0):
            amount = _passive_fade(self.holder.character, self.spotless, 1)

        self.assertEqual(amount, 1)
