"""Who may add to a story, read its parts and move it between tables (#5693).

A private story its GM leads and does not own (the state a claimed covenant story is in), a
private story of another GM, and a public one. Each test sends its request through the real
URL as the account that should not get through, then as the one that should.
"""

from django.test import tag
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB
from rest_framework.response import Response
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.scenes.factories import SceneFactory
from world.societies.constants import RenownRisk
from world.stories.constants import BeatOutcome, StoryOwner
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeProgressionRequirementFactory,
    EpisodeSceneFactory,
    PrivateStoryFactory,
    StakeFactory,
    StakeResolutionFactory,
    StakeRewardLineFactory,
    StoryFactory,
    StoryParticipationFactory,
    TransitionFactory,
    TransitionRequiredOutcomeFactory,
)
from world.stories.models import (
    Chapter,
    Episode,
    EpisodeProgressionRequirement,
    StakeContractActivation,
    Story,
    Transition,
    TransitionRequiredOutcome,
)
from world.stories.tests.played_by import play_as

#: The parts of a story any reader of it lists, and the parts only the people running it do.
READABLE_ROUTES = ("chapter", "episode", "episodescene", "transition", "beat")
GM_ROUTES = (
    "stake",
    "stakeresolution",
    "stakerewardline",
    "stakecontractactivation",
    "episodeprogressionrequirement",
    "transitionrequiredoutcome",
)


class StoryParts:
    """One story with a row behind every route."""

    def __init__(self, story: Story) -> None:
        self.story = story
        self.chapter = ChapterFactory(story=story, order=1)
        self.episode = EpisodeFactory(chapter=self.chapter, order=1)
        self.next_episode = EpisodeFactory(chapter=self.chapter, order=2)
        self.beat = BeatFactory(episode=self.episode)
        self.transition = TransitionFactory(
            source_episode=self.episode, target_episode=self.next_episode
        )
        stake = StakeFactory(beat=self.beat)
        resolution = StakeResolutionFactory(stake=stake)
        self.rows = {
            "chapter": self.chapter,
            "episode": self.episode,
            "episodescene": EpisodeSceneFactory(episode=self.episode, scene=SceneFactory()),
            "transition": self.transition,
            "beat": self.beat,
            "stake": stake,
            "stakeresolution": resolution,
            "stakerewardline": StakeRewardLineFactory(resolution=resolution),
            "stakecontractactivation": StakeContractActivation.objects.create(
                beat=self.beat,
                resolved_at=timezone.now(),
                party_average_level=1,
                declared_target_level=1,
                declared_risk=RenownRisk.LOW,
                effective_risk=RenownRisk.LOW,
                is_ready=True,
            ),
            "episodeprogressionrequirement": EpisodeProgressionRequirementFactory(
                episode=self.episode, beat=self.beat
            ),
            "transitionrequiredoutcome": TransitionRequiredOutcomeFactory(
                transition=self.transition, beat=self.beat
            ),
        }


class StoryAccessTests(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.lead = AccountFactory()
        lead_profile = GMProfileFactory(account=cls.lead)
        cls.table = GMTableFactory(gm=lead_profile)
        cls.second_table = GMTableFactory(gm=lead_profile)
        cls.other_gm = AccountFactory()
        cls.other_table = GMTableFactory(gm=GMProfileFactory(account=cls.other_gm))
        cls.staff = AccountFactory(is_staff=True)
        cls.stranger = AccountFactory()
        play_as(cls.stranger, CharacterSheetFactory(), select=True)
        cls.participant = AccountFactory()
        sheet = CharacterSheetFactory()
        play_as(cls.participant, sheet, select=True)

        cls.private = StoryParts(PrivateStoryFactory(primary_table=cls.table))
        StoryParticipationFactory(story=cls.private.story, character=sheet, is_active=True)
        cls.elsewhere = StoryParts(PrivateStoryFactory(primary_table=cls.other_table))
        cls.public = StoryParts(StoryFactory(primary_table=cls.other_table))

    def listed(self, route: str, account: AccountDB, **query: str) -> set[int]:
        self.client.force_authenticate(user=account)
        response = self.client.get(reverse(f"{route}-list"), {"page_size": 100, **query})
        self.assertEqual(response.status_code, 200, response.content)
        return {row["id"] for row in response.data["results"]}

    def post(self, account: AccountDB, route: str, body: dict) -> Response:
        self.client.force_authenticate(user=account)
        return self.client.post(reverse(f"{route}-list"), body, format="json")

    # --- reading ---------------------------------------------------------------------

    @tag("regression")
    def test_a_storys_parts_are_listed_for_the_people_who_may_read_it(self) -> None:
        """Regression for #5693."""
        for route in READABLE_ROUTES:
            with self.subTest(route=route):
                private_row = self.private.rows[route].pk
                public_row = self.public.rows[route].pk
                strangers_rows = self.listed(route, self.stranger)
                self.assertIn(public_row, strangers_rows)
                self.assertNotIn(private_row, strangers_rows)
                self.assertIn(private_row, self.listed(route, self.participant))
                self.assertIn(private_row, self.listed(route, self.lead))
                self.assertNotIn(self.elsewhere.rows[route].pk, self.listed(route, self.lead))
                self.assertIn(private_row, self.listed(route, self.staff))

    @tag("regression")
    def test_stakes_and_routing_rules_are_listed_for_the_people_running_the_story(self) -> None:
        """Regression for #5693."""
        for route in GM_ROUTES:
            with self.subTest(route=route):
                row = self.private.rows[route].pk
                self.assertEqual(self.listed(route, self.stranger), set())
                self.assertEqual(self.listed(route, self.participant), set())
                self.assertEqual(self.listed(route, self.lead), {row})
                self.assertIn(row, self.listed(route, self.staff))
                self.client.force_authenticate(user=self.participant)
                detail = self.client.get(reverse(f"{route}-detail", args=[row]))
                self.assertEqual(detail.status_code, 404)

    @tag("regression")
    def test_a_participation_is_listed_for_its_player_and_the_people_running_the_story(
        self,
    ) -> None:
        """Regression for #5693."""
        row = self.private.story.participants.get().pk
        self.assertEqual(self.listed("storyparticipation", self.stranger), set())
        self.assertEqual(self.listed("storyparticipation", self.other_gm), set())
        for account in (self.participant, self.lead, self.staff):
            self.assertIn(row, self.listed("storyparticipation", account))

    @tag("regression")
    def test_a_search_reads_titles_only(self) -> None:
        """Regression for #5693."""
        story, chapter, episode = self.public.story, self.public.chapter, self.public.episode
        for part, field in ((story, "description"), (chapter, "description"), (episode, "summary")):
            setattr(part, field, "The regent is the poisoner.")
            part.save(update_fields=[field])
        for route, part in (("story", story), ("chapter", chapter), ("episode", episode)):
            with self.subTest(route=route):
                self.assertEqual(self.listed(route, self.stranger, search="poisoner"), set())
                self.assertIn(part.pk, self.listed(route, self.stranger, search=part.title))

    # --- adding ------------------------------------------------------------------------

    @tag("regression")
    def test_only_the_people_running_a_story_add_a_chapter_or_an_episode(self) -> None:
        """Regression for #5693."""
        chapter = {"story": self.private.story.pk, "title": "The Long Night", "order": 7}
        episode = {"chapter": self.private.chapter.pk, "title": "The First Hour", "order": 7}
        for account in (self.stranger, self.participant, self.other_gm):
            self.assertEqual(self.post(account, "chapter", chapter).status_code, 400)
            self.assertEqual(self.post(account, "episode", episode).status_code, 400)
        self.assertFalse(Chapter.objects.filter(title="The Long Night").exists())
        self.assertFalse(Episode.objects.filter(title="The First Hour").exists())

        for route, body in (("chapter", chapter), ("episode", episode)):
            response = self.post(self.lead, route, body)
            self.assertEqual(response.status_code, 201, response.content)

    @tag("regression")
    def test_only_the_storys_gm_adds_a_transition_or_a_routing_rule(self) -> None:
        """Regression for #5693."""
        Transition.objects.filter(pk=self.private.transition.pk).delete()
        EpisodeProgressionRequirement.objects.all().delete()
        TransitionRequiredOutcome.objects.all().delete()
        transition = {
            "source_episode": self.private.episode.pk,
            "target_episode": self.private.next_episode.pk,
        }
        requirement = {
            "episode": self.private.episode.pk,
            "beat": self.private.beat.pk,
            "required_outcome": BeatOutcome.SUCCESS,
        }
        for route, body in (
            ("transition", transition),
            ("episodeprogressionrequirement", requirement),
        ):
            with self.subTest(route=route):
                self.assertEqual(self.post(self.other_gm, route, body).status_code, 400)
                response = self.post(self.lead, route, body)
                self.assertEqual(response.status_code, 201, response.content)
        outcome = {
            "transition": Transition.objects.get(source_episode=self.private.episode).pk,
            "beat": self.private.beat.pk,
            "required_outcome": BeatOutcome.SUCCESS,
        }
        route = "transitionrequiredoutcome"
        self.assertEqual(self.post(self.other_gm, route, outcome).status_code, 400)
        self.assertEqual(self.post(self.lead, route, outcome).status_code, 201)

    @tag("regression")
    def test_a_transition_or_a_rule_never_reaches_into_another_gms_story(self) -> None:
        """Regression for #5693."""
        self.client.force_authenticate(user=self.lead)
        for route, body in (
            ("transition", {"source_episode": self.elsewhere.episode.pk}),
            ("transition", {"target_episode": self.elsewhere.episode.pk}),
            ("episodeprogressionrequirement", {"episode": self.elsewhere.episode.pk}),
            ("episodeprogressionrequirement", {"beat": self.elsewhere.beat.pk}),
            ("transitionrequiredoutcome", {"transition": self.elsewhere.transition.pk}),
            ("transitionrequiredoutcome", {"beat": self.elsewhere.beat.pk}),
        ):
            with self.subTest(route=route, body=body):
                url = reverse(f"{route}-detail", args=[self.private.rows[route].pk])
                response = self.client.patch(url, body, format="json")
                self.assertEqual(response.status_code, 400, response.content)

    # --- moving a story to a table -------------------------------------------------------

    def move(self, account: AccountDB, story: Story, table: int) -> Response:
        self.client.force_authenticate(user=account)
        url = reverse("story-assign-to-table", args=[story.pk])
        return self.client.post(url, {"table": table}, format="json")

    @tag("regression")
    def test_a_gm_never_takes_a_story_from_another_gms_table(self) -> None:
        """Regression for #5693."""
        story = self.public.story
        self.assertEqual(self.move(self.lead, story, self.table.pk).status_code, 403)
        story.refresh_from_db()
        self.assertEqual(story.primary_table_id, self.other_table.pk)
        self.assertEqual(self.move(self.staff, story, self.table.pk).status_code, 200)

    def test_a_gm_moves_a_story_between_their_own_tables(self) -> None:
        response = self.move(self.lead, self.private.story, self.second_table.pk)
        self.assertEqual(response.status_code, 200, response.content)

    @tag("regression")
    def test_only_staff_moves_a_global_story(self) -> None:
        """Regression for #5693."""
        story = StoryFactory(owner=StoryOwner.GLOBAL, primary_table=None)
        self.assertEqual(self.move(self.lead, story, self.table.pk).status_code, 403)
        self.assertEqual(self.move(self.staff, story, self.table.pk).status_code, 200)
