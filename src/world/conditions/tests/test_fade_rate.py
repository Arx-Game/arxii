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

from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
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
    perform_treatment,
)
from world.magic.factories import SoulfrayContentFactory
from world.mechanics.constants import (
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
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
    """The card's holder, Spotless at severity 3, and one other character.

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

    def bear(self, target, condition: ConditionTemplate, severity: int) -> ConditionInstance:
        return ConditionInstanceFactory(target=target, condition=condition, severity=severity)

    def severity_of(self, instance: ConditionInstance) -> int:
        instance.refresh_from_db()
        return instance.severity


class OnlyTheDailyFadeTests(FadeRateCase):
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
        success = MagicMock()
        success.outcome = CheckOutcomeFactory(name="Fade rate test success", success_level=1)
        success.success_level = 1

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
