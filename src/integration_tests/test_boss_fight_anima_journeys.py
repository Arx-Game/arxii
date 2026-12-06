"""Anima variations of the shared boss scenario (#5424, the cost of a cast).

A cast costs its technique's own base anima times a multiplier read from the gap between the
technique's intensity level and the caster's control level: ``ceil(base x multiplier(gap))``.
Every test is a variation of ``BossFightScenarioCase``: one piece changes (the technique's
intensity, a second technique, a scene instead of a fight, a burn) and the anima spent, or the
damage dealt, is read back.

Expected numbers come from the table the test seeds (``world.seeds.modifier_values``), never
from the code's output. The table is gap -4 to 4 with multipliers 0, 0.25, 0.5, 0.75, 1, 1.5,
2.25, 3.5 and 5; a gap past either end reads that end's row. A base cost of 4 therefore costs
4 at a gap of 0, 6 at 1 (4 x 1.5), 9 at 2 (4 x 2.25), 14 at 3 (4 x 3.5), 20 at 4 (4 x 5), and
the same 20 at any gap above 4. At a gap of -4 or below the cast is free (x 0).
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

import integration_tests.test_boss_fight_damage_journeys as damage
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.constants import LevelTarget
from world.checks.factories import CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.combat.models import CombatOpponent
from world.combat.services import begin_declaration_phase, damage_level, resolve_round
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.constants import TargetKind
from world.magic.factories import CharacterAnimaFactory, SoulfrayConfigFactory, TechniqueFactory
from world.magic.models import CharacterAnima, CharacterTechnique, PullBurnPart, Technique
from world.magic.services.techniques import get_runtime_technique_stats
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

BASE_COST = 4
#: What a base cost of 4 costs at each gap of intensity over control, from the seeded table.
COST_AT_GAP = {-4: 0, -1: 3, 0: 4, 1: 6, 2: 9, 3: 14, 4: 20, 9: 20}
START_ANIMA = 50
CONTROL = 10
LEVEL_WIDTH = damage.LEVEL_WIDTH


class AnimaVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        strength = StatTraitFactory(name="strength")
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=damage.CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=damage.STRENGTH)
        for technique in Technique.objects.filter(action_template__isnull=False):
            CheckTypeTraitFactory(
                check_type=technique.action_template.check_type, trait=strength, weight=1
            )
        flush_cache()

    # -- what a player does ----------------------------------------------------

    def technique_of(self, character) -> Technique:
        return CharacterTechnique.objects.filter(character=character.sheet_data).first().technique

    def price(self, technique: Technique, *, cost: int, intensity: int, control: int) -> None:
        """Set the technique's own base cost, intensity level and control level."""
        technique.anima_cost = cost
        technique.intensity = intensity
        technique.control = control
        technique.save()

    def declare_cast(self, character, technique, opponent, **kwargs) -> None:
        """Declare ``technique`` at ``opponent`` the way the web client does."""
        response = self.api(self.account_of(character)).post(
            f"/api/actions/characters/{character.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique.pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_opponent_target_id": opponent.pk,
                }
                | kwargs,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def fresh_round(self) -> CombatOpponent:
        """Open the next round with the boss at full health and the caster rested, at 50 anima."""
        boss = self.boss()
        boss.health = boss.max_health = damage.HEALTH
        boss.save()
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        sheet = self.caster().sheet_data
        pool = FatiguePool.objects.get(character_sheet=sheet)
        pool.physical_current = pool.mental_current = 0
        pool.save()
        anima = CharacterAnima.objects.get(character=sheet)
        anima.current = anima.maximum = START_ANIMA
        anima.save()
        return self.boss()

    def spent_casting(self, technique: Technique, **kwargs) -> int:
        """The anima one round of the caster casting ``technique`` at the boss costs her."""
        boss = self.fresh_round()
        self.declare_cast(self.caster(), technique, boss, **kwargs)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter())
        return START_ANIMA - CharacterAnima.objects.get(character=self.caster().sheet_data).current

    def assertRunsAt(self, technique, *, intensity: int, control: int) -> None:  # noqa: N802
        """Nothing else adds to the caster's levels, so the gap the table reads is the one set."""
        stats = get_runtime_technique_stats(technique, self.caster())
        self.assertEqual((stats.intensity, stats.control), (intensity, control))

    # -- intensity over control -------------------------------------------------------

    def test_high_intensity_costs_far_more(self) -> None:
        """The same technique, every level of intensity over her control costs more: a base of
        4 costs 4 at a gap of 0 and 20 at a gap of 4, five times as much, and the cost stops
        growing past the table's last row."""
        technique = self.technique_of(self.caster())
        for gap, cost in COST_AT_GAP.items():
            if gap < 0:
                continue
            self.price(technique, cost=BASE_COST, intensity=CONTROL + gap, control=CONTROL)
            self.assertRunsAt(technique, intensity=CONTROL + gap, control=CONTROL)
            self.assertEqual(self.spent_casting(technique), cost, f"gap {gap}")

    def test_high_control_makes_the_cast_cheap_and_then_free(self) -> None:
        """Control above intensity cuts the cost: a gap of -1 costs 4 x 0.75 = 3, and a gap of
        -4 is free."""
        technique = self.technique_of(self.caster())
        for gap in (-1, -4):
            self.price(technique, cost=BASE_COST, intensity=CONTROL + gap, control=CONTROL)
            self.assertRunsAt(technique, intensity=CONTROL + gap, control=CONTROL)
            self.assertEqual(self.spent_casting(technique), COST_AT_GAP[gap], f"gap {gap}")

    # -- every technique keeps its own price ---------------------------------------------

    def test_techniques_keep_different_prices(self) -> None:
        """Two techniques at the same gap of 2 cost different amounts: a base of 4 costs 9
        (4 x 2.25) and a base of 10 costs 23 (22.5 rounded up)."""
        cheap = self.technique_of(self.caster())
        dear = TechniqueFactory(
            name="Scenario Costly Cast",
            gift=cheap.gift,
            effect_type=cheap.effect_type,
            action_template=cheap.action_template,
        )
        grant_technique(self.caster().sheet_data.primary_persona, dear)
        self.price(cheap, cost=4, intensity=CONTROL + 2, control=CONTROL)
        self.price(dear, cost=10, intensity=CONTROL + 2, control=CONTROL)

        cheap_cost = self.spent_casting(cheap)
        dear_cost = self.spent_casting(dear)

        self.assertEqual((cheap_cost, dear_cost), (9, 23))

    # -- a scene is not a fight ------------------------------------------------------------

    def test_high_control_social_scene_costs_nothing(self) -> None:
        """Out of a fight a character is at ease, and the safe ground adds to her control: with
        a bonus of 4 over a technique whose control equals its intensity the gap is -4 and the
        cast is free. The same technique costs its full 4 for the caster in the fight."""
        SoulfrayConfigFactory(social_safety_bonus=4)
        technique = self.technique_of(self.caster())
        self.price(technique, cost=BASE_COST, intensity=CONTROL, control=CONTROL)
        in_the_fight = self.spent_casting(technique)

        room = self.caster().location
        speaker = self.make_player("Scenario Speaker", room=room)
        sheet = speaker.sheet_data
        CharacterAnimaFactory(character=sheet, current=START_ANIMA, maximum=START_ANIMA)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        grant_technique(sheet.primary_persona, technique)
        scene = SceneFactory(room=room)

        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(speaker)).post(
                "/api/action-requests/cast/",
                {
                    "scene": scene.pk,
                    "initiator_persona": sheet.primary_persona.pk,
                    "technique_id": technique.pk,
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(in_the_fight, BASE_COST)
        self.assertEqual(CharacterAnima.objects.get(character=sheet).current, START_ANIMA)

    # -- a burn reaches damage once ----------------------------------------------------------

    def damage_terms_seen(self):
        """Wrap the level-term gatherer, recording the terms each damage gather returned."""
        seen: list[list] = []
        real = damage_level.collect_level_terms

        def watching(sheet, *, target, context):
            terms = real(sheet, target=target, context=context)
            if target == LevelTarget.DAMAGE:
                seen.append(list(terms))
            return terms

        return seen, patch.object(damage_level, "collect_level_terms", watching)

    def cast_with_pull(self, thread, **burn) -> int:
        """The caster casts at the boss with a tier 1 pull, every roll a Success; returns the
        health the boss lost."""
        boss = self.fresh_round()
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            self.declare_cast(
                self.caster(),
                self.technique_of(self.caster()),
                boss,
                **(
                    {
                        "pull_resonance_id": thread.resonance.pk,
                        "pull_tier": 1,
                        "pull_thread_ids": [thread.pk],
                    }
                    if thread
                    else {}
                ),
                **burn,
            )
            resolve_round(self.encounter())
        return damage.HEALTH - CombatOpponent.objects.get(pk=boss.pk).health

    def test_burn_counts_once_in_damage(self) -> None:
        """A burn adds its reached strain units to the damage once, as one term of units/8 of a
        level at her level 3 (8 points a level). The damage gather holds one burn term, and the
        damage the boss takes is what the damage ladder reads for the attack level, the
        Success impact share and every term the gather held, the burn's once among them."""
        technique = self.technique_of(self.caster())
        self.price(technique, cost=BASE_COST, intensity=20, control=5)
        (thread,) = self.caster().threads.threads_of_kind(TargetKind.COVENANT_ROLE)
        damage.DamageVariations.author_pulls(self, thread)
        damage.DamageVariations.author_strain(self)

        def expected(levels: Decimal) -> int:
            level = damage.HIT_LEVEL + damage.IMPACT_SHARE["Success"] + levels
            percent = damage.mitigated_percent(level - damage.BOSS_TOUGHNESS)
            return damage.half_up(damage.range_midpoint(level) * (100 - percent) / 100)

        seen, watch = self.damage_terms_seen()
        with watch:
            pull_only = self.cast_with_pull(thread)
        # A tier 1 pull is a Moderate boost: a quarter of a level, and no burn term.
        self.assertEqual([(t.label, t.levels) for t in seen[-1]], [("Pull", Decimal("0.25"))])
        self.assertEqual(pull_only, expected(Decimal("0.25")))

        seen, watch = self.damage_terms_seen()
        with watch:
            burned = self.cast_with_pull(
                thread, pull_burn=[{"resonance_id": thread.resonance.pk, "points": damage.BURN}]
            )

        # The strain roll lands as a Success, which reaches 75 percent of the 6 burned points:
        # 4 whole strain units, each an eighth of a level at her level 3.
        self.assertEqual(PullBurnPart.objects.get().strain_units, 4)
        self.assertEqual(len(seen), 1, "one damage gather for the one hit")
        burn_terms = [t for t in seen[0] if t.label.startswith("Stoked")]
        self.assertEqual(len(burn_terms), 1, "the burn is one term, not two")
        self.assertEqual(burn_terms[0].levels, Decimal("0.5"))
        # Each reached unit also steps the pull up one size (Moderate to Large, Major, Full and
        # Great), and a Great boost is a level and a half.
        pull_terms = [t for t in seen[0] if t.label == "Pull"]
        self.assertEqual([t.levels for t in pull_terms], [Decimal("1.5")])
        self.assertEqual(burned, expected(Decimal(2)))
