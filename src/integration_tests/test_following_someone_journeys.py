"""Journeys for following someone from room to room (#6004).

Ysmay, Hobb and Bram stand in the Taproom, which opens onto the Yard; the Lane lies beyond the
Yard. A hedge door leads from the Taproom into the Hedge, whose rooms are picked at random by an
authored flow (#3416), as in a maze. The expected results are the owner's rules on the issue:
you just follow, ``unfollow`` and ``ditch`` end it, a block refuses it, and wherever the leader
lands the followers land.
"""

from __future__ import annotations

import random
from unittest.mock import patch

from django.test import tag
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from actions.definitions.movement import ROUTE_LEFT
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
    TriggerFactory,
)
from integration_tests.harness import JourneyCase
from world.combat.factories import CombatParticipantFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import apply_condition, remove_condition
from world.npc_services.models import ExpulsionBar
from world.scenes.block_services import create_block
from world.scenes.name_search import worn_persona
from world.scenes.services import create_mask

HEDGE = "Hedge Room"
NOBODY = "You aren't following anyone."


class FollowingSomeone(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        taproom, yard, lane = (cls.make_room(f"The {n}") for n in ("Taproom", "Yard", "Lane"))
        hedge = [cls.make_room(f"Hedge {n}") for n in range(5)]
        for room in (taproom, yard, lane, hedge[0]):
            room.room_profile.is_public = True
            room.room_profile.save()
        cls.exit_between("out", taproom, yard)
        cls.exit_between("lane", yard, lane)
        cls.exit_between("hedge", taproom, hedge[0])
        cls.hedge_flow(taproom, hedge)
        cls.taproom_pk, cls.yard_pk, cls.lane_pk = taproom.pk, yard.pk, lane.pk
        cls.hedge_pks = {room.pk for room in hedge}
        cls.pks = {n: cls.make_player(n, room=taproom).pk for n in ("Ysmay", "Hobb", "Bram")}
        flush_cache()

    @staticmethod
    def exit_between(name: str, start: ObjectDB, end: ObjectDB) -> ObjectDB:
        return evennia_create.create_object(
            "typeclasses.exits.Exit", key=name, location=start, destination=end
        )

    @staticmethod
    def hedge_flow(taproom: ObjectDB, hedge: list[ObjectDB]) -> None:
        """Whoever aims at the hedge lands in one of its rooms at random, all as rows."""
        marker = ConditionTemplateFactory(name=HEDGE)
        stage = ConditionStageFactory(condition=marker, stage_order=1, rounds_to_next=None)
        for room in hedge:
            ConditionInstanceFactory(target=room, condition=marker, current_stage=stage)
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            parent_id=None,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="flows.service_functions.movement.redirect_move_to_bearer_at_stage",
            parameters={"payload": "@payload", "condition_name": HEDGE, "stage_order": 1},
        )
        TriggerFactory(
            trigger_definition=TriggerDefinitionFactory(
                event_name=EventName.MOVE_PRE_DEPART, flow_definition=flow
            ),
            obj=taproom,
            additional_filter_condition={
                "path": "destination.id",
                "op": "==",
                "value": hedge[0].pk,
            },
        )

    def who(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.pks[name])

    def setUp(self) -> None:
        super().setUp()
        self.ysmay, self.hobb, self.bram = (self.who(n) for n in ("Ysmay", "Hobb", "Bram"))
        self.watch(self.ysmay, self.hobb, self.bram)

    def assertAt(self, room_pk: int, *people: ObjectDB) -> None:  # noqa: N802 - unittest style
        self.assertEqual({p.key: p.location.pk for p in people}, {p.key: room_pk for p in people})

    def menu(self, viewer: ObjectDB, target: ObjectDB) -> dict[str, bool]:
        """The entries of the menu on ``target``'s name, and whether each can be chosen."""
        url = reverse("actions:persona-menu", args=[viewer.pk, worn_persona(target).pk])
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["key"]: row["available"] for row in response.json()["items"]}

    # -- going along ----------------------------------------------------------

    def test_two_followers_go_where_the_leader_goes(self) -> None:
        """One follows by telnet and one from the web menu; only the leader picks exits."""
        self.assertIn("You are now following Ysmay.", self.telnet(self.hobb, "follow ysmay"))
        self.assertTold(self.ysmay, "Hobb is now following you.")
        self.assertTrue(self.menu(self.bram, self.ysmay)["follow"])
        result = self.web(self.bram, "follow", target_persona_id=worn_persona(self.ysmay).pk)
        self.assertTrue(result.detail.success, result.detail.message)

        self.telnet(self.ysmay, "out")
        self.assertAt(self.yard_pk, self.ysmay, self.hobb, self.bram)
        self.telnet(self.ysmay, "lane")
        self.assertAt(self.lane_pk, self.ysmay, self.hobb, self.bram)

    def test_a_line_of_followers_goes_together(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.bram, "follow hobb")
        self.telnet(self.ysmay, "out")
        self.assertAt(self.yard_pk, self.ysmay, self.hobb, self.bram)

    def test_two_people_following_each_other_do_not_loop(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.ysmay, "follow hobb")
        self.assertIn("You are no longer following Hobb.", self.telnet(self.ysmay, "out"))
        self.assertAt(self.yard_pk, self.ysmay, self.hobb)

    @tag("regression")
    def test_a_random_room_never_splits_the_followers(self) -> None:
        """Regression for #6004. An exit that leads elsewhere said "You cannot go that way."."""
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.bram, "follow hobb")
        taproom = ObjectDB.objects.get(pk=self.taproom_pk)
        landings = set()
        for seed in range(20):
            random.seed(seed)
            said = self.telnet(self.ysmay, "hedge")
            self.assertNotIn("cannot go that way", said)
            self.assertAt(self.ysmay.location.pk, self.ysmay, self.hobb, self.bram)
            landings.add(self.ysmay.location.pk)
            for person in (self.ysmay, self.hobb, self.bram):
                person.move_to(taproom, quiet=True)
            self.telnet(self.hobb, "follow ysmay")
            self.telnet(self.bram, "follow hobb")
        self.assertLessEqual(landings, self.hedge_pks)
        self.assertGreater(len(landings), 1, "the hedge should be random in this test")

    def travel(self, walker: ObjectDB, line: str) -> None:
        """Type a ``travel`` line and run each step of the walk as its time comes."""
        waiting = []
        with patch(
            "actions.definitions.movement.delay",
            side_effect=lambda _seconds, step, *args: waiting.append((step, args)),
        ):
            self.telnet(walker, line)
            while waiting:
                step, args = waiting.pop(0)
                step(*args)

    def test_an_automatic_walk_brings_the_followers(self) -> None:
        self.bram.move_to(ObjectDB.objects.get(pk=self.lane_pk), quiet=True)
        self.telnet(self.hobb, "follow ysmay")
        self.travel(self.ysmay, "travel bram")
        self.assertAt(self.lane_pk, self.ysmay, self.hobb, self.bram)

    # -- ending it ------------------------------------------------------------

    def test_unfollow_and_ditch_end_it(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.assertIn("You are no longer following Ysmay.", self.telnet(self.hobb, "unfollow"))
        self.assertTold(self.ysmay, "Hobb is no longer following you.")
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))

        self.telnet(self.bram, "follow ysmay")
        self.assertIn("Bram is no longer following you.", self.telnet(self.ysmay, "ditch bram"))
        self.assertTold(self.bram, "You are no longer following Ysmay.")
        self.assertIn("Bram isn't following you.", self.telnet(self.ysmay, "ditch bram"))

        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb, self.bram)

    def test_the_menu_offers_what_applies(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        hobbs, ysmays = self.menu(self.hobb, self.ysmay), self.menu(self.ysmay, self.hobb)
        self.assertTrue(hobbs["unfollow"])
        self.assertNotIn("follow", hobbs)
        self.assertNotIn("ditch", hobbs)
        self.assertTrue(ysmays["ditch"])
        self.assertTrue(ysmays["follow"])

    def test_walking_off_alone_ends_it(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.assertIn("You are no longer following Ysmay.", self.telnet(self.hobb, "out"))
        self.telnet(self.ysmay, "hedge")
        self.assertAt(self.yard_pk, self.hobb)

    def test_a_leader_who_leaves_by_no_exit_leaves_the_followers(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.ysmay.move_to(ObjectDB.objects.get(pk=self.lane_pk))
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))

    def test_logging_out_ends_it_for_both(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.ysmay, "follow bram")
        self.ysmay.at_post_unpuppet(self.account_of(self.ysmay))
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))
        self.assertIsNone(self.ysmay.ndb.following)

    # -- refusals -------------------------------------------------------------

    def block(self, blocker: ObjectDB, blocked: ObjectDB) -> None:
        create_block(
            blocker_account=self.account_of(blocker),
            blocker_persona=worn_persona(blocker),
            blocked_persona=worn_persona(blocked),
            reason="Enough.",
            account_level=True,
        )

    def test_a_block_refuses_it_both_ways(self) -> None:
        self.block(self.ysmay, self.hobb)
        self.assertIn("Ysmay is not receptive.", self.telnet(self.hobb, "follow ysmay"))
        self.assertIn("Hobb is not receptive.", self.telnet(self.ysmay, "follow hobb"))
        self.assertNotIn("follow", self.menu(self.hobb, self.ysmay))

    def test_a_block_made_later_ends_it(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.block(self.ysmay, self.hobb)
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))

    def test_a_follower_barred_from_the_next_room_stays_behind(self) -> None:
        """He meets the way in as anybody would and is told why; Bram still goes along."""
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.bram, "follow ysmay")
        ExpulsionBar.objects.create(
            room=ObjectDB.objects.get(pk=self.yard_pk).room_profile,
            barred_sheet=self.hobb.character_sheet,
            barred_persona=worn_persona(self.hobb),
            imposed_by=worn_persona(self.bram),
        )
        self.telnet(self.ysmay, "out")
        self.assertAt(self.yard_pk, self.ysmay, self.bram)
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertTold(self.hobb, "You can't follow Ysmay. You are barred from entering there.")
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))

    def test_a_follower_barred_from_the_room_the_leader_was_sent_to_stays_behind(self) -> None:
        """The bar stands on the hedge rooms the flow picks, not on the exit's own room."""
        self.telnet(self.hobb, "follow ysmay")
        first = min(self.hedge_pks)
        for pk in self.hedge_pks - {first}:
            ExpulsionBar.objects.create(
                room=ObjectDB.objects.get(pk=pk).room_profile,
                barred_sheet=self.hobb.character_sheet,
                barred_persona=worn_persona(self.hobb),
                imposed_by=worn_persona(self.bram),
            )
        other = max(self.hedge_pks)
        with patch("random.choice", return_value=other):
            self.telnet(self.ysmay, "hedge")
        self.assertAt(other, self.ysmay)
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertTold(self.hobb, "You can't follow Ysmay. You are barred from entering there.")

    def test_travel_sent_elsewhere_on_its_last_exit_does_not_say_it_arrived(self) -> None:
        first, other = min(self.hedge_pks), max(self.hedge_pks)
        with patch("random.choice", return_value=first):
            self.telnet(self.bram, "hedge")
        self.assertAt(first, self.bram)
        with patch("random.choice", return_value=other):
            self.travel(self.ysmay, "travel bram")
        self.assertAt(other, self.ysmay)
        self.assertTold(self.ysmay, ROUTE_LEFT)
        self.assertNotTold(self.ysmay, "You arrive.")

    def test_a_follower_who_hides_is_not_taken_along(self) -> None:
        """The leader could not ditch them, since she no longer finds them."""
        self.telnet(self.hobb, "follow ysmay")
        self.hide(self.hobb)
        before = self.said(self.ysmay)
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertTold(self.hobb, "You can't follow Ysmay. You are hidden.")
        self.assertNotIn("Hobb", self.said(self.ysmay)[len(before) :])

    def test_a_story_npc_left_standing_follows_nobody(self) -> None:
        """Its player logs out and it keeps its place, so nobody may lead it away."""
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.bram, "follow hobb")
        with patch.object(type(self.hobb), "_stays_when_unplayed", return_value=True):
            self.hobb.at_post_unpuppet(self.account_of(self.hobb))
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertIn(NOBODY, self.telnet(self.bram, "unfollow"))

    def test_nobody_follows_a_leader_they_cannot_see_leave(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.hide(self.ysmay)
        before = self.said(self.hobb)
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertEqual(self.said(self.hobb), before)

    def test_somebody_hidden_cannot_start_following(self) -> None:
        self.hide(self.hobb)
        self.assertIn("while you are hidden", self.telnet(self.hobb, "follow ysmay"))
        self.assertNotTold(self.ysmay, "following you")

    def test_two_people_mask_in_front_of_each_other_and_go_in_together(self) -> None:
        """The masquerade: new masks go on outside, in plain sight, and nobody is left behind."""
        self.telnet(self.hobb, "follow ysmay")
        self.telnet(self.ysmay, "persona mask The Grey Fox")
        self.telnet(self.hobb, "persona mask The Red Hart")
        self.assertEqual(worn_persona(self.ysmay).name, "The Grey Fox")
        self.assertEqual(worn_persona(self.hobb).name, "The Red Hart")
        self.assertTrue(self.menu(self.hobb, self.ysmay)["unfollow"])
        self.assertTrue(self.menu(self.ysmay, self.hobb)["ditch"])
        self.telnet(self.ysmay, "out")
        self.assertAt(self.yard_pk, self.ysmay, self.hobb)
        self.assertIn("no longer following The Grey Fox", self.telnet(self.hobb, "unfollow"))
        self.assertTold(self.ysmay, "The Red Hart is no longer following you.")

    def mask_out_of_sight(self, character: ObjectDB, name: str) -> None:
        veil = self.hide(character)
        create_mask(character.character_sheet, name=name)
        remove_condition(character, veil)

    def test_a_new_face_is_not_followed_and_nothing_says_whose_it_is(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.mask_out_of_sight(self.ysmay, "The Grey Fox")
        before = self.said(self.hobb)
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertNotIn("Ysmay", self.said(self.hobb)[len(before) :])

    def test_a_followers_new_face_is_never_tied_to_who_followed(self) -> None:
        """Neither the menu, ``ditch`` nor ``unfollow`` says who the Grey Fox is."""
        self.telnet(self.hobb, "follow ysmay")
        self.mask_out_of_sight(self.hobb, "The Grey Fox")
        self.assertNotIn("ditch", self.menu(self.ysmay, self.hobb))
        self.assertIn("isn't following you", self.telnet(self.ysmay, "ditch The Grey Fox"))
        before = self.said(self.ysmay)
        self.telnet(self.hobb, "unfollow")
        self.assertEqual(self.said(self.ysmay), before)

    def test_a_hidden_follower_is_not_given_away_by_unfollow(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        self.hide(self.hobb)
        before = self.said(self.ysmay)
        self.assertIn("You are no longer following Ysmay.", self.telnet(self.hobb, "unfollow"))
        self.assertEqual(self.said(self.ysmay), before)

    def test_followers_are_not_taken_where_an_arrival_sends_the_leader(self) -> None:
        """Ysmay is seized on arriving in the Yard: Hobb walks into the Yard, not to her cell."""
        self.telnet(self.hobb, "follow ysmay")
        lane = ObjectDB.objects.get(pk=self.lane_pk)
        arrive = type(self.ysmay).at_post_move

        def seized(person: ObjectDB, *args: object, **kwargs: object) -> None:
            arrive(person, *args, **kwargs)
            if person == self.ysmay and person.location.pk == self.yard_pk:
                person.move_to(lane, quiet=True)

        with patch.object(type(self.ysmay), "at_post_move", seized):
            self.telnet(self.ysmay, "out")
        self.assertAt(self.lane_pk, self.ysmay)
        self.assertAt(self.yard_pk, self.hobb)
        self.assertIn(NOBODY, self.telnet(self.hobb, "unfollow"))

    def test_a_follower_in_a_fight_is_not_led_out_of_it(self) -> None:
        self.telnet(self.hobb, "follow ysmay")
        CombatParticipantFactory(character_sheet=self.hobb.character_sheet)
        self.telnet(self.ysmay, "out")
        self.assertAt(self.taproom_pk, self.hobb)
        self.assertTold(self.hobb, "You can't follow Ysmay. You are in a fight.")

    def test_you_cannot_follow_yourself_or_nobody(self) -> None:
        for line in ("follow", "follow me", "follow Nemo", "ditch"):
            self.telnet(self.hobb, line)
            self.assertIsNone(self.hobb.ndb.following, line)

    @staticmethod
    def hide(character: ObjectDB) -> ConditionTemplate:
        veil = ConditionTemplateFactory(
            name="Veil",
            category=ConditionCategoryFactory(name="Veiled", conceals_from_perception=True),
        )
        apply_condition(character, veil)
        return veil
