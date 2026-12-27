"""Prayers and visions (#3779): the plain log, its three qualifying conditions, the GM's answer."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase
from evennia.accounts.models import AccountDB

from actions.definitions.worship import PrayAction, SendVisionAction
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.factories import ClueFactory
from world.clues.models import CharacterClue
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.conditions.factories import ConditionTemplateFactory
from world.roster.factories import grant_test_tenure
from world.stories.factories import EpisodeFactory, StoryParticipationFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory
from world.worship.constants import (
    DireStraitsKind,
    FavorAwardKind,
    MiracleTrigger,
)
from world.worship.exceptions import (
    VisionClueNotFact,
    VisionEpisodeNotShared,
)
from world.worship.factories import (
    DevotionConfigFactory,
    FavorOutcomeAwardFactory,
    PrayerFactory,
    ShrineDetailsFactory,
    WorshippedBeingFactory,
)
from world.worship.models import DevotionStanding, Miracle, Prayer, Vision
from world.worship.prayer_services import pray, send_vision


def _soulfray_on():
    return patch("world.worship.prayer_services.get_soulfray_warning", return_value=object())


class PrayerTestBase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.being = WorshippedBeingFactory(resonance_pool=500)
        cls.room = ObjectDBFactory(db_key="Chapel", db_typeclass_path="typeclasses.rooms.Room")
        cls.profile = RoomProfileFactory(objectdb=cls.room)
        cls.sheet.character.db_location = cls.room
        cls.sheet.character.save(update_fields=["db_location"])
        CharacterVitalsFactory(character_sheet=cls.sheet, health=100, max_health=100)


class HolySitePrayerTests(PrayerTestBase):
    def test_favor_that_pays_owed_favor_first_says_so(self) -> None:
        ShrineDetailsFactory(feature_instance__room_profile=self.profile, being=self.being)
        DevotionStanding.objects.create(
            character_sheet=self.sheet, being=self.being, favor=0, owed_favor=2
        )

        outcome = pray(self.sheet, self.being, "Keep this house.", ap=15)

        # 3 base favor: 2 pay the debt first, the remaining 1 is earned.
        self.assertEqual((outcome.owed_paid, outcome.devotion_granted), (2, 1))
        standing = DevotionStanding.objects.get(character_sheet=self.sheet, being=self.being)
        standing.owed_favor = 1
        standing.save(update_fields=["owed_favor"])
        result = PrayAction().run(
            actor=self.sheet.character, being_id=self.being.pk, text="Again.", ap=5
        )
        self.assertIn("paid what you owe", result.message)


class DireStraitsTests(PrayerTestBase):
    """A prayer in dire straits is one graded roll (#4349); the result is forced each way."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.check_type = CheckTypeFactory(name="Invocation")
        cls.config = DevotionConfigFactory(invocation_check_type=cls.check_type)
        outcomes = {
            name: CheckOutcomeFactory(name=name, success_level=level)
            for name, level in CANONICAL_OUTCOME_LEVELS.items()
        }
        cls.success = outcomes["Success"]
        for kind, amount in (
            (FavorAwardKind.INTERVENTION_SPEND, 20),
            (FavorAwardKind.INTERVENTION_DEBT, 10),
            (FavorAwardKind.INTERVENTION_WAIT_HOURS, 72),
        ):
            FavorOutcomeAwardFactory(
                config=cls.config, kind=kind, outcome_tier=cls.success, amount=amount
            )
        cls.miracle = Miracle.objects.create(
            name="Last Breath",
            being=cls.being,
            resonance_pool_cost=100,
            intervention_trigger=MiracleTrigger.NEAR_DEATH,
            favor_threshold=0,
            narrative_text="[PLACEHOLDER] A hand closes the wound.",
        )
        cls.standing = DevotionStanding.objects.create(
            character_sheet=cls.sheet, being=cls.being, favor=75
        )
        cls.cooldown = ConditionTemplateFactory(name="Divine Intervention Cooldown")

    def _wound(self) -> None:
        vitals = self.sheet.vitals
        vitals.health = 10
        vitals.save(update_fields=["health"])

    def _pray(self, outcome):
        with (
            force_check_outcome(outcome),
            patch("world.worship.services._broadcast_miracle_narrative"),
        ):
            return pray(self.sheet, self.being, "Not yet.")

    def test_soulfray_counts_as_dire_straits(self) -> None:
        with _soulfray_on():
            outcome = self._pray(self.success)

        self.assertEqual(outcome.dire_straits.kind, DireStraitsKind.SOULFRAY)
        self.assertEqual(outcome.intervention.performance.trigger_event, "prayer_soulfray")

    def test_an_incapacitation_miracle_does_not_answer_a_prayer(self) -> None:
        self.miracle.intervention_trigger = MiracleTrigger.INCAPACITATED
        self.miracle.save(update_fields=["intervention_trigger"])
        self._wound()

        outcome = self._pray(self.success)

        self.assertIsNone(outcome.intervention.performance)
        self.assertEqual(Prayer.objects.count(), 1)


class SendVisionTests(PrayerTestBase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.tenure = grant_test_tenure(cls.sheet)
        cls.gm = AccountDB.objects.create(username="gm-3779", is_staff=True)

    def test_a_codex_clue_is_handed_over_with_the_vision(self) -> None:
        clue = ClueFactory()

        vision = send_vision(
            recipient=self.sheet, being=self.being, body="A name, half heard.", clue=clue
        )

        self.assertEqual(vision.clue, clue)
        self.assertTrue(
            CharacterClue.objects.filter(roster_entry=self.sheet.roster_entry, clue=clue).exists()
        )

    def test_a_research_codex_clue_is_only_held_by_the_vision(self) -> None:
        entry = CodexEntryFactory(learn_threshold=5)
        clue = ClueFactory(target_codex_entry=entry, resolution_mode=ClueResolution.RESEARCH)

        send_vision(recipient=self.sheet, being=self.being, body="A name, half heard.", clue=clue)

        self.assertTrue(
            CharacterClue.objects.filter(roster_entry=self.sheet.roster_entry, clue=clue).exists()
        )
        self.assertFalse(
            CharacterCodexKnowledge.objects.filter(
                roster_entry=self.sheet.roster_entry, entry=entry
            ).exists()
        )

    def test_only_a_codex_or_secret_clue_rides_a_vision(self) -> None:
        clue = ClueFactory()
        clue.target_kind = ClueTargetKind.MISSION
        with self.assertRaises(VisionClueNotFact):
            send_vision(recipient=self.sheet, being=self.being, body="No.", clue=clue)

    def test_an_episode_needs_the_recipient_in_its_story(self) -> None:
        episode = EpisodeFactory()
        with self.assertRaises(VisionEpisodeNotShared):
            send_vision(recipient=self.sheet, being=self.being, body="No.", episode=episode)

        StoryParticipationFactory(story=episode.chapter.story, character=self.sheet)
        vision = send_vision(
            recipient=self.sheet, being=self.being, body="A beat.", episode=episode
        )
        self.assertEqual(vision.episode, episode)
        self.assertEqual(vision.message.related_story, episode.chapter.story)


class PrayerActionTests(PrayerTestBase):
    def test_vision_send_is_staff_only(self) -> None:
        player = AccountDB.objects.create(username="player-3779", is_staff=False)
        gm = AccountDB.objects.create(username="gm2-3779", is_staff=True)
        hearer = CharacterSheetFactory()
        sender = self.sheet.character

        sender.db_account = player
        refused = SendVisionAction().run(
            actor=sender, recipient=hearer.character.key, being=self.being.name, body="No."
        )
        sender.db_account = gm
        sent = SendVisionAction().run(
            actor=sender,
            recipient=hearer.character.key,
            being=self.being.name,
            body="A door opens.",
            reveal=True,
        )

        self.assertFalse(refused.success)
        self.assertTrue(sent.success, sent.message)
        vision = Vision.objects.get()
        self.assertEqual(vision.sent_by, gm)
        self.assertTrue(vision.reveal_source)


class PrayerAndVisionAPITests(PrayerTestBase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.tenure = grant_test_tenure(cls.sheet)
        cls.owner = cls.tenure.player_data.account
        cls.stranger = AccountDB.objects.create(username="stranger-3779", is_staff=False)
        cls.gm = AccountDB.objects.create(username="gm-api-3779", is_staff=True)
        cls.prayer = PrayerFactory(character_sheet=cls.sheet, being=cls.being)
        cls.vision = send_vision(
            recipient=cls.sheet, being=cls.being, body="A door opens.", prayer=cls.prayer
        )

    def _client(self, account):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def test_the_owner_reads_their_own_prayers_and_visions(self) -> None:
        client = self._client(self.owner)

        prayers = client.get("/api/worship/prayers/").json()["results"]
        visions = client.get("/api/worship/visions/").json()["results"]

        self.assertEqual([row["id"] for row in prayers], [self.prayer.pk])
        self.assertTrue(prayers[0]["answered"])
        self.assertEqual([row["id"] for row in visions], [self.vision.pk])
        # The source stays concealed unless revealed.
        self.assertIsNone(visions[0]["being_name"])

    def test_a_stranger_sees_none_of_them(self) -> None:
        client = self._client(self.stranger)
        self.assertEqual(client.get("/api/worship/prayers/").json()["results"], [])
        self.assertEqual(client.get("/api/worship/visions/").json()["results"], [])

    def test_staff_read_the_source_and_send_a_vision(self) -> None:
        client = self._client(self.gm)

        listed = client.get(f"/api/worship/visions/?recipient={self.sheet.pk}").json()["results"]
        response = client.post(
            "/api/worship/visions/",
            {
                "recipient": self.sheet.pk,
                "being": self.being.pk,
                "body": "A second door.",
                "reveal_source": True,
                "prayer": self.prayer.pk,
            },
            format="json",
        )

        self.assertEqual(listed[0]["being_name"], self.being.name)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["being_name"], self.being.name)
        self.assertEqual(Vision.objects.filter(recipient=self.sheet).count(), 2)

    def test_a_player_cannot_send_a_vision(self) -> None:
        client = self._client(self.owner)
        response = client.post(
            "/api/worship/visions/",
            {"recipient": self.sheet.pk, "being": self.being.pk, "body": "No."},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
