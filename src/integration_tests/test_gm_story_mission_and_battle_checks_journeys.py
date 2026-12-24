"""Who may change a fight, help a story, approve a request, take a posting and act in a
battle (#5034)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from django.test import tag
from django.utils import timezone

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.battles.factories import BattleFactory, BattleParticipantFactory
from world.combat.constants import PaceMode, RiskLevel
from world.combat.factories import CombatEncounterFactory
from world.distinctions.factories import DistinctionFactory, SheetUpdateRequestFactory
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import SheetUpdateRequestStatus
from world.gm.constants import GMLevel
from world.gm.factories import (
    GMProfileFactory,
    GMTableFactory,
    GMTableMembershipFactory,
    seed_default_gm_level_caps,
)
from world.missions.constants import GiverKind
from world.missions.factories import (
    MissionGiverFactory,
    MissionNodeFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionGiverCooldown, MissionInstance
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.stories.constants import BeatOutcome, BeatPredicateType, StoryOwner
from world.stories.factories import BeatFactory, GroupStoryProgressFactory, StoryFactory


class _Hall(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Hall")

    def as_player(self, hero):
        return self.api(self.account_of(hero))


class AGMRunsAFight(_Hall):
    @tag("regression")
    def test_a_gm_changes_a_fight_only_through_its_settings(self) -> None:
        """Regression for #5034. A raw edit went past the GM's risk limit."""
        seed_default_gm_level_caps()
        ravenna = self.make_player("Ravenna", room=self.hall)
        GMProfileFactory(account=self.account_of(ravenna), level=GMLevel.STARTING)
        scene = SceneFactory(room=self.hall)
        SceneParticipationFactory(scene=scene, account=self.account_of(ravenna), is_gm=True)
        fight = CombatEncounterFactory(
            scene=scene, room=self.hall, risk_level=RiskLevel.LOW, pace_mode=PaceMode.TIMED
        )
        url = f"/api/combat/{fight.pk}/"
        lethal = {"risk_level": RiskLevel.LETHAL}
        client = self.as_player(ravenna)

        self.assertEqual(client.patch(url, lethal, format="json").status_code, 405)
        self.assertEqual(client.delete(url).status_code, 405)
        capped = client.patch(f"{url}settings/", lethal, format="json")
        self.assertEqual(capped.status_code, 400, capped.content)
        started = client.post("/api/combat/", {"scene": scene.pk, **lethal}, format="json")
        self.assertEqual(started.status_code, 400, started.content)
        fight.refresh_from_db()
        self.assertEqual(fight.risk_level, RiskLevel.LOW)

        unnamed = client.post("/api/combat/", {"scene": scene.pk}, format="json")
        self.assertEqual(unnamed.status_code, 201, unnamed.content)
        self.assertEqual(unnamed.json()["risk_level"], RiskLevel.LOW)

        paced = client.patch(f"{url}settings/", {"pace_mode": PaceMode.MANUAL}, format="json")
        self.assertEqual(paced.status_code, 200, paced.content)
        self.assertEqual(paced.json()["pace_mode"], PaceMode.MANUAL)


class AStorysSharedGoal(_Hall):
    @tag("regression")
    def test_a_goal_is_met_by_the_people_in_the_story(self) -> None:
        """Regression for #5034. A stranger could meet a story's shared goal alone."""
        ysmay, tomas = (self.make_player(name, room=self.hall) for name in ("Ysmay", "Tomas"))
        table = GMTableFactory()
        GMTableMembershipFactory(table=table, persona=ysmay.sheet_data.primary_persona)
        goal = BeatFactory(
            episode__chapter__story=StoryFactory(owner=StoryOwner.GROUP, primary_table=table),
            predicate_type=BeatPredicateType.AGGREGATE_THRESHOLD,
            outcome=BeatOutcome.UNSATISFIED,
            required_points=5,
        )
        GroupStoryProgressFactory(story=goal.episode.chapter.story, gm_table=table)

        def add(hero):
            return self.as_player(hero).post(
                f"/api/beats/{goal.pk}/contribute/",
                {"character_sheet": hero.sheet_data.pk, "points": 5},
                format="json",
            )

        refused = add(tomas)
        self.assertEqual(refused.status_code, 400, refused.content)
        goal.refresh_from_db()
        self.assertEqual(goal.outcome, BeatOutcome.UNSATISFIED)
        added = add(ysmay)
        self.assertEqual(added.status_code, 201, added.content)
        goal.refresh_from_db()
        self.assertEqual(goal.outcome, BeatOutcome.SUCCESS)


class AGMsOwnCharacter(_Hall):
    @tag("regression")
    def test_another_gm_answers_for_a_gms_own_character(self) -> None:
        """Regression for #5034. A GM could approve a request for a character they play."""
        ravenna = self.make_player("Ravenna", room=self.hall)
        own_table = GMTableFactory(gm=GMProfileFactory(account=self.account_of(ravenna)))
        corvins_table = GMTableFactory()
        face = ravenna.sheet_data.primary_persona
        seat = GMTableMembershipFactory(table=own_table, persona=face)
        GMTableMembershipFactory(table=corvins_table, persona=face)
        requests = "/api/gm/table-update-requests/"
        asked = self.as_player(ravenna).post(
            requests,
            {
                "membership": seat.pk,
                "kind": "profile_text",
                "field": "background",
                "proposed_text": "Raised at sea.",
                "reasoning": "It came up in play.",
            },
            format="json",
        )
        self.assertEqual(asked.status_code, 201, asked.content)
        signoff = f"{requests}{asked.json()['id']}/signoff/"

        own = self.as_player(ravenna).post(signoff, {"approve": True}, format="json")
        self.assertEqual(own.status_code, 400, own.content)
        self.assertIn("your own character", own.content.decode())
        corvin = self.api(corvins_table.gm.account)
        other = corvin.post(signoff, {"approve": True}, format="json")
        self.assertEqual(other.status_code, 200, other.content)

    @tag("regression")
    def test_a_gm_awards_no_distinction_to_a_character_they_play(self) -> None:
        """Regression for #5034. The award went through without asking whose character it is."""
        ravenna = self.make_player("Ravenna", room=self.hall)
        GMProfileFactory(account=self.account_of(ravenna), level=GMLevel.JUNIOR)
        card = DistinctionFactory(name="Keen Eyes")
        for remove in (False, True):
            with self.subTest(remove=remove):
                refused = self.web(
                    ravenna,
                    "gm_award_distinction",
                    target=ravenna.key,
                    distinction=card.slug,
                    remove=remove,
                )
                self.assertFalse(refused.detail.success)
                self.assertIn("your own character", refused.detail.message)
        self.assertFalse(CharacterDistinction.objects.filter(distinction=card).exists())

    @tag("regression")
    def test_the_rule_holds_while_the_gms_character_is_not_in_the_game(self) -> None:
        """Regression for #5034. The rule read the puppet's account, which is then empty."""
        ravenna = self.make_player("Ravenna", room=self.hall)
        profile = GMProfileFactory(account=self.account_of(ravenna), level=GMLevel.JUNIOR)
        GMTableMembershipFactory(
            table=GMTableFactory(gm=profile), persona=ravenna.sheet_data.primary_persona
        )
        card = DistinctionFactory(name="Keen Eyes")
        own = SheetUpdateRequestFactory(character_sheet=ravenna.sheet_data)
        stranger = self.make_player("Tomas", room=self.hall)
        strangers = SheetUpdateRequestFactory(character_sheet=stranger.sheet_data)
        ravenna.db_account = None
        ravenna.save()

        award = self.web(ravenna, "gm_award_distinction", target=ravenna.key, distinction=card.slug)
        self.assertFalse(award.detail.success)
        self.assertIn("your own character", award.detail.message)
        self.assertIn("another GM", award.detail.message)
        self.assertFalse(CharacterDistinction.objects.filter(distinction=card).exists())
        for asked, reason in ((own, "your own character"), (strangers, "your own tables")):
            with self.subTest(reason=reason):
                answer = self.web(
                    ravenna, "review_sheet_update", request_id=asked.pk, decision="deny"
                )
                self.assertFalse(answer.detail.success)
                self.assertIn(reason, answer.detail.message)
                asked.refresh_from_db()
                self.assertEqual(asked.status, SheetUpdateRequestStatus.PENDING)


class AMissionBoard(_Hall):
    @tag("regression")
    def test_a_board_is_used_where_it_stands_and_once_per_wait(self) -> None:
        """Regression for #5034. The web took a posting from any room and at any time."""
        square = self.make_room("The Square")
        ysmay = self.make_player("Ysmay", room=self.hall)
        board = ObjectDBFactory(db_key="a notice board", location=square)
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=board)
        postings = []
        for name in ("A Lost Hound", "A Broken Bridge"):
            posting = MissionTemplateFactory(name=name, cooldown=timedelta(hours=12))
            MissionNodeFactory(template=posting, key="entry", is_entry=True)
            giver.templates.add(posting)
            postings.append(posting)

        def take(posting):
            return self.as_player(ysmay).post(
                f"/api/missions/boards/{board.pk}/take/",
                {"template_id": posting.pk},
                format="json",
            )

        afar = take(postings[0])
        self.assertEqual(afar.status_code, 400, afar.content)
        self.assertIn("Go to the board", afar.content.decode())
        self.assertFalse(MissionInstance.objects.exists())
        ysmay.location = square
        here = take(postings[0])
        self.assertEqual(here.status_code, 201, here.content)
        again = take(postings[1])
        self.assertEqual(again.status_code, 400, again.content)
        self.assertIn("Come back in 12 hours.", again.content.decode())
        self.assertEqual(MissionInstance.objects.count(), 1)

        # The time given is never short of the wait that is left.
        wait = MissionGiverCooldown.objects.get(giver=giver)
        for left, told in (
            (timedelta(seconds=30), "1 minute"),
            (timedelta(hours=2, minutes=30), "2 hours, 30 minutes"),
            (timedelta(days=1, hours=2, minutes=20), "1 day, 3 hours"),
        ):
            with self.subTest(told=told):
                wait.available_at = timezone.now() + left
                wait.save()
                self.assertIn(f"Come back in {told}.", take(postings[1]).content.decode())

        wait.available_at = timezone.now()
        wait.save()
        later = take(postings[1])
        self.assertEqual(later.status_code, 201, later.content)

        # A posting with no wait lets the next one be taken at once.
        MissionGiverCooldown.objects.all().delete()
        postings[0].cooldown = timedelta(0)
        postings[0].save()
        self.assertEqual(take(postings[0]).status_code, 201)
        self.assertEqual(take(postings[1]).status_code, 201)

        # Nobody takes from a board while neither it nor they are in any room.
        MissionGiverCooldown.objects.all().delete()
        board.db_location = None
        board.save()
        ysmay.db_location = None
        ysmay.save()
        nowhere = take(postings[0])
        self.assertEqual(nowhere.status_code, 400, nowhere.content)


class ABattlesScene(_Hall):
    @tag("regression")
    def test_a_battle_takes_actions_from_the_people_in_it(self) -> None:
        """Regression for #5034. Anybody could act in a running scene that has no room."""
        ysmay, tomas, hobb = (
            self.make_player(name, room=self.hall) for name in ("Ysmay", "Tomas", "Hobb")
        )
        battle = BattleFactory()
        first = BattleParticipantFactory(battle=battle, character_sheet=ysmay.sheet_data)
        BattleParticipantFactory(battle=battle, character_sheet=hobb.sheet_data, side=first.side)

        def intimidate(hero):
            return self.as_player(hero).post(
                "/api/action-requests/",
                {
                    "scene": battle.scene.pk,
                    "initiator_persona": hero.sheet_data.primary_persona.pk,
                    "target_persona": hobb.sheet_data.primary_persona.pk,
                    "action_key": "intimidate",
                },
                format="json",
            )

        refused = intimidate(tomas)
        self.assertEqual(refused.status_code, 404, refused.content)
        self.assertFalse(SceneActionRequest.objects.filter(scene=battle.scene).exists())

        def pose(hero):
            return self.as_player(hero).post(
                "/api/interactions/submit-pose/",
                {
                    "persona_id": hero.sheet_data.primary_persona.pk,
                    "scene_id": battle.scene.pk,
                    "content": "raises a hand.",
                    "client_request_id": str(uuid4()),
                },
                format="json",
            )

        unposed = pose(tomas)
        self.assertEqual(unposed.status_code, 400, unposed.content)
        self.assertIn("scene_id", unposed.json())
        self.assertFalse(Interaction.objects.filter(scene=battle.scene).exists())
        posed = pose(ysmay)
        self.assertEqual(posed.status_code, 201, posed.content)
        opened = intimidate(ysmay)
        self.assertEqual(opened.status_code, 201, opened.content)

        battle.scene.is_active = False
        battle.scene.save()
        late = pose(ysmay)
        self.assertEqual(late.status_code, 400, late.content)
        self.assertIn("This scene has ended.", late.content.decode())
