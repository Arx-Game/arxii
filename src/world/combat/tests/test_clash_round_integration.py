"""Integration tests for the clash post-pass wired into resolve_round (Task 5.3)."""

from __future__ import annotations

from unittest.mock import patch

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from actions.factories import ActionTemplateFactory, ConsequencePoolFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.constants import (
    ActionCategory,
    ClashActionSlot,
    ClashStatus,
    OpponentTier,
)
from world.combat.factories import (
    ClashConfigFactory,
    ClashFactory,
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    Clash,
    ClashContribution,
    ClashContributionDeclaration,
    ClashRound,
    CombatEncounter,
    CombatOpponentAction,
    CombatRoundAction,
)
from world.combat.services import resolve_round
from world.combat.test_helpers import make_fight
from world.magic.factories import (
    TechniqueFactory,
)
from world.mechanics.factories import CharacterEngagementFactory
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.traits.factories import CheckOutcomeFactory


class ResolveRoundClashIntegrationTests(SeededLevelLadderMixin, TestCase):
    """Integration tests for the clash post-pass in resolve_round.

    These tests verify that:
    - resolve_round includes clash_outcomes when clashes are active
    - detect_clash_opportunities fires during each resolve_round call
    - ClashContributionDeclaration rows are consumed and deleted per round
    - Atomic rollback works: if run_clash_round raises, the whole round rolls back
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.config_clash = ClashConfigFactory()
        cls.check_type = ActionTemplateFactory().check_type
        # Seed CheckOutcome rows used by meter-band / threshold logic.
        cls.outcome_critical = CheckOutcomeFactory(name="ri_critical", success_level=3)
        cls.outcome_great = CheckOutcomeFactory(name="ri_great", success_level=2)
        cls.outcome_success = CheckOutcomeFactory(name="ri_success", success_level=1)
        cls.outcome_partial = CheckOutcomeFactory(name="ri_partial", success_level=0)
        cls.outcome_failure = CheckOutcomeFactory(name="ri_failure", success_level=-1)
        cls.outcome_botch = CheckOutcomeFactory(name="ri_botch", success_level=-2)

    # ---------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------

    def _start_fight(self, **encounter_fields: object) -> tuple[CombatEncounter, object]:
        """A declaring round with one PC (anima, engagement, vitals) and no opponent."""
        fight = make_fight(opponents=0, pc_anima=30, **encounter_fields)
        CharacterEngagementFactory(character=fight.sheet)
        return fight.encounter, fight.participant

    def _make_technique(self) -> object:
        template = ActionTemplateFactory(check_type=self.check_type)
        return TechniqueFactory(
            intensity=5,
            control=10,
            anima_cost=3,
            action_template=template,
        )

    def _make_opponent(self, encounter: CombatEncounter) -> object:
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        return CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )

    def _add_npc_action(
        self,
        opponent: object,
        *,
        round_number: int = 1,
        clash_capable: bool = False,
    ) -> object:
        """Write a CombatOpponentAction row for the NPC."""
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(
            pool=pool,
            attack_category=ActionCategory.PHYSICAL,
            clash_capable=clash_capable,
        )
        opponent.threat_pool = pool
        opponent.save(update_fields=["threat_pool"])
        return CombatOpponentAction.objects.create(
            opponent=opponent,
            threat_entry=entry,
            round_number=round_number,
        )

    # ---------------------------------------------------------------------------
    # 1. No clashes → clash_outcomes == []
    # ---------------------------------------------------------------------------

    def test_resolve_round_with_no_clashes(self) -> None:
        """A normal resolve_round with no clashes runs without error; clash_outcomes is empty."""
        encounter, participant = self._start_fight()
        opponent = self._make_opponent(encounter)

        # Provide an NPC action so the round can proceed.
        self._add_npc_action(opponent, round_number=1)

        # Give the PC a passive (pass) action.
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
        )

        result = resolve_round(encounter)

        self.assertEqual(result.clash_outcomes, [])

    # ---------------------------------------------------------------------------
    # 2. detect_clash_opportunities fires during resolve_round
    # ---------------------------------------------------------------------------

    def test_clash_opportunity_detected_during_resolve(self) -> None:
        """When a PC and NPC both have clash-capable actions, a Clash row is created."""
        encounter, participant = self._start_fight()

        # Create an opponent with a clash-capable pool entry.
        pool = ThreatPoolFactory()
        npc_entry = ThreatPoolEntryFactory(
            pool=pool,
            clash_capable=True,
        )
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        # Write the NPC action with a clash-capable entry.
        CombatOpponentAction.objects.create(
            opponent=opponent,
            threat_entry=npc_entry,
            round_number=1,
        )

        # Build a clash-capable PC technique.
        pool_consequence = ConsequencePoolFactory()
        technique = self._make_technique()
        technique.clash_capable = True
        technique.clash_resolution_pool = pool_consequence
        technique.save(update_fields=["clash_capable", "clash_resolution_pool"])

        # PC action: clash-capable technique aimed at the opponent.
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

        result = resolve_round(encounter)

        # A Clash row should have been created.
        self.assertTrue(
            Clash.objects.filter(encounter=encounter, status=ClashStatus.ACTIVE).exists(),
            "Expected a Clash row to be created by detect_clash_opportunities.",
        )
        # The post-pass runs on the newly-created clash this same round.
        self.assertEqual(len(result.clash_outcomes), 1)

    # ---------------------------------------------------------------------------
    # 3. Declared contribution drives the meter
    # ---------------------------------------------------------------------------

    def test_declared_contribution_drives_meter(self) -> None:
        """An active Clash + a ClashContributionDeclaration → meter moves after resolve_round."""
        encounter, participant = self._start_fight()
        opponent = self._make_opponent(encounter)

        self._add_npc_action(opponent, round_number=1)

        # Create an active Clash manually.
        pool_consequence = ConsequencePoolFactory()
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            status=ClashStatus.ACTIVE,
            progress=0,
            pc_win_threshold=20,
            npc_win_threshold=20,
            resolution_consequence_pool=pool_consequence,
        )

        technique = self._make_technique()

        # Create the declaration before entering the force context (no check yet).
        ClashContributionDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=technique,
        )

        # Give the PC a regular round action so resolve_round doesn't short-circuit.
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
        )

        # Force a check outcome so the contribution has a deterministic delta.
        with force_check_outcome(self.outcome_success):
            result = resolve_round(encounter)

        # A ClashContribution row should exist (meter was driven).
        self.assertTrue(
            ClashContribution.objects.filter(
                clash_round__clash=clash,
            ).exists(),
            "Expected a ClashContribution audit row to exist after the post-pass.",
        )
        # clash_outcomes carries the result.
        self.assertEqual(len(result.clash_outcomes), 1)

        clash.refresh_from_db()
        self.assertNotEqual(clash.progress, 0, "Clash meter should have moved from 0.")

    # ---------------------------------------------------------------------------
    # 4. Declarations are deleted after the post-pass
    # ---------------------------------------------------------------------------

    def test_declarations_cleaned_up_after_post_pass(self) -> None:
        """ClashContributionDeclaration rows are deleted after round's post-pass completes."""
        encounter, participant = self._start_fight()
        opponent = self._make_opponent(encounter)

        self._add_npc_action(opponent, round_number=1)

        pool_consequence = ConsequencePoolFactory()
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            status=ClashStatus.ACTIVE,
            progress=0,
            pc_win_threshold=20,
            npc_win_threshold=20,
            resolution_consequence_pool=pool_consequence,
        )

        technique = self._make_technique()

        ClashContributionDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=technique,
        )

        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
        )

        with force_check_outcome(self.outcome_success):
            resolve_round(encounter)

        # All declarations for this round should have been deleted.
        remaining = ClashContributionDeclaration.objects.filter(
            encounter=encounter,
            round_number=1,
        ).count()
        self.assertEqual(remaining, 0, "All ClashContributionDeclaration rows should be deleted.")

    # ---------------------------------------------------------------------------
    # 4b. The post-pass does not leave its order to the database
    # ---------------------------------------------------------------------------

    @tag("regression")
    def test_contributions_resolve_in_the_order_they_were_declared(self) -> None:
        """Regression for #ISSUE_TBD. Two fighters in one clash roll in the order they declared.

        The post-pass read the round's declarations with no ORDER BY, so the database chose
        whose contribution resolved first. SQLite walks the declaration's unique index and
        names the fighter who joined the fight first; PostgreSQL names whichever row it finds
        first and changes its mind once rows are rewritten. Here the fighter who joined second
        declares first, so the order declared and the order the database prefers differ.
        """
        fight = make_fight(pcs=2, opponents=0, pc_anima=30)
        encounter = fight.encounter
        joined_first, joined_second = fight.participants
        opponent = self._make_opponent(encounter)
        self._add_npc_action(opponent, round_number=1)
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            status=ClashStatus.ACTIVE,
            progress=0,
            pc_win_threshold=20,
            npc_win_threshold=20,
            resolution_consequence_pool=ConsequencePoolFactory(),
        )
        technique = self._make_technique()
        declared_order = [joined_second, joined_first]
        for participant in declared_order:
            CharacterEngagementFactory(character=participant.character_sheet)
            ClashContributionDeclaration.objects.create(
                encounter=encounter,
                round_number=1,
                participant=participant,
                clash=clash,
                action_slot=ClashActionSlot.FOCUSED,
                technique=technique,
            )
            CombatRoundAction.objects.create(participant=participant, round_number=1)

        # One forced outcome for each fighter's roll.
        with force_check_outcome(self.outcome_success, self.outcome_success):
            resolve_round(encounter)

        resolved_order = list(
            ClashContribution.objects.filter(clash_round__clash=clash)
            .order_by("pk")
            .values_list("character_id", flat=True)
        )
        self.assertEqual(
            resolved_order,
            [participant.character_sheet_id for participant in declared_order],
            "contributions resolved in the database's order, not the order declared",
        )

    @tag("regression")
    def test_active_clashes_are_read_in_pk_order_not_left_to_the_database(self) -> None:
        """Regression for #ISSUE_TBD. The post-pass reads a fight's clashes with an ORDER BY.

        ``_resolve_clashes`` promises to drive the ACTIVE clashes in ``Clash.pk`` order, and
        each one's rolls and outcome line follow that order. The read carried no ORDER BY, so
        PostgreSQL was free to return them in any order once a clash row had been rewritten
        (every clash is rewritten each round it runs). SQLite hands rows back in pk order with
        or without the ORDER BY, so asserting the resulting order proves nothing here; this
        asserts the ordering on the read itself, as the completion counters' test does.
        """
        encounter, participant = self._start_fight()
        opponent = self._make_opponent(encounter)
        self._add_npc_action(opponent, round_number=1)
        for _ in range(2):
            ClashFactory(
                encounter=encounter,
                npc_opponent=opponent,
                status=ClashStatus.ACTIVE,
                progress=0,
                pc_win_threshold=20,
                npc_win_threshold=20,
                resolution_consequence_pool=ConsequencePoolFactory(),
            )
        CombatRoundAction.objects.create(participant=participant, round_number=1)

        with CaptureQueriesContext(connection) as captured:
            result = resolve_round(encounter)

        self.assertEqual(len(result.clash_outcomes), 2)
        # The one read that loads every ACTIVE clash of the fight with its opponent.
        clash_reads = [
            query["sql"]
            for query in captured.captured_queries
            if query["sql"].startswith('SELECT "arxii_clash"."id"')
            and 'INNER JOIN "arxii_combatopponent"' in query["sql"]
            and "LIMIT" not in query["sql"]
        ]
        self.assertEqual(len(clash_reads), 1, clash_reads)
        self.assertTrue(
            clash_reads[0].endswith('ORDER BY "arxii_clash"."id" ASC'),
            "the post-pass read the fight's active clashes unordered",
        )

    # ---------------------------------------------------------------------------
    # 5. Resolved clash appears in outcomes; subsequent rounds don't re-process
    # ---------------------------------------------------------------------------

    def test_resolved_clash_appears_in_outcomes(self) -> None:
        """A clash that crosses its threshold during the post-pass is RESOLVED and in outcomes."""
        encounter, participant = self._start_fight()
        opponent = self._make_opponent(encounter)

        self._add_npc_action(opponent, round_number=1)

        pool_consequence = ConsequencePoolFactory()
        # Set pc_win_threshold=1 so a single success resolves the clash.
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            status=ClashStatus.ACTIVE,
            progress=0,
            pc_win_threshold=1,
            npc_win_threshold=1,
            resolution_consequence_pool=pool_consequence,
        )

        technique = self._make_technique()

        ClashContributionDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=technique,
        )

        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
        )

        # Force a critical success so the clash resolves decisively.
        with force_check_outcome(self.outcome_critical):
            result = resolve_round(encounter)

        clash.refresh_from_db()
        self.assertEqual(clash.status, ClashStatus.RESOLVED, "Clash should be RESOLVED.")
        self.assertEqual(len(result.clash_outcomes), 1)

        # --- Round 2: the resolved clash is NOT re-processed ---
        encounter.round_number = 2
        encounter.status = RoundStatus.DECLARING
        encounter.save(update_fields=["round_number", "status"])

        opponent.health = 30
        opponent.save(update_fields=["health"])

        entry2 = ThreatPoolEntryFactory(pool=opponent.threat_pool)
        CombatOpponentAction.objects.create(
            opponent=opponent,
            threat_entry=entry2,
            round_number=2,
        )

        CombatRoundAction.objects.create(
            participant=participant,
            round_number=2,
        )

        result2 = resolve_round(encounter)
        self.assertEqual(
            result2.clash_outcomes,
            [],
            "No clash_outcomes expected for a RESOLVED clash in the next round.",
        )

    def test_resolved_clash_broadcasts_outcome_narration(self) -> None:
        """A clash resolving during the post-pass broadcasts a Narrator OUTCOME line (#644).

        The PC's bare CombatRoundAction (no technique) and the targetless NPC
        action never produce a "resolves" narration, so the clash outcome line
        is the only OUTCOME interaction matching that token.
        """
        encounter, participant = self._start_fight(scene=SceneFactory())
        opponent = self._make_opponent(encounter)

        self._add_npc_action(opponent, round_number=1)

        pool_consequence = ConsequencePoolFactory()
        clash = ClashFactory(
            encounter=encounter,
            npc_opponent=opponent,
            status=ClashStatus.ACTIVE,
            progress=0,
            pc_win_threshold=1,
            npc_win_threshold=1,
            resolution_consequence_pool=pool_consequence,
        )

        technique = self._make_technique()
        ClashContributionDeclaration.objects.create(
            encounter=encounter,
            round_number=1,
            participant=participant,
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=technique,
        )
        CombatRoundAction.objects.create(participant=participant, round_number=1)

        with force_check_outcome(self.outcome_critical):
            resolve_round(encounter)

        clash.refresh_from_db()
        self.assertEqual(clash.status, ClashStatus.RESOLVED, "Clash should be RESOLVED.")
        outcomes = Interaction.objects.filter(
            mode=InteractionMode.OUTCOME, content__icontains="resolves"
        )
        self.assertEqual(outcomes.count(), 1, "Expected one clash OUTCOME narration line.")

    # ---------------------------------------------------------------------------
    # 6. Atomic rollback: if run_clash_round raises, nothing persists
    # ---------------------------------------------------------------------------

    def test_atomic_rollback_on_run_clash_round_failure(self) -> None:
        """Atomic rollback: detect creates a Clash, run_clash_round raises, all rolls back."""
        encounter, participant = self._start_fight()

        # Create an opponent with a clash-capable pool entry.
        pool = ThreatPoolFactory()
        npc_entry = ThreatPoolEntryFactory(
            pool=pool,
            clash_capable=True,
        )
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        # NPC action: clash-capable.
        CombatOpponentAction.objects.create(
            opponent=opponent,
            threat_entry=npc_entry,
            round_number=1,
        )

        # Build a clash-capable PC technique.
        pool_consequence = ConsequencePoolFactory()
        technique = self._make_technique()
        technique.clash_capable = True
        technique.clash_resolution_pool = pool_consequence
        technique.save(update_fields=["clash_capable", "clash_resolution_pool"])

        # PC action: clash-capable technique aimed at the opponent.
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_action=technique,
            focused_opponent_target=opponent,
        )

        # Record the clash count before the failure.
        initial_clash_count = Clash.objects.count()

        # Patch run_clash_round to simulate failure AFTER detection runs.
        with patch(
            "world.combat.clash.run_clash_round",
            side_effect=RuntimeError("simulated clash failure"),
        ):
            with self.assertRaises(RuntimeError):
                resolve_round(encounter)

        # The transaction should have rolled back entirely.
        # No new Clash rows should exist (detection's creation was rolled back).
        final_clash_count = Clash.objects.count()
        self.assertEqual(
            final_clash_count,
            initial_clash_count,
            "Clash rows created by detection should be rolled back.",
        )

        # No ClashRound rows should exist.
        self.assertFalse(
            ClashRound.objects.exists(),
            "No ClashRound should be written when resolve_round rolls back.",
        )
