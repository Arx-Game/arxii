"""Journeys for the stories tranche (#3657, tranche 4, step 1): a player reading her
own story while her Lead GM runs it beat by beat, the GM calling the canon on a
story's impact, and a GM opening a scene room for her players. Each types what a
player types or sends what the web client sends, and asserts what the player and
the GM were told."""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.battles.constants import BattleOutcome
from world.battles.factories import BattleFactory, BattleMapBlueprintFactory
from world.battles.models import Battle
from world.boundaries.factories import TreasuredSubjectFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.factories import (
    CombatEncounterFactory,
    ThreatPoolFactory,
    seed_scaling_defaults,
)
from world.combat.services.boss.boss_phase import check_and_advance_boss_phase
from world.covenants.constants import BattleBinding
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantManagerRankFactory,
    CovenantRankFactory,
)
from world.covenants.services import leave_covenant
from world.events.factories import EventFactory, EventHostFactory
from world.gm.constants import GMLevel
from world.gm.factories import (
    GMLevelCapFactory,
    GMProfileFactory,
    GMTableFactory,
    StoryAreaFactory,
    seed_default_gm_level_caps,
)
from world.gm.models import GMRewardConfig
from world.gm.services import join_table
from world.instances.models import InstancedRoom
from world.missions.constants import MissionStatus
from world.missions.factories import MissionInstanceFactory, MissionParticipantFactory
from world.narrative.models import NarrativeMessageDelivery
from world.progression.models import XPTransaction
from world.progression.types import ProgressionReason
from world.scenes.constants import RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Scene
from world.societies.constants import ImpactTier, RenownRisk
from world.societies.factories import SocietyFactory
from world.societies.models import LegendEntry, SocietyReputation
from world.stories.constants import (
    AssistantClaimStatus,
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    BeatVisibility,
    CanonReviewStatus,
    ProgressStatus,
    SessionRequestStatus,
    StakeResolutionColumn,
    StakeSubjectKind,
    StoryMaturity,
    StoryOwner,
)
from world.stories.factories import (
    AggregateBeatContributionFactory,
    AssistantGMClaimFactory,
    BeatFactory,
    BeatStagedBattleFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StakeRewardLineFactory,
    StoryFactory,
    StoryParticipationFactory,
    StoryProgressFactory,
    TransitionFactory,
)
from world.stories.models import (
    AggregateBeatContribution,
    Beat,
    BeatCompletion,
    CanonReview,
    Chapter,
    Episode,
    EpisodeResolution,
    SessionRequest,
    StakeContractActivation,
    Story,
    Transition,
)
from world.stories.services.beats import evaluate_auto_beats, expire_overdue_beats
from world.stories.services.canon_review import request_changes
from world.stories.services.completion import complete_story, resolve_foreclosed_progress
from world.stories.services.crossover import create_crossover_invite
from world.stories.services.frontier import set_progress_status
from world.stories.services.progress import (
    advance_progress_to_episode,
    create_character_progress,
    create_global_progress,
)
from world.stories.tests.played_by import play_as
from world.stories.types import StoryPrivacy, StoryStatus


class _StoryTable(JourneyCase):
    """Ysmay has a personal story; Ravenna, an approved GM, runs it from her table."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.watch(self.ysmay, self.hobb)
        self.gm_profile = GMProfileFactory(account=self.ravenna.db_account)
        self.table = GMTableFactory(gm=self.gm_profile, name="Ravenna's Table")
        self.story = StoryFactory(
            title="The Lantern Debt",
            owner=StoryOwner.CHARACTER,
            character_sheet=self.ysmay.sheet_data,
            primary_table=self.table,
        )
        self.chapter = ChapterFactory(story=self.story, title="Debts", order=1, is_active=True)
        self.first = EpisodeFactory(
            chapter=self.chapter, title="The First Knock", order=1, is_active=True
        )
        self.second = EpisodeFactory(chapter=self.chapter, title="The Second Knock", order=2)
        TransitionFactory(source_episode=self.first, target_episode=self.second)
        self.beat = BeatFactory(
            episode=self.first,
            player_hint="Find out who knocked",
            player_resolution_text="The knocker is found: a debt collector from the docks.",
        )
        self.progress = StoryProgressFactory(
            story=self.story, character_sheet=self.ysmay.sheet_data, current_episode=self.first
        )


class RunningAStory(_StoryTable):
    @tag("regression")
    def test_her_other_character_does_not_read_her_story(self) -> None:
        """Regression for #5288. Typing `story` as a second character on the account lists
        that character's stories, not the first character's."""
        wick = CharacterFactory(db_key="Wick", location=self.lantern)
        play_as(self.ysmay.db_account, CharacterSheetFactory(character=wick))
        wick.db_account = self.ysmay.db_account
        wick.save()
        self.watch(wick)

        self.assertIn("You have no active stories.", self.telnet(wick, "story"))

    def test_she_reads_her_story_while_the_gm_runs_it(self) -> None:
        told = self.telnet(self.ysmay, "story")
        self.assertIn("Your active stories:", told)
        self.assertIn(f'[{self.story.pk}] The Lantern Debt — currently in "The First Knock"', told)
        self.assertIn("You have no active stories.", self.telnet(self.hobb, "story"))

        self.assertIn(f"[{self.story.pk}] The Lantern Debt", self.telnet(self.ysmay, "story list"))
        self.assertIn("story list", self.telnet(self.ysmay, "story frobnicate"))

        hidden = BeatFactory(
            episode=self.first, order=9, player_hint="", visibility=BeatVisibility.SECRET
        )
        told = self.telnet(self.ysmay, f"story beats {self.first.pk}")
        self.assertIn(f"Beats:\n  [{self.beat.pk}] Find out who knocked (unsatisfied)", told)
        # A Secret beat that asks nothing of her is not listed (#5764).
        self.assertNotIn(f"[{hidden.pk}]", told)
        self.assertIn(
            "That's not one of your active stories.",
            self.telnet(self.ysmay, f"story beats {self.second.pk}"),
        )
        self.assertIn(
            "'episode' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "story beats first"),
        )
        self.assertIn("story beats <episode>", self.telnet(self.ysmay, "story beats"))

        self.assertIn(
            "'beat' must be a whole number of 1 or more.",
            self.telnet(self.ravenna, "story mark abc=success"),
        )
        told = self.telnet(self.hobb, f"story mark {self.beat.pk}=success")
        self.assertIn(
            "Only the story's Lead GM, staff, or an approved Assistant GM may mark a beat.", told
        )
        told = self.telnet(self.ravenna, f"story mark {self.beat.pk}=success notes=The collector.")
        self.assertIn("Beat marked Success.", told)
        self.beat.refresh_from_db()
        self.assertEqual(self.beat.outcome, BeatOutcome.SUCCESS)
        # The narration is pushed to a connected session; a harness character has
        # none, so the queued copy her next login delivers is the record to read.
        queued = NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=self.ysmay.sheet_data,
            message__body="The knocker is found: a debt collector from the docks.",
        )
        self.assertTrue(queued.exists())
        self.assertFalse(
            NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=self.hobb.sheet_data
            ).exists()
        )
        self.assertIn(
            f"[{self.beat.pk}] Find out who knocked (success)",
            self.telnet(self.ysmay, f"story beats {self.first.pk}"),
        )
        self.assertIn(
            "'outcome' must be one of:",
            self.telnet(self.ravenna, f"story mark {self.beat.pk}=maybe"),
        )
        self.assertIn(
            "story mark <beat>=<unsatisfied|success|failure|expired>",
            strip_ansi(self.telnet(self.ravenna, "story mark")),
        )

        self.assertIn(
            "story resolve <episode> [notes=<notes>]", self.telnet(self.ravenna, "story resolve")
        )
        told = self.telnet(
            self.ravenna, f"story resolve {self.first.pk} notes=The door swings open."
        )
        self.assertIn("Episode 'The First Knock' resolved.", told)
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.current_episode_id, self.second.pk)
        self.assertIn('currently in "The Second Knock"', self.telnet(self.ysmay, "story"))
        self.assertIn(
            "Only the story's Lead GM or staff may do that.",
            self.telnet(self.hobb, f"story resolve {self.second.pk}"),
        )

        self.assertIn("story complete <story>", self.telnet(self.ravenna, "story complete"))
        self.assertIn("'Nobody' not found.", self.telnet(self.ravenna, "story complete Nobody"))
        # A story may be named by its title, any case, in place of its id.
        told = self.telnet(self.ravenna, "story complete the lantern debt")
        self.assertIn("Story 'The Lantern Debt' completed.", told)
        self.story.refresh_from_db()
        self.assertEqual(self.story.status, StoryStatus.COMPLETED)
        self.assertIn(
            "Only the story's Lead GM or staff may do that.",
            self.telnet(self.hobb, f"story complete {self.story.pk}"),
        )

    def test_an_episode_is_promoted_through_its_maturities(self) -> None:
        draft = EpisodeFactory(
            chapter=self.chapter,
            title="The Reckoning",
            order=3,
            maturity=StoryMaturity.OUTLINE,
            resting_conclusion="The debt is paid in full, one way or another.",
            is_ending=True,
        )
        told = self.telnet(self.ravenna, f"story promote {draft.pk}=plot")
        self.assertIn("Episode 'The Reckoning' promoted to Plot.", told)
        draft.refresh_from_db()
        self.assertEqual(draft.maturity, StoryMaturity.PLOT)
        (
            self.assertIn(
                "'maturity' must be one of: pitch, outline, plot.",
                self.telnet(self.ravenna, f"story promote {draft.pk}=sideways"),
            ),
        )
        self.assertIn(
            "story promote <episode>=<pitch|outline|plot>",
            strip_ansi(self.telnet(self.ravenna, f"story promote {draft.pk}")),
        )
        self.assertIn(
            "Only the story's Lead GM or staff may do that.",
            self.telnet(self.hobb, f"story promote {draft.pk}=plot"),
        )

    def test_the_web_marks_the_same_beat(self) -> None:
        result = self.web(self.ravenna, "mark_beat", beat_id=self.beat.pk, outcome="success")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "Beat marked Success.")
        result = self.web(self.hobb, "mark_beat", beat_id=self.beat.pk, outcome="failure")
        self.assertFalse(result.detail.success)

    def staff(self):
        marrow = self.make_player("Marrow", room=self.lantern)
        account = marrow.db_account
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        return marrow

    def rewarded(self, character) -> bool:
        return XPTransaction.objects.filter(
            account=character.db_account, reason=ProgressionReason.GM_STORY_REWARD
        ).exists()

    def test_an_assistant_marks_only_what_she_is_cleared_for_and_is_the_one_credited(
        self,
    ) -> None:
        second_beat = BeatFactory(
            episode=self.first,
            order=2,
            player_hint="Ask the collector's name",
            predicate_type=BeatPredicateType.GM_MARKED,
            agm_eligible=True,
        )
        hobb_gm = GMProfileFactory(account=self.hobb.db_account)
        claim = AssistantGMClaimFactory(
            beat=second_beat, assistant_gm=hobb_gm, status=AssistantClaimStatus.REQUESTED
        )
        self.assertIn(
            "Only the story's Lead GM, staff, or an approved Assistant GM may mark a beat.",
            self.telnet(self.hobb, f"story mark {second_beat.pk}=success"),
        )
        claim.status = AssistantClaimStatus.APPROVED
        claim.approved_by = self.gm_profile
        claim.save(update_fields=["status", "approved_by"])
        self.assertIn(
            "Beat marked Success.", self.telnet(self.hobb, f"story mark {second_beat.pk}=success")
        )
        second_beat.refresh_from_db()
        self.assertEqual(second_beat.outcome, BeatOutcome.SUCCESS)
        self.assertTrue(self.rewarded(self.hobb))
        self.assertFalse(self.rewarded(self.ravenna))

    def test_staff_run_any_story(self) -> None:
        marrow = self.staff()
        draft = EpisodeFactory(
            chapter=self.chapter,
            title="The Reckoning",
            order=3,
            maturity=StoryMaturity.OUTLINE,
            resting_conclusion="The debt is paid.",
            is_ending=True,
        )
        self.assertIn(
            "Episode 'The Reckoning' promoted to Plot.",
            self.telnet(marrow, f"story promote {draft.pk}=plot"),
        )
        self.assertIn(
            "Beat marked Failure.", self.telnet(marrow, f"story mark {self.beat.pk}=failure")
        )
        self.assertIn(
            "Episode 'The First Knock' resolved.",
            self.telnet(marrow, f"story resolve {self.first.pk}"),
        )
        self.assertIn(
            "Story 'The Lantern Debt' completed.",
            self.telnet(marrow, f"story complete {self.story.pk}"),
        )
        self.story.refresh_from_db()
        self.assertEqual(self.story.status, StoryStatus.COMPLETED)

    def test_the_plot_gate_the_routing_and_a_story_nobody_is_in(self) -> None:
        pitch = EpisodeFactory(
            chapter=self.chapter, title="A Loose Thread", order=4, maturity=StoryMaturity.PITCH
        )
        self.assertIn(
            "This episode is not ready to be promoted to Plot. It needs a resting conclusion "
            "and either an outbound transition or an explicit ending.",
            self.telnet(self.ravenna, f"story promote {pitch.pk}=plot"),
        )
        pitch.refresh_from_db()
        self.assertEqual(pitch.maturity, StoryMaturity.PITCH)

        # The author routes the story, never the GM after the fact: with two ways out of
        # an episode, the lowest-ordered transition is the one taken.
        third = EpisodeFactory(chapter=self.chapter, title="The Third Knock", order=3)
        TransitionFactory(source_episode=self.first, target_episode=third, order=1)
        self.assertIn(
            "Episode 'The First Knock' resolved.",
            self.telnet(self.ravenna, f"story resolve {self.first.pk}"),
        )
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.current_episode_id, self.second.pk)
        self.assertTrue(EpisodeResolution.objects.filter(episode=self.first).exists())

        self.progress.delete()
        self.assertIn(
            "No active progress record found for this story.",
            self.telnet(self.ravenna, f"story resolve {self.second.pk}"),
        )

    def test_a_gm_running_her_own_arc_earns_nothing_for_it(self) -> None:
        own = StoryFactory(
            title="Ravenna's Reckoning",
            owner=StoryOwner.CHARACTER,
            character_sheet=self.ravenna.sheet_data,
            primary_table=self.table,
        )
        episode = EpisodeFactory(chapter__story=own, title="Alone", order=1, is_active=True)
        beat = BeatFactory(
            episode=episode, player_hint="Face it", predicate_type=BeatPredicateType.GM_MARKED
        )
        StoryProgressFactory(
            story=own, character_sheet=self.ravenna.sheet_data, current_episode=episode
        )
        self.assertIn(
            "Beat marked Success.", self.telnet(self.ravenna, f"story mark {beat.pk}=success")
        )
        self.assertFalse(self.rewarded(self.ravenna))

    def test_a_group_story_advances_one_table_at_a_time(self) -> None:
        group = StoryFactory(
            title="The Guild's Wager",
            owner=StoryOwner.GROUP,
            primary_table=self.table,
            owners=[self.ravenna.db_account],
        )
        chapter = ChapterFactory(story=group, title="Stakes", order=1, is_active=True)
        opening = EpisodeFactory(chapter=chapter, title="The Opening Bid", order=1, is_active=True)
        closing = EpisodeFactory(chapter=chapter, title="The Closing Bid", order=2)
        TransitionFactory(source_episode=opening, target_episode=closing)
        ours = GroupStoryProgressFactory(story=group, gm_table=self.table, current_episode=opening)
        theirs = GroupStoryProgressFactory(
            story=group, gm_table=GMTableFactory(gm=GMProfileFactory()), current_episode=opening
        )
        self.assertIn(
            "Episode 'The Opening Bid' resolved.",
            self.telnet(self.ravenna, f"story resolve {opening.pk}"),
        )
        ours.refresh_from_db()
        theirs.refresh_from_db()
        advanced = [p for p in (ours, theirs) if p.current_episode_id == closing.pk]
        self.assertEqual(len(advanced), 1)


class AGMTakesOnAStory(JourneyCase):
    """A GM takes on a covenant's story and a player's own, writes them, starts them, runs a
    Secret beat and schedules the session; when the GM changes, the new one can and the old one
    cannot.

    Every story here is made the way the game makes it, so it starts inactive, with no episode,
    and its GM is not among its ``owners``.
    """

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.wick = self.make_player("Wick", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(self.ysmay, self.wick, self.hobb)
        self.staff = AccountFactory(is_staff=True)
        self.ravenna_gm = GMProfileFactory(account=self.account_of(self.ravenna))
        self.bram_gm = GMProfileFactory(account=self.account_of(self.bram))
        self.table = GMTableFactory(gm=self.ravenna_gm, name="Ravenna's Table")
        self.gm = self.api(self.account_of(self.ravenna))
        self.other_gm = self.api(self.account_of(self.bram))
        self.member = self.api(self.account_of(self.wick))
        self.stranger = self.api(self.account_of(self.hobb))

    # --- the steps, each on the seam a person takes it by ---------------------------------

    def covenant_story(self) -> Story:
        """Ysmay's covenant asks for a GM and Ravenna claims the request."""
        covenant = CovenantFactory(name="The Ash Compact")
        CharacterCovenantRoleFactory(
            character_sheet=self.ysmay.sheet_data,
            covenant=covenant,
            rank=CovenantManagerRankFactory(covenant=covenant),
        )
        CharacterCovenantRoleFactory(
            character_sheet=self.wick.sheet_data,
            covenant=covenant,
            rank=CovenantRankFactory(covenant=covenant),
        )
        asked = self.web(self.ysmay, "request_gm_for_covenant", covenant_id=covenant.pk)
        self.assertTrue(asked.detail.success, asked.detail.message)
        request = covenant.gm_requests.get()
        claimed = self.web(self.ravenna, "claim_group_story_request", request_id=request.pk)
        self.assertTrue(claimed.detail.success, claimed.detail.message)
        story = Story.objects.get(covenant=covenant)
        self.assertEqual(story.status, StoryStatus.INACTIVE)
        return story

    def personal_story(self, player: ObjectDB) -> Story:
        """A story of ``player``'s own with no GM yet, as the model makes one."""
        story = Story.objects.create(
            title="The Lantern Debt",
            description="Who knocked.",
            owner=StoryOwner.CHARACTER,
            character_sheet=player.sheet_data,
        )
        create_character_progress(story=story, character_sheet=player.sheet_data)
        return story

    def offer_and_accept(self, story: Story, player: ObjectDB, client, gm_profile) -> None:
        offer = self.api(self.account_of(player)).post(
            f"/api/stories/{story.pk}/offer-to-gm/",
            {"gm_profile_id": gm_profile.pk},
            format="json",
        )
        self.assertEqual(offer.status_code, 201, offer.content)
        accepted = client.post(
            f"/api/story-gm-offers/{offer.data['id']}/accept/", {}, format="json"
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)

    def write(self, client, route: str, body: dict) -> Response:
        return client.post(f"/api/{route}/", body, format="json")

    def written(self, client, route: str, body: dict) -> Response:
        response = self.write(client, route, body)
        self.assertEqual(response.status_code, 201, response.content)
        return response

    def two_episodes(self, client, story: Story) -> tuple[Episode, Episode]:
        """A chapter of two episodes with a way from the first to the second."""
        order = story.chapters.count() + 1
        self.written(
            client, "chapters", {"story": story.pk, "title": f"Debts {order}", "order": order}
        )
        chapter = Chapter.objects.get(story=story, order=order)
        for place, title in ((1, "The First Knock"), (2, "The Second Knock")):
            self.written(
                client, "episodes", {"chapter": chapter.pk, "title": title, "order": place}
            )
        first, second = chapter.episodes.order_by("order")
        self.written(
            client, "transitions", {"source_episode": first.pk, "target_episode": second.pk}
        )
        return first, second

    def beat_body(self, episode: Episode, **fields: object) -> dict:
        return {
            "episode": episode.pk,
            "predicate_type": BeatPredicateType.GM_MARKED,
            "internal_description": "The collector answers to the regent.",
            "player_hint": "Who sent the collector",
            "visibility": BeatVisibility.SECRET,
            "order": 1,
            **fields,
        }

    def start(self, client, episode: Episode) -> Response:
        return client.post(f"/api/episodes/{episode.pk}/start/", {}, format="json")

    def running_covenant_story(self) -> tuple[Story, Episode]:
        """The claimed story as it stands once it runs: written, active, on its first episode."""
        story = self.covenant_story()
        chapter = ChapterFactory(story=story, title="Debts", order=1)
        first = EpisodeFactory(chapter=chapter, title="The First Knock", order=1)
        second = EpisodeFactory(chapter=chapter, title="The Second Knock", order=2)
        TransitionFactory(source_episode=first, target_episode=second)
        story.status = StoryStatus.ACTIVE
        story.save(update_fields=["status"])
        advance_progress_to_episode(story.group_progress_records.get(), first)
        return story, first

    def beat_with_visibility(self, episode: Episode, visibility: str, order: int) -> Beat:
        """A beat its GM marks, which is what makes the episode need a session."""
        return BeatFactory(
            episode=episode,
            order=order,
            visibility=visibility,
            predicate_type=BeatPredicateType.GM_MARKED,
            player_hint="Who sent the collector",
        )

    def session_request(self, story: Story, episode: Episode) -> SessionRequest:
        """The request the game opens by itself for an episode with such a beat."""
        self.beat_with_visibility(episode, BeatVisibility.HINTED, 1)
        evaluate_auto_beats(story.group_progress_records.get())
        return SessionRequest.objects.get(episode=episode)

    def queue(self, client) -> dict:
        response = client.get("/api/stories/gm-queue/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    # --- 3: writing for a story the GM took on --------------------------------------------

    @tag("regression")
    def test_the_gm_writes_for_a_story_she_claimed_and_a_stranger_does_not(self) -> None:
        """Regression for #5764. The checks asked only who owns the story, and claiming one
        makes nobody its owner."""
        story = self.covenant_story()
        first, _second = self.two_episodes(self.gm, story)
        beat = self.written(self.gm, "beats", self.beat_body(first))
        stake_body = {
            "beat": beat.data["id"],
            "subject_kind": StakeSubjectKind.CUSTOM,
            "subject_label": "The covenant's name",
            "player_summary": "The covenant's good name.",
            "severity": 1,
        }
        seed_default_gm_level_caps()
        self.ravenna_gm.level = GMLevel.SENIOR
        self.ravenna_gm.save(update_fields=["level"])
        self.written(self.gm, "stakes", stake_body)
        chapter_url = f"/api/chapters/{first.chapter_id}/"
        episode_url = f"/api/episodes/{first.pk}/"
        beat_url = f"/api/beats/{beat.data['id']}/"
        for url in (chapter_url, episode_url, beat_url):
            changed = self.gm.patch(url, {"order": 4}, format="json")
            self.assertEqual(changed.status_code, 200, changed.content)

        for client in (self.other_gm, self.member, self.stranger):
            for url in (chapter_url, episode_url):
                self.assertEqual(client.patch(url, {"order": 9}, format="json").status_code, 403)
                self.assertEqual(client.delete(url).status_code, 403)
            self.assertEqual(client.patch(beat_url, {"order": 9}, format="json").status_code, 404)
            self.assertEqual(self.write(client, "beats", self.beat_body(first)).status_code, 400)
            self.assertEqual(self.write(client, "stakes", stake_body).status_code, 400)
        self.assertEqual(Beat.objects.filter(episode=first).count(), 1)

    @tag("regression")
    def test_a_story_staff_give_to_a_table_is_its_gms_to_run(self) -> None:
        """Regression for the GM night played before the first players. Staff make a story and
        give it to Ravenna's table, and Ravenna, who is not staff, opens it and writes it."""
        staff = self.api(self.staff)
        self.written(
            staff,
            "stories",
            {"title": "The Harrow Mill", "description": "Who woke it.", "privacy": "private"},
        )
        story = Story.objects.get(title="The Harrow Mill")
        self.assertEqual(story.owner, StoryOwner.UNASSIGNED)
        self.assertEqual(self.gm.get(f"/api/stories/{story.pk}/").status_code, 404)

        given = staff.post(
            f"/api/stories/{story.pk}/assign-to-owner/",
            {"owner": StoryOwner.GROUP, "gm_table": self.table.pk},
            format="json",
        )
        self.assertEqual(given.status_code, 200, given.content)

        opened = self.gm.get(f"/api/stories/{story.pk}/")
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertEqual(opened.data["description"], "Who woke it.")
        self.written(self.gm, "chapters", {"story": story.pk, "title": "The Wheel", "order": 1})
        self.assertEqual(self.other_gm.get(f"/api/stories/{story.pk}/").status_code, 404)

    @tag("regression")
    def test_when_the_gm_changes_the_new_one_writes_and_the_old_one_does_not(self) -> None:
        """Regression for #5764. Every way a story changes GM: the table is handed on, staff
        move the story, and the GM gives it up. The first GM is among the ``owners`` here, as
        the GM of a character made for a table was, and still loses the story."""
        bram_table = GMTableFactory(gm=self.bram_gm, name="Bram's Table")

        def hand_on_the_table(story: Story) -> None:
            response = self.api(self.staff).post(
                f"/api/gm/tables/{self.table.pk}/transfer_ownership/",
                {"new_gm": self.bram_gm.pk},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.content)

        def staff_move_the_story(story: Story) -> None:
            response = self.api(self.staff).post(
                f"/api/stories/{story.pk}/assign-to-table/",
                {"table": bram_table.pk},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.content)

        def give_it_up(story: Story) -> None:
            response = self.gm.post(f"/api/stories/{story.pk}/surrender/", {}, format="json")
            self.assertEqual(response.status_code, 200, response.content)
            self.offer_and_accept(story, self.ysmay, self.other_gm, self.bram_gm)

        for change in (staff_move_the_story, give_it_up, hand_on_the_table):
            with self.subTest(change=change.__name__):
                story = self.personal_story(self.ysmay)
                self.offer_and_accept(story, self.ysmay, self.gm, self.ravenna_gm)
                story.owners.add(self.account_of(self.ravenna))
                first, _second = self.two_episodes(self.gm, story)
                change(story)

                url = f"/api/episodes/{first.pk}/"
                body = {"story": story.pk, "title": "The Reckoning", "order": 7}
                self.assertEqual(self.gm.patch(url, {"order": 5}, format="json").status_code, 403)
                self.assertEqual(self.write(self.gm, "chapters", body).status_code, 400)
                changed = self.other_gm.patch(url, {"order": 5}, format="json")
                self.assertEqual(changed.status_code, 200, changed.content)
                self.written(self.other_gm, "chapters", body)

    # --- 4 and 5: the story starts to run -------------------------------------------------

    @tag("regression")
    def test_the_gm_starts_a_story_on_its_first_episode_and_it_reaches_her_queue(self) -> None:
        """Regression for #5764. No page, request or command could set the first episode, and
        nothing made a story active, so the queue and the dashboard stayed empty."""
        story = self.covenant_story()
        first, second = self.two_episodes(self.gm, story)
        self.assertEqual(self.queue(self.gm)["episodes_ready_to_run"], [])

        for client in (self.other_gm, self.member, self.stranger):
            self.assertEqual(self.start(client, first).status_code, 403)
        story.refresh_from_db()
        self.assertEqual(story.status, StoryStatus.INACTIVE)

        started = self.start(self.gm, first)
        self.assertEqual(started.status_code, 200, started.content)
        story.refresh_from_db()
        self.assertEqual(story.status, StoryStatus.ACTIVE)
        ready = self.queue(self.gm)["episodes_ready_to_run"]
        self.assertEqual([row["episode_id"] for row in ready], [first.pk])
        self.assertEqual(self.queue(self.other_gm)["episodes_ready_to_run"], [])
        mine = self.member.get("/api/stories/my-active/").json()["group_stories"]
        self.assertEqual([row["current_episode_title"] for row in mine], ["The First Knock"])

        again = self.start(self.gm, second)
        self.assertEqual(again.status_code, 400)
        self.assertEqual(again.json()["non_field_errors"], ["This story is already on an episode."])

    @tag("regression")
    def test_a_personal_and_a_global_story_start_the_same_way(self) -> None:
        """Regression for #5764. One request starts a story whatever kind it is, and the
        author page is told where the story stands."""
        personal = self.personal_story(self.ysmay)
        self.offer_and_accept(personal, self.ysmay, self.gm, self.ravenna_gm)
        first, _second = self.two_episodes(self.gm, personal)
        page = self.gm.get(f"/api/stories/{personal.pk}/").json()
        self.assertIsNone(page["progress"]["current_episode_id"])
        self.assertIsNone(self.member.get(f"/api/stories/{personal.pk}/").json()["progress"])
        self.assertEqual(self.start(self.gm, first).status_code, 200)
        personal.refresh_from_db()
        self.assertEqual(personal.status, StoryStatus.ACTIVE)
        page = self.gm.get(f"/api/stories/{personal.pk}/").json()
        self.assertEqual(page["progress"]["current_episode_id"], first.pk)

        metaplot = Story.objects.create(
            title="The Long Night", description="", owner=StoryOwner.GLOBAL
        )
        create_global_progress(story=metaplot)
        staff = self.api(self.staff)
        opening, _next = self.two_episodes(staff, metaplot)
        self.assertEqual(self.start(self.gm, opening).status_code, 403)
        started = self.start(staff, opening)
        self.assertEqual(started.status_code, 200, started.content)
        metaplot.refresh_from_db()
        self.assertEqual(metaplot.status, StoryStatus.ACTIVE)

    @tag("regression")
    def test_a_story_already_under_way_is_active_once_a_gm_takes_it(self) -> None:
        """Regression for #5764. A story that stands on an episode starts to run when it gets
        its GM; a story that ended stays ended."""
        story = self.personal_story(self.ysmay)
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
        progress = story.progress_records.get()
        progress.current_episode = episode
        progress.save(update_fields=["current_episode"])
        self.offer_and_accept(story, self.ysmay, self.gm, self.ravenna_gm)
        story.refresh_from_db()
        self.assertEqual(story.status, StoryStatus.ACTIVE)

        self.assertEqual(
            self.gm.post(f"/api/stories/{story.pk}/complete/", {}, format="json").status_code, 200
        )
        self.assertEqual(
            self.gm.post(f"/api/stories/{story.pk}/surrender/", {}, format="json").status_code, 200
        )
        taken = self.gm.post(
            f"/api/stories/{story.pk}/assign-to-table/", {"table": self.table.pk}, format="json"
        )
        self.assertEqual(taken.status_code, 200, taken.content)
        story.refresh_from_db()
        self.assertEqual(story.status, StoryStatus.COMPLETED)

    # --- 6: a Secret beat ------------------------------------------------------------------

    @tag("regression")
    def test_the_gm_marks_the_secret_beat_she_wrote_and_nobody_else_learns_of_it(self) -> None:
        """Regression for #5764. A Secret beat was left out for everybody but staff, the GM who
        wrote it included. To a player it answers exactly as a beat that is not there."""
        _story, first = self.running_covenant_story()
        secret = self.beat_with_visibility(first, BeatVisibility.SECRET, 1).pk
        hinted = self.beat_with_visibility(first, BeatVisibility.HINTED, 2).pk
        missing = Beat.objects.order_by("-pk").first().pk + 1000

        listed = self.gm.get("/api/beats/", {"episode": first.pk}).json()
        self.assertEqual({row["id"] for row in listed["results"]}, {secret, hinted})
        for client in (self.member, self.stranger, self.other_gm):
            listed = client.get("/api/beats/", {"episode": first.pk}).json()
            self.assertEqual((listed["count"], listed["results"][0]["id"]), (1, hinted))
            for method, path in (
                ("get", ""),
                ("patch", ""),
                ("post", "mark/"),
                ("post", "contribute/"),
                ("get", "stakes-summary/"),
                ("get", "readiness/"),
                ("get", "stake-availability/"),
            ):
                with self.subTest(method=method, path=path):
                    answers = [
                        getattr(client, method)(f"/api/beats/{pk}/{path}", {}, format="json")
                        for pk in (secret, missing)
                    ]
                    self.assertEqual([a.status_code for a in answers], [404, 404])
                    self.assertEqual(answers[0].json(), answers[1].json())

        told = self.telnet(self.wick, f"story beats {first.pk}")
        self.assertIn(f"[{hinted}] Who sent the collector", told)
        self.assertNotIn(f"[{secret}]", told)

        marked = self.gm.post(
            f"/api/beats/{secret}/mark/", {"outcome": BeatOutcome.SUCCESS}, format="json"
        )
        self.assertEqual(marked.status_code, 201, marked.content)

    def test_an_assistant_is_given_the_secret_beat_her_claim_is_approved_for(self) -> None:
        """Bram asks to run a beat, and Ravenna then makes it Secret. He gets it back when she
        approves his claim, without her private description, and no other Secret beat."""
        _story, first = self.running_covenant_story()
        self.beat_with_visibility(first, BeatVisibility.SECRET, 1)
        claimed = self.beat_with_visibility(first, BeatVisibility.HINTED, 2)
        claimed.internal_description = "The collector answers to the regent."
        claimed.agm_eligible = True
        claimed.save(update_fields=["internal_description", "agm_eligible"])
        url = f"/api/beats/{claimed.pk}/"

        asked = self.written(
            self.other_gm, "assistant-gm-claims/request", {"beat": claimed.pk}
        ).json()
        self.assertEqual(asked["status"], AssistantClaimStatus.REQUESTED)
        hidden = self.gm.patch(url, {"visibility": BeatVisibility.SECRET}, format="json")
        self.assertEqual(hidden.status_code, 200, hidden.content)
        self.assertEqual(self.other_gm.get("/api/beats/").json()["results"], [])
        self.assertEqual(self.other_gm.get(url).status_code, 404)

        approve = f"/api/assistant-gm-claims/{asked['id']}/approve/"
        self.assertEqual(self.other_gm.post(approve, {}, format="json").status_code, 403)
        self.assertEqual(self.other_gm.get("/api/beats/").json()["results"], [])
        approved = self.gm.post(approve, {}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)

        listed = self.other_gm.get("/api/beats/").json()["results"]
        self.assertEqual([row["id"] for row in listed], [claimed.pk])
        self.assertIsNone(listed[0]["internal_description"])
        self.assertNotIn("regent", self.other_gm.get(url).content.decode())
        self.assertEqual(
            self.gm.get(url).json()["internal_description"], "The collector answers to the regent."
        )
        self.assertEqual(self.stranger.get("/api/beats/").json()["results"], [])

    @tag("regression")
    def test_an_assistant_runs_her_beat_of_a_story_she_may_not_read(self) -> None:
        """Regression for #5764. The beat of a private story was missing for the Assistant GM
        its GM had approved, who could then neither read it nor mark it. The approval gives
        them that one beat, and nothing else of the story."""
        story, first = self.running_covenant_story()
        other = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        claimed = self.beat_with_visibility(first, BeatVisibility.HINTED, 2)
        claimed.agm_eligible = True
        claimed.save(update_fields=["agm_eligible"])
        url = f"/api/beats/{claimed.pk}/"
        story_url = f"/api/stories/{story.pk}/"

        asked = self.written(
            self.other_gm, "assistant-gm-claims/request", {"beat": claimed.pk}
        ).json()
        story.privacy = StoryPrivacy.PRIVATE
        story.save(update_fields=["privacy"])
        self.assertEqual(self.other_gm.get(url).status_code, 404)
        approved = self.gm.post(
            f"/api/assistant-gm-claims/{asked['id']}/approve/", {}, format="json"
        )
        self.assertEqual(approved.status_code, 200, approved.content)

        for privacy in (StoryPrivacy.PRIVATE, StoryPrivacy.INVITE_ONLY):
            with self.subTest(privacy=privacy):
                story.privacy = privacy
                story.save(update_fields=["privacy"])
                self.assertEqual(self.other_gm.get(url).status_code, 200)
                listed = self.other_gm.get("/api/beats/").json()["results"]
                self.assertEqual([row["id"] for row in listed], [claimed.pk])
                for hidden in (
                    story_url,
                    f"/api/episodes/{first.pk}/",
                    f"/api/beats/{other.pk}/",
                ):
                    self.assertIn(self.other_gm.get(hidden).status_code, (403, 404), hidden)
                self.assertEqual(self.stranger.get(url).status_code, 404)

        outcome = {"outcome": BeatOutcome.SUCCESS}
        self.assertEqual(self.stranger.post(f"{url}mark/", outcome, format="json").status_code, 404)
        marked = self.other_gm.post(f"{url}mark/", outcome, format="json")
        self.assertEqual(marked.status_code, 201, marked.content)
        claimed.refresh_from_db()
        self.assertEqual(claimed.outcome, BeatOutcome.SUCCESS)

    @tag("regression")
    def test_a_request_that_names_a_secret_beat_is_refused_as_if_there_were_none(self) -> None:
        """Regression for #5764. Every request and typed line that takes a beat by its number
        answers a Secret one as it answers a number no beat has."""
        story, first = self.running_covenant_story()
        secret = self.beat_with_visibility(first, BeatVisibility.SECRET, 1).pk
        missing = Beat.objects.order_by("-pk").first().pk + 1000
        # The horse is Wick's, and it is not at stake on this beat.
        horse = TreasuredSubjectFactory(owner=self.wick.sheet_data.roster_entry.current_tenure)
        StakeFactory(beat_id=secret, subject_label="The regent's ring")

        def shown(client, route: str, body: dict, pk: int) -> tuple[int, str]:
            answer = client.post(f"/api/{route}/", body, format="json")
            return answer.status_code, answer.content.decode().replace(str(pk), "N")

        bodies = {
            "stakes": lambda pk: {"beat": pk, "subject_kind": "custom", "severity": 1},
            "treasured-signoffs": lambda pk: {"beat": pk, "treasured_subject": horse.pk},
            "assistant-gm-claims/request": lambda pk: {"beat": pk},
            "protected-subjects": lambda pk: {
                "story": story.pk,
                "beat": pk,
                "subject_kind": "custom",
                "subject_label": "A ring",
            },
            "episode-progression-requirements": lambda pk: {
                "episode": first.pk,
                "beat": pk,
                "required_outcome": "success",
            },
        }
        for route, body in bodies.items():
            for client in (self.member, self.other_gm):
                with self.subTest(route=route):
                    named = shown(client, route, body(secret), secret)
                    nothing = shown(client, route, body(missing), missing)
                    self.assertEqual(named, nothing)
                    self.assertGreaterEqual(named[0], 400)
        pending = self.member.get("/api/stories/my-pending-signoffs/", {"beats": [secret]})
        self.assertEqual(pending.json(), [])

        for character, line in (
            (self.wick, "story signoff {}=" + horse.subject_label),
            (self.wick, "story mark {}=success"),
            (self.bram, "story mark {}=success"),
        ):
            with self.subTest(line=line):
                self.watch(character)
                named, nothing = (
                    self.telnet(character, line.format(pk)).replace(str(pk), "N")
                    for pk in (secret, missing)
                )
                self.assertEqual(named, nothing)
        for key in ("run_beat", "declare_stakes", "mark_beat"):
            with self.subTest(key=key):
                named, nothing = (
                    self.web(self.bram, key, beat_id=pk, outcome="success").detail.message
                    for pk in (secret, missing)
                )
                self.assertEqual(named, nothing)

    @tag("regression")
    def test_a_player_signs_off_her_own_subject_on_a_secret_beat(self) -> None:
        """Regression for #5764. The stakes waited for a sign-off nobody could give. The rule of
        #1853: the beat reads "(Hidden Beat)" with the player's own subject, and nothing else."""
        _story, first = self.running_covenant_story()
        secret = self.beat_with_visibility(first, BeatVisibility.SECRET, 1).pk
        horse = TreasuredSubjectFactory(
            owner=self.wick.sheet_data.roster_entry.current_tenure, subject_label="Her old horse"
        )
        StakeFactory(
            beat_id=secret,
            subject_kind=horse.subject_kind,
            subject_label=horse.subject_label,
            subject_sheet=horse.subject_sheet,
        )
        pending_url, signoffs = "/api/stories/my-pending-signoffs/", "/api/treasured-signoffs/"
        signoff = {"beat": secret, "treasured_subject": horse.pk}

        def waiting_for_a_signoff() -> int:
            counts = self.gm.get(
                f"/api/beats/{secret}/stake-availability/", {"sheets": [self.wick.sheet_data.pk]}
            )
            return counts.json()["needs_signoff"]

        told = self.telnet(self.wick, f"story beats {first.pk}")
        self.assertIn(
            f"  [{secret}] (Hidden Beat)\n      SIGN-OFF NEEDED: Her old horse", strip_ansi(told)
        )
        self.assertNotIn("Who sent the collector", told)
        self.assertNotIn("unsatisfied", told)
        self.assertEqual(
            self.member.get(pending_url, {"beats": [secret]}).json(),
            [{"beat_id": secret, "treasured_subject_ids": [horse.pk]}],
        )
        self.assertEqual(self.member.get(f"/api/beats/{secret}/").status_code, 404)

        # Nobody else learns of it, by their own list or by naming her subject.
        self.assertIn("No beats yet", self.telnet(self.ysmay, f"story beats {first.pk}"))
        self.assertEqual(self.stranger.get(pending_url, {"beats": [secret]}).json(), [])
        self.assertEqual(self.write(self.stranger, "treasured-signoffs", signoff).status_code, 400)
        self.assertEqual(waiting_for_a_signoff(), 1)

        given = self.member.post(signoffs, signoff, format="json")
        self.assertEqual(given.status_code, 201, given.content)
        self.assertEqual(waiting_for_a_signoff(), 0)
        line = f"story signoff {secret}=Her old horse"
        self.assertIn(
            f"Withdrawn: Her old horse on beat {secret}.",
            self.telnet(self.wick, f"story/withdraw signoff {secret}=Her old horse"),
        )
        self.assertEqual(waiting_for_a_signoff(), 1)
        self.assertIn(f"Signed off: Her old horse on beat {secret}.", self.telnet(self.wick, line))
        self.assertEqual(waiting_for_a_signoff(), 0)

        # Once the beat has an outcome there is nothing left to agree to.
        self.telnet(self.wick, f"story/withdraw signoff {secret}=Her old horse")
        done = self.gm.post(
            f"/api/beats/{secret}/mark/", {"outcome": BeatOutcome.SUCCESS}, format="json"
        )
        self.assertEqual(done.status_code, 201, done.content)
        self.assertEqual(self.member.get(pending_url, {"beats": [secret]}).json(), [])
        self.assertNotIn("SIGN-OFF", self.telnet(self.wick, f"story beats {first.pk}"))

    @tag("regression")
    def test_the_private_text_of_a_beat_names_no_battle_and_no_deed(self) -> None:
        """Regression for #5764. A battle with no name of its own and a deed with no text of
        its own took the GM's private description, and players read both."""
        _story, first = self.running_covenant_story()
        seed_default_gm_level_caps()
        self.ravenna_gm.level = GMLevel.SENIOR
        self.ravenna_gm.save(update_fields=["level"])
        private = "The collector answers to the regent."
        scene = SceneFactory(room=self.lantern, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.ravenna), is_gm=True)

        siege = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        siege.kind, siege.internal_description = BeatKind.ENCOUNTER, private
        siege.save(update_fields=["kind", "internal_description"])
        BeatStagedBattleFactory(
            beat=siege, name="", blueprint=BattleMapBlueprintFactory(name="The Ferry Gate")
        )
        run = self.web(self.ravenna, "run_beat", beat_id=siege.pk)
        self.assertTrue(run.detail.success, run.detail.message)
        battle = Battle.objects.get(pk=run.detail.data["battle_id"])
        with self.subTest(named="battle"):
            self.assertEqual(battle.name, "The Ferry Gate")

        # A deed is paid by the danger against a character's level.
        CharacterClassLevelFactory(
            character=self.ysmay.sheet_data, character_class=CharacterClassFactory(), level=5
        )
        self.ysmay.sheet_data.invalidate_class_level_cache()
        debt = self.personal_story(self.ysmay)
        self.offer_and_accept(debt, self.ysmay, self.gm, self.ravenna_gm)
        knock, _second = self.two_episodes(self.gm, debt)
        self.assertEqual(self.start(self.gm, knock).status_code, 200)
        errand = self.beat_with_visibility(knock, BeatVisibility.HINTED, 1)
        errand.internal_description, errand.player_resolution_text = private, ""
        errand.save(update_fields=["internal_description", "player_resolution_text"])
        marked = self.gm.post(
            f"/api/beats/{errand.pk}/mark/",
            {"outcome": BeatOutcome.SUCCESS, "danger_declared_after": RenownRisk.HIGH},
            format="json",
        )
        self.assertEqual(marked.status_code, 201, marked.content)
        deed = LegendEntry.objects.get(persona=self.ysmay.sheet_data.primary_persona)
        with self.subTest(named="deed"):
            self.assertEqual((deed.title, deed.description), (debt.title, debt.title))

    # --- 7 and 8: the session --------------------------------------------------------------

    @tag("regression")
    def test_the_covenant_reads_its_story_while_a_session_is_arranged(self) -> None:
        """Regression for #5764. The page asks for the session request and the story log. Only
        a character with a part of their own in the story was answered."""
        story, first = self.running_covenant_story()
        self.session_request(story, first)
        mine = self.member.get("/api/stories/my-active/").json()["group_stories"][0]
        request_id = mine["open_session_request_id"]
        self.assertIsNotNone(request_id)

        for path in (
            f"/api/session-requests/{request_id}/",
            f"/api/stories/{story.pk}/",
            f"/api/stories/{story.pk}/log/",
            f"/api/episodes/{first.pk}/",
        ):
            with self.subTest(path=path):
                answer = self.member.get(path)
                self.assertEqual(answer.status_code, 200, answer.content)
        url = f"/api/session-requests/{request_id}/"
        self.assertEqual(self.stranger.get(url).status_code, 404)
        self.assertEqual(self.stranger.get("/api/session-requests/").json()["count"], 0)
        self.assertEqual(self.other_gm.get(url).status_code, 404)
        self.assertEqual(self.member.post(f"{url}cancel/", {}, format="json").status_code, 403)

        seat = self.table.memberships.get(persona__character_sheet=self.wick.sheet_data)
        self.assertEqual(
            self.member.delete(f"/api/gm/table-memberships/{seat.pk}/").status_code, 204
        )
        self.assertEqual(self.member.get(url).status_code, 404)

    @tag("regression")
    def test_the_gm_of_the_table_schedules_the_session_whoever_that_is_now(self) -> None:
        """Regression for #5764. The queue listed only requests that name a GM, and nothing
        ever named one."""
        story, first = self.running_covenant_story()
        self.session_request(story, first)
        row = self.queue(self.gm)["assigned_session_requests"][0]
        self.assertEqual((row["episode_id"], row["status"]), (first.pk, "open"))
        url = f"/api/session-requests/{row['session_request_id']}/create-event/"
        room = RoomProfileFactory()
        body = {
            "name": "The First Knock",
            "scheduled_real_time": (timezone.now() + timedelta(days=7)).isoformat(),
            "host_persona": self.bram.sheet_data.primary_persona.pk,
            "location_id": room.pk,
        }
        self.assertIn(self.other_gm.post(url, body, format="json").status_code, (403, 404))
        self.assertEqual(self.member.post(url, body, format="json").status_code, 403)

        moved = self.api(self.staff).post(
            f"/api/gm/tables/{self.table.pk}/transfer_ownership/",
            {"new_gm": self.bram_gm.pk},
            format="json",
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(self.queue(self.gm)["assigned_session_requests"], [])
        self.assertIn(self.gm.post(url, body, format="json").status_code, (403, 404))
        self.assertEqual(len(self.queue(self.other_gm)["assigned_session_requests"]), 1)
        scheduled = self.other_gm.post(url, body, format="json")
        self.assertEqual(scheduled.status_code, 201, scheduled.content)
        request = SessionRequest.objects.get(pk=row["session_request_id"])
        self.assertEqual(request.status, SessionRequestStatus.SCHEDULED)

    def test_another_guest_of_the_table_is_not_let_into_a_players_own_story(self) -> None:
        """A personal story's session is its player's and its GM's, not the whole table's."""
        story = self.personal_story(self.ysmay)
        self.offer_and_accept(story, self.ysmay, self.gm, self.ravenna_gm)
        first, _second = self.two_episodes(self.gm, story)
        self.written(self.gm, "beats", self.beat_body(first, kind=BeatKind.SITUATION))
        self.assertEqual(self.start(self.gm, first).status_code, 200)
        join_table(self.table, self.wick.sheet_data.primary_persona)
        request = SessionRequest.objects.get(episode=first)
        url = f"/api/session-requests/{request.pk}/"
        self.assertEqual(self.api(self.account_of(self.ysmay)).get(url).status_code, 200)
        self.assertEqual(self.member.get(url).status_code, 404)

    @tag("regression")
    def test_an_edited_beat_does_not_ask_again_for_a_session_the_gm_called_off(self) -> None:
        """Regression for #5764. Each corrected word opened the cancelled request again."""
        _story, first = self.running_covenant_story()
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        url = f"/api/beats/{beat.pk}/"
        # The first edit of an episode that never asked opens its request.
        self.assertEqual(self.gm.patch(url, {"order": 2}, format="json").status_code, 200)
        (row,) = self.queue(self.gm)["assigned_session_requests"]
        called_off = self.gm.post(
            f"/api/session-requests/{row['session_request_id']}/cancel/", {}, format="json"
        )
        self.assertEqual(called_off.status_code, 200, called_off.content)

        self.assertEqual(self.gm.patch(url, {"order": 3}, format="json").status_code, 200)
        self.assertEqual(self.queue(self.gm)["assigned_session_requests"], [])
        self.assertEqual(SessionRequest.objects.filter(episode=first).count(), 1)

        # A beat written after that is new work, and it does ask.
        self.written(self.gm, "beats", self.beat_body(first, order=4))
        self.assertEqual(len(self.queue(self.gm)["assigned_session_requests"]), 1)

    @tag("regression")
    def test_the_covenant_reads_its_story_when_it_is_private(self) -> None:
        """Regression for #5764. The story was listed for its members, and its page was not
        there for them."""
        story, first = self.running_covenant_story()
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        paths = (
            f"/api/stories/{story.pk}/",
            f"/api/episodes/{first.pk}/",
            f"/api/beats/{beat.pk}/",
        )
        for privacy in (StoryPrivacy.PRIVATE, StoryPrivacy.INVITE_ONLY):
            story.privacy = privacy
            story.save(update_fields=["privacy"])
            mine = self.member.get("/api/stories/my-active/").json()["group_stories"]
            self.assertEqual([row["story_id"] for row in mine], [story.pk])
            for path in paths:
                with self.subTest(privacy=privacy, path=path):
                    answer = self.member.get(path)
                    self.assertEqual(answer.status_code, 200, answer.content)
                    self.assertEqual(self.stranger.get(path).status_code, 404)

        # The story is still theirs to read once it has ended.
        set_progress_status(story.group_progress_records.get(), ProgressStatus.COMPLETED)
        for path in paths:
            with self.subTest(ended=True, path=path):
                self.assertEqual(self.member.get(path).status_code, 200)
                self.assertEqual(self.stranger.get(path).status_code, 404)

        seat = self.table.memberships.get(persona__character_sheet=self.wick.sheet_data)
        self.member.delete(f"/api/gm/table-memberships/{seat.pk}/")
        for path in paths:
            self.assertEqual(self.member.get(path).status_code, 404)

    @tag("regression")
    def test_a_seat_alone_does_not_open_a_covenants_private_story(self) -> None:
        """Regression for #5764. Hobb, of another covenant, sits at the same table, and the
        private story of Ysmay's covenant was there for him too."""
        story, first = self.running_covenant_story()
        story.privacy = StoryPrivacy.PRIVATE
        story.save(update_fields=["privacy"])
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        paths = (
            f"/api/stories/{story.pk}/",
            f"/api/episodes/{first.pk}/",
            f"/api/beats/{beat.pk}/",
        )
        other = CovenantFactory(name="The Salt Oath")
        CharacterCovenantRoleFactory(
            character_sheet=self.hobb.sheet_data,
            covenant=other,
            rank=CovenantRankFactory(covenant=other),
        )
        join_table(self.table, self.hobb.sheet_data.primary_persona)
        # The table also tells a story that belongs to no covenant.
        shared = StoryFactory(
            owner=StoryOwner.GROUP, primary_table=self.table, privacy=StoryPrivacy.PRIVATE
        )
        GroupStoryProgressFactory(story=shared, gm_table=self.table)

        def read_by(client) -> list[int]:
            return [client.get(path).status_code for path in paths]

        def listed_for(client) -> set[int]:
            mine = client.get("/api/stories/my-active/").json()["group_stories"]
            runs = client.get("/api/group-story-progress/").json()["results"]
            listed = {row["story_id"] for row in mine}
            self.assertEqual({row["story"] for row in runs}, listed)
            return listed

        self.assertEqual(read_by(self.member), [200, 200, 200])
        self.assertEqual(listed_for(self.member), {story.pk, shared.pk})
        self.assertEqual(read_by(self.stranger), [404, 404, 404])
        self.assertEqual(listed_for(self.stranger), {shared.pk})
        self.assertEqual(self.stranger.get(f"/api/stories/{shared.pk}/").status_code, 200)
        self.telnet(self.hobb, f"story beats {first.pk}")
        self.assertTold(self.hobb, "That's not one of your active stories.")

        with self.subTest("somebody who takes part in it"):
            StoryParticipationFactory(story=story, character=self.hobb.sheet_data)
            self.assertEqual(read_by(self.stranger), [200, 200, 200])
            self.assertEqual(listed_for(self.stranger), {story.pk, shared.pk})

        with self.subTest("a member who has left the covenant and keeps the seat"):
            leave_covenant(
                membership=self.wick.sheet_data.covenant_role_assignments.get(
                    covenant=story.covenant
                )
            )
            self.assertEqual(read_by(self.member), [404, 404, 404])
            self.assertEqual(listed_for(self.member), {shared.pk})

    # --- 3 and 6, where a story meets another system ----------------------------------------

    @tag("regression")
    def test_the_gm_of_the_table_answers_an_invite_to_another_gms_event(self) -> None:
        """Regression for #5764. Only an owner was shown the invite and could answer it."""
        story, _first = self.running_covenant_story()
        fair = EventHostFactory(
            event=EventFactory(name="The Harvest Fair"),
            persona=self.hobb.sheet_data.primary_persona,
        ).event
        invite = create_crossover_invite(
            from_gm=GMProfileFactory(account=self.account_of(self.hobb)),
            event=fair,
            to_story=story,
        )
        listed = self.gm.get("/api/crossover-invites/").json()
        self.assertEqual([row["id"] for row in listed["results"]], [invite.pk])
        url = f"/api/crossover-invites/{invite.pk}/decline/"
        for client in (self.other_gm, self.member):
            self.assertIn(client.post(url, {}, format="json").status_code, (403, 404))
        answered = self.gm.post(url, {}, format="json")
        self.assertEqual(answered.status_code, 200, answered.content)

    @tag("regression")
    def test_a_mission_from_a_secret_beat_gives_no_hint_in_the_journal(self) -> None:
        """Regression for #5764. The player's journal quoted the hint of the beat a mission
        came from, a Secret one too."""
        _story, first = self.running_covenant_story()
        runs = {}
        for order, visibility in enumerate((BeatVisibility.SECRET, BeatVisibility.HINTED), 1):
            runs[visibility] = MissionInstanceFactory(
                source_beat=self.beat_with_visibility(first, visibility, order)
            )
            MissionParticipantFactory(
                instance=runs[visibility], character=self.wick.sheet_data, is_contract_holder=True
            )
        told = self.telnet(self.wick, "mission")
        # An entry runs from its own number to the next one.
        secret, hinted = (
            told.split(f"[#{runs[visibility].pk}]")[1].split("[#")[0]
            for visibility in (BeatVisibility.SECRET, BeatVisibility.HINTED)
        )
        self.assertIn("Who sent the collector", hinted)
        self.assertNotIn("Who sent the collector", secret)

    # --- who is told, and who starts the session ---------------------------------------------

    def recipients_of(self, story: Story) -> list[int]:
        """The character of every message about ``story``, one entry a delivery."""
        return sorted(
            NarrativeMessageDelivery.objects.filter(message__related_story=story).values_list(
                "recipient_character_sheet_id", flat=True
            )
        )

    @tag("regression")
    def test_the_host_starts_the_session_in_the_room_of_the_tables_gm(self) -> None:
        """Regression for a session nobody but staff could start. The GM who schedules it runs
        the story from their table, and only an owner's right to the room was asked for."""
        story, first = self.running_covenant_story()
        request = self.session_request(story, first)
        room = RoomProfileFactory(is_public=False, area=StoryAreaFactory(gm=self.ravenna_gm).area)
        scheduled = self.gm.post(
            f"/api/session-requests/{request.pk}/create-event/",
            {
                "name": "The First Knock",
                "scheduled_real_time": (timezone.now() + timedelta(days=7)).isoformat(),
                "host_persona": self.wick.sheet_data.primary_persona.pk,
                "location_id": room.pk,
            },
            format="json",
        )
        self.assertEqual(scheduled.status_code, 201, scheduled.content)
        event = f"/api/events/{SessionRequest.objects.get(pk=request.pk).event_id}"
        self.assertEqual(self.member.post(f"{event}/schedule/").status_code, 200)
        started = self.member.post(f"{event}/start/")
        self.assertEqual(started.status_code, 200, started.content)

    @tag("regression")
    def test_the_gm_runs_a_scene_whoever_was_in_the_room_first(self) -> None:
        """Regression for a session its GM could not run. A scene that began before the table's
        GM and a member of it stood in the room together never made her its GM: she started the
        event from its page and walked in, or she began the scene alone and they came to her."""
        join_table(self.table, self.wick.sheet_data.primary_persona)
        room = self.make_room("The Harrow Mill")

        def viewer_can_gm(scene: Scene) -> tuple[bool, bool]:
            row = scene.participations.filter(account=self.account_of(self.ravenna)).first()
            page = self.gm.get(f"/api/scenes/{scene.pk}/")
            return bool(row and row.is_gm), page.data["viewer_can_gm"]

        with self.subTest("the scene is there when she walks in after them"):
            scene = SceneFactory(location=room.room_profile, is_active=True)
            self.wick.move_to(room)
            self.assertEqual(viewer_can_gm(scene), (False, False))
            self.ravenna.move_to(room)
            self.assertEqual(viewer_can_gm(scene), (True, True))

        scene.is_active = False
        scene.save()
        with self.subTest("she begins it alone and a member of the table comes to her"):
            self.wick.move_to(self.lantern)
            self.assertTrue(self.web(self.ravenna, "start_scene").detail.success)
            scene = Scene.objects.active_for_room(room).get()
            self.wick.move_to(room)
            self.assertEqual(viewer_can_gm(scene), (True, True))
            # A GM who runs no table of anybody here is a guest in the scene.
            self.bram.move_to(room)
            self.assertFalse(
                scene.participations.filter(account=self.account_of(self.bram), is_gm=True).exists()
            )

    @tag("regression")
    def test_a_private_session_is_not_scheduled_in_a_listed_room(self) -> None:
        """Regression for a private session in a publicly listed room. It was scheduled, and
        the host was refused only when it was time to start."""
        story, first = self.running_covenant_story()
        request = self.session_request(story, first)
        answer = self.gm.post(
            f"/api/session-requests/{request.pk}/create-event/",
            {
                "name": "The First Knock",
                "scheduled_real_time": (timezone.now() + timedelta(days=7)).isoformat(),
                "host_persona": self.wick.sheet_data.primary_persona.pk,
                "location_id": RoomProfileFactory(is_public=True).pk,
                "is_public": False,
            },
            format="json",
        )
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertIn("A private event cannot be held in a publicly-listed room.", str(answer.data))
        self.assertEqual(
            SessionRequest.objects.get(pk=request.pk).status, SessionRequestStatus.OPEN
        )

    @tag("regression")
    def test_neither_a_part_in_a_story_nor_a_scene_of_it_is_posted_bare(self) -> None:
        """Regression for two requests that crashed for everybody: a part in a story is applied
        for at the story, and a scene joins an episode when it is played."""
        for route in ("story-participations", "episode-scenes"):
            with self.subTest(route=route):
                self.assertEqual(self.write(self.stranger, route, {}).status_code, 405)

    @tag("regression")
    def test_the_gm_of_the_table_is_told_what_staff_decided_about_the_canon(self) -> None:
        """Regression for a canon decision its GM never heard of. Staff's answer went to the
        owners of the story, and a GM who claimed it is not one."""
        story = self.covenant_story()
        NarrativeMessageDelivery.objects.all().delete()
        review = CanonReview.objects.create(story=story, tier=ImpactTier.WORLD)
        request_changes(review, self.staff, notes="Narrow the scope")
        self.assertEqual(self.recipients_of(story), [self.ravenna.pk])

    def seat_an_outsider(self, story: Story) -> None:
        """Hobb sits at the table for another story, and Ysmay sits there under two faces."""
        join_table(self.table, self.hobb.sheet_data.primary_persona)
        join_table(
            self.table, PersonaFactory(character_sheet=self.ysmay.sheet_data, name="The Ash Lady")
        )
        story.privacy = StoryPrivacy.PRIVATE
        story.save(update_fields=["privacy"])
        # What the claim itself sent is not what these tests ask about.
        NarrativeMessageDelivery.objects.all().delete()

    @tag("regression")
    def test_an_ooc_notice_reaches_each_member_of_the_covenant_once(self) -> None:
        """Regression for an OOC notice that crashed when one character had two faces at the
        table, and that also went to people seated there for another story."""
        story, _first = self.running_covenant_story()
        self.seat_an_outsider(story)
        sent = self.gm.post(
            f"/api/stories/{story.pk}/send-ooc/", {"body": "No session tonight."}, format="json"
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertEqual(self.recipients_of(story), sorted([self.ysmay.pk, self.wick.pk]))

    @tag("regression")
    def test_the_news_of_a_covenants_story_goes_to_the_covenant_only(self) -> None:
        """Regression for the news of a covenant's private story, which went to everybody with
        a seat at its table."""
        story, first = self.running_covenant_story()
        self.seat_an_outsider(story)
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        marked = self.gm.post(f"/api/beats/{beat.pk}/mark/", {"outcome": "success"}, format="json")
        self.assertEqual(marked.status_code, 201, marked.content)
        self.assertEqual(self.recipients_of(story), sorted([self.ysmay.pk, self.wick.pk]))

    @tag("regression")
    def test_the_end_of_a_war_covenants_story_still_reaches_its_members(self) -> None:
        """Regression for the news of a covenant's story: its end dissolves a war covenant, and
        those who were sworn then are still told how it closed."""
        story, _first = self.running_covenant_story()
        self.seat_an_outsider(story)
        covenant = story.covenant
        covenant.battle_binding = BattleBinding.CAMPAIGN
        covenant.campaign_story = story
        covenant.save(update_fields=["battle_binding", "campaign_story"])
        complete_story(story=story)
        covenant.refresh_from_db()
        self.assertIsNotNone(covenant.dissolved_at)
        NarrativeMessageDelivery.objects.all().delete()
        resolve_foreclosed_progress(
            progress=story.group_progress_records.get(), resolved_by=self.ravenna_gm
        )
        self.assertEqual(self.recipients_of(story), sorted([self.ysmay.pk, self.wick.pk]))

    @tag("regression")
    def test_an_outsider_at_the_table_does_not_complete_the_covenants_beat(self) -> None:
        """Regression for a covenant's beat that anybody with a seat at the table completed."""
        story, first = self.running_covenant_story()
        self.seat_an_outsider(story)
        beat = BeatFactory(
            episode=first,
            predicate_type=BeatPredicateType.CHARACTER_LEVEL_AT_LEAST,
            required_level=5,
        )
        run = story.group_progress_records.get()
        for player, outcome in (
            (self.hobb, BeatOutcome.UNSATISFIED),
            (self.wick, BeatOutcome.SUCCESS),
        ):
            CharacterClassLevelFactory(
                character=player.sheet_data,
                character_class=CharacterClassFactory(),
                level=5,
                is_primary=True,
            )
            player.sheet_data.invalidate_class_level_cache()
            evaluate_auto_beats(run)
            self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, outcome)

    @tag("regression")
    def test_an_outsider_at_the_table_has_no_part_in_the_covenants_public_story(self) -> None:
        """Regression for a covenant's story log and its shared beats, which were open to
        anybody with a seat at the table."""
        story, first = self.running_covenant_story()
        self.seat_an_outsider(story)
        story.privacy = StoryPrivacy.PUBLIC
        story.save(update_fields=["privacy"])
        beat = BeatFactory(
            episode=first,
            predicate_type=BeatPredicateType.AGGREGATE_THRESHOLD,
            required_points=50,
        )

        def answers(client, player: ObjectDB) -> tuple[int, int]:
            log = client.get(f"/api/stories/{story.pk}/log/")
            given = client.post(
                f"/api/beats/{beat.pk}/contribute/",
                {"character_sheet": player.sheet_data.pk, "points": 5},
                format="json",
            )
            return log.status_code, given.status_code

        self.assertEqual(answers(self.member, self.wick), (200, 201))
        self.assertEqual(answers(self.stranger, self.hobb), (403, 400))

    @tag("regression")
    def test_staff_send_an_ooc_notice_to_those_in_a_world_story(self) -> None:
        """Regression for an OOC notice of a world story, which crashed once somebody took
        part in it."""
        story = StoryFactory(title="The Long Winter", owner=StoryOwner.GLOBAL)
        StoryParticipationFactory(story=story, character=self.hobb.sheet_data)
        sent = self.api(self.staff).post(
            f"/api/stories/{story.pk}/send-ooc/", {"body": "It snows on Friday."}, format="json"
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertEqual(self.recipients_of(story), [self.hobb.pk])

    @tag("regression")
    def test_staff_who_are_gms_surrender_another_gms_story(self) -> None:
        """Regression for the surrender button, which crashed for staff who run games too."""
        story = self.covenant_story()
        GMProfileFactory(account=self.staff)
        answer = self.api(self.staff).post(f"/api/stories/{story.pk}/surrender/")
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertIsNone(Story.objects.get(pk=story.pk).primary_table_id)

    @tag("regression")
    def test_a_typed_surrender_is_answered_whoever_types_it(self) -> None:
        """Regression for `story surrender`, which crashed for staff and for an owner who does
        not lead the story."""
        story = self.covenant_story()
        story.owners.add(self.account_of(self.bram))
        line = f"story surrender {story.pk}"
        self.assertIn("You do not oversee this story.", self.telnet(self.bram, line))
        self.assertEqual(Story.objects.get(pk=story.pk).primary_table_id, self.table.pk)
        marrow = self.make_player("Marrow", room=self.lantern)
        marrow.db_account.is_staff = True
        marrow.db_account.save(update_fields=["is_staff"])
        GMProfileFactory(account=marrow.db_account)
        self.assertIn("Surrendered oversight of", self.telnet(marrow, line))
        self.assertIsNone(Story.objects.get(pk=story.pk).primary_table_id)

    @tag("regression")
    def test_a_missed_deadline_costs_the_covenant_only(self) -> None:
        """Regression for a covenant's beat whose missed deadline also cost people with a seat
        at the table for another story."""
        story, first = self.running_covenant_story()
        self.seat_an_outsider(story)
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        beat.deadline = timezone.now() - timedelta(hours=1)
        beat.save(update_fields=["deadline"])
        stake = StakeFactory(
            beat=beat, subject_kind=StakeSubjectKind.FACTION, subject_society=SocietyFactory()
        )
        StakeResolutionFactory(
            stake=stake, column=StakeResolutionColumn.LOSS, subject_standing_delta=-5
        )
        expire_overdue_beats()
        self.assertEqual(
            sorted(SocietyReputation.objects.values_list("persona__character_sheet_id", flat=True)),
            sorted([self.ysmay.pk, self.wick.pk]),
        )

    @tag("regression")
    def test_the_gm_is_rewarded_for_the_players_of_the_story_only(self) -> None:
        """Regression for a GM's story reward that counted every seat at the table, so a
        covenant's story paid for outsiders and twice for a character with two faces."""
        story, first = self.running_covenant_story()
        self.seat_an_outsider(story)
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        marked = self.gm.post(f"/api/beats/{beat.pk}/mark/", {"outcome": "success"}, format="json")
        self.assertEqual(marked.status_code, 201, marked.content)
        reward = XPTransaction.objects.get(
            account=self.account_of(self.ravenna), reason=ProgressionReason.GM_STORY_REWARD
        )
        self.assertEqual(reward.amount, GMRewardConfig.load().beat_xp_per_player * 2)

    @tag("regression")
    def test_staff_who_run_no_games_surrender_a_story(self) -> None:
        """Regression for staff without a GM profile, who were refused the surrender of a
        story, on the web and typed."""
        story = self.covenant_story()
        answer = self.api(self.staff).post(f"/api/stories/{story.pk}/surrender/")
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertIsNone(Story.objects.get(pk=story.pk).primary_table_id)

        story.primary_table = self.table
        story.save(update_fields=["primary_table"])
        marrow = self.make_player("Marrow", room=self.lantern)
        marrow.db_account.is_staff = True
        marrow.db_account.save(update_fields=["is_staff"])
        told = self.telnet(marrow, f"story surrender {story.pk}")
        self.assertIn("Surrendered oversight of", told)
        self.assertIsNone(Story.objects.get(pk=story.pk).primary_table_id)

    # --- what whoever runs the story may not do either ---------------------------------------

    @tag("regression")
    def test_a_covenants_run_follows_its_story_to_another_table(self) -> None:
        """Regression for #5764. The run answered to the table it began at, so the former GM
        could still stop it and the present one could not find it."""
        story, _first = self.running_covenant_story()
        run = story.group_progress_records.get()
        url = f"/api/group-story-progress/{run.pk}/"
        theirs = GMTableFactory(gm=self.bram_gm, name="Bram's Table")
        # A run of somebody else's story cannot be opened at one's own table.
        refused = self.write(
            self.other_gm, "group-story-progress", {"story": story.pk, "gm_table": theirs.pk}
        )
        self.assertEqual(refused.status_code, 400, refused.content)

        moved = self.api(self.staff).post(
            f"/api/stories/{story.pk}/assign-to-table/", {"table": theirs.pk}, format="json"
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        stop = {"is_active": False}
        self.assertEqual(self.gm.patch(url, stop, format="json").status_code, 404)
        self.assertEqual(self.gm.delete(url).status_code, 404)
        self.assertEqual(self.other_gm.get(url).status_code, 200)
        self.assertEqual(self.member.get(url).status_code, 200)
        self.assertEqual(self.member.patch(url, stop, format="json").status_code, 403)
        self.assertEqual(self.other_gm.patch(url, stop, format="json").status_code, 200)

    @tag("regression")
    def test_each_episode_asks_for_its_own_session(self) -> None:
        """Regression for #5764. Only an episode written in full before the start opened a
        session request, and the request of an episode left behind stayed in the queue."""
        story = self.covenant_story()
        first, second = self.two_episodes(self.gm, story)
        third = EpisodeFactory(chapter=first.chapter, title="The Third Knock", order=3)
        self.assertEqual(self.start(self.gm, first).status_code, 200)
        self.assertEqual(self.queue(self.gm)["assigned_session_requests"], [])
        # Written while the story stands on the episode.
        self.written(self.gm, "beats", self.beat_body(first))
        rows = self.queue(self.gm)["assigned_session_requests"]
        self.assertEqual([row["episode_id"] for row in rows], [first.pk])

        self.written(self.gm, "beats", self.beat_body(second))
        self.written(
            self.gm, "transitions", {"source_episode": second.pk, "target_episode": third.pk}
        )
        resolved = self.gm.post(f"/api/episodes/{first.pk}/resolve/", {}, format="json")
        self.assertEqual(resolved.status_code, 201, resolved.content)
        rows = self.queue(self.gm)["assigned_session_requests"]
        self.assertEqual([row["episode_id"] for row in rows], [second.pk])

    def test_a_story_goes_on_from_the_frontier_and_plays_no_episode_twice(self) -> None:
        """A branch that leads nowhere yet leaves the story on no episode."""
        story = self.covenant_story()
        first, second = self.two_episodes(self.gm, story)
        way = Transition.objects.get(source_episode=first)
        way.target_episode = None
        way.save(update_fields=["target_episode"])
        self.assertEqual(self.start(self.gm, first).status_code, 200)
        resolved = self.gm.post(f"/api/episodes/{first.pk}/resolve/", {}, format="json")
        self.assertEqual(resolved.status_code, 201, resolved.content)
        again = self.start(self.gm, first)
        self.assertEqual(again.status_code, 400)
        self.assertEqual(
            again.json()["non_field_errors"], ["This episode has already been resolved."]
        )

        run = story.group_progress_records.get()
        run.status = ProgressStatus.WAITING_FOR_GM
        run.save(update_fields=["status"])
        self.assertEqual(self.start(self.gm, second).status_code, 200)
        run.refresh_from_db()
        self.assertEqual(run.status, ProgressStatus.ACTIVE)

        ended = self.personal_story(self.ysmay)
        self.offer_and_accept(ended, self.ysmay, self.gm, self.ravenna_gm)
        opening, _next = self.two_episodes(self.gm, ended)
        ended.status = StoryStatus.CANCELLED
        ended.save(update_fields=["status"])
        refused = self.start(self.gm, opening)
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json()["non_field_errors"], ["This story has ended."])

    @tag("regression")
    def test_writing_a_story_does_not_grade_it(self) -> None:
        """Regression for #5764. Whoever runs a story writes its beats and episodes, but an
        outcome is recorded by marking and a Plot episode is promoted."""
        _story, first = self.running_covenant_story()
        beat = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        self.gm.patch(f"/api/beats/{beat.pk}/", {"outcome": BeatOutcome.SUCCESS}, format="json")
        self.gm.patch(f"/api/episodes/{first.pk}/", {"maturity": StoryMaturity.PLOT}, format="json")
        beat.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.UNSATISFIED)
        self.assertEqual(first.maturity, StoryMaturity.PITCH)

    @tag("regression")
    def test_the_stakes_of_a_completed_beat_are_not_taken_apart(self) -> None:
        """Regression for #5764. The GM deletes a stake, its branch or its reward line while the
        beat is open. Once the beat is marked, each is refused and is still there."""
        _story, first = self.running_covenant_story()
        for order, marked in ((1, False), (2, True)):
            beat = self.beat_with_visibility(first, BeatVisibility.HINTED, order)
            reward = StakeRewardLineFactory(resolution__stake__beat=beat)
            if marked:
                done = self.gm.post(
                    f"/api/beats/{beat.pk}/mark/", {"outcome": BeatOutcome.SUCCESS}, format="json"
                )
                self.assertEqual(done.status_code, 201, done.content)
            for route, row in (
                ("stake-reward-lines", reward),
                ("stake-resolutions", reward.resolution),
                ("stakes", reward.resolution.stake),
            ):
                with self.subTest(route=route, marked=marked):
                    model, pk = type(row), row.pk
                    answer = self.gm.delete(f"/api/{route}/{pk}/")
                    if marked:
                        self.assertEqual(answer.status_code, 400, answer.content)
                        self.assertIn("This beat has completed", answer.content.decode())
                        self.assertEqual(self.gm.get(f"/api/{route}/{pk}/").status_code, 200)
                    else:
                        self.assertEqual(answer.status_code, 204, answer.content)
                    self.assertEqual(model.objects.filter(pk=pk).exists(), marked)

    @tag("regression")
    def test_what_was_played_is_not_deleted_and_the_rest_is(self) -> None:
        """Regression for #5764. Deleting a chapter, an episode or a beat took the record of
        what happened to the players with it."""
        story, first = self.running_covenant_story()
        marked = self.beat_with_visibility(first, BeatVisibility.HINTED, 1)
        done = self.gm.post(
            f"/api/beats/{marked.pk}/mark/", {"outcome": BeatOutcome.SUCCESS}, format="json"
        )
        self.assertEqual(done.status_code, 201, done.content)
        # A chapter where an episode was resolved, and one where a contract is open.
        resolved = EpisodeFactory(chapter=ChapterFactory(story=story, order=2), order=1)
        EpisodeResolution.objects.create(episode=resolved, gm_table=self.table)
        staked = EpisodeFactory(chapter=ChapterFactory(story=story, order=3), order=1)
        open_beat = self.beat_with_visibility(staked, BeatVisibility.HINTED, 1)
        StakeContractActivation.objects.create(
            beat=open_beat,
            party_average_level=1,
            declared_target_level=1,
            declared_risk=RenownRisk.LOW,
            effective_risk=RenownRisk.LOW,
            is_ready=True,
        )
        # One with a beat that a player gave points to, and one where the run stands now.
        given = EpisodeFactory(chapter=ChapterFactory(story=story, order=5), order=1)
        points = AggregateBeatContributionFactory(
            beat=BeatFactory(
                episode=given,
                predicate_type=BeatPredicateType.AGGREGATE_THRESHOLD,
                required_points=50,
            ),
            character_sheet=self.wick.sheet_data,
        )
        standing = EpisodeFactory(chapter=ChapterFactory(story=story, order=6), order=1)
        advance_progress_to_episode(story.group_progress_records.get(), standing)
        for route, row in (
            ("beats", marked),
            ("episodes", first),
            ("chapters", first.chapter),
            ("episodes", resolved),
            ("chapters", resolved.chapter),
            ("beats", open_beat),
            ("episodes", staked),
            ("chapters", staked.chapter),
            ("beats", points.beat),
            ("episodes", given),
            ("chapters", given.chapter),
            ("episodes", standing),
            ("chapters", standing.chapter),
        ):
            with self.subTest(route=route, pk=row.pk):
                answer = self.gm.delete(f"/api/{route}/{row.pk}/")
                self.assertEqual(answer.status_code, 400, answer.content)
                self.assertEqual(
                    answer.json(), ["This was already played, so it stays in the story."]
                )
        self.assertTrue(BeatCompletion.objects.filter(beat=marked).exists())
        self.assertTrue(AggregateBeatContribution.objects.filter(pk=points.pk).exists())

        spare = EpisodeFactory(chapter=ChapterFactory(story=story, order=4), order=1)
        loose = self.beat_with_visibility(spare, BeatVisibility.HINTED, 1)
        for route, row in (("beats", loose), ("episodes", spare), ("chapters", spare.chapter)):
            self.assertEqual(self.gm.delete(f"/api/{route}/{row.pk}/").status_code, 204)

    @tag("regression")
    def test_what_is_being_played_is_not_deleted(self) -> None:
        """Regression for #5764. A beat could be deleted under the mission, the fight, the
        battle or the scene that ran it, and what the players did there never reached the
        story."""
        story, _first = self.running_covenant_story()

        def in_play(order: int) -> Beat:
            episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=order), order=1)
            return self.beat_with_visibility(episode, BeatVisibility.HINTED, 1)

        errand = MissionInstanceFactory(source_beat=in_play(2), status=MissionStatus.ACTIVE)
        fight = CombatEncounterFactory(story_beat=in_play(3), status=RoundStatus.DECLARING)
        battle = BattleFactory(story_beat=in_play(4))
        scene = SceneFactory(room=self.lantern, is_active=True, running_beat=in_play(5))
        beats = {
            "mission": errand.source_beat,
            "fight": fight.story_beat,
            "battle": battle.story_beat,
            "scene": scene.running_beat,
        }

        def rows(beat: Beat) -> tuple[tuple[str, int], ...]:
            return (
                ("beats", beat.pk),
                ("episodes", beat.episode_id),
                ("chapters", beat.episode.chapter_id),
            )

        for played_in, beat in beats.items():
            for route, pk in rows(beat):
                with self.subTest(played_in=played_in, route=route):
                    answer = self.gm.delete(f"/api/{route}/{pk}/")
                    self.assertEqual(answer.status_code, 400, answer.content)
                    self.assertEqual(
                        answer.json(), ["This was already played, so it stays in the story."]
                    )

        # Once each of them is over and wrote nothing to its beat, the GM may delete it.
        errand.status = MissionStatus.ABANDONED
        errand.save(update_fields=["status"])
        fight.status = RoundStatus.COMPLETED
        fight.save(update_fields=["status"])
        battle.outcome = BattleOutcome.ATTACKER_MARGINAL
        battle.save(update_fields=["outcome"])
        scene.is_active = False
        scene.save(update_fields=["is_active"])
        for played_in, beat in beats.items():
            with self.subTest(over=played_in):
                self.assertEqual(self.gm.delete(f"/api/beats/{beat.pk}/").status_code, 204)

    @tag("regression")
    def test_a_fight_and_a_decisive_check_keep_a_secret_beat_from_the_players(self) -> None:
        """Regression for #5764. The fight's panel showed the hint and number of the beat it was
        for, and the pending marker named it, a Secret one too. Its scene's GM knows it."""
        _story, first = self.running_covenant_story()
        scene = SceneFactory(room=self.lantern, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.bram), is_gm=True)
        EpisodeSceneFactory(episode=first, scene=scene)
        for visibility, order in ((BeatVisibility.SECRET, 1), (BeatVisibility.HINTED, 2)):
            with self.subTest(visibility=visibility):
                beat = self.beat_with_visibility(first, visibility, order)
                fight = CombatEncounterFactory(scene=scene, story_beat=beat)
                url = f"/api/combat/{fight.pk}/"
                seen = self.member.get(url, HTTP_X_CHARACTER_ID=str(self.wick.pk))
                self.assertEqual(seen.status_code, 200, seen.content)
                self.assertEqual(
                    self.other_gm.get(url).json()["objective"]["key"], f"beat:{beat.pk}"
                )
                if visibility == BeatVisibility.SECRET:
                    self.assertIsNone(seen.json()["objective"])
                else:
                    self.assertEqual(seen.json()["objective"]["label"], "Who sent the collector")

        secret = BeatFactory(
            episode=first,
            order=3,
            visibility=BeatVisibility.SECRET,
            predicate_type=BeatPredicateType.OUTCOME_TIER,
        ).pk
        marked = self.telnet(self.bram, f"scene decisive {secret}")
        self.assertIn(f"Decisive check marked for beat #{secret}", marked)
        self.assertIn(f"beat #{secret}", self.telnet(self.bram, "scene decisive status"))
        self.assertIn(
            "No decisive check is pending in this scene.",
            self.telnet(self.wick, "scene decisive status"),
        )


class CallingTheCanon(_StoryTable):
    def make_staff_player(self, name: str):
        """A player whose account holds the Admin permission and is staff."""
        player = self.make_player(name, room=self.lantern)
        player.db_account.permissions.add("Admin")
        player.db_account.is_staff = True
        player.db_account.save(update_fields=["is_staff"])
        return player

    def test_the_gm_raises_the_stakes_and_then_steps_away(self) -> None:
        # A GM may tell a story as far as a region; a wider one waits for a higher level.
        seed_default_gm_level_caps()
        self.gm_profile.level = GMLevel.GM
        self.gm_profile.save(update_fields=["level"])
        told = self.telnet(self.ravenna, f"story review-status {self.story.pk}")
        self.assertIn("Scope: local (effective: local)", told)
        self.assertIn("Canon review: none requested", told)
        self.assertIn(
            "You do not own or lead this story.",
            self.telnet(self.hobb, f"story review-status {self.story.pk}"),
        )
        self.assertIn(
            "'scope' must be one of: personal, local, city, regional, nation, world.",
            self.telnet(self.ravenna, f"story scope {self.story.pk}=cosmic"),
        )

        told = self.telnet(self.ravenna, f"story scope {self.story.pk}=regional")
        self.assertIn("Scope set to regional for The Lantern Debt.", told)
        self.assertIn("Canon review requested; awaiting staff clearance.", told)
        told = self.telnet(self.ravenna, f"story review-status {self.story.pk}")
        self.assertIn("Scope: regional", told)
        self.assertIn("Canon review: Pending", told)

        # Staff work the queue. Marrow sends it back once, then clears the raised tier.
        marrow = self.make_staff_player("Marrow")
        review = CanonReview.objects.get(story=self.story)
        self.assertIn(
            f"Pending canon reviews:\n  [{review.pk}] The Lantern Debt — tier regional "
            "(status pending)",
            self.telnet(marrow, "canon list"),
        )
        self.assertIn(
            "canon changes <review> notes=<notes>",
            self.telnet(marrow, f"canon changes {review.pk}"),
        )
        self.assertIn("'999999' not found.", self.telnet(marrow, "canon clear 999999"))
        self.assertIn(
            f"Canon review #{review.pk} returned with changes for The Lantern Debt.",
            self.telnet(marrow, f"canon changes {review.pk} notes=Narrow the scope"),
        )
        review.refresh_from_db()
        self.assertEqual(review.status, CanonReviewStatus.CHANGES_REQUESTED)
        told = self.telnet(self.ravenna, f"story review-status {self.story.pk}")
        self.assertIn("Canon review: Changes requested", told)
        self.assertIn("Notes: Narrow the scope", told)

        self.assertIn(
            "A GM's level does not permit stories wider than regional.",
            self.telnet(self.ravenna, f"story scope {self.story.pk}=world"),
        )
        self.gm_profile.level = GMLevel.SENIOR
        self.gm_profile.save(update_fields=["level"])
        told = self.telnet(self.ravenna, f"story scope {self.story.pk}=world")
        self.assertIn("Scope set to world for The Lantern Debt.", told)
        self.assertIn("Canon review requested; awaiting staff clearance.", told)
        second = CanonReview.objects.get(story=self.story, status=CanonReviewStatus.PENDING)
        self.assertIn(
            f"Canon review #{second.pk} cleared for The Lantern Debt.",
            self.telnet(marrow, f"canon clear {second.pk} notes=Fine by me"),
        )
        self.assertIn("No pending canon reviews.", self.telnet(marrow, "canon list"))
        self.assertIn(
            "Canon review: CLEARED",
            self.telnet(self.ravenna, f"story review-status {self.story.pk}"),
        )
        self.assertIn(
            "This story's scope cannot change, because a canon review has cleared it.",
            self.telnet(self.ravenna, f"story scope {self.story.pk}=local"),
        )

        # An experienced GM's regional tier clears itself; a local tier asks for no review.
        GMProfileFactory(account=self.hobb.db_account, level=GMLevel.EXPERIENCED)
        ledger = StoryFactory(title="The Dock Ledger", owners=[self.hobb.db_account])
        self.assertIn(
            "Scope set to local for The Dock Ledger.",
            self.telnet(self.hobb, f"story scope {ledger.pk}=local"),
        )
        self.assertFalse(CanonReview.objects.filter(story=ledger).exists())
        told = self.telnet(self.hobb, f"story scope {ledger.pk}=regional")
        self.assertIn("Canon review auto-cleared by your GM level.", told)
        self.assertEqual(CanonReview.objects.get(story=ledger).status, CanonReviewStatus.CLEARED)

        told = self.telnet(self.ravenna, f"story surrender {self.story.pk}")
        self.assertIn("Surrendered oversight of The Lantern Debt. It is now seeking a GM.", told)
        self.story.refresh_from_db()
        self.assertIsNone(self.story.primary_table_id)
        self.assertIn(
            "You do not own or lead this story.",
            self.telnet(self.ravenna, f"story review-status {self.story.pk}"),
        )
        self.assertIn("story surrender <story>", self.telnet(self.ravenna, "story surrender"))

    def test_a_starting_gm_may_not_tell_a_story_wider_than_her_level_allows(self) -> None:
        """Rule 30 (#4599): a Starting GM may not set a tier past a locality."""
        seed_default_gm_level_caps()
        profile = GMProfileFactory(account=self.hobb.db_account, level=GMLevel.STARTING)
        ledger = StoryFactory(title="The Dock Ledger", owners=[self.hobb.db_account])
        self.assertIn(
            "A GM's level does not permit stories wider than local.",
            self.telnet(self.hobb, f"story scope {ledger.pk}=regional"),
        )
        profile.level = GMLevel.EXPERIENCED
        profile.save(update_fields=["level"])
        self.assertIn(
            "Canon review auto-cleared by your GM level.",
            self.telnet(self.hobb, f"story scope {ledger.pk}=regional"),
        )


class OpeningASceneRoom(JourneyCase):
    """Ravenna spins up a scene room, lets Ysmay in, and closes it with her inside."""

    def setUp(self) -> None:
        super().setUp()
        GMLevelCapFactory()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.gm_profile = GMProfileFactory(account=self.ravenna.db_account)

    @tag("regression")
    def test_a_boss_she_adds_keeps_its_first_phase_until_it_is_hurt(self) -> None:
        """Regression for a boss that ran through all its phases untouched. The phases a new
        boss gets change at two thirds and one third of its health, and a round that did it no
        harm moved it on."""
        seed_scaling_defaults()
        scene = SceneFactory(location=self.lantern.room_profile, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.ravenna.db_account, is_gm=True)
        encounter = CombatEncounterFactory(
            scene=scene, room=self.lantern, status=RoundStatus.BETWEEN_ROUNDS
        )
        pool = ThreatPoolFactory()
        added = self.telnet(
            self.ravenna, f"encounter add tier=boss pool={pool.pk} level=1 The Miller"
        )
        self.assertIn("Opponent 'The Miller' added to the encounter.", added)
        boss = encounter.opponents.get()
        self.assertEqual(boss.phases.count(), 3)

        # What the end of every round asks about each boss.
        self.assertIsNone(check_and_advance_boss_phase(boss))
        boss.health = boss.max_health * 6 // 10
        boss.save(update_fields=["health"])
        self.assertEqual(check_and_advance_boss_phase(boss).phase_number, 2)
        self.assertIsNone(check_and_advance_boss_phase(boss))
        boss.health = boss.max_health * 3 // 10
        boss.save(update_fields=["health"])
        self.assertEqual(check_and_advance_boss_phase(boss).phase_number, 3)
        self.assertIsNone(check_and_advance_boss_phase(boss))

    def test_a_room_is_spun_up_entered_left_and_closed(self) -> None:
        self.assertIn(
            "GM trust required.",
            self.telnet(self.hobb, "storyroom open The Old Mill description=A ruined mill."),
        )
        self.assertIn("storyroom open <name>", self.telnet(self.ravenna, "storyroom open"))

        told = self.telnet(
            self.ravenna, "storyroom open The Old Mill description=A ruined mill, long abandoned."
        )
        instance = InstancedRoom.objects.get(gm_owner=self.gm_profile)
        mill = instance.room.objectdb
        mill_id = mill.pk  # closing the room deletes it, and a deleted row's pk reads None
        self.assertIn(f"The Old Mill spun up (#{instance.room.pk}); grant characters access.", told)

        self.assertIn("You have no story room grants.", self.telnet(self.ysmay, "storyroom join"))
        self.assertIn(
            f"'{mill.pk}' not found.",
            self.telnet(self.ysmay, f"storyroom join {mill.pk}"),
        )
        self.assertIn(
            "'Nowhere' not found.",
            self.telnet(self.ysmay, "storyroom join Nowhere"),
        )

        result = self.web(self.ravenna, "grant_story_room", room_id=mill.pk, character_name="Ysmay")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "Ysmay may now join The Old Mill.")

        self.assertIn(
            f"Rooms you may join:\n  #{mill.pk} The Old Mill",
            self.telnet(self.ysmay, "storyroom join"),
        )
        self.assertIn(
            "You join The Old Mill.", self.telnet(self.ysmay, "storyroom join The Old Mill")
        )
        self.ysmay.refresh_from_db()
        self.assertEqual(self.ysmay.location, mill)
        self.assertIn("You leave.", self.telnet(self.ysmay, "storyroom leave"))
        self.assertEqual(self.ysmay.location, self.lantern)
        self.assertIn(
            "That cannot be done now. You are not in a story room.",
            self.telnet(self.ysmay, "storyroom leave"),
        )

        # Two grants sharing a name: the numbered list, and a number or `2-name` picks one.
        self.telnet(
            self.ravenna,
            "storyroom open The Old Mill description=The other mill, across the stream.",
        )
        twin = InstancedRoom.objects.exclude(pk=instance.pk).get(gm_owner=self.gm_profile)
        self.web(self.ravenna, "grant_story_room", room_id=twin.room.pk, character_name="Ysmay")
        self.assertIn(
            "More than one match for 'The Old Mill'",
            self.telnet(self.ysmay, "storyroom join The Old Mill"),
        )
        self.assertIn(
            "You join The Old Mill.", self.telnet(self.ysmay, f"storyroom join {twin.room.pk}")
        )
        self.assertEqual(self.ysmay.location.pk, twin.room.pk)
        self.assertIn("You leave.", self.telnet(self.ysmay, "storyroom leave"))
        self.assertIn("'x' not found.", self.telnet(self.ravenna, "storyroom close x"))

        self.assertIn(
            "You join The Old Mill.", self.telnet(self.ysmay, f"storyroom join #{mill.pk}")
        )
        self.assertIn(
            f"'{mill.pk}' not found.", self.telnet(self.hobb, f"storyroom close {mill.pk}")
        )
        self.assertIn("Scene room closed.", self.telnet(self.ravenna, f"storyroom close {mill.pk}"))
        self.assertEqual(self.ysmay.location, self.lantern)
        self.assertIn(
            f"'{mill_id}' not found.", self.telnet(self.ravenna, f"storyroom close {mill_id}")
        )
