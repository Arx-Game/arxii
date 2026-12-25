"""Fuzz: with a block between two characters, no request from one writes a row the other answers.

From issue #5846: the Block window says "You won't see or be targeted by them", so whichever
of the two set the block, whether it covers the whole account, and whether either wears a
mask, a trade, a treatment, an anima ritual, a ritual invitation and a cast are each refused
before anything is written. With no block, the same call writes its row.
"""

from __future__ import annotations

from collections.abc import Callable

from django.core.exceptions import ValidationError
from django.test import tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.conditions import TreatConditionAction
from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.items.trade.exceptions import TradeNotReceptive
from world.items.trade.models import TradeSession
from world.items.trade.services import propose_trade
from world.magic.constants import ParticipationRule
from world.magic.exceptions import SessionInviteClosedError
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    RitualFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import RitualSession
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.anima_ritual_action import ANIMA_RITUAL_ACTION_KEY
from world.magic.services.sessions import draft_session
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import create_action_request
from world.scenes.block_services import create_block
from world.scenes.cast_services import request_technique_cast
from world.scenes.factories import SceneFactory
from world.scenes.services import active_persona_for_sheet, create_mask
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart

#: Each example builds its own two people.
FEWER = settings(max_examples=25)

KINDS = ("trade", "treatment", "anima ritual", "ritual invitation", "cast")
ROWS = {
    "trade": TradeSession,
    "treatment": SceneActionRequest,
    "anima ritual": SceneActionRequest,
    "ritual invitation": RitualSession,
    "cast": SceneActionRequest,
}


@tag("postgres")
class NoRequestCrossesABlock(HypothesisTestCase):
    def _asks(self, kind: str, masks: tuple[bool, bool], blocker: str | None) -> Callable[[], None]:
        """Two players in one scene, ``blocker`` of them blocking; the request, not yet made."""
        flush_cache()
        ResultChart.clear_cache()
        seed_check_resolution_tables()
        room = JourneyCase.make_room("The Lantern")
        sender = JourneyCase.make_player("Maren", room=room)
        target = JourneyCase.make_player("Tobin", room=room)
        scene = SceneFactory(room=room)
        faces = []
        for person, masked, name in ((sender, masks[0], "Heron"), (target, masks[1], "Figure")):
            if masked:
                create_mask(person.sheet_data, name=name)
            faces.append(active_persona_for_sheet(person.sheet_data))
        mine, theirs = faces
        if blocker is not None:
            own, other, player = (
                (mine, theirs, sender) if blocker == "sender" else (theirs, mine, target)
            )
            create_block(
                blocker_account=player.db_account,
                blocker_persona=own,
                blocked_persona=other,
                reason="fuzz",
                account_level=self.account_level,
            )
        if kind == "trade":
            return lambda: propose_trade(sender.sheet_data, target.sheet_data)
        if kind == "ritual invitation":
            circle = RitualFactory(participation_rule=ParticipationRule.FORMATION)
            return lambda: draft_session(
                ritual=circle,
                initiator=sender.sheet_data,
                proposed_terms="",
                session_kwargs={},
                invitee_sheets=[target.sheet_data],
                session_references=[],
                initiator_participant_kwargs={},
                initiator_references=[],
                expires_at=scene.date_started,
            )
        if kind == "cast":
            CharacterAnimaFactory(character=sender.sheet_data, current=20, maximum=20)
            technique = TechniqueFactory(
                effect_type=BinaryEffectTypeFactory(),
                damage_profile=False,
                action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            )
            # A ward, which reaches somebody else.
            TechniqueAppliedConditionFactory(
                technique=technique, target_kind=ConditionTargetKind.ALLY
            )
            grant_technique(sender.sheet_data.primary_persona, technique)
            return lambda: request_technique_cast(
                scene=scene, initiator_persona=mine, target_persona=theirs, technique=technique
            )
        key = TreatConditionAction.key if kind == "treatment" else ANIMA_RITUAL_ACTION_KEY
        return lambda: create_action_request(
            scene=scene, initiator_persona=mine, target_persona=theirs, action_key=key
        )

    @FEWER
    @given(
        kind=st.sampled_from(KINDS),
        masks=st.tuples(st.booleans(), st.booleans()),
        blocker=st.sampled_from(("sender", "target", None)),
        account_level=st.booleans(),
    )
    def test_a_block_writes_no_row_to_answer(
        self, kind: str, masks: tuple[bool, bool], blocker: str | None, account_level: bool
    ) -> None:
        self.account_level = account_level
        ask = self._asks(kind, masks, blocker)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            if blocker is None:
                ask()
            else:
                with self.assertRaises(
                    (ValidationError, TradeNotReceptive, SessionInviteClosedError)
                ):
                    ask()
        self.assertEqual(ROWS[kind].objects.count(), 0 if blocker else 1)
