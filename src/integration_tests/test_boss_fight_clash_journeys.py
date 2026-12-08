"""Clash variations of the shared boss scenario (#5424, spec Verification 3 and 6).

A clash roll is made against the boss's own strength, not against a number authored on the
threat entry: the boss's level, its tier and the other holds the player keeps on it set the
difficulty. Effort adds to the player's roll and to the anima the cast costs, and the combat
style's skill counts on the roll. A charm on the boss is broken against the same tier offset.
Every test is a variation of ``BossFightScenarioCase``: one piece of the fight changes (the
boss's level, its tier, a second hold, the effort declared) and the roll the player made is read
back from the check seam.

The expected numbers come from the seeded check ladder, never from the code's output: level N
has a baseline of 18 + 8 x (N - 1) points and is 8 points wide, and the boss tier adds 2 levels
of difficulty on top (the elite tier 1). A Moderate share is a quarter of a level.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.combat.clash import commit_to_clash
from world.combat.constants import ClashActionSlot, OpponentTier
from world.combat.factories import ClashConfigFactory, LockClashFactory
from world.combat.models import Clash, CombatOpponent
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.covenants.models import CombatStyle
from world.magic.factories import TechniqueFactory
from world.magic.models import CharacterAnima
from world.npc_services.allegiance_outcomes import attempt_allegiance_break
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import SkillTraitFactory
from world.traits.models import CheckOutcome

BOSS_LEVEL = 5
CASTER_LEVEL = 3
#: Level 5 is 18 + 8 x 4 points; below the first tier jump (level 6), so none is added.
LEVEL_BASELINE = 50
#: One level of difficulty at the boss's level: a level is 8 points wide.
LEVEL_WIDTH = 8
BOSS_TIER_LEVELS = 2
ELITE_TIER_LEVELS = 1
#: What each extra hold adds: a quarter of a level at the boss's level.
EXTRA_HOLD_POINTS = 2
TECHNIQUE_COST = 4
#: A pool deep enough that no cast of these tests runs it dry.
ANIMA_POOL = 100
#: The effort a test declares: two steps, each a quarter of a level.
EFFORT_STEPS = 2
#: Two steps of a quarter level, at the caster's level width, in points.
EFFORT_POINTS = 4


class ClashVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        for pk in (cls.caster_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CASTER_LEVEL)
            sheet.invalidate_class_level_cache()
        flush_cache()

    # -- the fight, varied ------------------------------------------------

    def set_boss(self, *, level: int = BOSS_LEVEL, tier: str = OpponentTier.BOSS) -> CombatOpponent:
        boss = self.boss()
        boss.level = level
        boss.tier = tier
        boss.save()
        return boss

    def hold_on_boss(self, sheet) -> Clash:
        """An active clash where ``sheet`` holds the boss: the player sustains a lock."""
        return LockClashFactory(
            encounter=self.encounter(),
            npc_opponent=self.boss(),
            initiator=sheet,
            triggering_threat_entry=self.threat("hold"),
            pc_win_threshold=20,
            started_round=1,
        )

    def technique(self):
        return TechniqueFactory(
            intensity=5,
            control=5,
            anima_cost=TECHNIQUE_COST,
            action_template=ActionTemplateFactory(),
        )

    def contribute(self, character: ObjectDB, clash: Clash, technique, *, effort: int = 0):
        """The player's contribution to ``clash``, with the roll forced to a Success.

        Returns the contribution and what the roll was made against. The player is shown the
        contribution's line.
        """
        sheet = character.sheet_data
        self.watch(character)
        anima = CharacterAnima.objects.get(character=sheet)
        anima.current = anima.maximum = ANIMA_POOL
        anima.save()
        with force_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
            result = commit_to_clash(
                character_sheet=sheet,
                technique=technique,
                clash=clash,
                action_slot=ClashActionSlot.FOCUSED,
                config_clash=ClashConfigFactory(),
                effort_level=effort,
            )
        self.assertShownRow(character, f"{technique.name} \N{RIGHTWARDS ARROW} clash contribution")
        return result, rolled

    # -- the variations ---------------------------------------------------

    def test_hold_rolls_against_boss_level(self) -> None:
        """A hold on the boss is rolled against the boss's level and tier, not a number
        authored on the entry. A higher level, a lower tier and a second hold each move it."""
        caster = self.caster()
        technique = self.technique()
        self.set_boss(level=BOSS_LEVEL)
        clash = self.hold_on_boss(caster.sheet_data)

        _, base = self.contribute(caster, clash, technique)

        boss_points = LEVEL_BASELINE + BOSS_TIER_LEVELS * LEVEL_WIDTH
        self.assertEqual(base.target_difficulty, boss_points)

        self.set_boss(level=BOSS_LEVEL, tier=OpponentTier.ELITE)
        _, elite = self.contribute(caster, self.hold_on_boss(caster.sheet_data), technique)
        # Two clashes now hold the boss for the caster, so one extra hold is in the roll.
        self.assertEqual(
            elite.target_difficulty,
            LEVEL_BASELINE + ELITE_TIER_LEVELS * LEVEL_WIDTH + EXTRA_HOLD_POINTS,
        )

        self.set_boss(level=BOSS_LEVEL - 1)
        _, lower = self.contribute(caster, clash, technique)
        self.assertEqual(
            lower.target_difficulty,
            LEVEL_BASELINE - LEVEL_WIDTH + BOSS_TIER_LEVELS * LEVEL_WIDTH + EXTRA_HOLD_POINTS,
        )

    def test_effort_raises_roll_and_cost(self) -> None:
        """Each step of effort adds a quarter of a level to the roll and a quarter to the price
        of the cast."""
        caster = self.caster()
        technique = self.technique()
        self.set_boss()
        clash = self.hold_on_boss(caster.sheet_data)

        calm, calm_roll = self.contribute(caster, clash, technique)
        pushed, pushed_roll = self.contribute(caster, clash, technique, effort=EFFORT_STEPS)

        self.assertEqual(calm.anima_committed, TECHNIQUE_COST)
        # 4 anima x (1 + 2 x 0.25) = 6
        self.assertEqual(pushed.anima_committed, 6)
        self.assertEqual(
            pushed_roll.extra_modifiers - calm_roll.extra_modifiers,
            EFFORT_POINTS,
        )
        self.assertEqual(pushed_roll.target_difficulty, calm_roll.target_difficulty)

    def test_style_skill_reaches_clash(self) -> None:
        """The combat style's skill counts on a clash roll, as on every combat check made in
        the style, and counts once."""
        tank = self.tank("barrier")
        style = CombatStyle.objects.get(pk=tank.sheet_data.combat_style_id)
        style.skill = SkillTraitFactory(name="Scenario Clash Style Skill")
        style.save()
        skill_id = style.skill_id
        self.set_boss()
        clash = self.hold_on_boss(tank.sheet_data)

        _, rolled = self.contribute(tank, clash, self.technique())

        terms = [term.trait.pk for term in rolled.extra_traits]
        self.assertEqual(terms.count(skill_id), 1)

    def test_charm_ultimate_rolls_allegiance_break(self) -> None:
        """A charm on the boss is broken against the boss tier's extra levels of difficulty:
        the same break at the boss tier is two levels harder than at the mook tier."""
        striker = self.caster().sheet_data
        break_check = CheckTypeFactory(name="Clash Charm Break")
        charm = ConditionTemplateFactory(
            name="Clash Charm Hold",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=break_check,
        )
        self.set_boss(tier=OpponentTier.MOOK)
        ConditionInstanceFactory(target=self.boss().objectdb, condition=charm, severity=6)

        with force_check_outcome(CheckOutcome.objects.get(name="Failure")) as mook:
            attempt_allegiance_break(striker=striker, opponent=self.boss(), damage_dealt=5)
        self.set_boss(tier=OpponentTier.BOSS)
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")) as boss:
            attempt_allegiance_break(striker=striker, opponent=self.boss(), damage_dealt=5)

        self.assertEqual(
            boss.target_difficulty - mook.target_difficulty,
            BOSS_TIER_LEVELS * LEVEL_WIDTH,
        )
