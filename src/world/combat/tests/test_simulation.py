"""Tests for the Monte Carlo party-vs-boss combat simulator (#1221 Task 5).

The isolation contract is the entire point of this module: a simulation run
must write nothing, fire no reactive side effects, and use only real dice
through the production combat pipeline (never ``force_check_outcome``, never
reinvented combat math).
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

from django.test import TestCase, tag
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from typeclasses.characters import Character
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassLevelFactory, PathFactory
from world.combat import services
from world.combat.constants import FightKind, OpponentTier, RiskLevel
from world.combat.factories import (
    CombatEncounterFactory,
    EscalationCurveFactory,
    seed_scaling_defaults,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    OpponentTierTemplate,
)
from world.combat.scaling import compute_opponent_stat_block
from world.combat.simulation import SimulationParams, run_party_vs_boss_simulation
from world.combat.tests.test_mounted_combat import _equip_weapon
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantRoleFactory
from world.covenants.models import CharacterCovenantRole
from world.fatigue.services import get_or_create_fatigue_pool
from world.items.constants import GearArchetype
from world.items.models import ItemInstance
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ThreadResonanceFactory,
)
from world.magic.models import CharacterAnima, Thread
from world.magic.services.perks import sync_thread_perks
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.selectors import current_path_for_character
from world.scenes.level_services import level_for_character_scene
from world.scenes.models import Interaction
from world.skills.factories import CharacterSpecializationValueFactory
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckOutcomeFactory,
    SkillTraitFactory,
    StatTraitFactory,
)
from world.traits.models import CharacterTraitValue
from world.vitals.models import CharacterVitals


def _anima(character: Character) -> int:
    return CharacterAnima.objects.get(character_id=character.pk).current


class SimulationIsolationTests(TestCase):
    """The isolation contract: a simulation run persists absolutely nothing."""

    def test_simulation_writes_nothing(self) -> None:
        vitals_before = CharacterVitals.objects.count()
        encounters_before = CombatEncounter.objects.count()
        consequence_outcomes_before = ConsequenceOutcome.objects.count()
        interactions_before = Interaction.objects.count()

        run_party_vs_boss_simulation(
            SimulationParams(
                party_size=2,
                tier=OpponentTier.MOOK,
                iterations=2,
                round_cap=10,
            )
        )
        flush_cache()

        self.assertEqual(CombatEncounter.objects.count(), encounters_before)
        self.assertEqual(ConsequenceOutcome.objects.count(), consequence_outcomes_before)
        self.assertEqual(Interaction.objects.count(), interactions_before)
        self.assertEqual(CharacterVitals.objects.count(), vitals_before)


class SimulationReportShapeTests(TestCase):
    """The report's shape is internally consistent regardless of dice outcomes."""

    def test_report_shape(self) -> None:
        report = run_party_vs_boss_simulation(
            SimulationParams(
                party_size=2,
                tier=OpponentTier.MOOK,
                iterations=2,
                round_cap=10,
            )
        )

        self.assertEqual(report.iterations_run, 2)
        self.assertEqual(report.victories + report.defeats + report.stalemates, 2)
        self.assertEqual(len(report.round_counts), 2)
        self.assertGreaterEqual(report.win_rate, 0.0)
        self.assertLessEqual(report.win_rate, 1.0)
        self.assertGreater(report.opponent_max_health, 0)


class SimulationRespectsLiveTierTuningTests(TestCase):
    """Regression: the batch must never reset a GM's live scaling tuning.

    ``seed_scaling_defaults()`` uses ``update_or_create`` at every layer, so
    calling it unconditionally inside the batch's transaction would silently
    reset any staff tuning of ``OpponentTierTemplate`` back to the hardcoded
    defaults before the simulator's own opponent stat block is computed
    (read-your-own-writes inside the uncommitted transaction) — a
    tuning-preview tool that misrepresents the very tuning it previews.
    """

    def test_simulation_respects_live_tier_tuning(self) -> None:
        seed_scaling_defaults()
        template = OpponentTierTemplate.objects.get(tier=OpponentTier.MOOK)
        template.base_health = 7777
        template.save()

        params = SimulationParams(
            party_size=2,
            avg_level=5,
            tier=OpponentTier.MOOK,
            risk_level=RiskLevel.MODERATE,
            iterations=1,
            round_cap=5,
        )

        report = run_party_vs_boss_simulation(params)

        # Compute the expected scaled value the same way the simulator does —
        # never hand-derived — using a throwaway encounter with identical
        # party/risk context, against the tuning that's live right now.
        throwaway_encounter = CombatEncounterFactory(risk_level=params.risk_level)
        expected_block = compute_opponent_stat_block(
            params.tier,
            throwaway_encounter,
            party_size=params.party_size,
            avg_level=float(params.avg_level),
        )

        self.assertEqual(report.opponent_max_health, expected_block.max_health)

        # Sanity check the regression actually bites: the hardcoded MOOK
        # default (base_health=30) scaled by the same party/risk context caps
        # out under 100, while the 7777 tuning scales into the thousands.
        # Pre-fix, the batch's unconditional seed_scaling_defaults() call
        # would have reset base_health back to 30 inside the batch's
        # transaction before the opponent stat block was computed, so
        # report.opponent_max_health would have landed under 100 instead.
        self.assertGreater(report.opponent_max_health, 1000)


class OpponentStatBlockScalingTests(TestCase):
    """Sanity-check the scaling baseline the simulator builds its opponent from."""

    def test_party_size_scales_stat_block(self) -> None:
        seed_scaling_defaults()
        encounter = CombatEncounterFactory(risk_level=RiskLevel.MODERATE)

        small_party = compute_opponent_stat_block(
            OpponentTier.MOOK, encounter, party_size=2, avg_level=5
        )
        large_party = compute_opponent_stat_block(
            OpponentTier.MOOK, encounter, party_size=6, avg_level=5
        )

        self.assertGreaterEqual(large_party.max_health, small_party.max_health)


class SimulationComboRateTests(TestCase):
    """Tests for the combo_rate simulation parameter."""

    def test_combo_rate_zero_default(self) -> None:
        params = SimulationParams()
        self.assertEqual(params.combo_rate, 0.0)

    def test_combo_rate_one(self) -> None:
        params = SimulationParams(combo_rate=1.0)
        self.assertEqual(params.combo_rate, 1.0)

    def test_simulation_runs_with_combo_rate(self) -> None:
        """A simulation with combo_rate > 0 should complete without errors."""
        seed_scaling_defaults()
        report = run_party_vs_boss_simulation(
            SimulationParams(
                party_size=2,
                tier=OpponentTier.MOOK,
                iterations=1,
                round_cap=5,
                combo_rate=0.5,
            )
        )
        self.assertEqual(report.iterations_run, 1)


class SimulationTechniqueAndVowTests(TestCase):
    """The party's technique and vow (#4930), seen from inside each round.

    ``resolve_round`` is wrapped, not replaced: the wrapper reads the round's
    declarations and the party's vows, then the real round resolves. Every row it
    sees rolls back with the batch.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.technique = TechniqueFactory(
            name="Simulated lash", action_template=ActionTemplateFactory()
        )
        cls.role = CovenantRoleFactory(name="Simulated vow")

    def _run(self, **params: object) -> list[CombatEncounter]:
        seen: list[CombatEncounter] = []
        self.actions: set[int] = set()
        self.memberships: list[tuple[int, int, int | None]] = []
        real = services.resolve_round

        def watch(encounter: CombatEncounter) -> None:
            seen.append(encounter)
            self.actions |= set(
                CombatRoundAction.objects.filter(participant__encounter=encounter).values_list(
                    "focused_action_id", flat=True
                )
            )
            for participant in CombatParticipant.objects.filter(encounter=encounter):
                sheet = participant.character_sheet
                membership = CharacterCovenantRole.objects.filter(
                    character_sheet=sheet, left_at__isnull=True
                ).first()
                thread = Thread.objects.filter(
                    owner=sheet, target_kind=TargetKind.COVENANT_ROLE
                ).first()
                self.memberships.append(
                    (
                        sheet.pk,
                        membership.covenant_role_id if membership else 0,
                        thread.level if thread else None,
                    )
                )
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=watch):
            run_party_vs_boss_simulation(
                SimulationParams(
                    party_size=2,
                    avg_level=4,
                    tier=OpponentTier.MOOK,
                    iterations=1,
                    round_cap=1,
                    **params,
                )
            )
        return seen

    def test_a_technique_is_what_every_party_member_casts(self) -> None:
        self.assertTrue(self._run(technique_id=self.technique.pk))
        self.assertEqual(self.actions, {self.technique.pk})

    def test_without_one_the_party_casts_the_basic_attack(self) -> None:
        self._run()
        self.assertEqual(len(self.actions), 1)
        self.assertNotIn(self.technique.pk, self.actions)

    def test_a_vow_gives_every_member_the_membership_and_its_thread(self) -> None:
        self._run(covenant_role_id=self.role.pk)
        self.assertEqual(len(self.memberships), 2)
        for _sheet, role_id, level in self.memberships:
            self.assertEqual((role_id, level), (self.role.pk, 40))

    def test_without_one_nobody_holds_a_vow(self) -> None:
        self._run()
        self.assertEqual([(r, lvl) for _s, r, lvl in self.memberships], [(0, None)] * 2)

    def test_the_run_still_writes_nothing(self) -> None:
        before = CharacterCovenantRole.objects.count()
        self._run(technique_id=self.technique.pk, covenant_role_id=self.role.pk)
        flush_cache()
        self.assertEqual(CharacterCovenantRole.objects.count(), before)
        self.assertEqual(CombatEncounter.objects.count(), 0)


class SimulationFightersTests(TestCase):
    """Who fights: the enemies asked for, and copies of real characters (#6060).

    Hilde is far stronger than Wen, by a margin no run of dice closes. Her blade is
    two-handed, so she strikes with her strength. Bryn hits softly and lasts, so her fight
    with a boss runs every round asked for.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.strength = StatTraitFactory(name="strength")
        skill = SkillTraitFactory(name="Melee Combat")
        for name in ("Melee Attack", "Unarmed Attack"):
            check_type = CheckTypeFactory(name=name)
            CheckTypeTraitFactory(check_type=check_type, trait=cls.strength, weight=1)
            CheckTypeTraitFactory(check_type=check_type, trait=skill, weight=1)
        cls.hit = CheckOutcomeFactory(name="Sure hit", success_level=1)
        cls.hilde_pk = cls._fighter(strength=90, health=900)
        cls.wen_pk = cls._fighter(strength=10, health=10)
        cls.bryn_pk = cls._fighter(strength=10, health=900)
        cls.blade_pk = _equip_weapon(
            CharacterSheet.objects.get(pk=cls.hilde_pk).character,
            archetype=GearArchetype.MELEE_TWO_HAND,
            damage=6,
        ).pk
        cls.path = PathFactory()
        hilde = CharacterSheet.objects.get(pk=cls.hilde_pk)
        for path in (PathFactory(), cls.path):
            CharacterPathHistoryFactory(character=hilde, path=path)
        CharacterSpecializationValueFactory(character=hilde, value=20)
        flush_cache()

    @classmethod
    def _fighter(cls, *, strength: int, health: int) -> int:
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=sheet, level=2, is_primary=True)
        CharacterTraitValueFactory(character=sheet, trait=cls.strength, value=strength)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=5, max_health=health, base_max_health=health
        )
        return sheet.pk

    def _enemy_levels(self, **params: object) -> list[int]:
        """The level of each enemy when a one-round fight reaches its first round."""
        levels: list[int] = []
        real = services.resolve_round

        def watch(encounter: CombatEncounter) -> None:
            levels.extend(
                CombatOpponent.objects.filter(encounter=encounter).values_list("level", flat=True)
            )
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=watch):
            run_party_vs_boss_simulation(
                SimulationParams(tier=OpponentTier.MOOK, iterations=1, round_cap=1, **params)
            )
        return levels

    @tag("regression")
    def test_an_enemy_has_the_level_asked_for(self) -> None:
        """Regression for #6060. Every enemy fought at level 1."""
        self.assertEqual(self._enemy_levels(avg_level=7), [7])

    def test_every_enemy_asked_for_joins_the_fight(self) -> None:
        self.assertEqual(self._enemy_levels(avg_level=2, opponents=3), [2, 2, 2])

    @tag("regression")
    def test_the_fight_is_played_in_a_scene_of_the_level_asked_for(self) -> None:
        """Regression for #6070. Knockout, wound and death rolls were measured from level 1."""
        levels: list[int] = []
        real = services.resolve_round

        def watch(encounter: CombatEncounter) -> None:
            fighter = encounter.participants.first().character_sheet.character
            levels.append(level_for_character_scene(fighter))
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=watch):
            for rival in (None, self.wen_pk):
                run_party_vs_boss_simulation(
                    SimulationParams(
                        avg_level=7,
                        tier=OpponentTier.MOOK,
                        iterations=1,
                        round_cap=1,
                        character_id=self.hilde_pk,
                        rival_id=rival,
                    )
                )
        self.assertEqual(levels, [7, 7])

    def test_a_copy_fights_with_the_characters_stats_health_and_weapon(self) -> None:
        fighters: list[tuple[object, ...]] = []
        real = services.resolve_round

        def watch(encounter: CombatEncounter) -> None:
            for action in CombatRoundAction.objects.filter(participant__encounter=encounter):
                sheet = action.participant.character_sheet
                fighters.append(
                    (
                        sheet.pk == self.hilde_pk,
                        sheet.character.traits.get_trait_value("strength"),
                        sheet.vitals.health,
                        current_path_for_character(sheet.character) == self.path,
                        [v.value for v in sheet.specialization_values.all()],
                        action.item_instance_id not in (None, self.blade_pk),
                    )
                )
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=watch):
            run_party_vs_boss_simulation(
                SimulationParams(
                    party_size=2, iterations=1, round_cap=1, character_id=self.hilde_pk
                )
            )
        self.assertEqual(fighters, [(False, 90, 900, True, [20], True)] * 2)

    def test_the_stronger_duelist_wins_from_either_side(self) -> None:
        for fighter, rival, win_rate, down_rate in (
            (self.hilde_pk, self.wen_pk, 1.0, 0.0),
            (self.wen_pk, self.hilde_pk, 0.0, 1.0),
        ):
            with self.subTest(fighter=fighter):
                report = run_party_vs_boss_simulation(
                    SimulationParams(iterations=3, character_id=fighter, rival_id=rival)
                )
                self.assertEqual((report.win_rate, report.down_rate), (win_rate, down_rate))
                self.assertGreater(report.median_damage_dealt + report.median_damage_taken, 0)

    def test_a_coin_decides_which_duelist_swings_first(self) -> None:
        """Equal speeds act in the order seated, so a fixed seat would favor one side."""
        for coin, win_rate in ((0.1, 0.0), (0.9, 1.0)):
            with (
                self.subTest(coin=coin),
                patch("world.combat.simulation.random.random", return_value=coin),
                force_check_outcome(self.hit),
            ):
                report = run_party_vs_boss_simulation(
                    SimulationParams(iterations=1, character_id=self.wen_pk, rival_id=self.wen_pk)
                )
                self.assertEqual(report.win_rate, win_rate)

    def test_every_fight_starts_rested(self) -> None:
        """One fight's fatigue carried into the next, so later fights were lost sooner."""
        tired: list[int] = []
        real = services.resolve_round

        def watch(encounter: CombatEncounter) -> None:
            if encounter.round_number == 1:
                sheet = encounter.participants.get().character_sheet
                tired.append(get_or_create_fatigue_pool(sheet).physical_current)
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=watch):
            run_party_vs_boss_simulation(
                SimulationParams(party_size=1, iterations=3, round_cap=2, character_id=self.wen_pk)
            )
        self.assertEqual(tired, [0, 0, 0])

    def test_the_real_characters_are_unchanged(self) -> None:
        def state() -> tuple[object, ...]:
            return (
                CharacterSheet.objects.count(),
                list(ItemInstance.objects.values_list("pk", "durability", "updated_at")),
                list(CharacterTraitValue.objects.order_by("pk").values_list("pk", "value")),
                CharacterVitals.objects.get(character_sheet_id=self.hilde_pk).health,
            )

        before = state()
        run_party_vs_boss_simulation(
            SimulationParams(iterations=2, character_id=self.hilde_pk, rival_id=self.wen_pk)
        )
        self.assertEqual(state(), before)

    def test_a_copy_has_the_characters_techniques_and_threads(self) -> None:
        """What a real covenant gives her stays behind: the vow is picked for the fight."""
        bryn = CharacterSheet.objects.get(pk=self.bryn_pk)
        vow = CharacterCovenantRoleFactory(character_sheet=bryn)
        known = CharacterTechniqueFactory(character=bryn).technique
        CharacterTechniqueFactory(character=bryn, technique=TechniqueFactory(), role_source=vow)
        thread = ThreadFactory(owner=bryn, level=30)
        ThreadResonanceFactory(thread=thread, resonance=thread.resonance, amount=40)
        kept, left = ConditionTemplateFactory(), ConditionTemplateFactory()
        perk = ThreadPerkFactory(condition_template=kept)
        ThreadPerkHoldingFactory(thread=thread, perk=perk)
        ThreadFactory(owner=bryn, as_technique_thread=True, retired_at=timezone.now())
        vow_thread = ThreadFactory(
            owner=bryn,
            level=30,
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=vow.covenant_role,
        )
        ThreadPerkHoldingFactory(thread=vow_thread, perk=ThreadPerkFactory(condition_template=left))
        sync_thread_perks(bryn)
        self.assertEqual(
            {row.condition for row in bryn.character.conditions.active()}, {kept, left}
        )
        seen: list[tuple[object, ...]] = []

        def watch(encounter: CombatEncounter) -> None:
            fighter = encounter.participants.get().character_sheet.character
            threads = fighter.threads
            seen.append(
                (
                    fighter.techniques.all(),
                    [
                        (copy.pk == thread.pk, copy.level, threads.rows_of(copy))
                        for copy in threads.all()
                    ],
                    [held.perk for copy in threads.all() for held in copy.cached_perk_holdings],
                    [row.condition for row in fighter.conditions.active()],
                )
            )

        self._watch_rounds(watch, rounds=1)
        self.assertEqual(seen, [([known], [(False, 30, [(thread.resonance, 40)])], [perk], [kept])])

    def test_a_copy_has_the_characters_conditions_and_each_caster_pays(self) -> None:
        """One ward is her own and one an ally laid. A stand-in pays for the ally's."""
        characters = [
            CharacterSheet.objects.get(pk=pk).character for pk in (self.bryn_pk, self.wen_pk)
        ]
        for caster in characters:
            CharacterAnimaFactory(character=caster.character_sheet, current=9, maximum=9)
            ConditionInstanceFactory(
                target=characters[0],
                condition=ConditionTemplateFactory(upkeep_anima_per_round=2),
                source_character=caster,
                severity=7,
                rounds_remaining=None,
            )
        casters: list[list[bool]] = []
        live_anima: list[int] = []

        def watch(encounter: CombatEncounter) -> None:
            fighter = encounter.participants.get().character_sheet.character
            # Her own first: the copies are made in whatever order the database gave the rows.
            worn = sorted(
                fighter.conditions.active(), key=lambda row: row.source_character != fighter
            )
            casters.append(
                [(row.source_character == fighter, _anima(row.source_character)) for row in worn]
            )
            live_anima.extend(_anima(c) for c in characters)

        self._watch_rounds(watch, rounds=3)
        self.assertEqual(
            casters,
            [[(True, 30), (False, 30)], [(True, 28), (False, 28)], [(True, 26), (False, 26)]],
        )
        self.assertEqual(live_anima, [9] * 6)

    @tag("regression")
    def test_a_fighters_intensity_climbs_with_the_fight(self) -> None:
        """Regression for #6279. The fight climbed and no fighter in it did."""
        EscalationCurveFactory(
            suggested_for=FightKind.BOSS, start_round=2, intensity_step=3, ceiling=5
        )
        climbed: list[int] = []

        def watch(encounter: CombatEncounter) -> None:
            engagement = encounter.participants.get().character_sheet.engagement
            climbed.append(engagement.intensity - engagement.intensity_modifier)

        self._watch_rounds(watch, rounds=3)
        self.assertEqual(climbed, [0, 3, 5])

    def _watch_rounds(self, watch: Callable[[CombatEncounter], None], *, rounds: int) -> None:
        """Call ``watch`` as each round of one fight by a copy of Bryn is about to resolve."""
        real = services.resolve_round

        def resolve(encounter: CombatEncounter) -> None:
            watch(encounter)
            real(encounter)

        with patch.object(services, "resolve_round", side_effect=resolve):
            run_party_vs_boss_simulation(
                SimulationParams(
                    party_size=1,
                    iterations=1,
                    round_cap=rounds,
                    tier=OpponentTier.BOSS,
                    character_id=self.bryn_pk,
                )
            )
