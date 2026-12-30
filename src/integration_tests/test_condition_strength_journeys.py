"""Journeys for a condition that is as strong as whatever laid it (#6100).

Before this, a condition no technique sized changed a roll by a typed number of points, which
is half a rank for a level 1 character and nothing for a level 15 one. Now whatever lays the
condition passes a strength along: a level, and a size when it picks one. With no size, the
condition's severity is the size (1 Minor, 2 Moderate, 3 Sizable, 4 Large, 6 Major). With no
level, the scene's counts (ruled 2026-12-30). The bearer's own level is never read, except for
what comes out of the bearer.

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
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import place_in_position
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
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import remove_condition
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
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
from world.room_features.factories import TrapFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.game_content.social import SocialContent
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome

#: The typed number on every row here. Its sign counts; its size in points must never show up.
TYPED = 4


class ConditionStrengthCase(JourneyCase):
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

    def condition(self, name: str, *, typed: int) -> ConditionTemplate:
        """A condition that changes Nerve, as staff author it in the admin."""
        condition = ConditionTemplateFactory(name=name)
        ConditionCheckModifierFactory(
            condition=condition, check_type=self.nerve_check, modifier_value=typed
        )
        return condition

    def set_scene_level(self, level: int | None) -> None:
        self.scene.level = level
        self.scene.save(update_fields=["level"])

    def nerve(self) -> int:
        """The points Corin brings to a Nerve roll, with everything on him and around him."""
        return perform_check_with_modifiers(
            self.corin, self.nerve_check, target_difficulty=10, scene=self.scene
        ).total_points

    def nerve_change(self) -> int:
        return self.nerve() - self.nerve_before


class ACastGivesTheLevel(ConditionStrengthCase):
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
            base_severity=4,
            severity_intensity_multiplier=0,
            severity_per_extra_sl=0,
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

    def test_with_no_size_picked_the_severity_counts_at_the_casts_level(self) -> None:
        self.cast(self.technique(self.condition("Inspired", typed=TYPED), size=None))
        self.assertEqual(self.nerve_change(), 80)

    def test_the_size_the_technique_picks_wins(self) -> None:
        inspired = self.condition("Inspired", typed=TYPED)
        self.cast(self.technique(inspired, size=ModifierSize.MODERATE))
        self.assertEqual(self.nerve_change(), 40)

    def test_a_condition_that_stops_a_check_still_stops_it(self) -> None:
        self.cast(self.technique(self.condition("Stunned", typed=-500), size=None))
        self.assertEqual(self.nerve_change(), -500)


class WhoeverCausedItGivesTheLevel(ConditionStrengthCase):
    """The scene is level 2, so a level from anyone else shows."""

    def seed_checks(self) -> None:
        self.social = SocialContent.create_all()

    def setUp(self) -> None:
        super().setUp()
        self.set_scene_level(2)
        self.frightened = self.condition("Frightened", typed=-TYPED)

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

        # Severity 1 is Minor: an eighth of the 160 points down to level 4.
        self.assertEqual(self.nerve_change(), -20)

    def test_an_intimidation_frightens_at_the_intimidators_level(self) -> None:
        self.seed_social_engagement()
        hobb = self.player("Hobb", level=4)
        pool = self.social.templates["intimidate"].consequence_pool
        for effect in ConsequenceEffect.objects.filter(
            consequence__pool_entries__pool=pool, condition_template__isnull=False
        ):
            effect.condition_template = self.frightened
            effect.condition_severity = 4
            effect.save()

        self.telnet(hobb, "intimidate Corin")
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            self.telnet(self.corin, "accept")

        self.assertEqual(self.nerve_change(), -40)

    def driven_into_a_trap(self, **trap_fields: object) -> None:
        """A level 5 enemy's blow leaves Corin standing on a trap that frightens him."""
        frighten = ConsequenceFactory(
            label="Sprung", outcome_tier=CheckOutcome.objects.get(name="Failure")
        )
        ConsequenceEffectFactory(
            consequence=frighten,
            effect_type=EffectType.APPLY_CONDITION,
            target=EffectTarget.SELF,
            condition_template=self.frightened,
            condition_severity=4,
        )
        trap_pool = ConsequencePoolFactory(name="Trap pool")
        ConsequencePoolEntryFactory(pool=trap_pool, consequence=frighten)
        pit = PositionFactory(room=self.hall, name="The Pit")
        TrapFactory(
            room_profile=self.hall.room_profile,
            position=pit,
            consequence_pool=trap_pool,
            **trap_fields,
        )
        enemy_pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(
            pool=enemy_pool,
            targeting_mode=TargetingMode.SINGLE,
            on_hit_consequence_pool=ConsequencePoolFactory(name="Shove pool"),
        )
        fight = make_fight(
            pcs=[self.corin.sheet_data],
            pc_health=100_000,
            opponent_fields={"threat_pool": enemy_pool, "level": 5},
            room=self.hall,
            scene=self.scene,
        )
        place_in_position(self.corin, pit)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Failure")):
            resolve_round(fight.encounter, defense_check_fn=lambda *_, **__: make_check_result(-1))

    def test_a_trap_no_one_conjured_counts_at_the_scenes_level(self) -> None:
        self.driven_into_a_trap()
        # The scene is level 2; the enemy who drove him in is level 5 and would give 80.
        self.assertEqual(self.nerve_change(), -10)

    def test_a_conjured_trap_counts_at_the_conjurers_level(self) -> None:
        conjurer = self.player("Isolde", level=4)
        self.driven_into_a_trap(created_by_sheet=conjurer.sheet_data, duration_rounds=9)
        self.assertEqual(self.nerve_change(), -40)


class TheSceneGivesTheLevel(ConditionStrengthCase):
    """Nobody's level stands behind a hazard or a GM's word, so the scene's does."""

    def setUp(self) -> None:
        super().setUp()
        self.shaken = self.condition("Shaken", typed=-TYPED)

    def gm_lays_it(self, *, severity: int) -> None:
        gm = self.player("Storyteller", level=5)
        GMProfileFactory(account=self.account_of(gm), level=GMLevel.JUNIOR)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(gm), is_gm=True)
        result = self.web(
            gm,
            "gm_apply_condition",
            target=self.corin,
            condition_ref=self.shaken.name,
            severity=severity,
        )
        self.assertTrue(result.detail.success, result.detail.message)

    def test_a_gms_condition_counts_at_the_scenes_level(self) -> None:
        self.set_scene_level(4)
        self.gm_lays_it(severity=4)
        self.assertEqual(self.nerve_change(), -40)

    def test_with_no_size_each_severity_is_a_size(self) -> None:
        self.set_scene_level(4)
        # 80 points lie between levels 4 and 3: a quarter, three eighths, half, three quarters.
        for severity, points in ((2, -20), (3, -30), (5, -40), (6, -60)):
            with self.subTest(severity=severity):
                self.shaken = self.condition(f"Shaken {severity}", typed=-TYPED)
                self.gm_lays_it(severity=severity)
                self.assertEqual(self.nerve_change(), points)
                # Several at once would taper, so each is read alone.
                remove_condition(self.corin, self.shaken)

    def test_the_level_is_fixed_when_the_condition_lands(self) -> None:
        self.set_scene_level(2)
        self.gm_lays_it(severity=4)
        self.set_scene_level(4)
        self.assertEqual(self.nerve_change(), -10)

    def test_a_scene_with_no_level_counts_as_level_one(self) -> None:
        self.set_scene_level(None)
        self.gm_lays_it(severity=4)
        landed = ConditionInstance.objects.get(target=self.corin, condition=self.shaken)
        self.assertEqual(landed.modifier_level, 1)


class ADrinkGivesTheLevel(ConditionStrengthCase):
    """The ale is a level 4 brew in a level 2 scene."""

    def test_each_cup_goes_deeper_at_the_level_of_its_quality(self) -> None:
        self.set_scene_level(2)
        ensure_intoxication_content()
        drunk = ConditionTemplate.objects.get(name="Intoxicated")
        ConditionCheckModifierFactory(
            condition=drunk, check_type=self.nerve_check, modifier_value=-1
        )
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
        ale = held_item(
            self.corin, "Ale", is_consumable=False, on_use_pool=pool, on_use_check_type=None
        )
        ale.quality_tier = QualityTierFactory(name="Strong brew", modifier_level=4)
        ale.save(update_fields=["quality_tier"])

        self.telnet(self.corin, "use Ale")
        self.assertEqual(self.nerve_change(), -20)
        self.telnet(self.corin, "use Ale")
        self.assertEqual(self.nerve_change(), -40)


class AWornItemGivesTheLevel(ConditionStrengthCase):
    """Two worn things steady Corin, a fine one (level 4) and a plain one (level 2)."""

    def setUp(self) -> None:
        super().setUp()
        steadied = self.condition("Steadied", typed=TYPED)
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
        # Severity 1 is Minor: an eighth of 160 points at level 4 and of 40 at level 2.
        self.assertEqual(self.nerve_change(), 20)
        self.telnet(self.corin, "wear Plain Hood")
        self.assertEqual(self.nerve_change(), 20)
        self.telnet(self.corin, "remove Fine Cloak")
        self.assertEqual(self.nerve_change(), 5)
