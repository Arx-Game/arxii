"""Tests for defensive check integration in combat."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.constants import (
    DEFENSE_CRITICAL_MULTIPLIER,
    DEFENSE_FULL_MULTIPLIER,
    DEFENSE_REDUCED_MULTIPLIER,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatOpponentAction
from world.combat.services import (
    _damage_multiplier_for_success,
    resolve_npc_attack,
)
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind, Situation
from world.magic.factories import ensure_canonical_affinities
from world.magic.models import Affinity
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import (
    CheckOutcomeFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
    ensure_level_ladder,
)
from world.traits.models import ResultChart
from world.vitals.models import CharacterVitals


class DamageMultiplierTests(TestCase):
    """Tests for _damage_multiplier_for_success."""

    def test_great_success_no_damage(self) -> None:
        self.assertEqual(_damage_multiplier_for_success(2), 0.0)
        self.assertEqual(_damage_multiplier_for_success(3), 0.0)

    def test_partial_success_reduced(self) -> None:
        self.assertEqual(
            _damage_multiplier_for_success(1),
            DEFENSE_REDUCED_MULTIPLIER,
        )

    def test_failure_full_damage(self) -> None:
        self.assertEqual(
            _damage_multiplier_for_success(0),
            DEFENSE_FULL_MULTIPLIER,
        )

    def test_critical_failure_extra(self) -> None:
        self.assertEqual(
            _damage_multiplier_for_success(-1),
            DEFENSE_CRITICAL_MULTIPLIER,
        )
        self.assertEqual(
            _damage_multiplier_for_success(-3),
            DEFENSE_CRITICAL_MULTIPLIER,
        )


class ResolveNpcAttackTests(TestCase):
    """Tests for resolve_npc_attack with mocked perform_check.

    Uses setUp (not setUpTestData) because CombatOpponentFactory creates a CombatNPC
    ObjectDB at the encounter's room, and Evennia's SharedMemoryModel identity map means
    that room Python object accumulates contents across tests. This makes the room
    non-deepcopyable (DbHolder), breaking setUpTestData's per-test deepcopy.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        pool = ThreatPoolFactory()
        self.entry = ThreatPoolEntryFactory(pool=pool, base_damage=100)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=pool,
        )
        self.sheet = CharacterSheetFactory()
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.sheet,
        )
        CharacterVitals.objects.create(character_sheet=self.sheet, health=200, max_health=200)
        self.npc_action = CombatOpponentAction.objects.create(
            opponent=self.opponent,
            round_number=1,
            threat_entry=self.entry,
        )
        self.npc_action.targets.add(self.participant)
        self.mock_check_type = MagicMock()

    def _make_mock_check(self, success_level: int) -> MagicMock:
        mock_fn = MagicMock()
        mock_result = MagicMock()
        mock_result.success_level = success_level
        mock_result.outcome = None
        mock_fn.return_value = mock_result
        return mock_fn

    def _full_blow(self) -> int:
        """What the entry deals before a defense roll scales it (#5424): the opponent's level
        and the entry's strength in its damage range, less the defender's toughness."""
        from world.combat.services.damage_level import npc_blow_damage

        blow = npc_blow_damage(self.opponent, self.entry, self.sheet)
        self.assertGreater(blow, 0)
        return blow

    def test_great_success_no_damage(self) -> None:
        mock_fn = self._make_mock_check(success_level=2)
        result = resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.mock_check_type,
            perform_check_fn=mock_fn,
        )
        self.assertEqual(result.final_damage, 0)
        self.assertEqual(result.damage_multiplier, 0.0)

    def test_partial_success_half_damage(self) -> None:
        mock_fn = self._make_mock_check(success_level=1)
        result = resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.mock_check_type,
            perform_check_fn=mock_fn,
        )
        self.assertEqual(result.final_damage, int(self._full_blow() * DEFENSE_REDUCED_MULTIPLIER))
        self.assertEqual(result.damage_multiplier, DEFENSE_REDUCED_MULTIPLIER)

    def test_failure_full_damage(self) -> None:
        mock_fn = self._make_mock_check(success_level=0)
        result = resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.mock_check_type,
            perform_check_fn=mock_fn,
        )
        self.assertEqual(result.final_damage, self._full_blow())

    def test_critical_failure_extra_damage(self) -> None:
        mock_fn = self._make_mock_check(success_level=-1)
        result = resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.mock_check_type,
            perform_check_fn=mock_fn,
        )
        self.assertEqual(result.final_damage, int(self._full_blow() * DEFENSE_CRITICAL_MULTIPLIER))

    def test_damage_applies_to_participant(self) -> None:
        """Health is reduced after the attack resolves."""
        mock_fn = self._make_mock_check(success_level=0)
        result = resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.mock_check_type,
            perform_check_fn=mock_fn,
        )
        vitals = CharacterVitals.objects.get(character_sheet=self.sheet)
        self.assertEqual(vitals.health, 200 - result.final_damage)


class ResolveNpcAttackLevelOppositionTests(TestCase):
    """#2707 Task 6 review finding: the defence-side ``target_difficulty`` line
    had zero behavioural coverage. Every existing ``resolve_npc_attack`` test
    either hands it a bare ``MagicMock`` (``ResolveNpcAttackTests`` above, which
    ignores the difficulty argument entirely), forces the check outcome
    (``ResolveNpcAttackSituationalPerkTests``, pinning the result regardless of
    difficulty), or asserts on something else (``extra_modifiers`` in
    ``test_wind_modifier.py``, the on-hit pool in ``test_knockback.py``) — none
    observe ``target_difficulty``. A subtler inversion of the ``level=`` argument at
    that call site (e.g. sourcing the defending PC's level instead of the attacking
    NPC's) would pass the entire suite silently.

    The PC defends here, so the difficulty must come from the ATTACKING NPC's
    level, never the defending PC's. The defending PC is given its own class
    level (11), distinct from BOTH attacker levels tested (2 and 20) below —
    if the wiring were swapped to read the defender's level instead, both
    calls would return the SAME (defender-derived) difficulty rather than one
    that rises with the attacker's level, so the swap can't hide behind a
    coincidental equality.

    NOT covered here: a ``character=`` swap (sourcing the aspect-bonus lookup from
    the wrong side while ``level=`` stays correct). ``_calculate_aspect_bonus``
    returns 0 for a character with no ``CharacterPathHistory`` row, and neither
    ``CombatOpponentFactory`` (ephemeral NPC, no sheet) nor ``CharacterSheetFactory``
    (the defending PC, below) creates one — so ``aspect_bonus`` is 0 for both sides
    in this fixture, and a ``character=``-only swap would produce an identical
    number here. Catching that would need an attacker with an authored
    ``CharacterPathHistory`` + matching ``CheckTypeAspect``, which this fixture
    doesn't build.

    Uses setUp (not setUpTestData) for the same DbHolder/CombatNPC-ObjectDB
    reason as ``ResolveNpcAttackTests`` above.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        ensure_level_ladder()
        self.check_type = CheckTypeFactory(name="NPC Defense Level Opposition")

    def _resolve_and_capture_difficulty(
        self, *, attacker_level: int, defender_class_level: int
    ) -> tuple[int, object]:
        """Resolve one NPC attack; return (captured target_difficulty, opponent)."""
        from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory

        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=100)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            threat_pool=pool,
            level=attacker_level,
        )
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(
            character=sheet,
            character_class=CharacterClassFactory(),
            level=defender_class_level,
            is_primary=True,
        )
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        CharacterVitals.objects.create(character_sheet=sheet, health=200, max_health=200)
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        captured: list[int] = []

        def spy(character, check_type, *args, **kwargs) -> MagicMock:
            captured.append(kwargs.get("target_difficulty"))
            result = MagicMock()
            result.success_level = 0
            result.outcome = None
            return result

        resolve_npc_attack(npc_action, participant, self.check_type, perform_check_fn=spy)
        self.assertEqual(len(captured), 1, "expected exactly one defensive check to roll")
        return captured[0], opponent

    def test_difficulty_rises_with_attacking_opponents_level_not_defenders(self) -> None:
        low, _ = self._resolve_and_capture_difficulty(attacker_level=2, defender_class_level=11)
        high, _ = self._resolve_and_capture_difficulty(attacker_level=20, defender_class_level=11)
        self.assertGreater(high, low)

    def test_difficulty_matches_level_opposition_on_the_attacker(self) -> None:
        """Pins the exact formula (not just the direction) via the real
        ``level_opposition`` function, using the same attacker CombatOpponent
        (level + objectdb) the call site should be reading from."""
        from world.checks.services import level_opposition

        difficulty, opponent = self._resolve_and_capture_difficulty(
            attacker_level=7, defender_class_level=19
        )
        expected = level_opposition(
            self.check_type, level=opponent.level, character=opponent.objectdb
        )
        self.assertEqual(difficulty, expected)


class DefensiveFashionWiringTests(TestCase):
    """resolve_npc_attack routes the defensive check through collect_check_modifiers
    so a scene-derived fashion bonus reaches the defender's roll (#750).

    The whole point: a character whose attire matches the perceiving society's
    vogue is harder to hit/kill. Defense previously rolled with zero modifiers,
    making this structurally impossible.

    Uses setUp (not setUpTestData) for the same DbHolder reason as
    ResolveNpcAttackTests, and because the area-room / fashion chain are simplest
    to build per-test.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        from evennia_extensions.factories import ObjectDBFactory
        from evennia_extensions.models import RoomProfile
        from world.areas.constants import AreaLevel
        from world.areas.factories import AreaFactory
        from world.checks.factories import CheckTypeFactory
        from world.items.constants import BodyRegion, EquipmentLayer
        from world.items.factories import (
            EquippedItemFactory,
            FashionStyleBonusFactory,
            FashionStyleFactory,
            ItemFacetFactory,
            ItemInstanceFactory,
            ItemTemplateFactory,
            QualityTierFactory,
            TemplateSlotFactory,
        )
        from world.magic.factories import FacetFactory
        from world.mechanics.factories import ModifierTargetFactory
        from world.realms.models import Realm
        from world.scenes.factories import SceneFactory
        from world.societies.factories import SocietyFactory

        RoomProfile.flush_instance_cache()

        # --- fashion chain: an item carrying an in-vogue facet, worn by the PC ---
        quality = QualityTierFactory(name="DefenseCommon", stat_multiplier=1.0)
        facet = FacetFactory(name="DefenseFacetIn")
        template = ItemTemplateFactory(name="DefenseTestItem")
        TemplateSlotFactory(
            template=template,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        item = ItemInstanceFactory(template=template, quality_tier=quality)
        ItemFacetFactory(item_instance=item, facet=facet, attachment_quality_tier=quality)
        self.sheet = CharacterSheetFactory(character__db_key="DefenseChar")
        EquippedItemFactory(
            character=self.sheet,
            item_instance=item,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )

        # --- a defensive CheckType with a scoped ModifierTarget (so fashion lands) ---
        self.check_type = CheckTypeFactory(name="DefenseCheck")
        self.target = ModifierTargetFactory(name="DefenseTarget", target_check_type=self.check_type)

        # --- style puts the facet in vogue; society adopts the style ---
        style = FashionStyleFactory(name="DefenseStyle")
        style.in_vogue_facets.add(facet)
        FashionStyleBonusFactory(fashion_style=style, target=self.target, weight=1)
        realm = Realm.objects.create(name="DefenseRealm")
        self.society = SocietyFactory(
            name="DefenseSociety", realm=realm, current_fashion_style=style
        )

        # --- scene located in an area dominated by that society ---
        area = AreaFactory(
            name="Defense Ward",
            level=AreaLevel.WARD,
            realm=realm,
            dominant_society=self.society,
        )
        area_room = ObjectDBFactory(
            db_key="Defense Room",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        RoomProfile.objects.update_or_create(objectdb=area_room, defaults={"area": area})
        self.scene = SceneFactory(room=area_room)

        # --- encounter wired to the scene ---
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
            scene=self.scene,
        )
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=100)
        opponent = CombatOpponentFactory(encounter=self.encounter, threat_pool=pool)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.sheet,
        )
        CharacterVitals.objects.create(character_sheet=self.sheet, health=200, max_health=200)
        self.npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        self.npc_action.targets.add(self.participant)

    def _spy(self) -> tuple:
        """A perform_check spy that records the extra_modifiers it was handed."""
        captured: dict = {}

        def spy(character, check_type, *args, **kwargs) -> MagicMock:
            captured["extra_modifiers"] = kwargs.get("extra_modifiers", 0)
            result = MagicMock()
            result.success_level = 0
            result.outcome = None
            return result

        return spy, captured

    def test_defense_receives_scene_fashion_bonus(self) -> None:
        """The defensive roll is handed the fashion bonus derived from the scene."""
        from world.items.constants import FASHION_MATCH_BASE

        spy, captured = self._spy()
        resolve_npc_attack(
            self.npc_action,
            self.participant,
            self.check_type,
            perform_check_fn=spy,
        )
        self.assertEqual(captured["extra_modifiers"], FASHION_MATCH_BASE)


class ResolveNpcAttackSituationalPerkTests(TestCase):
    """The defense-side situation seam (#2536 slice 3, Task 6): ``resolve_npc_attack``
    threads a ``SituationContext`` (holder/subject = defender, attacker = the NPC's
    ``CombatOpponent``) into the REAL ``perform_check`` (no ``perform_check_fn``
    override), so ``BOTCH_IMMUNITY``/``TIER_FLOOR`` situational perks — including
    ``ATTACKER_AFFINITY``-gated ones — live on the PC's defensive roll.

    Not ``setUpTestData`` — factories here create Evennia ``ObjectDB`` instances
    (``DbHolder``, not deepcopyable), same rationale as ``ResolveNpcAttackTests``
    above and ``OutcomeGuaranteeTests`` (``world/checks/tests/test_outcome_guarantees.py``),
    whose ``_chart``/force-outcome pattern this mirrors.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        self.character = CharacterFactory()
        self.sheet = CharacterSheetFactory(character=self.character)
        self.check_type = CheckTypeFactory(name="NPC Defense Guarantee")
        ResultChart.clear_cache()

        self.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet
        )
        CharacterVitals.objects.create(character_sheet=self.sheet, health=200, max_health=200)

        self.pool = ThreatPoolFactory()
        self.entry = ThreatPoolEntryFactory(pool=self.pool, base_damage=100)

        self.covenant = CovenantFactory()
        self.role = CovenantRoleFactory(covenant_type=self.covenant.covenant_type)
        CharacterCovenantRoleFactory(
            character_sheet=self.sheet,
            covenant=self.covenant,
            covenant_role=self.role,
            engaged=True,
        )

    def _chart(self, *levels: int) -> tuple[ResultChart, dict[int, object]]:
        """One rank-0 chart with one outcome per success_level, roll bands stacked
        (mirrors ``OutcomeGuaranteeTests._chart``)."""
        chart = ResultChartFactory(rank_difference=0)
        outcomes = {}
        lo = 1
        for level in levels:
            outcome = CheckOutcomeFactory(name=f"L{level}", success_level=level)
            ResultChartOutcomeFactory(chart=chart, outcome=outcome, min_roll=lo, max_roll=lo + 9)
            outcomes[level] = outcome
            lo += 10
        return chart, outcomes

    def _npc_action(self, *, affinity: Affinity | None = None) -> CombatOpponentAction:
        opponent = CombatOpponentFactory(
            encounter=self.encounter, threat_pool=self.pool, affinity=affinity
        )
        action = CombatOpponentAction.objects.create(
            opponent=opponent, round_number=1, threat_entry=self.entry
        )
        action.targets.add(self.participant)
        return action

    def test_botch_immunity_perk_suppresses_forced_botch_on_defense(self) -> None:
        """A BOTCH_IMMUNITY perk on the defender's engaged role means a forced
        botch on the defensive roll comes out a plain (least-bad) non-botch —
        a Stalwart Defender cannot botch a block while their perk holds.
        """
        _chart, outcomes = self._chart(-2, -1, 1)
        VowSituationalPerkFactory(
            covenant_role=self.role,
            effect_kind=PerkEffectKind.BOTCH_IMMUNITY,
            beneficiary=PerkBeneficiary.SELF,
        )
        action = self._npc_action()

        with force_check_outcome(outcomes[-2]):
            result = resolve_npc_attack(action, self.participant, self.check_type)

        self.assertGreater(result.success_level, BOTCH_SUCCESS_LEVEL_MAX)
        self.assertEqual(result.success_level, -1)

    def test_attacker_affinity_tier_floor_binds_only_vs_authored_matching_opponent(self) -> None:
        """A TIER_FLOOR perk gated on ATTACKER_AFFINITY (authored affinity=ABYSSAL,
        #2623 spec §2 — a required param) raises the defender's forced failure to
        the floor only when the attacking opponent is authored Abyssal — an
        otherwise-identical non-Abyssal attacker leaves the outcome untouched.
        """
        _chart, outcomes = self._chart(-1, 0, 1)
        perk = VowSituationalPerkFactory(
            covenant_role=self.role,
            effect_kind=PerkEffectKind.TIER_FLOOR,
            floor_success_level=1,
            beneficiary=PerkBeneficiary.SELF,
        )
        VowSituationalPerkSituationFactory(
            perk=perk,
            situation=Situation.ATTACKER_AFFINITY,
            affinity=ensure_canonical_affinities()[2],
        )

        abyssal_action = self._npc_action(affinity=ensure_canonical_affinities()[2])
        with force_check_outcome(outcomes[-1]):
            bound_result = resolve_npc_attack(abyssal_action, self.participant, self.check_type)
        self.assertEqual(bound_result.success_level, 1)

        non_abyssal_action = self._npc_action(affinity=ensure_canonical_affinities()[0])
        with force_check_outcome(outcomes[-1]):
            unbound_result = resolve_npc_attack(
                non_abyssal_action, self.participant, self.check_type
            )
        self.assertEqual(unbound_result.success_level, -1)


class ResolveNpcAttackConditionJourneyTests(TestCase):
    """#3384: a condition on the ATTACKING opponent lowers the difficulty its
    attack presents to the defending PC's roll -- the NPC "attacks worse."

    Drives the real ``perform_check`` (no ``perform_check_fn`` override) through
    ``resolve_npc_attack``, the same seam ``ResolveNpcAttackLevelOppositionTests``
    exercises for the level-only term. Not ``setUpTestData`` for the same
    DbHolder/CombatNPC-ObjectDB reason as ``ResolveNpcAttackTests`` above.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        seed_check_resolution_tables()
        self.check_type = CheckTypeFactory(name="NPC Defense Condition Journey")
        self.character_class = CharacterClassFactory()
        CheckType.flush_instance_cache()
        ResultChart.clear_cache()

    def _defense_success_level(self, *, roll: int, opponent_condition=None) -> int:
        """Resolve one NPC attack (level 15) against a fresh PC (also level 15);
        return the defender's CheckResult.success_level. ``opponent_condition``
        (#3384), when given, is applied to the attacking opponent's ObjectDB
        before the attack resolves."""
        encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, base_damage=100)
        opponent = CombatOpponentFactory(encounter=encounter, threat_pool=pool, level=15)
        if opponent_condition is not None:
            ConditionInstanceFactory(target=opponent.objectdb, condition=opponent_condition)
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(
            character=sheet,
            character_class=self.character_class,
            level=15,
            is_primary=True,
        )
        participant = CombatParticipantFactory(encounter=encounter, character_sheet=sheet)
        CharacterVitals.objects.create(character_sheet=sheet, health=200, max_health=200)
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent, round_number=1, threat_entry=entry
        )
        npc_action.targets.add(participant)

        with patch("world.checks.services.random.randint", return_value=roll):
            result = resolve_npc_attack(npc_action, participant, self.check_type)
        return result.success_level

    def test_a_condition_on_the_attacking_opponent_makes_the_pc_defend_more_easily(self) -> None:
        """The debuffed NPC 'attacks worse': across a spread of rolls, the PC's
        defense success_level is strictly higher with the condition than without
        it -- the defense-side mirror of the offense journey's
        ``test_a_condition_on_the_opponent_makes_it_easier_to_hit``.

        The condition's penalty (-70) takes the level-15 opponent's 130-point baseline to 60,
        close to a level-1 attacker's own level baseline swing (the ephemeral opponent has
        no CharacterPathHistory row, so the aspect bonus is 0 either way).
        """
        staggered = ConditionTemplateFactory(name="JourneyDefenseStaggered")
        ConditionCheckModifierFactory(
            condition=staggered,
            check_type=self.check_type,
            modifier_value=-70,
        )
        rolls = [20, 50, 85]

        control = [self._defense_success_level(roll=roll) for roll in rolls]
        conditioned = [
            self._defense_success_level(roll=roll, opponent_condition=staggered) for roll in rolls
        ]

        for hit_conditioned, hit_control in zip(conditioned, control, strict=True):
            self.assertGreater(hit_conditioned, hit_control)
        self.assertTrue(
            any(c - h >= 2 for c, h in zip(conditioned, control, strict=True)),
            "expected at least one roll to clear a full outcome tier, not a hair's difference",
        )
