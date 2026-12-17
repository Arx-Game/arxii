"""Tests for challenge resolution service."""

from typing import cast
from unittest.mock import MagicMock, patch

from django.db.utils import IntegrityError
from django.test import TestCase
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.types import ResolutionContext
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.mechanics.challenge_resolution import instantiate_challenge
from world.mechanics.constants import CapabilitySourceType, ResolutionType
from world.mechanics.factories import (
    ApplicationFactory,
    ApproachConsequenceFactory,
    ChallengeApproachFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance, CharacterChallengeRecord, ObjectProperty
from world.mechanics.types import (
    CapabilitySource,
    ChallengeResolutionError,
    ChallengeResolutionResult,
)
from world.scenes.action_constants import (
    DIFFICULTY_BAND_SHIFT_TENTHS,
)
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


def _make_source(
    capability_name: str = "fire_control",
    capability_id: int = 1,
    value: int = 10,
) -> CapabilitySource:
    """Helper to build a CapabilitySource for tests.

    A trait source: a technique source names a real Technique, whose skill the roll adds
    (#4450, covered by ``TechniqueSkillTermTests``).
    """
    return CapabilitySource(
        capability_name=capability_name,
        capability_id=capability_id,
        value=value,
        source_type=CapabilitySourceType.TRAIT,
        source_name="Test Trait",
        source_id=1,
    )


class ResolveValidationTests(TestCase):
    """Tests for resolve_challenge() validation."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory(character__db_key="ResolveChar").character
        cls.location = ObjectDBFactory(db_key="ResolveRoom")

        cls.capability = CapabilityTypeFactory(name="fire_resolve")
        cls.prop = PropertyFactory(name="flammable_resolve")
        cls.application = ApplicationFactory(
            name="BurnResolve",
            capability=cls.capability,
            target_property=cls.prop,
        )
        cls.outcome = CheckOutcomeFactory(name="Success_resolve", success_level=1)

        cls.template = ChallengeTemplateFactory(
            name="Wooden Gate",
            severity_level=0,
        )
        ChallengeTemplatePropertyFactory(
            challenge_template=cls.template,
            property=cls.prop,
            value=5,
        )
        cls.consequence = ConsequenceFactory(
            outcome_tier=cls.outcome,
            label="Gate burns down",
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.consequence,
        )
        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Burn the gate",
        )
        cls.challenge = ChallengeInstance.objects.create(
            template=cls.template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )
        cls.source = _make_source(
            capability_name="fire_resolve",
            capability_id=cls.capability.id,
        )

    def test_inactive_challenge_raises(self) -> None:
        """Cannot resolve an inactive challenge."""
        from world.mechanics.challenge_resolution import resolve_challenge

        self.challenge.is_active = False
        self.challenge.save()
        try:
            with self.assertRaises(ChallengeResolutionError):
                resolve_challenge(self.character, self.challenge, self.approach, self.source)
        finally:
            self.challenge.is_active = True
            self.challenge.save()

    def test_unrevealed_challenge_raises(self) -> None:
        """Cannot resolve an unrevealed challenge."""
        from world.mechanics.challenge_resolution import resolve_challenge

        self.challenge.is_revealed = False
        self.challenge.save()
        try:
            with self.assertRaises(ChallengeResolutionError):
                resolve_challenge(self.character, self.challenge, self.approach, self.source)
        finally:
            self.challenge.is_revealed = True
            self.challenge.save()

    def test_already_resolved_raises(self) -> None:
        """A challenge flagged once ever cannot be resolved twice."""
        from world.mechanics.challenge_resolution import resolve_challenge

        self.template.once_ever = True
        self.template.save(update_fields=["once_ever"])

        CharacterChallengeRecord.objects.create(
            character=self.character.sheet_data,
            challenge_instance=self.challenge,
            approach=self.approach,
        )
        try:
            with self.assertRaises(ChallengeResolutionError):
                resolve_challenge(self.character, self.challenge, self.approach, self.source)
        finally:
            CharacterChallengeRecord.objects.filter(
                character=self.character.sheet_data,
                challenge_instance=self.challenge,
            ).delete()
            self.template.once_ever = False
            self.template.save(update_fields=["once_ever"])

    def test_wrong_approach_raises(self) -> None:
        """Cannot use an approach from a different template."""
        from world.mechanics.challenge_resolution import resolve_challenge

        other_template = ChallengeTemplateFactory(name="Other Challenge")
        other_approach = ChallengeApproachFactory(
            challenge_template=other_template,
            application=self.application,
        )
        with self.assertRaises(ChallengeResolutionError):
            resolve_challenge(self.character, self.challenge, other_approach, self.source)


def _roll_landing_on(approach: object, outcome: object) -> object:
    """A check result for ``approach`` that landed on ``outcome``."""
    from world.checks.types import CheckResult

    return CheckResult(
        check_type=approach.check_type,  # type: ignore[attr-defined]
        outcome=outcome,  # type: ignore[arg-type]
        chart=None,
        roller_rank=None,
        target_rank=None,
        rank_difference=0,
        trait_points=0,
        aspect_bonus=0,
        total_points=0,
    )


class ConsequenceSelectionTests(TestCase):
    """Tests for consequence selection logic."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.template = ChallengeTemplateFactory(name="SelectionChallenge")
        cls.outcome_success = CheckOutcomeFactory(name="Success_sel", success_level=1)
        cls.outcome_failure = CheckOutcomeFactory(name="Failure_sel", success_level=-1)

        cls.capability = CapabilityTypeFactory(name="select_cap")
        cls.prop = PropertyFactory(name="select_prop")
        cls.application = ApplicationFactory(
            name="SelectApp",
            capability=cls.capability,
            target_property=cls.prop,
        )
        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
        )

        # Template-level consequences (via through model)
        cls.success_consequence = ConsequenceFactory(
            outcome_tier=cls.outcome_success,
            label="Template success",
            weight=1,
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.success_consequence,
        )
        cls.failure_consequence = ConsequenceFactory(
            outcome_tier=cls.outcome_failure,
            label="Template failure",
            weight=1,
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.failure_consequence,
        )

    def test_selects_matching_tier(self) -> None:
        """Selects consequence matching the outcome tier."""
        from world.mechanics.challenge_resolution import _select_consequence

        _, consequence, _ = _select_consequence(
            self.approach,
            self.template,
            _roll_landing_on(self.approach, self.outcome_success),
            ObjectDBFactory(db_key="SelChar1"),
        )
        assert consequence.label == "Template success"

    def test_approach_consequence_overrides_template(self) -> None:
        """Approach-level consequence overrides template-level for same tier."""
        from world.mechanics.challenge_resolution import _select_consequence

        override = ConsequenceFactory(
            outcome_tier=self.outcome_success,
            label="Approach success override",
            weight=1,
        )
        ApproachConsequenceFactory(
            approach=self.approach,
            consequence=override,
        )
        _, consequence, _ = _select_consequence(
            self.approach,
            self.template,
            _roll_landing_on(self.approach, self.outcome_success),
            ObjectDBFactory(db_key="SelChar2"),
        )
        assert consequence.label == "Approach success override"

    def test_fallback_when_no_consequences(self) -> None:
        """Creates fallback consequence when no tier matches."""
        from world.mechanics.challenge_resolution import _select_consequence

        other_outcome = CheckOutcomeFactory(name="CritSuccess_sel", success_level=2)
        _, consequence, _ = _select_consequence(
            self.approach,
            self.template,
            _roll_landing_on(self.approach, other_outcome),
            ObjectDBFactory(db_key="SelChar3"),
        )
        assert consequence.label == "CritSuccess_sel"
        assert consequence.pk is None  # Unsaved fallback


class EffectHandlerTests(TestCase):
    """Tests for consequence effect handlers."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.location = ObjectDBFactory(db_key="EffectRoom")
        cls.character = CharacterSheetFactory(character__db_key="EffectChar").character
        # Set location via FK update to avoid Evennia's at_db_location_postsave hook.
        # Flush the SharedMemoryModel identity-map cache so the next get() hits the DB.
        ObjectDB.objects.filter(pk=cls.character.pk).update(db_location=cls.location)
        ObjectDB.flush_cached_instance(cls.character)
        cls.character = ObjectDB.objects.get(pk=cls.character.pk)
        cls.template = ChallengeTemplateFactory(name="EffectChallenge")
        cls.outcome = CheckOutcomeFactory(name="Success_eff", success_level=1)
        cls.consequence = ConsequenceFactory(
            outcome_tier=cls.outcome,
            label="Effect test",
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.consequence,
        )
        cls.challenge = ChallengeInstance.objects.create(
            template=cls.template,
            location=cls.location,
            target_object=cls.location,
            is_active=True,
            is_revealed=True,
        )

    def test_apply_condition_effect(self) -> None:
        """APPLY_CONDITION calls apply_condition on the character."""
        from world.mechanics.effect_handlers import apply_effect

        condition = ConditionTemplateFactory(name="Burning_eff")
        effect = ConsequenceEffectFactory(
            consequence=self.consequence,
            effect_type=EffectType.APPLY_CONDITION,
            target=EffectTarget.SELF,
            condition_template=condition,
            condition_severity=3,
        )
        context = ResolutionContext(character=self.character, challenge_instance=self.challenge)
        result = apply_effect(effect, context)
        assert result.applied is True
        assert "Burning_eff" in result.description

    def test_add_property_effect(self) -> None:
        """ADD_PROPERTY creates an ObjectProperty on the location."""
        from world.mechanics.effect_handlers import apply_effect

        prop = PropertyFactory(name="flooded_eff")
        effect = ConsequenceEffectFactory(
            consequence=self.consequence,
            effect_type=EffectType.ADD_PROPERTY,
            target=EffectTarget.LOCATION,
            property=prop,
            property_value=5,
        )
        context = ResolutionContext(character=self.character, challenge_instance=self.challenge)
        result = apply_effect(effect, context)
        assert result.applied is True
        assert result.created_instance is not None
        assert result.created_instance.property == prop
        assert ObjectProperty.objects.filter(
            object=self.location,
            property=prop,
            value=5,
        ).exists()

    def test_remove_property_effect(self) -> None:
        """REMOVE_PROPERTY deletes the ObjectProperty from location."""
        from world.mechanics.effect_handlers import apply_effect

        prop = PropertyFactory(name="blocked_eff")
        ObjectProperty.objects.create(
            object=self.location,
            property=prop,
            value=3,
        )
        effect = ConsequenceEffectFactory(
            consequence=self.consequence,
            effect_type=EffectType.REMOVE_PROPERTY,
            target=EffectTarget.LOCATION,
            property=prop,
        )
        context = ResolutionContext(character=self.character, challenge_instance=self.challenge)
        result = apply_effect(effect, context)
        assert result.applied is True
        assert not ObjectProperty.objects.filter(
            object=self.location,
            property=prop,
        ).exists()

    def test_remove_condition_effect(self) -> None:
        """REMOVE_CONDITION removes an active condition from the character."""
        from world.conditions.services import apply_condition
        from world.mechanics.effect_handlers import apply_effect

        condition = ConditionTemplateFactory(name="Cursed_eff")
        # First apply the condition so there's something to remove
        apply_condition(self.character, condition, severity=1)

        effect = ConsequenceEffectFactory(
            consequence=self.consequence,
            effect_type=EffectType.REMOVE_CONDITION,
            target=EffectTarget.SELF,
            condition_template=condition,
        )
        context = ResolutionContext(character=self.character, challenge_instance=self.challenge)
        result = apply_effect(effect, context)
        assert result.applied is True
        assert "Removed" in result.description

    def test_stubbed_effect_returns_not_applied(self) -> None:
        """Stubbed effect types return applied=False with reason."""
        from world.mechanics.effect_handlers import apply_effect

        damage_type = DamageTypeFactory(name="fire_eff")
        effect = ConsequenceEffectFactory(
            consequence=self.consequence,
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=10,
            damage_type=damage_type,
        )
        context = ResolutionContext(character=self.character, challenge_instance=self.challenge)
        result = apply_effect(effect, context)
        assert result.applied is False
        assert result.skip_reason != ""


class ResolveFullTests(TestCase):
    """Integration tests for the full resolve_challenge flow."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory(character__db_key="FullResolveChar").character
        cls.location = ObjectDBFactory(db_key="FullResolveRoom")

        cls.capability = CapabilityTypeFactory(name="fire_full")
        cls.prop = PropertyFactory(name="flammable_full")
        cls.application = ApplicationFactory(
            name="BurnFull",
            capability=cls.capability,
            target_property=cls.prop,
        )

        cls.outcome_success = CheckOutcomeFactory(name="Success_full", success_level=1)
        cls.outcome_failure = CheckOutcomeFactory(name="Failure_full", success_level=-1)

        cls.template = ChallengeTemplateFactory(
            name="Barricade",
            severity_level=0,
        )
        ChallengeTemplatePropertyFactory(
            challenge_template=cls.template,
            property=cls.prop,
            value=5,
        )

        cls.success_consequence = ConsequenceFactory(
            outcome_tier=cls.outcome_success,
            label="Barricade destroyed",
        )
        cls.success_link = ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.success_consequence,
            resolution_type=ResolutionType.DESTROY,
        )
        cls.failure_consequence = ConsequenceFactory(
            outcome_tier=cls.outcome_failure,
            label="Barricade holds",
        )
        cls.failure_link = ChallengeTemplateConsequenceFactory(
            challenge_template=cls.template,
            consequence=cls.failure_consequence,
            resolution_type=ResolutionType.PERSONAL,
        )

        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Burn the barricade",
        )

        cls.source = _make_source(
            capability_name="fire_full",
            capability_id=cls.capability.id,
        )

    def _make_challenge(self) -> ChallengeInstance:
        """Create a fresh challenge instance for each test."""
        return ChallengeInstance.objects.create(
            template=self.template,
            location=self.location,
            target_object=self.location,
            is_active=True,
            is_revealed=True,
        )

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_successful_resolution_destroys_challenge(self, mock_check) -> None:
        """Successful resolution with DESTROY consequence deactivates challenge."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        result = resolve_challenge(self.character, challenge, self.approach, self.source)

        assert isinstance(result, ChallengeResolutionResult)
        assert result.consequence.label == "Barricade destroyed"
        assert result.challenge_deactivated is True
        assert result.resolution_type == ResolutionType.DESTROY

        challenge.refresh_from_db()
        assert challenge.is_active is False

        record = CharacterChallengeRecord.objects.get(
            character=self.character.sheet_data,
            challenge_instance=challenge,
        )
        assert record.outcome == self.outcome_success
        assert record.consequence == self.success_consequence

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_failed_resolution_personal(self, mock_check) -> None:
        """Failed resolution with PERSONAL consequence keeps challenge active."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_failure,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        result = resolve_challenge(self.character, challenge, self.approach, self.source)

        assert result.consequence.label == "Barricade holds"
        assert result.challenge_deactivated is False
        assert result.resolution_type == ResolutionType.PERSONAL

        challenge.refresh_from_db()
        assert challenge.is_active is True

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_display_consequences_include_all_tiers(self, mock_check) -> None:
        """Display payload includes consequences from all tiers."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        result = resolve_challenge(self.character, challenge, self.approach, self.source)

        labels = {d.label for d in result.display_consequences}
        assert "Barricade destroyed" in labels
        assert "Barricade holds" in labels

        selected = [d for d in result.display_consequences if d.is_selected]
        assert len(selected) == 1
        assert selected[0].label == "Barricade destroyed"

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_temporary_resolution_keeps_challenge_active(self, mock_check) -> None:
        """TEMPORARY resolution keeps challenge active (duration tracking is future work)."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        # Create a TEMPORARY consequence
        temp_outcome = CheckOutcomeFactory(name="Success_temp", success_level=1)
        temp_consequence = ConsequenceFactory(
            outcome_tier=temp_outcome,
            label="Temporarily bypassed",
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=self.template,
            consequence=temp_consequence,
            resolution_type=ResolutionType.TEMPORARY,
            resolution_duration_rounds=3,
        )

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=temp_outcome,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        result = resolve_challenge(self.character, challenge, self.approach, self.source)

        assert result.resolution_type == ResolutionType.TEMPORARY
        assert result.challenge_deactivated is False

        challenge.refresh_from_db()
        assert challenge.is_active is True

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_capability_source_value_adds_nothing_to_extra_modifiers(self, mock_check) -> None:
        """The source that opened the approach gates it and adds nothing to the roll (#5350)."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        # self.source.value == 10 (see _make_source's default) and none of it reaches the roll.
        resolve_challenge(self.character, challenge, self.approach, self.source, extra_modifiers=7)

        assert mock_check.call_args.kwargs["extra_modifiers"] == 7

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_a_cast_value_counts_through_the_authored_link(self, mock_check) -> None:
        """A technique's cast value is not standing, so the check's links weigh it (#5350)."""
        from world.checks.factories import CheckTypeCapabilityModifierFactory
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.approach.check_type, capability=self.capability, weight=2
        )
        source = _make_source(
            capability_name="fire_full", capability_id=self.capability.id, value=10
        )
        source.source_type = CapabilitySourceType.TECHNIQUE

        def cast(_character, _technique_id, _capability_id, roll):
            return roll(8, 1)

        with (
            patch("world.mechanics.technique_casts.cast_for_roll", side_effect=cast),
            patch("world.mechanics.challenge_resolution.capability_skill_terms", return_value=()),
        ):
            resolve_challenge(
                self.character, self._make_challenge(), self.approach, source, extra_modifiers=7
            )

        # 7 from the caller, 1 pull bonus, and the link: weight 2 times the cast's 8.
        assert mock_check.call_args.kwargs["extra_modifiers"] == 7 + 1 + 16

    @patch("actions.services.apply_resolution", return_value=[])
    @patch("actions.services.select_consequence_from_result")
    @patch("actions.services.perform_check")
    def test_resolve_challenge_delegates_to_action_template(
        self,
        mock_check: object,
        mock_select: object,
        mock_apply: object,  # noqa: ARG002
    ) -> None:
        """When approach has action_template, resolution uses the template pipeline."""
        from actions.factories import (
            ActionTemplateFactory,
            ConsequencePoolEntryFactory,
            ConsequencePoolFactory,
        )
        from world.checks.types import CheckResult, PendingResolution
        from world.mechanics.challenge_resolution import resolve_challenge

        check_result = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        cast(MagicMock, mock_check).return_value = check_result
        cast(MagicMock, mock_select).return_value = PendingResolution(
            check_result=check_result,
            selected_consequence=self.success_consequence,
        )

        pool = ConsequencePoolFactory(name="Template Pool")
        ConsequencePoolEntryFactory(pool=pool, consequence=self.success_consequence)
        template = ActionTemplateFactory(
            check_type=self.approach.check_type,
            consequence_pool=pool,
        )
        self.approach.action_template = template
        self.approach.save()

        try:
            challenge = self._make_challenge()
            result = resolve_challenge(self.character, challenge, self.approach, self.source)
            assert result.consequence is not None
            assert CharacterChallengeRecord.objects.filter(
                character=self.character.sheet_data,
                challenge_instance=challenge,
            ).exists()
        finally:
            self.approach.action_template = None
            self.approach.save()

    @patch("actions.services.apply_resolution", return_value=[])
    @patch("actions.services.select_consequence_from_result")
    @patch("actions.services.perform_check")
    def test_template_resolution_records_consequence_outcome(
        self,
        mock_check: object,
        mock_select: object,
        mock_apply: object,  # noqa: ARG002
    ) -> None:
        """The action-template challenge path persists a ConsequenceOutcome bound to the
        CharacterChallengeRecord, with the template's pool + the selected consequence."""
        from actions.factories import (
            ActionTemplateFactory,
            ConsequencePoolEntryFactory,
            ConsequencePoolFactory,
        )
        from world.character_sheets.factories import CharacterSheetFactory
        from world.checks.outcome_models import ConsequenceOutcome
        from world.checks.types import CheckResult, PendingResolution
        from world.mechanics.challenge_resolution import resolve_challenge

        # The challenge character needs a CharacterSheet for the outcome FK.
        sheet = CharacterSheetFactory()
        character = sheet.character

        check_result = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )
        cast(MagicMock, mock_check).return_value = check_result
        cast(MagicMock, mock_select).return_value = PendingResolution(
            check_result=check_result,
            selected_consequence=self.success_consequence,
        )

        pool = ConsequencePoolFactory(name="Recording Template Pool")
        ConsequencePoolEntryFactory(pool=pool, consequence=self.success_consequence)
        template = ActionTemplateFactory(
            check_type=self.approach.check_type,
            consequence_pool=pool,
        )
        self.approach.action_template = template
        self.approach.save()

        try:
            challenge = self._make_challenge()
            resolve_challenge(character, challenge, self.approach, self.source)

            record = CharacterChallengeRecord.objects.get(
                character=character.sheet_data,
                challenge_instance=challenge,
            )
            outcomes = list(ConsequenceOutcome.objects.filter(challenge_record=record))
            assert len(outcomes) == 1, "Exactly one ConsequenceOutcome should be recorded"
            outcome = outcomes[0]
            assert outcome.challenge_record_id == record.pk
            assert outcome.combat_interaction_id is None
            assert outcome.pool_id == pool.pk
            assert outcome.selected_consequence_id == self.success_consequence.pk
            assert outcome.check_type_id == self.approach.check_type_id
        finally:
            self.approach.action_template = None
            self.approach.save()

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_plain_resolution_records_consequence_outcome(self, mock_check) -> None:
        """Standard (non-template) resolve_challenge persists a ConsequenceOutcome, pool=None."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.checks.outcome_models import ConsequenceOutcome
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        sheet = CharacterSheetFactory()
        character = sheet.character

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=self.outcome_success,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        before = ConsequenceOutcome.objects.count()
        challenge = self._make_challenge()
        resolve_challenge(character, challenge, self.approach, self.source)

        self.assertEqual(ConsequenceOutcome.objects.count(), before + 1)
        outcome = ConsequenceOutcome.objects.latest("created_at")
        self.assertIsNone(outcome.pool)
        self.assertEqual(outcome.check_type, self.approach.check_type)
        self.assertIsNotNone(outcome.challenge_record_id)
        self.assertIsNone(outcome.combat_interaction_id)
        # No scene here, so no feed row: the stored roll still keeps its result (#5373).
        self.assertEqual(outcome.outcome, self.outcome_success)

    @patch("world.mechanics.challenge_resolution.perform_check")
    def test_approach_consequence_override_in_full_flow(self, mock_check) -> None:
        """Approach consequence override works through full resolution."""
        from world.checks.types import CheckResult
        from world.mechanics.challenge_resolution import resolve_challenge

        approach_outcome = CheckOutcomeFactory(name="Success_approach", success_level=1)

        # Template-level consequence
        template_consequence = ConsequenceFactory(
            outcome_tier=approach_outcome,
            label="Template version",
        )
        ChallengeTemplateConsequenceFactory(
            challenge_template=self.template,
            consequence=template_consequence,
            resolution_type=ResolutionType.DESTROY,
        )

        # Approach-level override
        override_consequence = ConsequenceFactory(
            outcome_tier=approach_outcome,
            label="Approach override version",
            weight=1,
        )
        ApproachConsequenceFactory(
            approach=self.approach,
            consequence=override_consequence,
        )

        mock_check.return_value = CheckResult(
            check_type=self.approach.check_type,
            outcome=approach_outcome,
            chart=None,
            roller_rank=None,
            target_rank=None,
            rank_difference=0,
            trait_points=0,
            aspect_bonus=0,
            total_points=0,
        )

        challenge = self._make_challenge()
        result = resolve_challenge(self.character, challenge, self.approach, self.source)

        # Approach override was selected
        assert result.consequence.label == "Approach override version"
        # No effects applied (approach consequences don't carry effects)
        assert result.applied_effects == []
        # Record created with saved consequence
        record = CharacterChallengeRecord.objects.get(
            character=self.character.sheet_data,
            challenge_instance=challenge,
        )
        assert record.consequence == override_consequence
        assert record.outcome == approach_outcome


class InstantiateChallengeTests(TestCase):
    def test_mints_active_revealed_instance(self):
        from evennia_extensions.factories import ObjectDBFactory

        template = ChallengeTemplateFactory()
        room = ObjectDBFactory()

        instance = instantiate_challenge(template, location=room, target_object=room)

        self.assertIsInstance(instance, ChallengeInstance)
        self.assertEqual(instance.template_id, template.pk)
        self.assertEqual(instance.location_id, room.pk)
        self.assertEqual(instance.target_object_id, room.pk)
        self.assertTrue(instance.is_active)
        self.assertTrue(instance.is_revealed)

    def test_two_calls_mint_two_independent_instances(self):
        from evennia_extensions.factories import ObjectDBFactory

        template = ChallengeTemplateFactory()
        room = ObjectDBFactory()

        first = instantiate_challenge(template, location=room, target_object=room)
        second = instantiate_challenge(template, location=room, target_object=room)

        self.assertNotEqual(first.pk, second.pk)

    def test_discoverable_template_mints_unrevealed(self):
        """is_revealed follows the authored discovery_type (#2865).

        It used to be hardcoded True, which silently defeated DISCOVERABLE on
        every template minted through this path.
        """
        from evennia_extensions.factories import ObjectDBFactory
        from world.mechanics.constants import DiscoveryType

        template = ChallengeTemplateFactory(discovery_type=DiscoveryType.DISCOVERABLE)
        room = ObjectDBFactory()

        instance = instantiate_challenge(template, location=room, target_object=room)

        self.assertFalse(instance.is_revealed)


class EffectiveSeverityTests(TestCase):
    """A GM's per-instance band shift is what resolution rolls against (#2865)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory(character__db_key="AdjustedChar").character
        cls.location = ObjectDBFactory(db_key="AdjustedRoom")
        cls.capability = CapabilityTypeFactory(name="pry_adjusted")
        cls.prop = PropertyFactory(name="barred_adjusted")
        cls.application = ApplicationFactory(
            name="PryAdjusted",
            capability=cls.capability,
            target_property=cls.prop,
        )
        ensure_level_ladder()
        cls.template = ChallengeTemplateFactory(
            name="Adjusted Gate",
            severity_level=2,
        )
        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Pry it open",
        )
        cls.source = _make_source(
            capability_name="pry_adjusted",
            capability_id=cls.capability.id,
        )

    def _instance(self, **overrides) -> ChallengeInstance:
        return ChallengeInstance.objects.create(
            template=self.template,
            location=self.location,
            target_object=self.location,
            **overrides,
        )

    def test_effective_severity_defaults_to_the_authored_value(self) -> None:
        instance = self._instance()

        assert instance.severity_adjustment_tenths == 0
        assert instance.effective_severity == 26  # level 2's baseline

    def test_effective_severity_folds_in_a_setback(self) -> None:
        instance = self._instance(
            severity_adjustment_tenths=DIFFICULTY_BAND_SHIFT_TENTHS,
            adjustment_reason="braced from the far side",
        )

        # 26 plus three levels' width (30 tenths of 8 is 24): level 5's baseline
        assert instance.effective_severity == 50

    def test_resolution_rolls_against_the_adjusted_difficulty(self) -> None:
        """resolve_challenge reads effective_severity, not the template's severity level."""
        from world.checks.test_helpers import force_check_outcome
        from world.mechanics.challenge_resolution import resolve_challenge

        instance = self._instance(
            severity_adjustment_tenths=DIFFICULTY_BAND_SHIFT_TENTHS,
            adjustment_reason="braced from the far side",
        )

        # The real roll with its outcome forced: the capture records the difficulty it was
        # rolled against, and the result carries the outcome back.
        outcome = CheckOutcomeFactory(name="AdjOutcome")
        with force_check_outcome(outcome) as roll:
            resolution = resolve_challenge(self.character, instance, self.approach, self.source)

        assert roll.target_difficulty == 50
        assert resolution.check_result.outcome == outcome

    def test_adjustment_without_a_reason_is_rejected_by_the_database(self) -> None:
        with self.assertRaises(IntegrityError):
            self._instance(severity_adjustment_tenths=DIFFICULTY_BAND_SHIFT_TENTHS)

    def test_arbitrary_offset_is_rejected_by_the_database(self) -> None:
        """Exactly one band either way -- never a freehand number."""
        with self.assertRaises(IntegrityError):
            self._instance(
                severity_adjustment_tenths=DIFFICULTY_BAND_SHIFT_TENTHS + 1,
                adjustment_reason="a little bit harder",
            )


class TechniqueSkillTermTests(TestCase):
    """A challenge met with a technique adds that technique's skill to the roll (#4450)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.magic.factories import CharacterAnimaFactory, TechniqueFactory
        from world.skills.factories import SkillFactory

        cls.character = CharacterSheetFactory(character__db_key="SkillTermChar").character
        cls.location = ObjectDBFactory(db_key="SkillTermRoom")
        cls.capability = CapabilityTypeFactory(name="fire_skill_term")
        cls.application = ApplicationFactory(
            name="BurnSkillTerm",
            capability=cls.capability,
            target_property=PropertyFactory(name="flammable_skill_term"),
        )
        cls.outcome = CheckOutcomeFactory(name="Success_skill_term", success_level=1)
        cls.template = ChallengeTemplateFactory(name="Thornwall", severity_level=0)
        cls.approach = ChallengeApproachFactory(
            challenge_template=cls.template,
            application=cls.application,
            display_name="Burn the thornwall",
        )
        cls.skill = SkillFactory()
        cls.technique = TechniqueFactory(skill=cls.skill)
        # A technique source's roll is a cast of it and pays its anima (#5503).
        CharacterAnimaFactory(character=cls.character.sheet_data, current=50, maximum=50)

    def _challenge(self) -> ChallengeInstance:
        return ChallengeInstance.objects.create(
            template=self.template,
            location=self.location,
            target_object=self.location,
            is_active=True,
            is_revealed=True,
        )

    def _source(self, source_type: CapabilitySourceType, source_id: int) -> CapabilitySource:
        return CapabilitySource(
            capability_name=self.capability.name,
            capability_id=self.capability.id,
            value=10,
            source_type=source_type,
            source_name="Source",
            source_id=source_id,
        )

    def _expected(self) -> tuple:
        from decimal import Decimal

        from world.checks.types import ExtraTraitTerm

        return (ExtraTraitTerm(trait=self.skill, weight=Decimal("1.00")),)

    def _resolve(self, source: CapabilitySource):
        """Resolve and return (terms the roll carried, terms the recorded breakdown used).

        The breakdown is gathered once, before the roll, and is the one stored (#4629).
        """
        from world.checks import services as check_services
        from world.checks.test_helpers import force_check_outcome
        from world.mechanics.challenge_resolution import resolve_challenge

        real_collect = check_services.collect_check_modifiers
        with (
            force_check_outcome(self.outcome) as capture,
            patch(
                "world.mechanics.challenge_resolution.collect_check_modifiers",
                side_effect=real_collect,
            ) as collect,
        ):
            resolve_challenge(self.character, self._challenge(), self.approach, source)
        recorded = collect.call_args_list[-1].kwargs.get("extra_traits")
        return capture.extra_traits, recorded

    def test_a_technique_source_adds_the_technique_skill(self) -> None:
        rolled, recorded = self._resolve(
            self._source(CapabilitySourceType.TECHNIQUE, self.technique.pk)
        )

        self.assertEqual(rolled, self._expected())
        self.assertEqual(tuple(recorded), self._expected())

    def test_a_trait_source_adds_nothing(self) -> None:
        rolled, recorded = self._resolve(
            self._source(CapabilitySourceType.TRAIT, self.technique.pk)
        )

        self.assertEqual(rolled, ())
        self.assertEqual(tuple(recorded), ())

    def _previewed_terms(self, source: CapabilitySource) -> tuple:
        """The skill terms the card was described with when the approach was offered."""
        from world.mechanics.services import get_available_actions
        from world.mechanics.tests.test_action_generation import fake_check_card

        self.template.properties.add(self.application.target_property)
        self._challenge()
        with patch(
            "world.mechanics.services.describe_check", return_value=fake_check_card(0)
        ) as describe:
            actions = get_available_actions(
                self.character, self.location, capability_sources=[source], with_cards=True
            )
        self.assertEqual(len(actions), 1)
        describe.assert_called_once()
        return tuple(describe.call_args.kwargs["extra_traits"])

    def test_the_difficulty_preview_carries_the_terms_the_roll_does(self) -> None:
        source = self._source(CapabilitySourceType.TECHNIQUE, self.technique.pk)

        previewed = self._previewed_terms(source)
        rolled, _ = self._resolve(source)

        self.assertEqual(previewed, rolled)
        self.assertEqual(rolled, self._expected())

    def test_the_difficulty_preview_of_a_trait_source_carries_nothing(self) -> None:
        source = self._source(CapabilitySourceType.TRAIT, self.technique.pk)

        self.assertEqual(self._previewed_terms(source), ())

    def test_the_action_template_path_adds_the_technique_skill(self) -> None:
        from actions.factories import ActionTemplateFactory
        from world.checks.test_helpers import force_check_outcome
        from world.mechanics.challenge_resolution import resolve_challenge

        self.approach.action_template = ActionTemplateFactory(check_type=self.approach.check_type)
        self.approach.save()
        try:
            with force_check_outcome(self.outcome) as capture:
                resolve_challenge(
                    self.character,
                    self._challenge(),
                    self.approach,
                    self._source(CapabilitySourceType.TECHNIQUE, self.technique.pk),
                )
        finally:
            self.approach.action_template = None
            self.approach.save()

        self.assertEqual(capture.extra_traits, self._expected())
