"""Tests for detect_clash_opportunities (Task 5.1).

One test per clash flavor. Tests verify:
  - Empty-encounter returns empty list.
  - CLASH: opposed clash-capable attacks produce a CLASH row.
  - LOCK/SUSTAINING: a lock-applying PC technique produces a LOCK row (SUSTAINING).
  - LOCK/ESCAPING: a lock-applying NPC action produces LOCK rows (ESCAPING) per target.
  - WARD: a sustained NPC attack produces a WARD row with correct ward_ends_on_round.
  - BREAK: an opponent with barrier_strength produces a BREAK row.
  - Idempotency: duplicate WARD and BREAK not recreated on second call.
  - Skip when resolution pool missing: no CLASH formed without clash_resolution_pool.
"""

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from actions.factories import ConsequencePoolFactory
from world.combat.constants import ClashFlavor, ClashStatus, LockPcRole
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import (
    Clash,
    CombatOpponentAction,
    CombatRoundAction,
)
from world.magic.factories import TechniqueFactory


class DetectClashOpportunitiesTests(TestCase):
    """Test suite for detect_clash_opportunities — one test per flavor."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _pc_action(self, *, participant, technique, opponent, round_number=1):
        """Create a CombatRoundAction for a PC."""
        return CombatRoundAction.objects.create(
            participant=participant,
            round_number=round_number,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

    def _npc_action(self, *, opponent, threat_entry, round_number=1, targets=None):
        """Create a CombatOpponentAction for an NPC."""
        action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=round_number,
            threat_entry=threat_entry,
        )
        if targets:
            for t in targets:
                action.targets.add(t)
        return action

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_no_actions_returns_empty(self):
        """Encounter with no declared actions / no barrier → empty list."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        result = detect_clash_opportunities(encounter=encounter, round_number=1)
        self.assertEqual(result, [])

    def test_clash_from_opposed_clash_capable_attacks(self):
        """PC declares clash-capable attack against NPC whose round action's threat_entry
        is also clash_capable → one CLASH formed.
        """
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()
        technique = TechniqueFactory(clash_capable=True, clash_resolution_pool=pool)
        opponent = CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)

        self._pc_action(participant=participant, technique=technique, opponent=opponent)

        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            clash_capable=True,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry)

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.flavor, ClashFlavor.CLASH)
        self.assertEqual(clash.status, ClashStatus.ACTIVE)
        self.assertEqual(clash.npc_opponent, opponent)
        self.assertEqual(clash.resolution_consequence_pool, pool)
        # The factory's technique carries one Large damage profile (a size of 50, five tenths of
        # a level) and the NPC entry has no attack size, so the larger side, five, sets both.
        self.assertEqual(clash.pc_win_threshold, 5)
        self.assertEqual(clash.npc_win_threshold, 5)
        self.assertEqual(clash.started_round, 1)

    def test_lock_sustaining_from_lock_applying_pc_technique(self):
        """PC declares a technique that applies an is_clash_lock=True condition → one
        LOCK/SUSTAINING formed with threshold = clash_lock_strength.
        """
        from world.combat.clash import detect_clash_opportunities
        from world.conditions.factories import ConditionTemplateFactory
        from world.magic.models.techniques import TechniqueAppliedCondition

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()
        technique = TechniqueFactory(clash_resolution_pool=pool)
        lock_condition = ConditionTemplateFactory(is_clash_lock=True, clash_lock_strength=8)
        TechniqueAppliedCondition.objects.create(
            technique=technique,
            condition=lock_condition,
        )
        opponent = CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)

        self._pc_action(participant=participant, technique=technique, opponent=opponent)

        # A declaration alone is not a landed grip.
        self.assertEqual(detect_clash_opportunities(encounter=encounter, round_number=1), [])
        from world.conditions.factories import ConditionInstanceFactory

        grip = ConditionInstanceFactory(
            target=opponent.objectdb,
            source_character=participant.character_sheet.character,
            condition=lock_condition,
            severity=4,
        )
        # NPC has an action this round so break-free force has a source.
        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry)

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.flavor, ClashFlavor.LOCK)
        self.assertEqual(clash.lock_pc_role, LockPcRole.SUSTAINING)
        self.assertEqual(clash.grip, grip)
        self.assertEqual(clash.pc_win_threshold, 8)
        self.assertEqual(clash.progress, 0)
        self.assertEqual(clash.resolution_consequence_pool, pool)

    def test_lock_escaping_from_lock_applying_npc_action(self):
        """NPC's round action threat_entry is is_lock_applying → one LOCK/ESCAPING per target."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        opponent = CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)

        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            is_lock_applying=True,
            clash_resolution_pool=pool,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry, targets=[participant])

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.flavor, ClashFlavor.LOCK)
        self.assertEqual(clash.lock_pc_role, LockPcRole.ESCAPING)
        self.assertEqual(clash.pc_win_threshold, 10)  # the scaffold default
        self.assertEqual(clash.progress, 5)
        self.assertEqual(clash.resolution_consequence_pool, pool)
        self.assertEqual(clash.initiator, participant.character_sheet)

    @tag("regression")
    def test_reads_that_open_clashes_are_ordered_not_left_to_the_database(self):
        """Regression for #ISSUE_TBD. Each read that opens clashes carries an ORDER BY.

        The round's clashes resolve in ``Clash.pk`` order, which is the order detection made
        them in, so that order is only fixed when detection's own reads are. Left unordered,
        PostgreSQL returns the declared actions, the opponents and a grip's targets in any
        order once one of those rows has been rewritten. SQLite returns them in one order
        with or without the ORDER BY, so this asserts the ordering on the reads themselves.
        """
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        opponent = CombatOpponentFactory(encounter=encounter)
        fighters = [CombatParticipantFactory(encounter=encounter) for _ in range(2)]
        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            is_lock_applying=True,
            clash_resolution_pool=ConsequencePoolFactory(),
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry, targets=fighters)

        with CaptureQueriesContext(connection) as captured:
            clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 2)
        # Every read of several rows: the fighters' declared actions for CLASH and for a
        # sustained LOCK, the opponents' actions for an escaped LOCK and for WARD, the
        # opponents with a barrier for BREAK, and the fighters one lock-applying action targets.
        tables = (
            "arxii_combatroundaction",
            "arxii_combatopponentaction",
            "arxii_combatopponent",
            "arxii_combatparticipant",
        )
        reads = [
            (sql.split(' FROM "', 1)[1].split('"', 1)[0], "ORDER BY" in sql[-120:])
            for sql in (query["sql"] for query in captured.captured_queries)
            if sql.startswith("SELECT") and ' FROM "' in sql and "LIMIT" not in sql
        ]
        reads = [(table, ordered) for table, ordered in reads if table in tables]
        self.assertEqual(len(reads), 6, reads)
        self.assertEqual(
            [table for table, ordered in reads if not ordered],
            [],
            "detection read these tables' rows unordered",
        )

    def test_ward_from_sustained_attack(self):
        """NPC's round action threat_entry is_sustained_attack → one WARD with
        ward_ends_on_round set correctly.
        """
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        opponent = CombatOpponentFactory(encounter=encounter)
        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            is_sustained_attack=True,
            sustained_duration_rounds=3,
            clash_resolution_pool=pool,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry, round_number=2)

        clashes = detect_clash_opportunities(encounter=encounter, round_number=2)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.flavor, ClashFlavor.WARD)
        self.assertEqual(clash.ward_ends_on_round, 5)  # round_number(2) + duration(3)
        # progress starts at pc_win_threshold (full ward integrity)
        self.assertEqual(clash.progress, clash.pc_win_threshold)
        self.assertEqual(clash.resolution_consequence_pool, pool)

    def test_ward_binds_rampart_when_target_covered(self):
        """A sustained attack whose PC target stands at a rampart-covered position
        binds clash.rampart and initializes progress from rampart.integrity, not
        pc_win_threshold (#2209).
        """
        from world.areas.positioning.constants import RampartSignature
        from world.areas.positioning.factories import (
            PositionFactory,
            RampartElementProfileFactory,
            RampartFactory,
        )
        from world.areas.positioning.services import place_in_position
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        opponent = CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)
        character = participant.character_sheet.character
        character.location = encounter.room
        character.save()
        pos = PositionFactory(room=encounter.room, name="behind_the_wall")
        place_in_position(character, pos)
        profile = RampartElementProfileFactory(signature_behavior=RampartSignature.SEAL_EDGES)
        rampart = RampartFactory(
            position=pos, element_profile=profile, integrity=17, max_integrity=30
        )

        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            is_sustained_attack=True,
            sustained_duration_rounds=3,
            clash_resolution_pool=pool,
        )
        self._npc_action(
            opponent=opponent, threat_entry=npc_entry, round_number=1, targets=[participant]
        )

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.rampart_id, rampart.pk)
        self.assertEqual(clash.progress, 17)  # rampart.integrity, not pc_win_threshold(30)
        self.assertEqual(clash.pc_win_threshold, 30)  # duration(3) * the scaffold default(10)

    def test_break_from_opponent_barrier(self):
        """Opponent with barrier_strength set → one BREAK formed."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        CombatOpponentFactory(
            encounter=encounter,
            barrier_strength=20,
            barrier_break_pool=pool,
        )

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(clashes), 1)
        clash = clashes[0]
        self.assertEqual(clash.flavor, ClashFlavor.BREAK)
        self.assertEqual(clash.pc_win_threshold, 20)
        self.assertEqual(clash.progress, 0)
        self.assertIsNone(clash.npc_win_threshold)
        self.assertEqual(clash.resolution_consequence_pool, pool)

    def test_duplicate_ward_not_recreated(self):
        """Running detection twice on the same round with a sustained attack → only ONE WARD."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        opponent = CombatOpponentFactory(encounter=encounter)
        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            is_sustained_attack=True,
            sustained_duration_rounds=3,
            clash_resolution_pool=pool,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry)

        first_run = detect_clash_opportunities(encounter=encounter, round_number=1)
        second_run = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(first_run), 1)
        self.assertEqual(len(second_run), 0)  # already exists, idempotent
        self.assertEqual(
            Clash.objects.filter(encounter=encounter, flavor=ClashFlavor.WARD).count(), 1
        )

    def test_duplicate_break_not_recreated(self):
        """Running detection twice with a standing barrier → only ONE BREAK."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        pool = ConsequencePoolFactory()

        CombatOpponentFactory(
            encounter=encounter,
            barrier_strength=10,
            barrier_break_pool=pool,
        )

        first_run = detect_clash_opportunities(encounter=encounter, round_number=1)
        second_run = detect_clash_opportunities(encounter=encounter, round_number=1)

        self.assertEqual(len(first_run), 1)
        self.assertEqual(len(second_run), 0)
        self.assertEqual(
            Clash.objects.filter(encounter=encounter, flavor=ClashFlavor.BREAK).count(), 1
        )

    def test_skips_when_no_resolution_pool(self):
        """PC attack is clash_capable but has no clash_resolution_pool → no CLASH formed."""
        from world.combat.clash import detect_clash_opportunities

        encounter = CombatEncounterFactory()
        # technique with clash_capable=True but NO clash_resolution_pool
        technique = TechniqueFactory(clash_capable=True, clash_resolution_pool=None)
        opponent = CombatOpponentFactory(encounter=encounter)
        participant = CombatParticipantFactory(encounter=encounter)

        self._pc_action(participant=participant, technique=technique, opponent=opponent)

        npc_entry = ThreatPoolEntryFactory(
            pool=opponent.threat_pool,
            clash_capable=True,
        )
        self._npc_action(opponent=opponent, threat_entry=npc_entry)

        clashes = detect_clash_opportunities(encounter=encounter, round_number=1)
        self.assertEqual(clashes, [])
        self.assertEqual(Clash.objects.filter(encounter=encounter).count(), 0)
