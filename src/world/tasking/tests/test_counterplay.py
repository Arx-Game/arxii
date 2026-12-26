"""Spy-vs-spy counterplay tests (#2820 phase 4)."""

from django.test import TestCase, tag

from evennia_extensions.factories import RoomProfileFactory
from world.assets.factories import NPCAssetFactory
from world.assets.models import NPCAsset
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.consent.constants import ANTAGONISM_CATEGORY_KEY, ConsentMode
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
)
from world.roster.factories import RosterTenureFactory
from world.scenes.factories import PersonaFactory
from world.secrets.models import Secret
from world.societies.factories import OrganizationFactory
from world.tasking.counterplay_services import (
    ConsentBlockedError,
    detect_listeners,
    flip_listener,
    plant_red_herring,
)
from world.tasking.listener_services import create_listener_post
from world.traits.factories import CheckOutcomeFactory


class CounterplayTestBase(TestCase):
    """An NPC-network listener (memberless org holds the agent) — always-on target."""

    @classmethod
    def setUpTestData(cls):
        CheckTypeFactory(name="Intimidation")
        CheckTypeFactory(name="Seduction")
        CheckTypeFactory(name="Perception")
        cls.room = RoomProfileFactory()
        cls.npc_org = OrganizationFactory()  # no PC members: staff-authored network
        cls.asset = NPCAssetFactory(promoter_persona=None, promoter_org=cls.npc_org)
        cls.handler = PersonaFactory()
        cls.actor = PersonaFactory()
        cls.win = CheckOutcomeFactory(name="counterplay win", success_level=2)

    def setUp(self):
        # Handler is an org... memberless org: use a persona-held sibling row
        # to authorize the posting instead. Simpler: post via a member-of-org
        # path is unavailable, so the handler personally co-owns the agent.
        self.handler_row = NPCAsset.objects.filter(
            promoter_persona=self.handler, asset_persona=self.asset.asset_persona
        ).first()
        if self.handler_row is None:
            self.handler_row = NPCAssetFactory(
                promoter_persona=self.handler, asset_persona=self.asset.asset_persona
            )
        self.post = create_listener_post(self.handler_row, self.room, self.handler)
        self._move(self.actor)

    def _move(self, persona):
        character = persona.character_sheet.character
        character.db_location = self.room.objectdb
        character.save()


class FlipTests(CounterplayTestBase):
    @tag("regression")
    def test_a_lie_is_not_planted_about_a_player_closed_to_antagonism(self):
        """Regression for #5034. A red herring mints a false accusation about its subject and
        never asked their consent setting, as accusing and smearing them do."""
        with force_check_outcome(self.win):
            flip_listener(self.actor, self.post)
        antagonism = SocialConsentCategoryFactory(
            key=ANTAGONISM_CATEGORY_KEY, default_mode=ConsentMode.EVERYONE
        )
        closed = RosterTenureFactory()
        SocialConsentCategoryRuleFactory(
            preference=SocialConsentPreferenceFactory(tenure=closed),
            category=antagonism,
            mode=ConsentMode.ALLOWLIST,
        )

        with self.assertRaises(ConsentBlockedError):
            plant_red_herring(
                self.actor,
                self.post,
                subject_persona=closed.roster_entry.character_sheet.primary_persona,
                content="PLACEHOLDER they meet a foreign paymaster at dusk.",
            )

        self.assertFalse(Secret.objects.exists())
        self.post.refresh_from_db()
        self.assertIsNone(self.post.pending_plant)


class DetectAndClearTests(CounterplayTestBase):
    def test_detect_reveals_agent_name_only(self):
        with force_check_outcome(self.win):
            revealed = detect_listeners(self.actor, self.room)
        self.assertEqual(len(revealed), 1)
        self.assertEqual(revealed[0]["post_id"], self.post.pk)
        self.assertNotIn("handler", revealed[0])
