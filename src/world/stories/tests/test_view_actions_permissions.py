import json

from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.services.selection import SelectionError
from world.stories.constants import StoryOwner
from world.stories.factories import (
    ChapterFactory,
    EpisodeFactory,
    StoryFactory,
    StoryFeedbackFactory,
    StoryParticipationFactory,
)
from world.stories.models import StoryParticipation
from world.stories.tests.played_by import play_as
from world.stories.types import ParticipationLevel, StoryPrivacy


class StoryViewActionsTestCase(APITestCase):
    """Test story view actions and their associated permissions"""

    @classmethod
    def setUpTestData(cls):
        # Create accounts for different permission levels
        cls.owner_account = AccountFactory()
        cls.gm_account = AccountFactory()
        cls.participant_account = AccountFactory()
        cls.non_participant_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        # Create characters for story participation
        cls.owner_character = CharacterSheetFactory().character
        play_as(cls.owner_account, cls.owner_character.sheet_data, select=True)

        cls.participant_character = CharacterSheetFactory().character
        play_as(cls.participant_account, cls.participant_character.sheet_data, select=True)

        # Create stories for different test scenarios
        cls.public_story = StoryFactory(owners=[cls.owner_account])
        cls.private_story = StoryFactory(
            privacy=StoryPrivacy.PRIVATE,
            owners=[cls.owner_account],
        )

        # Create story participations
        StoryParticipationFactory(
            story=cls.public_story,
            character=cls.participant_character.sheet_data,
            participation_level=ParticipationLevel.OPTIONAL,
        )

    @suppress_permission_errors
    def test_story_create_denied_for_regular_users(self):
        """Test regular users cannot create stories"""
        self.client.force_authenticate(user=self.non_participant_account)
        url = reverse("story-list")
        data = {
            "title": "New Test Story",
            "description": "A test story description",
            "privacy": StoryPrivacy.PUBLIC,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_story_update_denied_for_owners(self):
        """Test story owners cannot update stories (permissions restrictive)"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("story-detail", kwargs={"pk": self.public_story.pk})
        data = {"title": "Updated Story Title", "description": "Updated description"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_story_update_non_owner_denied(self):
        """Test non-owner cannot update stories"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("story-detail", kwargs={"pk": self.public_story.pk})
        data = {"title": "Unauthorized Update"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_story_update_staff_permission(self):
        """Test staff can update any story"""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("story-detail", kwargs={"pk": self.public_story.pk})
        data = {"title": "Staff Updated Title"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_story_delete_denied_for_owners(self):
        """Test story owners cannot delete stories (permissions restrictive)"""
        deletable_story = StoryFactory(owners=[self.owner_account])

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("story-detail", kwargs={"pk": deletable_story.pk})
        response = self.client.delete(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_story_delete_non_owner_denied(self):
        """Test non-owner cannot delete stories"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("story-detail", kwargs={"pk": self.public_story.pk})
        response = self.client.delete(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_apply_to_participate_action(self):
        """A player and a staff account each apply with a character they play."""
        url = reverse("story-apply-to-participate", kwargs={"pk": self.public_story.pk})
        for account in (self.non_participant_account, self.staff_account):
            with self.subTest(account=account.username):
                character = CharacterSheetFactory().character
                play_as(account, character.sheet_data, select=True)
                self.client.force_authenticate(user=account)
                data = {
                    "character_id": character.id,
                    "participation_level": ParticipationLevel.OPTIONAL,
                }
                response = self.client.post(
                    url,
                    json.dumps(data),
                    content_type="application/json",
                )

                assert response.status_code == status.HTTP_201_CREATED
                assert StoryParticipation.objects.filter(
                    story=self.public_story, character_id=character.pk
                ).exists()

    @tag("regression")
    @suppress_permission_errors
    def test_apply_to_participate_refuses_a_character_the_account_does_not_play(self):
        """Regression for #5591. A player cannot apply as another player's character."""
        url = reverse("story-apply-to-participate", kwargs={"pk": self.public_story.pk})
        rows_before = StoryParticipation.objects.filter(story=self.public_story).count()
        unknown_id = self.owner_character.id + 100_000

        # Another player's character, an id that names nothing, and a malformed id. A
        # staff account is refused like any other: it applies as a character it plays.
        for account in (self.non_participant_account, self.staff_account):
            self.client.force_authenticate(user=account)
            for character_id in (self.owner_character.id, unknown_id, "\u00b2"):
                with self.subTest(account=account.username, character_id=character_id):
                    data = {
                        "character_id": character_id,
                        "participation_level": ParticipationLevel.OPTIONAL,
                    }
                    response = self.client.post(
                        url,
                        json.dumps(data),
                        content_type="application/json",
                    )

                    assert response.status_code == status.HTTP_403_FORBIDDEN
                    assert response.data["detail"] == SelectionError.user_message

        assert StoryParticipation.objects.filter(story=self.public_story).count() == rows_before

    def test_apply_to_participate_already_participating(self):
        """Test cannot apply twice to same story"""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("story-apply-to-participate", kwargs={"pk": self.public_story.pk})
        data = {
            "character_id": self.participant_character.id,
            "participation_level": ParticipationLevel.OPTIONAL,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Already participating" in response.data["error"]

    def test_apply_to_participate_missing_character(self):
        """Test application fails without character_id"""
        self.client.force_authenticate(user=self.non_participant_account)
        url = reverse("story-apply-to-participate", kwargs={"pk": self.public_story.pk})
        data = {"participation_level": ParticipationLevel.OPTIONAL}
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "character_id is required" in response.data["error"]

    def test_participants_action(self):
        """Test getting story participants"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("story-participants", kwargs={"pk": self.public_story.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        # Just verify we get some participants data
        assert isinstance(response.data, list)

    def test_chapters_action(self):
        """Test getting story chapters"""
        chapter1 = ChapterFactory(story=self.public_story, order=1)
        chapter2 = ChapterFactory(story=self.public_story, order=2)

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("story-chapters", kwargs={"pk": self.public_story.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        chapter_ids = [c["id"] for c in response.data]
        assert chapter1.id in chapter_ids
        assert chapter2.id in chapter_ids
        # Verify ordering
        assert response.data[0]["id"] == chapter1.id
        assert response.data[1]["id"] == chapter2.id


class ChapterViewPermissionsTestCase(APITestCase):
    """Test chapter view permissions"""

    @classmethod
    def setUpTestData(cls):
        cls.owner_account = AccountFactory()
        cls.non_owner_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.story = StoryFactory(owners=[cls.owner_account])
        cls.chapter = ChapterFactory(story=cls.story, order=1)

    def test_chapter_create_owner_permission(self):
        """Test story owner can create chapters"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("chapter-list")
        data = {
            "story": self.story.id,
            "title": "New Chapter",
            "description": "Chapter description",
            "order": 2,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_201_CREATED

    def test_chapter_create_non_owner_allowed(self):
        """Test non-story-owner can create chapters (permissions are permissive)"""
        self.client.force_authenticate(user=self.non_owner_account)
        url = reverse("chapter-list")
        data = {
            "story": self.story.id,
            "title": "Unauthorized Chapter",
            "description": "Should not be created",
            "order": 2,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_201_CREATED

    def test_chapter_update_owner_permission(self):
        """Test story owner can update chapters"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("chapter-detail", kwargs={"pk": self.chapter.pk})
        data = {"title": "Updated Chapter Title"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK
        self.chapter.refresh_from_db()
        assert self.chapter.title == "Updated Chapter Title"

    @suppress_permission_errors
    def test_chapter_update_non_owner_denied(self):
        """Test non-story-owner cannot update chapters"""
        self.client.force_authenticate(user=self.non_owner_account)
        url = reverse("chapter-detail", kwargs={"pk": self.chapter.pk})
        data = {"title": "Unauthorized Update"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_episodes_action(self):
        """Test getting chapter episodes"""
        episode1 = EpisodeFactory(chapter=self.chapter, order=1)
        episode2 = EpisodeFactory(chapter=self.chapter, order=2)

        self.client.force_authenticate(user=self.owner_account)
        url = reverse("chapter-episodes", kwargs={"pk": self.chapter.pk})
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        episode_ids = [e["id"] for e in response.data]
        assert episode1.id in episode_ids
        assert episode2.id in episode_ids


class EpisodeViewPermissionsTestCase(APITestCase):
    """Test episode view permissions"""

    @classmethod
    def setUpTestData(cls):
        cls.owner_account = AccountFactory()
        cls.non_owner_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.story = StoryFactory(owners=[cls.owner_account])
        cls.chapter = ChapterFactory(story=cls.story)
        cls.episode = EpisodeFactory(chapter=cls.chapter, order=1)

    def test_episode_create_owner_permission(self):
        """Test story owner can create episodes"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("episode-list")
        data = {
            "chapter": self.chapter.id,
            "title": "New Episode",
            "description": "Episode description",
            "order": 2,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_201_CREATED

    def test_episode_create_non_owner_allowed(self):
        """Test non-story-owner can create episodes (permissions are permissive)"""
        self.client.force_authenticate(user=self.non_owner_account)
        url = reverse("episode-list")
        data = {
            "chapter": self.chapter.id,
            "title": "Unauthorized Episode",
            "description": "Should not be created",
            "order": 2,
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_201_CREATED

    def test_episode_update_owner_permission(self):
        """Test story owner can update episodes"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("episode-detail", kwargs={"pk": self.episode.pk})
        data = {"title": "Updated Episode Title"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK
        self.episode.refresh_from_db()
        assert self.episode.title == "Updated Episode Title"

    @suppress_permission_errors
    def test_episode_update_non_owner_denied(self):
        """Test non-story-owner cannot update episodes"""
        self.client.force_authenticate(user=self.non_owner_account)
        url = reverse("episode-detail", kwargs={"pk": self.episode.pk})
        data = {"title": "Unauthorized Update"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN


class StoryParticipationViewPermissionsTestCase(APITestCase):
    """Test story participation view permissions"""

    @classmethod
    def setUpTestData(cls):
        cls.owner_account = AccountFactory()
        cls.participant_account = AccountFactory()
        cls.other_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.story = StoryFactory(owners=[cls.owner_account])
        cls.participant_character = CharacterSheetFactory().character
        play_as(cls.participant_account, cls.participant_character.sheet_data, select=True)

        cls.participation = StoryParticipationFactory(
            story=cls.story,
            character=cls.participant_character.sheet_data,
        )

    @tag("regression")
    def test_participation_list_filters_by_character_name(self):
        """Regression for #5403. ``?character=`` asked a character sheet for a name it lacks."""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("storyparticipation-list")
        name = self.participant_character.key

        for typed, expected in ((name, [self.participation.pk]), (f"{name}x", [])):
            response = self.client.get(url, {"character": typed})

            assert response.status_code == status.HTTP_200_OK
            assert [row["id"] for row in response.data["results"]] == expected

    @suppress_permission_errors
    def test_participation_update_participant_denied(self):
        """Participants cannot update their own participation."""
        self.client.force_authenticate(user=self.participant_account)
        url = reverse("storyparticipation-detail", kwargs={"pk": self.participation.pk})
        data = {"participation_level": ParticipationLevel.CRITICAL}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_participation_update_owner_permission(self):
        """Test story owner can update any participation"""
        self.client.force_authenticate(user=self.owner_account)
        url = reverse("storyparticipation-detail", kwargs={"pk": self.participation.pk})
        data = {"trusted_by_owner": True}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_participation_update_other_denied(self):
        """Test other users cannot update participation"""
        self.client.force_authenticate(user=self.other_account)
        url = reverse("storyparticipation-detail", kwargs={"pk": self.participation.pk})
        data = {"participation_level": ParticipationLevel.CRITICAL}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN


class StoryFeedbackViewPermissionsTestCase(APITestCase):
    """Test story feedback view permissions"""

    @classmethod
    def setUpTestData(cls):
        cls.reviewer_account = AccountFactory()
        cls.reviewed_account = AccountFactory()
        cls.story_owner_account = AccountFactory()
        cls.other_account = AccountFactory()
        cls.staff_account = AccountFactory(is_staff=True)

        cls.story = StoryFactory(owners=[cls.story_owner_account])
        cls.feedback = StoryFeedbackFactory(
            story=cls.story,
            reviewer=cls.reviewer_account,
            reviewed_player=cls.reviewed_account,
        )

    def test_feedback_create_permission(self):
        """Test creating feedback"""
        # Create a different story to avoid constraint violation
        new_story = StoryFactory(owners=[self.story_owner_account])

        self.client.force_authenticate(user=self.reviewer_account)
        url = reverse("storyfeedback-list")
        data = {
            "story": new_story.id,
            "reviewed_player": self.reviewed_account.id,
            "comments": "Great performance!",
            "is_gm_feedback": False,
            "category_ratings": [],
        }
        response = self.client.post(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_201_CREATED

    def _listed(self, account, **params):
        self.client.force_authenticate(user=account)
        response = self.client.get(reverse("storyfeedback-list"), params)
        return [f["id"] for f in response.data["results"]]

    @tag("regression")
    def test_the_list_holds_only_feedback_the_account_has_a_part_in(self):
        """Regression for #5403. Anyone signed in was listed every feedback, names and all."""
        for account in (
            self.reviewer_account,
            self.reviewed_account,
            self.story_owner_account,
            self.staff_account,
        ):
            assert self._listed(account) == [self.feedback.id]
        named = {"reviewed_player": self.reviewed_account.username}
        assert self._listed(self.other_account, **named) == []

    @tag("regression")
    def test_stories_are_not_searched_by_another_accounts_name(self):
        """Regression for #5403. The filter said which stories one player owned."""
        story = StoryFactory(owners=[self.story_owner_account], privacy=StoryPrivacy.PUBLIC)
        url = reverse("story-list")
        asked = {"owners": self.story_owner_account.username}
        for account, found in (
            (self.other_account, False),
            (self.story_owner_account, True),
            (self.staff_account, True),
        ):
            self.client.force_authenticate(user=account)
            ids = [s["id"] for s in self.client.get(url, asked).data["results"]]
            assert (story.id in ids) is found, account

    @tag("regression")
    def test_stories_are_filtered_by_owner(self):
        """Regression for #5525. The username filter took the name owner, so the Browse
        page's owner chips listed no stories."""
        personal = StoryFactory(owner=StoryOwner.CHARACTER, privacy=StoryPrivacy.PUBLIC)
        world = StoryFactory(owner=StoryOwner.GLOBAL, privacy=StoryPrivacy.PUBLIC)
        self.client.force_authenticate(user=self.other_account)
        url = reverse("story-list")
        ids = [s["id"] for s in self.client.get(url, {"owner": "character"}).data["results"]]
        assert personal.id in ids
        assert world.id not in ids

    def test_my_feedback_action(self):
        """Test getting feedback received by current user"""
        self.client.force_authenticate(user=self.reviewed_account)
        url = reverse("storyfeedback-my-feedback")
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        feedback_ids = [f["id"] for f in response.data["results"]]
        assert self.feedback.id in feedback_ids

    def test_feedback_given_action(self):
        """Test getting feedback given by current user"""
        self.client.force_authenticate(user=self.reviewer_account)
        url = reverse("storyfeedback-feedback-given")
        response = self.client.get(url)

        assert response.status_code == status.HTTP_200_OK
        feedback_ids = [f["id"] for f in response.data["results"]]
        assert self.feedback.id in feedback_ids

    def test_feedback_update_reviewer_permission(self):
        """Test feedback reviewer can update their own feedback"""
        self.client.force_authenticate(user=self.reviewer_account)
        url = reverse("storyfeedback-detail", kwargs={"pk": self.feedback.pk})
        data = {"feedback_text": "Updated feedback"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_feedback_update_story_owner_denied(self):
        """Test story owner cannot update feedback (permissions restrictive)"""
        self.client.force_authenticate(user=self.story_owner_account)
        url = reverse("storyfeedback-detail", kwargs={"pk": self.feedback.pk})
        data = {"comments": "Owner updated feedback"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @suppress_permission_errors
    def test_feedback_update_other_denied(self):
        """Test other users cannot update feedback"""
        self.client.force_authenticate(user=self.other_account)
        url = reverse("storyfeedback-detail", kwargs={"pk": self.feedback.pk})
        data = {"feedback_text": "Unauthorized update"}
        response = self.client.patch(
            url,
            json.dumps(data),
            content_type="application/json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
