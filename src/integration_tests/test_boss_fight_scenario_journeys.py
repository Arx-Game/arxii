"""The shared boss scenario every combat journey of #5424 varies (#5424, spec "Test seams").

``BossFightScenarioCase`` builds one fight once, in ``setUpTestData``, and each test changes one
piece of it inside its own savepoint: bind a tank to a barrier vow, point the boss at the swarm
entry, force a roll, pull a thread, swap in gear the vow does not cover. Nothing is rebuilt per
test, and nothing a test does outlasts it. A test that checks one rule of the cast, the damage
or the defense is a variation of this class, not a new scenario and not a unit test.

What the scenario holds:

- a boss with 3 phases, a break bar, vulnerability windows and a lieutenant, and a combo two of
  the party know, and a finisher the same two build up to over two rounds;
- one threat entry per attack shape: a swarm of small hits, one big blow, a condition applier
  and a hold. The first two and the hold sit in a pool of their own, so a test points the boss
  at one by setting ``boss.threat_pool``; the condition applier is in the boss's own pool;
- three tanks, each in a covenant role with a vow of one defense style (evasion, mitigation,
  barrier) and light armor their vow covers;
- one character with no threads and no covenant, the baseline the others outclass;
- a caster with a covenant vow, a thread to a relationship, resonances with balance to burn,
  the situations that kindle them, Fury configured, and an Ultimate known.

The identity map is the trap. A model instance held on the class outlives the test that
changed it, and ``setUpTestData`` leaves a warm map behind it. So the class keeps only primary
keys, the last line of ``setUpTestData`` flushes the idmapper, and every accessor re-fetches by
key. ``open_fight`` is a separate step from the build, so a later test can run a pre-fight
step (a cynosure bonus, a weakness hunt, an ambush warning) before round 1.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.combat.factories import BossFightScenarioFactory
from world.combat.models import (
    BossPhase,
    CombatEncounter,
    CombatOpponent,
    ComboDefinition,
    ThreatPoolEntry,
)
from world.combat.services.declarations.declaration_phase import begin_declaration_phase
from world.covenants.constants import CovenantType, DefenseStyle
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    engage_vow_with_thread,
    give_combat_style,
)
from world.covenants.models import CharacterCovenantRole
from world.covenants.perks.constants import Situation
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.magic.factories import (
    CharacterResonanceFactory,
    FuryConfigFactory,
    FuryTierFactory,
    KindlingSituationFactory,
    KnownUltimateFactory,
    ResonanceFactory,
    ThreadFactory,
    UltimateTechniqueFactory,
)
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables

#: The defense style each tank's vow serves, keyed the way ``tank(style)`` is asked.
TANK_STYLES: dict[str, str] = {
    "evasion": DefenseStyle.EVASION,
    "mitigation": DefenseStyle.GEAR_SOAK,
    "barrier": DefenseStyle.BARRIER,
}

#: Tenths of its armor each style counts (#4759): evasion half, the others all of it.
TANK_ARMOR_TENTHS: dict[str, int] = {"evasion": 5, "mitigation": 10, "barrier": 5}

TANK_ARMOR_SOAK = 4
VOW_THREAD_LEVEL = 10


class BossFightScenarioCase(JourneyCase):
    """Base class of every boss-fight journey: one scenario, built once, varied per test."""

    boss_pk: int
    encounter_pk: int
    caster_pk: int
    unthreaded_pk: int
    combo_pk: int
    finisher_pk: int
    tank_pks: dict[str, int]
    threat_entry_pks: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()
        room = cls.make_room("The Boss Hall")

        caster = cls.make_player("Scenario Caster", room=room)
        tanks = {
            style: cls.make_player(f"Scenario {style.title()} Tank", room=room)
            for style in TANK_STYLES
        }
        unthreaded = cls.make_player("Scenario Bare", room=room)

        # The first two sheets learn the combo: the caster and the evasion tank.
        sheets = [caster.sheet_data, *(tank.sheet_data for tank in tanks.values())]
        sheets.append(unthreaded.sheet_data)
        scenario = BossFightScenarioFactory.create_full(sheets=sheets, room=room)

        covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        for style, tank in tanks.items():
            cls._swear_tank(tank, style, covenant)
        cls._arm_caster(caster, covenant)
        FuryConfigFactory()
        FuryTierFactory()

        cls.boss_pk = scenario.opponent.pk
        cls.encounter_pk = scenario.encounter.pk
        cls.combo_pk = scenario.combo.pk
        cls.finisher_pk = scenario.finisher.pk
        cls.caster_pk = caster.pk
        cls.unthreaded_pk = unthreaded.pk
        cls.tank_pks = {style: tank.pk for style, tank in tanks.items()}
        cls.threat_entry_pks = {
            "swarm": scenario.swarm_entry.pk,
            "blow": scenario.blow_entry.pk,
            "condition": scenario.condition_entry.pk,
            "hold": scenario.hold_entry.pk,
        }
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    @staticmethod
    def _swear_tank(tank: ObjectDB, style: str, covenant) -> None:
        """A tank sworn to a vow of one defense style, in light armor that vow covers."""
        sheet = tank.sheet_data
        vow = CovenantRoleFactory(name=f"Scenario {style.title()} Vow")
        give_combat_style(
            sheet,
            roles=[vow],
            kinds=[GearArchetype.LIGHT_ARMOR],
            name=f"Scenario {style.title()} Style",
            defense_style=TANK_STYLES[style],
            armor_share_tenths=TANK_ARMOR_TENTHS[style],
        )
        engage_vow_with_thread(sheet, vow, covenant=covenant, thread_level=VOW_THREAD_LEVEL)
        template = ItemTemplateFactory(
            name=f"Scenario {style.title()} Jerkin",
            gear_archetype=GearArchetype.LIGHT_ARMOR,
            base_armor_soak=TANK_ARMOR_SOAK,
            max_durability=30,
        )
        EquippedItemFactory(
            character=sheet,
            item_instance=ItemInstanceFactory(template=template, durability=30),
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        tank.equipped_items.invalidate()

    @staticmethod
    def _arm_caster(caster: ObjectDB, covenant) -> None:
        """A caster with a vow, a thread to a relationship, resonances to burn and an Ultimate."""
        sheet = caster.sheet_data
        covenant_resonance = ResonanceFactory(name="Scenario Covenant Resonance")
        bond_resonance = ResonanceFactory(name="Scenario Bond Resonance")
        engage_vow_with_thread(
            sheet,
            CovenantRoleFactory(name="Scenario Caster Vow"),
            covenant=covenant,
            thread_level=VOW_THREAD_LEVEL,
            resonance=covenant_resonance,
        )
        ThreadFactory(
            owner=sheet,
            resonance=bond_resonance,
            as_track_thread=True,
            level=VOW_THREAD_LEVEL,
        )
        for resonance in (covenant_resonance, bond_resonance):
            CharacterResonanceFactory(character_sheet=sheet, resonance=resonance, with_balance=True)
        # The two situations the spec names: a relationship's thread in danger, and a covenant
        # in bad shape. Each kindles the resonances of her own thread, so neither names one.
        KindlingSituationFactory(
            resonance=None, situation=Situation.THREAD_TIE_IN_DANGER, strength=1
        )
        KindlingSituationFactory(
            resonance=None, situation=Situation.COVENANT_IN_BAD_SHAPE, strength=1
        )
        KnownUltimateFactory(character=sheet, technique=UltimateTechniqueFactory())

    # -- re-fetching by key: the class holds no model instance ----------------

    def boss(self) -> CombatOpponent:
        return CombatOpponent.objects.get(pk=self.boss_pk)

    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    def combo(self) -> ComboDefinition:
        return ComboDefinition.objects.get(pk=self.combo_pk)

    def finisher(self) -> ComboDefinition:
        """The combo that two rounds of set-ups build up to."""
        return ComboDefinition.objects.get(pk=self.finisher_pk)

    def tank(self, style: str) -> ObjectDB:
        """The tank whose vow serves ``style``: ``"evasion"``, ``"mitigation"`` or ``"barrier"``."""
        return ObjectDB.objects.get(pk=self.tank_pks[style])

    def unthreaded(self) -> ObjectDB:
        """The character with no threads and no covenant."""
        return ObjectDB.objects.get(pk=self.unthreaded_pk)

    def caster(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.caster_pk)

    def threat(self, kind: str) -> ThreatPoolEntry:
        """The boss's threat entry of one shape: ``"swarm"``, ``"blow"``, ``"condition"``
        or ``"hold"``."""
        return ThreatPoolEntry.objects.get(pk=self.threat_entry_pks[kind])

    # -- the pre-fight step ------------------------------------------------

    def open_fight(self) -> CombatEncounter:
        """Start round 1, as the game does between rounds. The build leaves the fight at
        round 0, so a test can run a pre-fight step first."""
        begin_declaration_phase(self.encounter())
        return self.encounter()


class BossFightScenarioBuildsOnceJourney(BossFightScenarioCase):
    def test_scenario_builds_once_and_fight_opens(self) -> None:
        self.assertEqual(self.encounter().round_number, 0)

        encounter = self.open_fight()

        self.assertEqual(encounter.round_number, 1)
        self.assertEqual(encounter.status, RoundStatus.DECLARING)
        self.assertEqual(BossPhase.objects.filter(opponent=self.boss()).count(), 3)
        for style, pk in self.tank_pks.items():
            vow = CharacterCovenantRole.objects.get(character_sheet_id=pk, engaged=True)
            self.assertEqual(vow.covenant_role.name, f"Scenario {style.title()} Vow")
        self.assertEqual(set(self.threat_entry_pks), {"swarm", "blow", "condition", "hold"})
