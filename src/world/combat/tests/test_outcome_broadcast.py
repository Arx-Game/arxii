"""Integration: round resolution broadcasts ACTION + OUTCOME interactions.

Drives a full ``resolve_round`` over a 1-PC / 1-mook encounter (mirroring the
proven setup in ``test_round_orchestrator``) and asserts that resolution both
persists a Narrator-authored OUTCOME ``Interaction`` and pushes interactions to
the room over the WebSocket broadcast path.
"""

from unittest import mock

from django.test import TestCase

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import ObjectDBFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import (
    ActionCategory,
    OpponentTier,
)
from world.combat.factories import (
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatOpponentAction,
    CombatRoundAction,
)
from world.combat.services import resolve_round
from world.combat.test_helpers import FightSetup, seed_damage_levels
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.mechanics.factories import CharacterEngagementFactory
from world.scenes.constants import InteractionMode
from world.scenes.models import Interaction


class OutcomeBroadcastTest(FightSetup, TestCase):
    """Round resolution creates + broadcasts ACTION/OUTCOME interactions."""

    fight_options = {"pc_anima": 20, "opponents": 0}

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()
        cls.effect_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()

    def _setup_encounter(
        self, *, pc_hit_text: str = "", npc_hit_text: str = "", mook_health: int = 50
    ):
        encounter, sheet, participant = self.encounter, self.sheet, self.participant
        pool = ThreatPoolFactory()
        entry = ThreatPoolEntryFactory(pool=pool, hit_narration=npc_hit_text)
        opponent = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.MOOK,
            health=mook_health,
            max_health=mook_health,
            threat_pool=pool,
        )
        CharacterEngagementFactory(character=sheet)
        room = ObjectDBFactory(
            db_key="OutcomeBroadcastRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        sheet.character.location = room
        sheet.character.save()

        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=self.effect_attack,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            hit_narration=pc_hit_text,
        )
        CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=opponent,
        )
        npc_action = CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=1,
            threat_entry=entry,
        )
        npc_action.targets.add(participant)

        return encounter

    def test_resolution_creates_and_broadcasts_outcome(self) -> None:
        # mook_health=1: any landed hit (it always deals at least 1, #5424) defeats
        # it this round, so the encounter actually completes as VICTORY and
        # reaches _broadcast_encounter_outcome (a synchronous
        # _broadcast_to_location plus a non-web text line, #4091 fix round 4).
        # Without this, the round never completes and the test's own name
        # ("...and_broadcasts_outcome") is proven only by the unrelated,
        # always-synchronous per-action ACTION-interaction push (#4091 fix
        # round 3 -- caught as a false positive in round 2's review).
        encounter = self._setup_encounter(mook_health=1)

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        # No captureOnCommitCallbacks: the encounter-outcome push is synchronous.
        with mock.patch("world.scenes.interaction_services._broadcast_to_location") as broadcast:
            resolve_round(encounter, offense_check_fn=mock_check_fn)

        # Narrowed to the TOP-LEVEL encounter-outcome row specifically (its
        # ceremonial headline, see _ENCOUNTER_OUTCOME_HEADLINES) -- every
        # per-action attack narration is ALSO mode=OUTCOME and ALSO pushed via
        # this same mocked _broadcast_to_location, so an unscoped id set would
        # pass even with the encounter-outcome push removed (the exact false
        # positive #4091 fix round 2's review caught here).
        encounter_outcome_ids = set(
            Interaction.objects.filter(
                mode=InteractionMode.OUTCOME, content__icontains="field falls silent"
            ).values_list("pk", flat=True)
        )
        assert encounter_outcome_ids
        assert any(
            call.args[1]["id"] in encounter_outcome_ids
            and call.args[1]["mode"] == InteractionMode.OUTCOME
            for call in broadcast.call_args_list
        ), broadcast.call_args_list

    def test_authored_technique_line_heads_the_pc_outcome(self) -> None:
        encounter = self._setup_encounter(pc_hit_text="{actor} hurls a spear of rime at {target}")

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        with mock.patch("world.scenes.interaction_services._broadcast_to_location"):
            resolve_round(encounter, offense_check_fn=mock_check_fn)

        lines = list(
            Interaction.objects.filter(mode=InteractionMode.OUTCOME).values_list(
                "content", flat=True
            )
        )
        authored = [line for line in lines if "hurls a spear of rime at" in line]
        assert authored, lines
        assert "{actor}" not in authored[0]
        assert "{target}" not in authored[0]
        assert " damage" in authored[0]

    def test_authored_threat_entry_line_heads_the_npc_outcome(self) -> None:
        encounter = self._setup_encounter(npc_hit_text="{actor} rakes {target} with its claws")

        def mock_check_fn(*args, **kwargs):  # type: ignore[no-untyped-def]
            return make_check_result(2)

        with mock.patch("world.scenes.interaction_services._broadcast_to_location"):
            resolve_round(encounter, offense_check_fn=mock_check_fn)

        lines = list(
            Interaction.objects.filter(mode=InteractionMode.OUTCOME).values_list(
                "content", flat=True
            )
        )
        authored = [line for line in lines if "rakes " in line and " with its claws" in line]
        assert authored, lines
        assert "{actor}" not in authored[0]
        assert "{target}" not in authored[0]
