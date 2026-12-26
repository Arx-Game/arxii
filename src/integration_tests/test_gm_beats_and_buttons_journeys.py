"""Journeys for a GM's beats, episodes and buttons (#5837).

One situation: a covenant has a running story at Ravenna's table with two members, Ysmay and
Hobb. Wick, who is not at the table, has a story of their own. Each test types what a player
types or sends what the web client sends, and asserts what was told and what changed."""

from __future__ import annotations

from django.test import tag
from rest_framework.response import Response

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantFactory
from world.covenants.services import end_covenant_role
from world.gm.constants import GMLevel
from world.gm.factories import (
    GMProfileFactory,
    GMTableFactory,
    seed_default_gm_level_caps,
)
from world.gm.services import join_table
from world.narrative.models import NarrativeMessage
from world.npc_services.constants import NpcRegardEventReason
from world.npc_services.regard import record_npc_regard_event
from world.societies.constants import OrganizationReputationCause, RenownRisk
from world.societies.exceptions import LegendAwardParticipantMissingError
from world.societies.factories import (
    LegendSourceTypeFactory,
    OrganizationFactory,
    SocietyFactory,
)
from world.societies.models import LegendEntry
from world.societies.renown import bump_organization_reputation, bump_society_reputation
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    GlobalStoryProgressFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryParticipationFactory,
    StoryProgressFactory,
    TransitionFactory,
)
from world.stories.models import (
    Beat,
    EpisodeResolution,
    StakeContractActivation,
    StoryGMOffer,
)

DEED = "Held the gate at Ashfall"
NO_WORLD_LEGEND = "A beat on a Global story cannot award legend."
NOT_ON_AN_EPISODE = "This story is not on an episode."
OFFER_WAITING = "An offer of this story to this GM is already waiting."


def _legend_pool():
    consequence = ConsequenceFactory()
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.LEGEND_AWARD,
        legend_base_value=5,
        legend_source_type=LegendSourceTypeFactory(),
        legend_description_template=DEED,
    )
    pool = ConsequencePoolFactory()
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    return pool


@tag("regression")
class AGMRunsACovenantsStory(JourneyCase):
    """Regression for #5837. A GM can mark and resolve a covenant's beats, two kinds of beat
    complete on their own, and the buttons' answers say what is so."""

    def setUp(self) -> None:
        super().setUp()
        hall = self.make_room("The Gatehouse")
        self.ysmay = self.make_player("Ysmay", room=hall)
        self.hobb = self.make_player("Hobb", room=hall)
        self.wick = self.make_player("Wick", room=hall)
        self.ravenna = self.make_player("Ravenna", room=hall)
        seed_default_gm_level_caps()
        self.gm_profile = GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.SENIOR)
        self.table = GMTableFactory(gm=self.gm_profile, name="Ravenna's Table")
        for member in (self.ysmay, self.hobb):
            join_table(self.table, member.sheet_data.primary_persona)
            # A deed is priced from the character's station, so each needs a class level.
            CharacterClassLevelFactory(
                character=member.sheet_data, character_class=CharacterClassFactory(), level=5
            )
            member.sheet_data.invalidate_class_level_cache()
        self.covenant = CovenantFactory()
        self.sworn = {
            member.key: CharacterCovenantRoleFactory(
                character_sheet=member.sheet_data, covenant=self.covenant
            )
            for member in (self.ysmay, self.hobb)
        }
        self.story = StoryFactory(
            title="The Ashfall Gate",
            owner=StoryOwner.GROUP,
            covenant=self.covenant,
            primary_table=self.table,
        )
        chapter = ChapterFactory(story=self.story, order=1)
        self.first = EpisodeFactory(chapter=chapter, title="The Siege", order=1)
        self.second = EpisodeFactory(chapter=chapter, title="The Sortie", order=2)
        TransitionFactory(source_episode=self.first, target_episode=self.second)
        self.run = GroupStoryProgressFactory(
            story=self.story, gm_table=self.table, current_episode=self.first
        )
        self.wicks_story = StoryFactory(
            title="Wick's Errand",
            owner=StoryOwner.CHARACTER,
            character_sheet=self.wick.sheet_data,
        )
        StoryProgressFactory(story=self.wicks_story, character_sheet=self.wick.sheet_data)

    # -- helpers ---------------------------------------------------------

    def _legend_beat(self, episode=None, **fields) -> Beat:
        return BeatFactory(
            episode=episode or self.first, success_consequences=_legend_pool(), **fields
        )

    def _world_episode(self):
        """A running world story Hobb takes part in."""
        story = StoryFactory(title="The Long Winter", owner=StoryOwner.GLOBAL)
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
        GlobalStoryProgressFactory(story=story, current_episode=episode)
        StoryParticipationFactory(story=story, character=self.hobb.sheet_data)
        return episode

    def _beat_outcome(self, beat: Beat) -> str:
        """The beat's outcome as the next web request reads it."""
        response = self.api_as(self.ravenna).get(f"/api/beats/{beat.pk}/")
        if response.status_code == 200:
            return response.json()["outcome"]
        beat.refresh_from_db()
        return beat.outcome

    def _deed_holders(self) -> set[str]:
        return {e.persona.name for e in LegendEntry.objects.filter(title=DEED)}

    def _post(self, who, path: str, body: dict) -> Response:
        return self.api_as(who).post(path, body, format="json")

    def _standing_beat(self, episode=None, **fields) -> Beat:
        fields.setdefault("required_standing", 10)
        return BeatFactory(
            episode=episode or self.first,
            predicate_type=BeatPredicateType.FACTION_STANDING_AT_LEAST,
            **fields,
        )

    # -- marking a legend beat -------------------------------------------

    def test_web_mark_with_nobody_named_is_recorded(self) -> None:
        beat = self._legend_beat()

        response = self._post(self.ravenna, f"/api/beats/{beat.pk}/mark/", {"outcome": "success"})

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self._beat_outcome(beat), BeatOutcome.SUCCESS)

    def test_web_mark_with_nobody_named_credits_the_tables_members(self) -> None:
        beat = self._legend_beat()

        response = self._post(
            self.ravenna,
            f"/api/beats/{beat.pk}/mark/",
            {"outcome": "success", "danger_declared_after": "high"},
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self._deed_holders(), {"Ysmay", "Hobb"})

    def test_typed_mark_credits_the_tables_members(self) -> None:
        beat = self._legend_beat()

        told = self.telnet(self.ravenna, f"story mark {beat.pk}=success danger=high")

        self.assertIn("Beat marked Success.", told)
        self.assertEqual(self._deed_holders(), {"Ysmay", "Hobb"})

    def test_a_seat_without_a_place_in_the_covenant_earns_no_legend(self) -> None:
        """Wick sits at the table for another story; Hobb has left the covenant."""
        join_table(self.table, self.wick.sheet_data.primary_persona)
        CharacterClassLevelFactory(
            character=self.wick.sheet_data, character_class=CharacterClassFactory(), level=5
        )
        self.wick.sheet_data.invalidate_class_level_cache()
        end_covenant_role(assignment=self.sworn["Hobb"])
        beat = self._legend_beat()

        told = self.telnet(self.ravenna, f"story mark {beat.pk}=success danger=high")

        self.assertIn("Beat marked Success.", told)
        self.assertEqual(self._deed_holders(), {"Ysmay"})

    def test_a_table_with_no_sworn_member_left_is_refused_in_words(self) -> None:
        for membership in self.sworn.values():
            end_covenant_role(assignment=membership)
        beat = self._legend_beat()

        response = self._post(self.ravenna, f"/api/beats/{beat.pk}/mark/", {"outcome": "success"})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            response.json()["non_field_errors"], [LegendAwardParticipantMissingError.user_message]
        )
        self.assertEqual(self._beat_outcome(beat), BeatOutcome.UNSATISFIED)

    def test_a_beat_with_no_legend_reward_credits_nobody_new(self) -> None:
        beat = BeatFactory(episode=self.first)

        response = self._post(
            self.ravenna,
            f"/api/beats/{beat.pk}/mark/",
            {"outcome": "success", "danger_declared_after": "high"},
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(LegendEntry.objects.exists())

    def test_a_world_storys_staked_legend_is_refused_in_words(self) -> None:
        """The legend sits on a stake's branch, not on the beat."""
        episode = self._world_episode()
        episode.chapter.story.primary_table = self.table
        episode.chapter.story.save(update_fields=["primary_table"])
        beat = BeatFactory(episode=episode)
        StakeResolutionFactory(
            stake=StakeFactory(beat=beat),
            column=StakeResolutionColumn.WIN,
            consequence_pool=_legend_pool(),
        )

        response = self._post(self.ravenna, f"/api/beats/{beat.pk}/mark/", {"outcome": "success"})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["non_field_errors"], [NO_WORLD_LEGEND])
        self.assertEqual(self._beat_outcome(beat), BeatOutcome.UNSATISFIED)

    def test_a_staked_beat_pays_only_those_its_contract_names(self) -> None:
        """A seated member who was not in the contract is not added to its payout."""
        beat = self._legend_beat(risk=RenownRisk.HIGH, target_level=5)
        activation = StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=5,
            declared_target_level=5,
            declared_risk=RenownRisk.HIGH,
            effective_risk=RenownRisk.HIGH,
            is_ready=True,
        )
        activation.participant_sheets.add(self.ysmay.sheet_data)
        StakeFactory(beat=beat)

        response = self._post(self.ravenna, f"/api/beats/{beat.pk}/mark/", {"outcome": "success"})

        self.assertEqual(response.status_code, 201, response.content)
        credited = {e.persona.name for e in LegendEntry.objects.all()}
        self.assertEqual(credited, {"Ysmay"})

    def test_a_world_storys_legend_beat_is_refused_in_words_on_the_web(self) -> None:
        episode = self._world_episode()
        episode.chapter.story.primary_table = self.table
        episode.chapter.story.save(update_fields=["primary_table"])
        beat = self._legend_beat(episode)

        response = self._post(self.ravenna, f"/api/beats/{beat.pk}/mark/", {"outcome": "success"})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["non_field_errors"], [NO_WORLD_LEGEND])
        self.assertEqual(self._beat_outcome(beat), BeatOutcome.UNSATISFIED)

    def test_a_world_storys_legend_beat_is_refused_in_words_when_typed(self) -> None:
        episode = self._world_episode()
        episode.chapter.story.primary_table = self.table
        episode.chapter.story.save(update_fields=["primary_table"])
        beat = self._legend_beat(episode)

        told = self.telnet(self.ravenna, f"story mark {beat.pk}=success")

        self.assertIn(NO_WORLD_LEGEND, told)
        self.assertEqual(self._beat_outcome(beat), BeatOutcome.UNSATISFIED)

    # -- faction standing and NPC regard ---------------------------------

    def test_a_members_organization_standing_completes_the_beat(self) -> None:
        guild = OrganizationFactory()
        beat = self._standing_beat(required_organization=guild)

        bump_organization_reputation(
            self.hobb.sheet_data.primary_persona,
            guild,
            50,
            cause=OrganizationReputationCause.STAFF_ADJUSTMENT,
            scale_gain=False,
        )

        self.assertEqual(self._beat_outcome(beat), BeatOutcome.SUCCESS)

    def test_a_members_society_standing_completes_the_beat(self) -> None:
        society = SocietyFactory()
        beat = self._standing_beat(required_society=society)

        bump_society_reputation(
            self.ysmay.sheet_data.primary_persona, society, 50, scale_gain=False
        )

        self.assertEqual(self._beat_outcome(beat), BeatOutcome.SUCCESS)

    def test_a_participants_standing_completes_a_world_storys_beat(self) -> None:
        society = SocietyFactory()
        beat = self._standing_beat(self._world_episode(), required_society=society)

        bump_society_reputation(self.hobb.sheet_data.primary_persona, society, 50, scale_gain=False)

        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.SUCCESS)

    def test_an_npcs_regard_for_a_member_completes_the_beat(self) -> None:
        castellan = CharacterSheetFactory()
        beat = BeatFactory(
            episode=self.first,
            predicate_type=BeatPredicateType.NPC_REGARD_AT_LEAST,
            required_npc_sheet=castellan,
            required_standing=1,
        )

        record_npc_regard_event(
            holder_persona=castellan.primary_persona,
            target=self.hobb.sheet_data.primary_persona,
            amount=5,
            reason=NpcRegardEventReason.GM_MANUAL_ADJUSTMENT,
        )

        self.assertEqual(self._beat_outcome(beat), BeatOutcome.SUCCESS)

    def test_a_legend_beat_a_member_reaches_completes(self) -> None:
        society = SocietyFactory()
        beat = self._standing_beat(required_society=society, success_consequences=_legend_pool())

        bump_society_reputation(self.hobb.sheet_data.primary_persona, society, 50, scale_gain=False)

        self.assertEqual(self._beat_outcome(beat), BeatOutcome.SUCCESS)

    def test_a_world_storys_legend_beat_does_not_stop_the_standing_change(self) -> None:
        society = SocietyFactory()
        beat = self._standing_beat(
            self._world_episode(), required_society=society, success_consequences=_legend_pool()
        )

        value = bump_society_reputation(
            self.hobb.sheet_data.primary_persona, society, 50, scale_gain=False
        )

        self.assertEqual(value, 50)
        beat.refresh_from_db()
        self.assertEqual(beat.outcome, BeatOutcome.UNSATISFIED)

    # -- resolving an episode --------------------------------------------

    def _nothing_resolved(self, episode) -> None:
        self.assertFalse(EpisodeResolution.objects.exists())
        self.run.refresh_from_db()
        self.assertEqual(self.run.current_episode_id, episode and episode.pk)

    def _off_every_episode(self) -> None:
        self.run.current_episode = None
        self.run.save(update_fields=["current_episode"])

    def test_web_resolve_of_a_story_on_no_episode_is_refused(self) -> None:
        self._off_every_episode()

        response = self._post(self.ravenna, f"/api/episodes/{self.first.pk}/resolve/", {})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["non_field_errors"], [NOT_ON_AN_EPISODE])
        self._nothing_resolved(None)

    def test_typed_resolve_of_a_story_on_no_episode_is_refused(self) -> None:
        self._off_every_episode()

        told = self.telnet(self.ravenna, f"story resolve {self.first.pk}")

        self.assertIn(NOT_ON_AN_EPISODE, told)
        self._nothing_resolved(None)

    def test_web_resolve_of_another_episode_names_the_current_one(self) -> None:
        response = self._post(self.ravenna, f"/api/episodes/{self.second.pk}/resolve/", {})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            response.json()["non_field_errors"],
            ['The story is on the episode "The Siege", not this one.'],
        )
        self._nothing_resolved(self.first)

    def test_typed_resolve_of_another_episode_names_the_current_one(self) -> None:
        told = self.telnet(self.ravenna, f"story resolve {self.second.pk}")

        self.assertIn('The story is on the episode "The Siege", not this one.', told)
        self._nothing_resolved(self.first)

    # -- the other buttons -----------------------------------------------

    def test_a_second_offer_to_the_same_gm_says_one_is_waiting(self) -> None:
        path = f"/api/stories/{self.wicks_story.pk}/offer-to-gm/"
        body = {"gm_profile_id": self.gm_profile.pk}
        first = self._post(self.wick, path, body)
        self.assertEqual(first.status_code, 201, first.content)

        second = self._post(self.wick, path, body)

        self.assertEqual(second.status_code, 400, second.content)
        self.assertEqual(second.json()["non_field_errors"], [OFFER_WAITING])
        self.assertEqual(StoryGMOffer.objects.filter(story=self.wicks_story).count(), 1)

    def test_a_player_is_told_when_the_gm_removes_their_story(self) -> None:
        self.wicks_story.primary_table = self.table
        self.wicks_story.save(update_fields=["primary_table"])

        removed = self._post(
            self.ravenna, f"/api/stories/{self.wicks_story.pk}/detach-from-table/", {}
        )

        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertIsNone(removed.json()["primary_table"])
        told = NarrativeMessage.objects.get(related_story=self.wicks_story)
        self.assertEqual(
            told.body,
            "Your GM has surrendered oversight of your story 'Wick's Errand'. "
            "It is now seeking a new GM.",
        )
        self.assertEqual(
            [row.recipient_character_sheet_id for row in told.deliveries.all()],
            [self.wick.sheet_data.pk],
        )

    def test_browsing_counts_the_active_participants(self) -> None:
        for member in (self.ysmay, self.hobb):
            StoryParticipationFactory(story=self.story, character=member.sheet_data)
        StoryParticipationFactory(story=self.story, character=self.wick.sheet_data, is_active=False)

        listed = self.api_as(self.ysmay).get("/api/stories/").json()["results"]

        counts = {row["title"]: row.get("participants_count") for row in listed}
        self.assertEqual(counts["The Ashfall Gate"], 2)

    def test_only_those_who_run_the_story_may_send_an_ooc_notice(self) -> None:
        StoryParticipationFactory(story=self.story, character=self.ysmay.sheet_data)
        path = f"/api/stories/{self.story.pk}/"

        self.assertIs(self.api_as(self.ravenna).get(path).json().get("can_send_ooc"), True)
        self.assertIs(self.api_as(self.ysmay).get(path).json().get("can_send_ooc"), False)
        refused = self._post(self.ysmay, f"{path}send-ooc/", {"body": "Back on Friday."})
        self.assertEqual(refused.status_code, 403, refused.content)

    def test_the_gm_reads_where_the_covenants_run_stands(self) -> None:
        """Story Author's banner: the entry is on the story for its Lead GM alone."""
        StoryParticipationFactory(story=self.story, character=self.ysmay.sheet_data)
        path = f"/api/stories/{self.story.pk}/"

        entry = self.api_as(self.ravenna).get(path).json()["progress"]

        self.assertEqual(entry["current_episode_title"], "The Siege")
        self.assertIsNone(self.api_as(self.ysmay).get(path).json()["progress"])
