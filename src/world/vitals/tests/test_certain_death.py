"""Certain death from Soulfray, deferred by Audere until the encounter ends (#4098 d.9).

When it lands and whom it spares is in
``integration_tests.fuzz.test_who_may_die_properties``.
"""

from unittest.mock import MagicMock, patch

from django.test import TestCase
from evennia.utils.idmapper import models as idmapper_models

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import (
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
)
from world.magic.factories import (
    SoulfrayConfigFactory,
)
from world.magic.services.soulfray import _fire_stage_consequence_pool
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals
from world.vitals.services import apply_pending_certain_death


class CertainDeathTests(TestCase):
    def setUp(self) -> None:
        idmapper_models.flush_cache()
        self.sheet = CharacterSheetFactory()
        CharacterVitalsFactory(character_sheet=self.sheet)

    def _state(self) -> CharacterVitals:
        return CharacterVitals.objects.get(character_sheet=self.sheet)

    def test_apply_pending_certain_death_returns_false_when_already_dead(self) -> None:
        """#4098 fix round 1: no caller sees True unless this call killed someone."""
        vitals = self._state()
        vitals.life_state = CharacterLifeState.DEAD
        vitals.death_certain_pending = True
        vitals.save(update_fields=["life_state", "death_certain_pending"])

        self.assertFalse(apply_pending_certain_death(self.sheet))
        self.assertFalse(self._state().death_certain_pending)


class SoulfrayCharacterLossTests(TestCase):
    """A selected character_loss Soulfray consequence routes through the death check (#5424)."""

    def setUp(self) -> None:
        idmapper_models.flush_cache()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        CharacterVitalsFactory(character_sheet=self.sheet)
        tier = CheckOutcomeFactory(name="Soulfray loss tier", success_level=-3)
        pool = ConsequencePoolFactory(name="Soulfray lethal (test)")
        self.loss = ConsequenceFactory(outcome_tier=tier, label="Lost", character_loss=True)
        ConsequencePoolEntryFactory(pool=pool, consequence=self.loss)
        template = SoulfrayTemplateFactory()
        self.stage = ConditionStageFactory(condition=template, stage_order=5, consequence_pool=pool)
        self.config = SoulfrayConfigFactory(resilience_check_type=CheckTypeFactory())

    def _fire(self, *, lethal: bool):
        pending = MagicMock(selected_consequence=self.loss)
        with (
            patch("world.checks.services.perform_check_with_modifiers"),
            patch(
                "world.checks.consequence_resolution.select_consequence_from_result",
                return_value=pending,
            ),
            patch("world.checks.consequence_resolution.apply_resolution", return_value=[]),
            patch("world.vitals.services.resolve_loss_check") as seam,
        ):
            _fire_stage_consequence_pool(
                character=self.character,
                current_stage=self.stage,
                soulfray_config=self.config,
                technique_check_result=None,
                lethal=lethal,
            )
        return seam

    def test_non_lethal_never_calls_death_seam(self) -> None:
        self._fire(lethal=False).assert_not_called()

    def test_positive_rollmod_filters_character_loss_before_the_death_seam(self) -> None:
        """A positive rollmod redirects a character_loss pick to its worst non-loss
        sibling in the SAME tier (world.checks.outcome_utils.filter_character_loss)
        before the #4098 death seam ever sees a selection — exercised through the
        real selection path, with neither select_consequence_from_result nor
        apply_resolution patched (only the roll itself, so the outcome tier is known).

        loss carries weight 1000 against safe's weight 1 (#4098 fix round 3) so
        select_weighted picks the character_loss row on essentially every run —
        without the redirect this test would fail almost every time, not just when
        the dice happened to land on loss."""
        self.sheet.rollmod = 10
        self.sheet.save(update_fields=["rollmod"])

        tier = CheckOutcomeFactory(name="Soulfray mixed tier", success_level=-2)
        pool = ConsequencePoolFactory(name="Soulfray mixed (test)")
        loss = ConsequenceFactory(outcome_tier=tier, label="Lost", character_loss=True, weight=1000)
        safe = ConsequenceFactory(outcome_tier=tier, label="Safe", character_loss=False, weight=1)
        ConsequencePoolEntryFactory(pool=pool, consequence=loss)
        ConsequencePoolEntryFactory(pool=pool, consequence=safe)
        template = ConditionTemplateFactory(name="Soulfray mixed (test)")
        stage = ConditionStageFactory(condition=template, stage_order=5, consequence_pool=pool)
        check_result = make_check_result(
            tier.success_level, check_type=self.config.resilience_check_type
        ).with_outcome(tier)

        with (
            patch(
                "world.checks.services.perform_check_with_modifiers",
                return_value=check_result,
            ),
            patch("world.vitals.services.resolve_loss_check") as seam,
        ):
            _fire_stage_consequence_pool(
                character=self.character,
                current_stage=stage,
                soulfray_config=self.config,
                technique_check_result=None,
                lethal=True,
            )

        seam.assert_not_called()
