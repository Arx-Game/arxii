"""Journeys for a condition whose own bonus or penalty has a size (#6100).

Before this, a condition no technique sized changed a roll by a typed number of points, which
is half a rank for a level 1 character and nothing for a level 15 one. Now staff give the
condition's own check modifier a size, a share of one rank, and it counts at the level of
whatever laid it: the cast, else whoever caused it, else the scene (ruled 2026-12-30). The
bearer's own level is never read.

The ladder is ``seed_doubling_ladder``: level N is 10, 30, 70, 150, 310, 630 points, so each rank
is twice as wide as the one below and a wrong level always gives a wrong number. A Large bonus at
level N is half of the step up to N + 1, a Large penalty half of the step down to N - 1:

======  ===========  =============
level   Large bonus  Large penalty
======  ===========  =============
2       20           10
3       40           20
4       80           40
5       160          80
======  ===========  =============
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB

from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import held_item
from integration_tests.test_wearing_magical_gear_journeys import wearable
from world.checks.constants import EffectTarget, EffectType, ModifierSize
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeTraitFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.models import ConsequenceEffect
from world.checks.services import perform_check_with_modifiers
from world.checks.test_helpers import (
    force_check_outcome,
    force_every_check_outcome,
    make_check_result,
    seed_doubling_ladder,
)
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import TargetingMode
from world.combat.factories import ThreatPoolEntryFactory, ThreatPoolFactory
from world.combat.services import resolve_round
from world.combat.test_helpers import make_fight
from world.conditions.factories import ConditionCheckModifierFactory, ConditionTemplateFactory
from world.conditions.intoxication_content import ensure_intoxication_content
from world.conditions.models import ConditionCheckModifier, ConditionInstance, ConditionTemplate
from world.items.constants import BodyRegion
from world.items.factories import ItemWornConditionFactory, QualityTierFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import CastOutcomeLevelShift, CastPowerLevel, Technique
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneCheckModifier
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.game_content.social import SocialContent
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome

#: The typed number on every row here. Its sign counts; its size in points must never show up.
TYPED = 4


class ConditionSizeCase(JourneyCase):
    """Corin, level 1, whose Nerve check is read before and after a condition lands on him."""

    def setUp(self) -> None:
        super().setUp()
        self.seed_checks()
        seed_doubling_ladder()
        self.hall = self.make_room("The Watch Hall")
        self.nerve_check = CheckTypeFactory(name="Nerve")
        CheckTypeTraitFactory(check_type=self.nerve_check, trait=StatTraitFactory(), weight=1)
        self.corin = self.player("Corin", level=1)
        self.scene = SceneFactory(room=self.hall, participants=[self.account_of(self.corin)])
        self.nerve_before = self.nerve()

    def seed_checks(self) -> None:
        seed_check_resolution_tables()

    def player(self, name: str, *, level: int) -> ObjectDB:
        character = self.make_player(name, room=self.hall)
        CharacterClassLevelFactory(character=character.sheet_data, level=level, is_primary=True)
        character.sheet_data.invalidate_class_level_cache()
        return character

    def condition(self, name: str, *, typed: int, size: int | None) -> ConditionTemplate:
        """A condition that changes Nerve, as staff author it in the admin."""
        condition = ConditionTemplateFactory(name=name)
        self.sized_row(condition=condition, typed=typed, size=size)
        return condition

    def sized_row(self, *, typed: int, size: int | None, **owner: object) -> ConditionCheckModifier:
        return ConditionCheckModifierFactory(
            check_type=self.nerve_check, modifier_value=typed, modifier_size=size, **owner
        )

    def nerve(self) -> int:
        """The points Corin brings to a Nerve roll, with everything on him and around him."""
        return perform_check_with_modifiers(
            self.corin, self.nerve_check, target_difficulty=10, scene=self.scene
        ).total_points

    def nerve_change(self) -> int:
        return self.nerve() - self.nerve_before


class ACastGivesTheLevel(ConditionSizeCase):
    """Maren casts on Corin. Her cast resolves to level 4 whatever her own level is."""

    def setUp(self) -> None:
        super().setUp()
        CastPowerLevel.objects.all().delete()
        CastOutcomeLevelShift.objects.all().delete()
        CastPowerLevel.objects.create(min_power=1, level=4)
        self.maren = self.player("Maren", level=2)
        CharacterAnimaFactory(character=self.maren.sheet_data, current=50, maximum=50)

    def technique(self, condition: ConditionTemplate, *, size: int | None) -> Technique:
        technique = TechniqueFactory(
            name=f"Lay {condition.name}",
            gift=GiftFactory(),
            intensity=20,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name="Casting")),
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
            modifier_size=size,
        )
        grant_technique(self.maren.sheet_data.primary_persona, technique)
        return technique

    def cast(self, technique: Technique) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            result = self.web(
                self.maren,
                "cast_technique",
                technique_id=technique.pk,
                target_persona_id=self.corin.sheet_data.primary_persona.pk,
            )
        self.assertTrue(result.detail.success, result.detail.message)

    def test_the_conditions_own_size_counts_at_the_casts_level(self) -> None:
        inspired = self.condition("Inspired", typed=TYPED, size=ModifierSize.LARGE)
        self.cast(self.technique(inspired, size=None))
        self.assertEqual(self.nerve_change(), 80)

    def test_the_techniques_size_beats_the_conditions(self) -> None:
        inspired = self.condition("Inspired", typed=TYPED, size=ModifierSize.LARGE)
        self.cast(self.technique(inspired, size=ModifierSize.MODERATE))
        self.assertEqual(self.nerve_change(), 40)

    def test_with_no_size_anywhere_the_typed_points_stay(self) -> None:
        inspired = self.condition("Inspired", typed=TYPED, size=None)
        self.cast(self.technique(inspired, size=None))
        self.assertEqual(self.nerve_change(), TYPED)


class WhoeverCausedItGivesTheLevel(ConditionSizeCase):
    """The scene is level 2, so a level from anyone else shows."""

    def seed_checks(self) -> None:
        self.social = SocialContent.create_all()

    def setUp(self) -> None:
        super().setUp()
        self.scene.level = 2
        self.scene.save(update_fields=["level"])
        self.frightened = self.condition("Frightened", typed=-TYPED, size=ModifierSize.LARGE)

    def test_an_enemys_blow_frightens_at_the_enemys_level(self) -> None:
        pool = ThreatPoolFactory()
        blow = ThreatPoolEntryFactory(pool=pool, targeting_mode=TargetingMode.SINGLE)
        blow.conditions_applied.add(self.frightened)
        fight = make_fight(
            pcs=[self.corin.sheet_data],
            pc_health=100_000,
            opponent_fields={"threat_pool": pool, "level": 5},
            room=self.hall,
            scene=self.scene,
        )

        resolve_round(fight.encounter, defense_check_fn=lambda *_, **__: make_check_result(-1))

        self.assertEqual(self.nerve_change(), -80)

    def test_an_intimidation_frightens_at_the_intimidators_level(self) -> None:
        self.seed_social_engagement()
        hobb = self.player("Hobb", level=4)
        pool = self.social.templates["intimidate"].consequence_pool
        for effect in ConsequenceEffect.objects.filter(
            consequence__pool_entries__pool=pool, condition_template__isnull=False
        ):
            effect.condition_template = self.frightened
            effect.save()

        self.telnet(hobb, "intimidate Corin")
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            self.telnet(self.corin, "accept")

        self.assertEqual(self.nerve_change(), -40)


class TheSceneGivesTheLevel(ConditionSizeCase):
    """Nobody causes a drink or the dark, so both count at the level of the scene."""

    def setUp(self) -> None:
        super().setUp()
        ensure_intoxication_content()
        self.drunk = ConditionTemplate.objects.get(name="Intoxicated")
        stages = {stage.name: stage for stage in self.drunk.stages.all()}
        self.sized_row(condition=None, stage=stages["Tipsy"], typed=-1, size=ModifierSize.MODERATE)
        self.sized_row(condition=None, stage=stages["Drunk"], typed=-1, size=ModifierSize.LARGE)
        consequence = ConsequenceFactory(label="Ale")
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.INTOXICATE,
            target=EffectTarget.SELF,
            condition_template=None,
            intoxication_potency=2,
        )
        pool = ConsequencePoolFactory(name="Ale pool")
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        held_item(self.corin, "Ale", is_consumable=False, on_use_pool=pool, on_use_check_type=None)

    def set_scene_level(self, level: int | None) -> None:
        self.scene.level = level
        self.scene.save(update_fields=["level"])

    def test_each_stage_of_drink_has_its_own_size_at_the_scenes_level(self) -> None:
        self.set_scene_level(4)
        self.telnet(self.corin, "use Ale")
        self.assertEqual(self.nerve_change(), -20)
        self.telnet(self.corin, "use Ale")
        self.assertEqual(self.nerve_change(), -40)

    def test_a_scene_with_no_level_counts_as_level_one(self) -> None:
        self.set_scene_level(None)
        self.telnet(self.corin, "use Ale")
        landed = ConditionInstance.objects.get(target=self.corin, condition=self.drunk)
        self.assertEqual(landed.modifier_level, 1)

    def test_surroundings_with_a_size_and_no_level_follow_the_scene(self) -> None:
        surroundings = SceneCheckModifier.objects.create(
            scene=self.scene,
            check_type=self.nerve_check,
            modifier_value=-TYPED,
            modifier_size=ModifierSize.LARGE,
        )
        surroundings.full_clean()
        self.set_scene_level(3)
        self.assertEqual(self.nerve_change(), -20)
        self.set_scene_level(5)
        self.assertEqual(self.nerve_change(), -80)


class AWornItemGivesTheLevel(ConditionSizeCase):
    """Two worn things steady Corin, a fine one (level 4) and a plain one (level 2)."""

    def setUp(self) -> None:
        super().setUp()
        steadied = self.condition("Steadied", typed=TYPED, size=ModifierSize.LARGE)
        for name, region, level in (
            ("Fine Cloak", BodyRegion.TORSO, 4),
            ("Plain Hood", BodyRegion.HEAD, 2),
        ):
            item = wearable(self.corin, name, region=region)
            item.quality_tier = QualityTierFactory(name=f"{name} tier", modifier_level=level)
            item.save(update_fields=["quality_tier"])
            ItemWornConditionFactory(item_instance=item, condition=steadied)

    def test_it_counts_at_the_quality_of_the_item_that_gives_it_now(self) -> None:
        self.telnet(self.corin, "wear Fine Cloak")
        self.assertEqual(self.nerve_change(), 80)
        self.telnet(self.corin, "wear Plain Hood")
        self.assertEqual(self.nerve_change(), 80)
        self.telnet(self.corin, "remove Fine Cloak")
        self.assertEqual(self.nerve_change(), 20)
