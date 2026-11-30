from django.core.exceptions import ValidationError
from django.test import TestCase

from actions.constants import ActionTargetType
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    TechniqueRemovedConditionFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.targeting import (
    InvalidCastTarget,
    cast_requires_consent,
    derive_target_relationship,
    resolve_targets,
    technique_alters_behavior,
    validate_cast_target,
)
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import (
    AerialPropertyFactory,
    ObjectPropertyFactory,
    PrerequisiteFactory,
)
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory


class TechniqueTargetTypeTests(TestCase):
    def test_defaults_to_single(self):
        tech = TechniqueFactory()
        self.assertEqual(tech.target_type, ActionTargetType.SINGLE)

    def test_target_type_authorable(self):
        tech = TechniqueFactory(target_type=ActionTargetType.AREA)
        self.assertEqual(tech.target_type, ActionTargetType.AREA)


class ConditionCategoryAltersBehaviorTests(TestCase):
    def test_alters_behavior_defaults_false(self):
        cat = ConditionCategoryFactory()
        self.assertFalse(cat.alters_behavior)


class DeriveTargetRelationshipTests(TestCase):
    """Tests for derive_target_relationship."""

    def test_hostile_technique_returns_enemy(self):
        """A technique with a damage profile (is_technique_hostile=True) → ENEMY."""
        # damage_profile=True seeds a DamageProfile with base_damage>0 from the
        # effect type's base_power, which is what makes this hostile — hostility
        # is never read off base_power itself (ADR-0281).
        tech = TechniqueFactory(damage_profile=True)
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.ENEMY)

    def test_ally_condition_application_returns_ally(self):
        """A non-hostile technique with an ALLY condition application → ALLY."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.ALLY,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.ALLY)

    def test_self_only_technique_returns_self(self):
        """A non-hostile technique with only SELF conditions → SELF."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.SELF,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.SELF)

    def test_no_conditions_returns_self(self):
        """A non-hostile technique with no condition applications → SELF."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.SELF)

    def test_enemy_condition_alone_makes_hostile(self):
        """A technique with only ENEMY condition_applications (no damage) is hostile."""
        # is_technique_hostile also checks ENEMY condition_applications
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.ENEMY,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.ENEMY)

    def test_ally_removed_condition_returns_ally(self):
        """A non-hostile dispel technique cleansing an ALLY debuff → ALLY (#1585)."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueRemovedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.ALLY,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.ALLY)

    def test_enemy_removed_condition_makes_hostile(self):
        """A dispel technique stripping an ENEMY buff is hostile → ENEMY (#1585)."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueRemovedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.ENEMY,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.ENEMY)

    def test_self_removed_condition_returns_self(self):
        """A self-cleanse dispel technique → SELF (#1585)."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueRemovedConditionFactory(
            technique=tech,
            target_kind=ConditionTargetKind.SELF,
        )
        self.assertEqual(derive_target_relationship(tech), ConditionTargetKind.SELF)


class TechniqueAltersBehaviorTests(TestCase):
    """Tests for technique_alters_behavior."""

    def test_behavior_category_condition_returns_true(self):
        """A technique applying a condition in a behavior-altering category → True."""
        behavior_cat = ConditionCategoryFactory(alters_behavior=True)
        condition = ConditionTemplateFactory(category=behavior_cat)
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, condition=condition)
        self.assertTrue(technique_alters_behavior(tech))

    def test_stat_category_condition_returns_false(self):
        """A technique applying a condition in a normal (stat) category → False."""
        stat_cat = ConditionCategoryFactory(alters_behavior=False)
        condition = ConditionTemplateFactory(category=stat_cat)
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, condition=condition)
        self.assertFalse(technique_alters_behavior(tech))

    def test_no_conditions_returns_false(self):
        """A technique with no applied conditions → False."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        self.assertFalse(technique_alters_behavior(tech))


class CastRequiresConsentTests(TestCase):
    """Tests for cast_requires_consent."""

    def test_behavior_altering_technique_requires_consent(self):
        """A technique with a behavior-altering condition → requires consent."""
        behavior_cat = ConditionCategoryFactory(alters_behavior=True)
        condition = ConditionTemplateFactory(category=behavior_cat)
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, condition=condition)
        self.assertTrue(cast_requires_consent(tech))

    def test_non_behavior_altering_technique_no_consent(self):
        """A technique without behavior-altering conditions → no consent required."""
        stat_cat = ConditionCategoryFactory(alters_behavior=False)
        condition = ConditionTemplateFactory(category=stat_cat)
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, condition=condition)
        self.assertFalse(cast_requires_consent(tech))


class ValidateCastTargetTests(TestCase):
    """Tests for validate_cast_target and InvalidCastTarget."""

    def test_invalid_cast_target_is_validation_error_subclass(self):
        """InvalidCastTarget must subclass django.core.exceptions.ValidationError."""
        self.assertTrue(issubclass(InvalidCastTarget, ValidationError))

    # --- SELF relationship (technique returns SELF from derive_target_relationship) ---

    def test_self_relationship_technique_at_other_raises(self):
        """A SELF-relationship technique cast at another persona → InvalidCastTarget."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.SELF)
        initiator = PersonaFactory()
        other = PersonaFactory()  # different character_sheet
        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(
                technique=tech, initiator_persona=initiator, target_personas=[other]
            )

    def test_self_relationship_technique_at_initiator_ok(self):
        """A SELF-relationship technique with [initiator] as target → no raise."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.SELF)
        initiator = PersonaFactory()
        validate_cast_target(
            technique=tech, initiator_persona=initiator, target_personas=[initiator]
        )

    def test_self_relationship_technique_empty_targets_ok(self):
        """A SELF-relationship technique with empty target list → no raise."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.SELF)
        initiator = PersonaFactory()
        validate_cast_target(technique=tech, initiator_persona=initiator, target_personas=[])

    # --- ENEMY relationship (hostile technique) ---

    def test_hostile_technique_at_self_raises(self):
        """A hostile (ENEMY-relationship) technique cast at the initiator → InvalidCastTarget."""
        tech = TechniqueFactory()  # default base_power=10 → hostile → ENEMY
        initiator = PersonaFactory()
        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(
                technique=tech, initiator_persona=initiator, target_personas=[initiator]
            )

    def test_hostile_technique_at_other_ok(self):
        """A hostile technique cast at a different persona → no raise."""
        tech = TechniqueFactory()
        initiator = PersonaFactory()
        other = PersonaFactory()
        validate_cast_target(technique=tech, initiator_persona=initiator, target_personas=[other])

    # --- ALLY relationship ---

    def test_ally_buff_at_other_ok(self):
        """A non-hostile ALLY-relationship technique cast at another persona → no raise."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.ALLY)
        initiator = PersonaFactory()
        other = PersonaFactory()
        validate_cast_target(technique=tech, initiator_persona=initiator, target_personas=[other])

    def test_ally_buff_at_self_ok(self):
        """An ALLY-relationship technique cast at the initiator is allowed (self is fine)."""
        tech = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.ALLY)
        initiator = PersonaFactory()
        validate_cast_target(
            technique=tech, initiator_persona=initiator, target_personas=[initiator]
        )

    # --- SINGLE cardinality (target_type) ---

    def test_single_target_type_two_targets_raises(self):
        """A SINGLE-cardinality technique with two targets → InvalidCastTarget."""
        tech = TechniqueFactory()  # default target_type=SINGLE
        self.assertEqual(tech.target_type, ActionTargetType.SINGLE)
        initiator = PersonaFactory()
        other1 = PersonaFactory()
        other2 = PersonaFactory()
        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(
                technique=tech,
                initiator_persona=initiator,
                target_personas=[other1, other2],
            )

    def test_single_target_type_one_target_ok(self):
        """A SINGLE-cardinality technique with exactly one target → no raise (the target
        constraint)."""
        tech = TechniqueFactory()
        initiator = PersonaFactory()
        other = PersonaFactory()
        validate_cast_target(technique=tech, initiator_persona=initiator, target_personas=[other])

    # --- SELF cardinality (target_type == SELF) ---

    def test_self_target_type_at_other_raises(self):
        """target_type=SELF with a non-initiator target → InvalidCastTarget."""
        tech = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.SELF,
        )
        initiator = PersonaFactory()
        other = PersonaFactory()
        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(
                technique=tech, initiator_persona=initiator, target_personas=[other]
            )

    def test_self_target_type_empty_ok(self):
        """target_type=SELF with empty target list → no raise."""
        tech = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.SELF,
        )
        initiator = PersonaFactory()
        validate_cast_target(technique=tech, initiator_persona=initiator, target_personas=[])

    def test_self_target_type_with_initiator_ok(self):
        """target_type=SELF with [initiator] → no raise."""
        tech = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.SELF,
        )
        initiator = PersonaFactory()
        validate_cast_target(
            technique=tech, initiator_persona=initiator, target_personas=[initiator]
        )


class ResolveTargetsTests(TestCase):
    """Tests for resolve_targets."""

    def _make_ally_technique(self, **kwargs):
        """Non-hostile ALLY-relationship technique."""
        tech = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(), damage_profile=False, **kwargs
        )
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.ALLY)
        return tech

    def _make_self_technique(self, **kwargs):
        """Non-hostile SELF-relationship technique."""
        tech = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(), damage_profile=False, **kwargs
        )
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.SELF)
        return tech

    def _add_persona_to_scene(self, scene, persona):
        """Create an Interaction linking persona to scene so _collect_scene_personas sees them."""
        InteractionFactory(scene=scene, persona=persona)

    # --- SELF target_type ---

    def test_self_type_returns_initiator(self):
        """target_type=SELF → [initiator_persona] regardless of supplied_personas."""
        tech = self._make_self_technique(target_type=ActionTargetType.SELF)
        initiator = PersonaFactory()
        scene = SceneFactory()
        other = PersonaFactory()
        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[other],
        )
        self.assertEqual(result, [initiator])

    # --- SINGLE target_type ---

    def test_single_type_returns_first_supplied(self):
        """target_type=SINGLE → supplied_personas[:1]."""
        tech = self._make_ally_technique(target_type=ActionTargetType.SINGLE)
        initiator = PersonaFactory()
        scene = SceneFactory()
        target1 = PersonaFactory()
        target2 = PersonaFactory()
        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[target1, target2],
        )
        self.assertEqual(result, [target1])

    def test_single_type_empty_supplied_returns_empty(self):
        """target_type=SINGLE with no supplied → empty list."""
        tech = self._make_ally_technique(target_type=ActionTargetType.SINGLE)
        initiator = PersonaFactory()
        scene = SceneFactory()
        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        self.assertEqual(result, [])

    # --- AREA target_type ---

    def test_area_ally_technique_returns_all_others_in_scene(self):
        """AREA + ALLY relationship → all personas in scene except the initiator."""
        tech = self._make_ally_technique(target_type=ActionTargetType.AREA)
        initiator = PersonaFactory()
        ally1 = PersonaFactory()
        ally2 = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, ally1)
        self._add_persona_to_scene(scene, ally2)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        result_ids = {p.pk for p in result}
        self.assertNotIn(initiator.pk, result_ids)
        self.assertIn(ally1.pk, result_ids)
        self.assertIn(ally2.pk, result_ids)

    def test_area_enemy_technique_excludes_initiator(self):
        """AREA + ENEMY relationship → all scene personas excluding the initiator."""
        # Explicitly mark as ENEMY by adding an ENEMY condition application.
        tech = TechniqueFactory(
            target_type=ActionTargetType.AREA,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
        )
        TechniqueAppliedConditionFactory(technique=tech, target_kind=ConditionTargetKind.ENEMY)
        initiator = PersonaFactory()
        enemy1 = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, enemy1)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        result_ids = {p.pk for p in result}
        self.assertNotIn(initiator.pk, result_ids)
        self.assertIn(enemy1.pk, result_ids)

    def test_area_self_relationship_returns_only_initiator(self):
        """AREA + SELF relationship → [initiator] only."""
        tech = self._make_self_technique(target_type=ActionTargetType.AREA)
        initiator = PersonaFactory()
        other = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, other)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        result_sheet_ids = {p.character_sheet_id for p in result}
        self.assertEqual(len(result), 1)
        self.assertIn(initiator.character_sheet_id, result_sheet_ids)

    def test_area_self_relationship_initiator_no_interaction(self):
        """AREA + SELF returns [initiator] even if initiator has no Interaction in scene."""
        tech = self._make_self_technique(target_type=ActionTargetType.AREA)
        initiator = PersonaFactory()
        other = PersonaFactory()
        scene = SceneFactory()
        # Only add other to scene, NOT initiator.
        self._add_persona_to_scene(scene, other)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        # Should return initiator even though they have no Interaction in scene.
        result_sheet_ids = {p.character_sheet_id for p in result}
        self.assertEqual(len(result), 1)
        self.assertIn(initiator.character_sheet_id, result_sheet_ids)

    def test_area_only_counts_personas_present_in_scene(self):
        """AREA does not include personas that never posted in the scene."""
        tech = self._make_ally_technique(target_type=ActionTargetType.AREA)
        initiator = PersonaFactory()
        in_scene = PersonaFactory()
        not_in_scene = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, in_scene)
        # not_in_scene is never added

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[],
        )
        result_ids = {p.pk for p in result}
        self.assertIn(in_scene.pk, result_ids)
        self.assertNotIn(not_in_scene.pk, result_ids)

    # --- FILTERED_GROUP target_type ---

    def test_filtered_group_intersects_supplied_with_area_eligible(self):
        """FILTERED_GROUP → only supplied_personas that are in the scene's eligible set."""
        tech = self._make_ally_technique(target_type=ActionTargetType.FILTERED_GROUP)
        initiator = PersonaFactory()
        in_scene = PersonaFactory()
        not_in_scene = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, in_scene)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[in_scene, not_in_scene],
        )
        result_ids = {p.pk for p in result}
        self.assertIn(in_scene.pk, result_ids)
        self.assertNotIn(not_in_scene.pk, result_ids)

    def test_filtered_group_respects_relationship_exclusion(self):
        """FILTERED_GROUP with ENEMY relationship excludes the initiator even if supplied."""
        tech = TechniqueFactory(target_type=ActionTargetType.FILTERED_GROUP)
        initiator = PersonaFactory()
        enemy = PersonaFactory()
        scene = SceneFactory()
        self._add_persona_to_scene(scene, initiator)
        self._add_persona_to_scene(scene, enemy)

        result = resolve_targets(
            technique=tech,
            initiator_persona=initiator,
            scene=scene,
            supplied_personas=[initiator, enemy],
        )
        result_ids = {p.pk for p in result}
        self.assertNotIn(initiator.pk, result_ids)
        self.assertIn(enemy.pk, result_ids)


class TargetPrerequisitesEnforcementTest(TestCase):
    """Tests for Technique.target_prerequisites enforcement (#1793)."""

    def _aerial_prerequisite(self):
        return PrerequisiteFactory(
            property=AerialPropertyFactory(),
            property_holder=PropertyHolder.TARGET,
            minimum_value=1,
        )

    def test_single_target_missing_prerequisite_raises(self) -> None:
        # damage_profile=True (default) makes this ENEMY-relationship, target_type=SINGLE.
        technique = TechniqueFactory(target_type=ActionTargetType.SINGLE)
        technique.target_prerequisites.add(self._aerial_prerequisite())
        caster = PersonaFactory()
        target = PersonaFactory()

        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(
                technique=technique, initiator_persona=caster, target_personas=[target]
            )

    def test_single_target_meeting_prerequisite_passes(self) -> None:
        technique = TechniqueFactory(target_type=ActionTargetType.SINGLE)
        prereq = self._aerial_prerequisite()
        technique.target_prerequisites.add(prereq)
        caster = PersonaFactory()
        target = PersonaFactory()
        ObjectPropertyFactory(object=target.character_sheet.character, property=prereq.property)

        validate_cast_target(
            technique=technique, initiator_persona=caster, target_personas=[target]
        )  # does not raise

    def test_area_cast_silently_filters_non_matching_targets(self) -> None:
        """AREA + ALLY relationship (via _make_ally_technique's fixture shape)."""
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.AREA,
        )
        TechniqueAppliedConditionFactory(technique=technique, target_kind=ConditionTargetKind.ALLY)
        prereq = self._aerial_prerequisite()
        technique.target_prerequisites.add(prereq)
        scene = SceneFactory()
        caster_persona = PersonaFactory()
        flying_persona = PersonaFactory()
        grounded_persona = PersonaFactory()
        for persona in (caster_persona, flying_persona, grounded_persona):
            InteractionFactory(scene=scene, persona=persona)
        ObjectPropertyFactory(
            object=flying_persona.character_sheet.character, property=prereq.property
        )

        result = resolve_targets(
            technique=technique,
            initiator_persona=caster_persona,
            scene=scene,
            supplied_personas=[],
        )
        result_ids = {p.pk for p in result}

        self.assertIn(flying_persona.pk, result_ids)
        self.assertNotIn(grounded_persona.pk, result_ids)

    def test_filtered_group_cast_silently_filters_non_matching_targets(self) -> None:
        """FILTERED_GROUP + ALLY relationship silently filters non-matching supplied targets.

        Mirrors test_area_cast_silently_filters_non_matching_targets above, but supplies
        the candidate personas explicitly via supplied_personas rather than relying on
        scene-wide AREA expansion (mirroring
        test_filtered_group_intersects_supplied_with_area_eligible).
        """
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.FILTERED_GROUP,
        )
        TechniqueAppliedConditionFactory(technique=technique, target_kind=ConditionTargetKind.ALLY)
        prereq = self._aerial_prerequisite()
        technique.target_prerequisites.add(prereq)
        scene = SceneFactory()
        caster_persona = PersonaFactory()
        flying_persona = PersonaFactory()
        grounded_persona = PersonaFactory()
        for persona in (caster_persona, flying_persona, grounded_persona):
            InteractionFactory(scene=scene, persona=persona)
        ObjectPropertyFactory(
            object=flying_persona.character_sheet.character, property=prereq.property
        )

        result = resolve_targets(
            technique=technique,
            initiator_persona=caster_persona,
            scene=scene,
            supplied_personas=[flying_persona, grounded_persona],
        )
        result_ids = {p.pk for p in result}

        self.assertIn(flying_persona.pk, result_ids)
        self.assertNotIn(grounded_persona.pk, result_ids)

    def test_self_target_missing_prerequisite_raises(self) -> None:
        """target_type=SELF: a failing target_prerequisites row raises against the caster
        themselves, even though target_personas=[] — matching the real call site's
        convention (world/scenes/cast_services.py) of never supplying a target for SELF."""
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.SELF,
        )
        technique.target_prerequisites.add(self._aerial_prerequisite())
        caster = PersonaFactory()

        with self.assertRaises(InvalidCastTarget):
            validate_cast_target(technique=technique, initiator_persona=caster, target_personas=[])

    def test_self_target_meeting_prerequisite_passes(self) -> None:
        """target_type=SELF: a met target_prerequisites row against the caster does not raise."""
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.SELF,
        )
        prereq = self._aerial_prerequisite()
        technique.target_prerequisites.add(prereq)
        caster = PersonaFactory()
        ObjectPropertyFactory(object=caster.character_sheet.character, property=prereq.property)

        validate_cast_target(
            technique=technique, initiator_persona=caster, target_personas=[]
        )  # does not raise

    def test_no_target_prerequisites_is_complete_noop(self) -> None:
        """A technique with zero target_prerequisites rows never raises through
        validate_cast_target, regardless of target — an explicit assertion rather than
        relying only on the rest of the suite passing unchanged."""
        technique = TechniqueFactory(target_type=ActionTargetType.SINGLE)
        self.assertEqual(technique.target_prerequisites.count(), 0)
        caster = PersonaFactory()
        target = PersonaFactory()

        validate_cast_target(
            technique=technique, initiator_persona=caster, target_personas=[target]
        )  # does not raise


class FilteredGroupTargetPrerequisitesPreFlightTest(TestCase):
    """validate_cast_target must not pre-flight-block a FILTERED_GROUP cast (#1793).

    Third-pass review finding: nothing in the code actually prevents a client from
    sending ``target_persona`` (which `request_technique_cast` forwards into
    ``validate_cast_target``'s ``target_personas``) alongside a FILTERED_GROUP request
    — the "omit target_persona for AoE" rule is only a serializer-comment convention,
    not enforced. Before this fix, ``_check_target_prerequisites`` had no early-out for
    AREA/FILTERED_GROUP and fell through into the unconditional per-persona raise loop,
    so one arbitrary supplied persona failing the prerequisite would hard-block the
    whole cast — the exact bug class already fixed on the combat side
    (``CombatAoETargetPrerequisitesPreFlightTest``). This test mirrors that test in
    spirit: prove the pre-flight guard can't be tricked into wrongly blocking an
    AoE-shaped cast. The real per-target filtering happens in ``resolve_targets``
    (already correct, Task 5) — never in this pre-flight check.
    """

    def test_filtered_group_does_not_raise_when_supplied_persona_lacks_property(self) -> None:
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            target_type=ActionTargetType.FILTERED_GROUP,
        )
        TechniqueAppliedConditionFactory(technique=technique, target_kind=ConditionTargetKind.ALLY)
        prereq = PrerequisiteFactory(
            property=AerialPropertyFactory(),
            property_holder=PropertyHolder.TARGET,
            minimum_value=1,
        )
        technique.target_prerequisites.add(prereq)
        caster = PersonaFactory()
        # Improperly (but not-prevented) supplied alongside a FILTERED_GROUP cast;
        # lacks the required property.
        grounded_persona = PersonaFactory()

        validate_cast_target(
            technique=technique,
            initiator_persona=caster,
            target_personas=[grounded_persona],
        )  # must NOT raise
