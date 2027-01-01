"""Tests for NPC reinforcement spawning and break-bar reset at phase transitions."""

from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache

from world.combat.constants import OpponentTier
from world.combat.factories import (
    BossPhaseFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CreatureTemplateFactory,
    OpponentTierTemplateFactory,
    ThreatPoolFactory,
    ensure_tier_template,
)
from world.combat.models import CombatOpponent, CreatureTemplate
from world.combat.services import check_and_advance_boss_phase
from world.vitals.models import LevelHealth


class ReinforcementTests(TestCase):
    def test_phase_transition_spawns_reinforcements(self):
        ensure_tier_template(OpponentTier.MOOK)
        encounter = CombatEncounterFactory()
        pool = ThreatPoolFactory()
        add_template = CreatureTemplate.objects.create(
            name="Add",
            tier=OpponentTier.MOOK,
            threat_pool=pool,
        )
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.67,
            reinforcement_template=add_template,
            reinforcement_count=2,
        )
        opp.health = 66
        opp.save(update_fields=["health"])

        check_and_advance_boss_phase(opp)

        adds = CombatOpponent.objects.filter(
            encounter=encounter,
            tier=OpponentTier.MOOK,
        )
        self.assertEqual(adds.count(), 2)
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.67,
            reinforcement_count=0,
        )
        opp.health = 66
        opp.save(update_fields=["health"])

        check_and_advance_boss_phase(opp)

        self.assertEqual(CombatOpponent.objects.filter(encounter=encounter).count(), 1)


class ReinforcementHealthTests(TestCase):
    """A boss's adds take their tier's health, as every other scaled opponent does.

    One situation, built once: a boss one point above its phase 2 trigger, whose phase 2
    brings two level 5 mooks. Nobody has joined the fight and no risk multiplier is
    authored, so the party and risk multipliers are both 1 and an add's health is the
    authored number itself.
    """

    MOOK_BASE_HEALTH = 45
    ADD_LEVEL = 5
    TYPED_MOOK_HEALTH_AT_ADD_LEVEL = 70

    @classmethod
    def setUpTestData(cls) -> None:
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK, base_health=cls.MOOK_BASE_HEALTH)
        add_template = CreatureTemplateFactory(
            name="Scaled Add",
            tier=OpponentTier.MOOK,
            level=cls.ADD_LEVEL,
            threat_pool=ThreatPoolFactory(),
        )
        boss = CombatOpponentFactory(
            encounter=CombatEncounterFactory(),
            tier=OpponentTier.BOSS,
            max_health=100,
            health=66,
            current_phase=1,
        )
        BossPhaseFactory(
            opponent=boss,
            phase_number=2,
            health_trigger_percentage=0.67,
            reinforcement_template=add_template,
            reinforcement_count=2,
        )
        cls.boss_pk = boss.pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def _health_of_spawned_adds(self) -> list[tuple[int, int]]:
        boss = CombatOpponent.objects.get(pk=self.boss_pk)
        check_and_advance_boss_phase(boss)
        adds = CombatOpponent.objects.filter(encounter=boss.encounter, tier=OpponentTier.MOOK)
        return [(add.max_health, add.health) for add in adds]

    @tag("regression")
    def test_adds_arrive_with_their_tiers_base_health(self) -> None:
        """Regression for #ISSUE_TBD. An add's health is its tier's base health, not a fixed 20."""
        self.assertEqual(
            self._health_of_spawned_adds(),
            [(self.MOOK_BASE_HEALTH, self.MOOK_BASE_HEALTH)] * 2,
        )

    @tag("regression")
    def test_adds_arrive_with_the_health_staff_typed_for_their_level(self) -> None:
        """Regression for #ISSUE_TBD. Health typed for the add's tier and level is what it gets."""
        LevelHealth.objects.create(level=self.ADD_LEVEL, mook=self.TYPED_MOOK_HEALTH_AT_ADD_LEVEL)

        self.assertEqual(
            self._health_of_spawned_adds(),
            [(self.TYPED_MOOK_HEALTH_AT_ADD_LEVEL, self.TYPED_MOOK_HEALTH_AT_ADD_LEVEL)] * 2,
        )


class BreakBarPhaseResetTests(TestCase):
    def test_phase_transition_resets_break_bar(self):
        """When a boss transitions to a new phase, the break bar recharges
        from the new phase's break-bar config."""
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
            break_bar_threshold=30,
            break_bar_current=10,
            vulnerability_rounds=2,
            vulnerability_intensity_bonus=2,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.5,
            soak_value=10,
            break_bar_threshold=40,
            vulnerability_rounds=3,
            vulnerability_intensity_bonus=3,
        )
        # Damage the bar
        opp.break_bar_current = 10
        opp.save(update_fields=["break_bar_current"])
        # Trigger phase 2
        opp.health = 49
        opp.save(update_fields=["health"])
        check_and_advance_boss_phase(opp)
        opp.refresh_from_db()
        # Bar recharged from phase 2 config
        self.assertEqual(opp.break_bar_current, 40)
        self.assertEqual(opp.break_bar_threshold, 40)
        self.assertEqual(opp.vulnerability_rounds, 3)
        self.assertEqual(opp.vulnerability_intensity_bonus, 3)
        self.assertEqual(opp.vulnerability_rounds_remaining, 0)

    def test_phase_with_no_break_bar_clears_it(self):
        """Transitioning to a phase with no break bar (threshold=0) clears it."""
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
            break_bar_threshold=30,
            break_bar_current=15,
            vulnerability_rounds_remaining=1,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.5,
            break_bar_threshold=0,
        )
        opp.health = 49
        opp.save(update_fields=["health"])
        check_and_advance_boss_phase(opp)
        opp.refresh_from_db()
        self.assertEqual(opp.break_bar_threshold, 0)
        self.assertEqual(opp.break_bar_current, 0)
        self.assertEqual(opp.vulnerability_rounds_remaining, 0)
