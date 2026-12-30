"""Journeys for what else a staff-held Story NPC answers for itself (#5439).

``test_staff_held_npc_answers_journeys.py`` covers the social actions. This file covers the
other places the spec says a Story NPC that a staff account plays is treated as a player
character is: feeding on it, taking it into service, coercing it, sending it away.

The scene is The Lantern. Hobb is a player character. Galleron is a Story NPC a staff member
plays and Tam a Story NPC a GM plays. The expected sentences and states come from the spec on
#5439, not from what the code prints:

- feeding on a staff-held NPC opens a request that waits for the staff member, and the direct
  action refuses with a pointer at consent; a GM-held NPC is fed on at once;
- a staff-held NPC cannot be taken into service, coerced or sent away; a GM-held NPC can be.
"""

from __future__ import annotations

from django.test import tag

from actions.factories import ActionTemplateFactory
from actions.player_interface import get_player_actions
from integration_tests.harness import JourneyCase
from world.assets.constants import AssetAcquisitionSource
from world.assets.models import NPCAsset
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.distinctions.factories import CharacterDistinctionFactory
from world.magic.factories import CharacterAnimaFactory
from world.magic.models import CharacterAnima
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.secrets.factories import LeverageFactory
from world.species.appetites import FEEDING_ACTION_KEYS, NO_APPETITE
from world.species.factories import ensure_appetite_distinctions

WAITING = r"Awaiting their response \(request #\d+\)\."
SERVICE_REFUSAL = "They have a will of their own; you cannot take them into service."
SEND_AWAY_REFUSAL = "They have a will of their own; you cannot send them away."
COERCE_REFUSAL = "They're being played; press them with blackmail, where they answer."
FEED_REFUSAL = "goes through their consent"


def persona_of(character):
    return character.sheet_data.primary_persona


class _TheLantern(JourneyCase):
    """Hobb is a player character, Galleron a staff-held Story NPC and Tam a GM-held one."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.hobb = self.make_player("Hobb", room=self.room)
        npc_shelf = RosterFactory(roster_type=RosterType.NPC)
        self.galleron = self.make_player("Galleron", room=self.room)
        self.galleron.sheet_data.roster_entry.move_to_roster(npc_shelf)
        staff = self.account_of(self.galleron)
        staff.is_staff = True
        staff.save()
        self.tam = self.make_player("Tam", room=self.room)
        self.tam.sheet_data.roster_entry.move_to_roster(npc_shelf)
        self.scene = SceneFactory(room=self.room)
        for played in (self.hobb, self.galleron, self.tam):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(played))


@tag("regression")
class FeedingOnAStaffHeldNpc(_TheLantern):
    """Hobb has a blood appetite; Galleron's player is staff and Tam's is not."""

    def setUp(self) -> None:
        super().setUp()
        blood, _essence = ensure_appetite_distinctions()
        CharacterDistinctionFactory(character=self.hobb.sheet_data, distinction=blood)
        for who in (self.hobb, self.galleron, self.tam):
            CharacterAnimaFactory(character=who.sheet_data, current=10, maximum=10)

    def anima_of(self, character) -> int:
        return CharacterAnima.objects.get(character=character.sheet_data).current

    def test_feed_opens_a_request_that_waits_for_the_staff_member(self) -> None:
        """Regression for #5439. Hobb's bite waits for Galleron's player and drains nothing."""
        told = self.telnet(self.hobb, "feed Galleron")

        self.assertRegex(told, WAITING)
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)
        self.assertEqual(self.anima_of(self.galleron), 10)

    def test_someone_with_no_appetite_is_refused_and_not_offered_it(self) -> None:
        """Regression for #6115. Galleron has no appetite. He was offered Feed and Drain, and
        a request to feed on Hobb opened."""
        for key in FEEDING_ACTION_KEYS:
            ActionTemplateFactory(key=key, name=key.title(), category="social")
        told = self.telnet(self.galleron, "feed Hobb")

        self.assertIn(NO_APPETITE, told)
        self.assertFalse(SceneActionRequest.objects.exists())
        offered = {
            who: {action.ref.registry_key for action in get_player_actions(who)}
            for who in (self.hobb, self.galleron)
        }
        self.assertLessEqual(FEEDING_ACTION_KEYS, offered[self.hobb])
        self.assertTrue(FEEDING_ACTION_KEYS.isdisjoint(offered[self.galleron]))

    def test_the_direct_action_refuses_with_a_pointer_at_consent(self) -> None:
        """Regression for #5439. The registry action will not feed on a staff-held NPC."""
        result = self.web(self.hobb, "feed", target_character=self.galleron, amount_mode="DRINK")

        self.assertFalse(result.detail.success)
        self.assertIn(FEED_REFUSAL, result.detail.message)
        self.assertEqual(self.anima_of(self.galleron), 10)

    def test_a_gm_held_npc_is_fed_on_at_once(self) -> None:
        """The rule ADR-4418 set is unchanged for a Story NPC a GM plays."""
        self.telnet(self.hobb, "feed Tam")

        self.assertFalse(SceneActionRequest.objects.exists())
        self.assertLess(self.anima_of(self.tam), 10)


class _TakingIntoService(_TheLantern):
    """Hobb has charmed both Galleron and Tam, so only who plays them can stand in the way."""

    def setUp(self) -> None:
        super().setUp()
        charm = ConditionTemplateFactory(
            name="Won Over",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=CheckTypeFactory(name="Won Over Break"),
        )
        for npc in (self.galleron, self.tam):
            ConditionInstanceFactory(
                target=npc, condition=charm, source_character=self.hobb, severity=4
            )


@tag("regression")
class TakingAStaffHeldNpcIntoService(_TakingIntoService):
    def test_retain_refuses_a_staff_held_npc_and_takes_a_gm_held_one(self) -> None:
        """Regression for #5439. Hobb's charm does not reach a staff member's NPC."""
        told = self.telnet(self.hobb, "sway retain Galleron=informant")

        self.assertIn(SERVICE_REFUSAL, told)
        self.assertFalse(NPCAsset.objects.filter(asset_persona=persona_of(self.galleron)).exists())

        self.telnet(self.hobb, "sway retain Tam=informant")

        asset = NPCAsset.objects.get(asset_persona=persona_of(self.tam))
        self.assertEqual(asset.acquisition_source, AssetAcquisitionSource.CHARM)

    def test_the_web_action_gives_the_same_refusal(self) -> None:
        """Regression for #5439. The web client's charm action reads the same sentence."""
        result = self.web(
            self.hobb,
            "charm_asset",
            target_persona_id=persona_of(self.galleron).pk,
            role_context="informant",
        )

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, SERVICE_REFUSAL)

    def test_send_away_refuses_a_staff_held_npc_and_sends_a_gm_held_one(self) -> None:
        """Regression for #5439. Galleron stays in the room; Tam leaves at Hobb's word."""
        told = self.telnet(self.hobb, "sway dismiss Galleron")

        self.assertIn(SEND_AWAY_REFUSAL, told)
        self.galleron.refresh_from_db()
        self.assertEqual(self.galleron.db_location_id, self.room.pk)

        self.telnet(self.hobb, "sway dismiss Tam")

        self.tam.refresh_from_db()
        self.assertIsNone(self.tam.db_location)


@tag("regression")
class CoercingAStaffHeldNpc(_TheLantern):
    """Hobb holds leverage over both Galleron and Tam."""

    def setUp(self) -> None:
        super().setUp()
        for npc in (self.galleron, self.tam):
            LeverageFactory(holder_sheet=self.hobb.sheet_data, subject_sheet=npc.sheet_data)

    def coerce(self, npc):
        return self.web(
            self.hobb, "coerce", target_persona_id=persona_of(npc).pk, role_context="informant"
        )

    def test_a_staff_held_npc_is_refused_and_a_gm_held_one_is_coerced(self) -> None:
        """Regression for #5439. Blackmail is where a staff member's NPC answers."""
        refused = self.coerce(self.galleron)

        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, COERCE_REFUSAL)
        self.assertFalse(NPCAsset.objects.filter(asset_persona=persona_of(self.galleron)).exists())

        coerced = self.coerce(self.tam)

        self.assertTrue(coerced.detail.success, coerced.detail.message)
        asset = NPCAsset.objects.get(asset_persona=persona_of(self.tam))
        self.assertEqual(asset.acquisition_source, AssetAcquisitionSource.COERCION)
