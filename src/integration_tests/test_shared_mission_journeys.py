"""Journeys for a mission that several players share, from joining it to its reward (#5780).

Ysmay took the job at the broken weir and shared it with Hobb and Wren. The mission has three
beats, and every line and amount below is what staff wrote for it:

- **The weir** (the group votes, no dice): wade across, or call the ferryman. Either way leads
  to the bank. A helper can hold the rope.
- **The bank** (the group votes, no dice): search the reeds. The search takes a random turn, of
  which there is one, so the draw is known: a purse of 30 for each of them, and wet boots.
- **The mill** (everybody plays): force the door. A Success ends the mission with 50 for each
  of them and a moderate renown award. A helper can brace the door.

The scenario is built once in ``setUpTestData``; the class keeps primary keys and flushes the
identity map on its last line. A test changes one piece of it inside its own savepoint.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import timedelta
from importlib import import_module
import threading
import time
from typing import Any
from unittest.mock import patch

from django.db import connection
from django.test import TransactionTestCase, override_settings, tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.beat_wiring import wire_encounter_beat_triggers
from world.combat.constants import EncounterOutcome, RiskLevel
from world.combat.factories import CreatureTemplateFactory, seed_scaling_defaults
from world.combat.models import CombatEncounter, EncounterOutcomeMapping
from world.conditions.factories import CapabilityTypeFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.currency.services import get_or_create_purse
from world.gm.factories import GMTableFactory
from world.items.factories import ItemTemplateFactory
from world.items.models import ItemInstance
from world.justice.factories import CrimeKindFactory
from world.magic.factories import (
    CharacterTechniqueFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
    ThreadFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyFactory,
)
from world.missions.constants import (
    ConflictMode,
    DeedRewardKind,
    DeedRewardSink,
    ExternalAct,
    GiverKind,
    JointCombine,
    MissionStatus,
    NodeLocationMode,
    OptionKind,
    OptionSource,
)
from world.missions.factories import (
    MissionGiverFactory,
    MissionNodeFactory,
    MissionNodeSupportOptionFactory,
    MissionOptionFactory,
    MissionOptionOpponentLineFactory,
    MissionOptionRouteCandidateFactory,
    MissionOptionRouteFactory,
    MissionOptionRouteRewardFactory,
    MissionTemplateFactory,
)
from world.missions.models import (
    MissionDeedRecord,
    MissionGroupBallot,
    MissionInstance,
    MissionNode,
    MissionNodeSupportOption,
    MissionOption,
    MissionOptionRoute,
    MissionRenownAward,
    MissionSupportDeclaration,
    MissionTemplate,
)
from world.missions.services.cron import resolve_expired_group_votes
from world.missions.services.encounter_option import complete_encounter_for_option
from world.missions.services.external_acts import notify_external_act
from world.missions.services.resolution import enter_node
from world.missions.services.run import (
    gm_assign_mission,
    invite_to_mission,
    share_mission,
    staff_assign_mission,
)
from world.narrative.models import NarrativeMessageDelivery
from world.npc_services.factories import FunctionaryFactory, NPCRoleFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.scenario_services import build_scene_scenario_payload
from world.seeds.checks import seed_check_resolution_tables
from world.societies.constants import (
    MAGNITUDE_FAME_AWARDS,
    RenownMagnitude,
    RenownRisk,
    StakeSeverity,
)
from world.societies.models import LegendEntry
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StakeRewardSink,
    StoryMaturity,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StakeRewardLineFactory,
    StoryFactory,
    TransitionFactory,
    seed_default_risk_calibrations,
)
from world.stories.models import Beat, StakeContractActivation, TransitionRequiredOutcome
from world.traits.models import CheckOutcome
from world.worship.factories import (
    DevotionConfigFactory,
    DevotionStandingFactory,
    WorshippedBeingFactory,
)
from world.worship.favor_services import ensure_being_modifier_targets

WADED = "<The water takes your boots and gives you the far bank.>"
FERRIED = "<The ferryman asks no names and rows you over.>"
SEARCHED = "<A drowned man's purse, heavy enough to share.>"
DOOR_BREAKS = "<The door gives. Behind it the wheel has stopped.>"
DOOR_HOLDS = "<The door holds, and somebody inside laughs.>"
FILLER = "The party has acted."
ENDING = "<The weir will be mended. The clerk wants to hear of it.>"

TURN_MONEY = 30
END_MONEY = 50
STAKE_MONEY = 300
PARTY_LEVEL = 4


class _TheBrokenWeir(JourneyCase):
    """The mission at the weir, its three players and the clerk who pays for it."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()
        seed_default_risk_calibrations()
        room = cls.make_room("<The Weir>")
        profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        players = {name: cls.make_player(name, room=room) for name in ("Ysmay", "Hobb", "Wren")}
        for player in players.values():
            CharacterClassLevelFactory(
                character=player.sheet_data,
                character_class=CharacterClassFactory(),
                level=PARTY_LEVEL,
            )
        clerk = NPCRoleFactory(name="<Weir Clerk>")
        FunctionaryFactory(role=clerk, room=profile)

        template = MissionTemplateFactory(
            name="<The Broken Weir>", report_to_role=clerk, level_band_min=PARTY_LEVEL
        )
        weir = MissionNodeFactory(
            template=template, key="weir", is_entry=True, conflict_mode=ConflictMode.GROUP_VOTE
        )
        bank = MissionNodeFactory(
            template=template, key="bank", conflict_mode=ConflictMode.GROUP_VOTE
        )
        mill = MissionNodeFactory(
            template=template,
            key="mill",
            conflict_mode=ConflictMode.JOINT,
            joint_combine=JointCombine.ANY,
        )
        wade = MissionOptionFactory(node=weir, order=0, authored_ic_framing="[Wade across]")
        wade_route = MissionOptionRouteFactory(option=wade, target_node=bank, outcome_text=WADED)
        ferry = MissionOptionFactory(node=weir, order=1, authored_ic_framing="[Call the ferryman]")
        MissionOptionRouteFactory(option=ferry, target_node=bank, outcome_text=FERRIED)

        wet = ConditionTemplateFactory(name="<Wet Boots>")
        soaked = ConsequenceFactory(label="<Soaked>", character_loss=False)
        ConsequenceEffectFactory(
            consequence=soaked,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=wet,
            condition_severity=1,
        )
        search = MissionOptionFactory(node=bank, order=0, authored_ic_framing="[Search the reeds]")
        search_route = MissionOptionRouteFactory(option=search, is_random_set=True)
        purse = MissionOptionRouteCandidateFactory(
            route=search_route, target_node=mill, outcome_text=SEARCHED, consequence=soaked
        )
        MissionOptionRouteRewardFactory(route=None, candidate=purse, amount=TURN_MONEY)

        door = MissionOptionFactory(
            node=mill,
            order=0,
            option_kind=OptionKind.CHECK,
            authored_check_type=CheckTypeFactory(name="<Force>"),
            authored_ic_framing="[Force the door]",
        )
        for tier in CheckOutcome.objects.all():
            good = tier.success_level >= 1
            MissionOptionRouteFactory(
                option=door, outcome_tier=tier, outcome_text=DOOR_BREAKS if good else DOOR_HOLDS
            )
        # A combined success takes the best success route and a failure the worst, so staff
        # write the reward on each success route.
        for route in door.routes.filter(outcome_tier__success_level__gte=1):
            MissionOptionRouteRewardFactory(route=route, amount=END_MONEY)
            MissionRenownAward.objects.create(
                route=route,
                magnitude=RenownMagnitude.MODERATE,
                risk=RenownRisk.NONE,
                contract_holder_only=False,
            )

        rope_work = CapabilityTypeFactory(name="<rope work>", innate_level_tenths=10)
        for node, words in ((weir, "[Hold the rope]"), (mill, "[Brace the door]")):
            MissionNodeSupportOptionFactory(
                node=node,
                capability=rope_work,
                support_check_type=CheckTypeFactory(name="<Steady Hands>"),
                flavor_template=words,
            )
        cls.pks = {
            **{name.lower(): player.pk for name, player in players.items()},
            "room": room.pk,
            "template": template.pk,
            "weir": weir.pk,
            "bank": bank.pk,
            "mill": mill.pk,
            "wade": wade.pk,
            "wade_route": wade_route.pk,
            "ferry": ferry.pk,
            "search": search.pk,
            "door": door.pk,
            "soaked": soaked.pk,
            "wet": wet.pk,
        }
        flush_cache()

    # -- the pieces, read again by key ----------------------------------------

    def who(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.pks[name])

    @property
    def party(self) -> tuple[ObjectDB, ...]:
        return tuple(self.who(name) for name in ("ysmay", "hobb", "wren"))

    def start(self, *others: str, beat: Beat | None = None) -> MissionInstance:
        """Ysmay takes the job and shares it with ``others``."""
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        ysmay = self.who("ysmay")
        run = (
            staff_assign_mission(template, ysmay)
            if beat is None
            else gm_assign_mission(template, ysmay, beat=beat)
        )
        for name in others:
            share_mission(run, self.who(name))
        return run

    def go_to(self, run: MissionInstance, node: str) -> None:
        """The group arrives at ``node`` together, everybody who has joined so far."""
        enter_node(run, MissionNode.objects.get(pk=self.pks[node]))

    def make_wading_the_ending(self) -> MissionOptionRoute:
        """The first choice of the mission now ends it, and pays 50 and the renown award."""
        route = MissionOptionRoute.objects.get(pk=self.pks["wade_route"])
        route.target_node = None
        route.save()
        MissionOptionRouteRewardFactory(route=route, amount=END_MONEY)
        MissionRenownAward.objects.create(
            route=route,
            magnitude=RenownMagnitude.MODERATE,
            risk=RenownRisk.NONE,
            contract_holder_only=False,
        )
        return route

    # -- the seams ------------------------------------------------------------

    def post(self, name: str, run: MissionInstance, act: str, **body: Any):
        return self.api(self.account_of(self.who(name))).post(
            f"/api/missions/journal/{run.pk}/{act}/", body, format="json"
        )

    def did(self, name: str, run: MissionInstance, act: str, **body: Any) -> dict[str, Any]:
        response = self.post(name, run, act, **body)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def card(self, name: str, run: MissionInstance) -> dict[str, Any]:
        """The group card the web client reads for ``name``."""
        response = self.api(self.account_of(self.who(name))).get(
            f"/api/missions/journal/{run.pk}/group-beat/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["group_beat"]

    def pick(self, name: str, run: MissionInstance, option: str) -> dict[str, Any]:
        return self.did(name, run, "group-pick", option_id=self.pks[option])

    def vote(self, name: str, run: MissionInstance, option: str) -> dict[str, Any]:
        return self.did(name, run, "group-vote", option_id=self.pks[option])

    def help_with(self, name: str, run: MissionInstance, words: str) -> str:
        """``name`` helps in the one way this beat has, which staff called ``words``."""
        told = self.telnet(self.who(name), f"mission support {run.pk} option=1")
        self.assertIn(f"You declare support: {words}.", told)
        return told

    def labels(self, name: str, run: MissionInstance) -> list[str]:
        return [option["label"] for option in self.card(name, run)["options"]]

    def story_of(self, name: str) -> str:
        """The messages ``name`` was sent, as their message page lists them."""
        character = self.who(name)
        response = self.api(self.account_of(character)).get(
            "/api/narrative/my-messages/", {"character_sheet": character.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return "\n".join(row["message"]["body"] for row in response.json()["results"])

    def purses(self) -> list[int]:
        return [get_or_create_purse(player.sheet_data).balance for player in self.party]

    def fame(self) -> list[int]:
        return [player.sheet_data.primary_persona.fame_points for player in self.party]

    def rolled(self, success_level: int = 1):
        """Every check in the block lands on the tier of ``success_level``."""
        return force_every_check_outcome(
            CheckOutcome.objects.filter(success_level=success_level).order_by("pk").first()
        )


class HelpingFriendsWithAMission(_TheBrokenWeir):
    @tag("regression")
    def test_a_friend_who_joined_late_helps_on_this_beat_and_on_the_next(self) -> None:
        """Regression for #5780. Each way to help was refused."""
        run = self.start("hobb")
        with self.rolled():
            told = self.help_with("hobb", run, "[Hold the rope]")
            self.assertIn("Help given by Hobb: [Hold the rope]", told)
            self.assertNotIn("You can help", told)

            self.pick("ysmay", run, "wade")
            self.vote("ysmay", run, "wade")
            self.pick("ysmay", run, "search")
            self.pick("hobb", run, "search")
            self.vote("ysmay", run, "search")
            self.vote("hobb", run, "search")
            self.assertEqual(self.card("hobb", run)["node_key"], "mill")
            self.help_with("hobb", run, "[Brace the door]")

    @tag("regression")
    def test_a_beat_lists_the_ways_to_help_by_the_number_that_is_typed(self) -> None:
        """Regression for #5780. ``mission support`` takes a number that no list showed."""
        run = self.start("hobb")
        told = self.telnet(self.who("hobb"), f"mission beat {run.pk}")
        self.assertRegex(told, r"(?m)^\s*1\) \[Hold the rope\] \(rolls <Steady Hands>\)$")
        self.assertIn(f"Use 'mission support {run.pk} option=<n>' to help.", told)
        # The ways to help are those of this beat: the mill's is refused at the weir.
        brace = MissionNodeSupportOption.objects.get(node_id=self.pks["mill"])
        refused = self.post("hobb", run, "support", source_kind="gem", source_id=brace.pk)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json(), ["That is not a way you can help here."])

    @tag("regression")
    def test_a_beat_the_group_comes_back_to_asks_everybody_again(self) -> None:
        """Regression for #5780. Help from the first visit is not help on the second."""
        run = self.start("hobb")
        self.go_to(run, "weir")
        route = MissionOptionRoute.objects.get(pk=self.pks["wade_route"])
        route.target_node_id = self.pks["weir"]
        route.save()
        with self.rolled():
            self.help_with("hobb", run, "[Hold the rope]")
            again = self.telnet(self.who("hobb"), f"mission support {run.pk} option=1")
            self.assertEqual(again, "You have already declared support at this beat.")
            self.pick("ysmay", run, "wade")
            self.vote("ysmay", run, "wade")
            back = self.telnet(self.who("hobb"), f"mission beat {run.pk}")
            self.assertIn("Group decision — weir|n (phase: pick)", back)
            self.assertNotIn("Help given", back)
            # Nobody has helped or picked on this visit, so Ysmay's pick waits for Hobb.
            self.assertEqual(self.pick("ysmay", run, "wade")["group_beat"]["phase"], "pick")
            told = self.help_with("hobb", run, "[Hold the rope]")
        self.assertIn("(phase: vote)", told)
        self.assertEqual(told.count("Help given"), 1)

    @tag("regression")
    def test_help_is_that_players_pick_and_vote(self) -> None:
        """Regression for #5780. The beat waited two minutes for the helper's vote."""
        run = self.start("hobb", "wren")
        self.go_to(run, "weir")
        with self.rolled():
            self.pick("ysmay", run, "wade")
            self.pick("hobb", run, "ferry")
            self.assertEqual(self.card("ysmay", run)["phase"], "pick")
            self.assertIn("(phase: vote)", self.help_with("wren", run, "[Hold the rope]"))
            self.assertIsNone(self.vote("ysmay", run, "ferry")["resolved"])
            resolved = self.vote("hobb", run, "ferry")["resolved"]
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["story_text"], FERRIED)
        self.assertEqual(resolved["next_beat"]["node_key"], "bank")

    @tag("regression")
    def test_a_player_who_voted_waits_for_a_helper_who_helps_last(self) -> None:
        """Regression for #5780. Help that comes after the votes ends the beat."""
        run = self.start("hobb")
        self.go_to(run, "weir")
        with self.rolled():
            self.pick("ysmay", run, "wade")
            self.pick("hobb", run, "wade")
            self.assertIsNone(self.vote("ysmay", run, "wade")["resolved"])
            told = self.help_with("hobb", run, "[Hold the rope]")
        self.assertIn("The group decides.", told)
        self.assertIn(WADED, told)

    @tag("regression")
    def test_a_helper_is_not_asked_to_vote(self) -> None:
        """Regression for #5780. Hobb was told to vote, and his vote was then refused."""
        run = self.start("hobb")
        with self.rolled():
            told = self.help_with("hobb", run, "[Hold the rope]")
            self.pick("ysmay", run, "wade")
        seen = self.telnet(self.who("hobb"), f"mission beat {run.pk}")
        self.assertIn("(phase: vote)", seen)
        self.assertNotIn("mission vote", seen)
        self.assertNotIn("mission vote", told)
        self.assertEqual(self.card("hobb", run)["asks_reader"], False)
        self.assertEqual(self.card("ysmay", run)["asks_reader"], True)
        refusal = "You helped here, and your help is your vote."
        voted = self.post("hobb", run, "group-vote", option_id=self.pks["wade"])
        self.assertEqual((voted.status_code, voted.json()), (400, [refusal]))
        self.assertEqual(self.telnet(self.who("hobb"), f"mission vote {run.pk} option=1"), refusal)

    @tag("regression")
    def test_a_beat_where_everybody_helps_still_takes_a_pick(self) -> None:
        """Regression for #5780. With no pick there is nothing to vote on, so picking stays open."""
        run = self.start("hobb")
        self.go_to(run, "weir")
        with self.rolled():
            self.help_with("ysmay", run, "[Hold the rope]")
            told = self.help_with("hobb", run, "[Hold the rope]")
            self.assertIn("(phase: pick)", told)
            self.assertEqual(self.labels("ysmay", run), ["[Wade across]", "[Call the ferryman]"])
            resolved = self.pick("ysmay", run, "ferry")["resolved"]
        self.assertEqual(resolved["story_text"], FERRIED)

    @tag("regression")
    def test_help_with_one_roll_of_a_long_task_is_spent_by_that_roll(self) -> None:
        """Regression for #5780. On a beat of several rolls the first help counted for all."""
        bank = MissionNode.objects.get(pk=self.pks["bank"])
        bank.track_successes, bank.track_failures = 2, 2
        bank.track_success_target_id = self.pks["mill"]
        bank.track_failure_target_id = self.pks["mill"]
        bank.save()
        bank.options.all().delete()
        dig = MissionOptionFactory(
            node=bank,
            order=0,
            option_kind=OptionKind.CHECK,
            authored_check_type=CheckTypeFactory(name="<Dig>"),
            authored_ic_framing="[Dig at the bank]",
        )
        for tier in CheckOutcome.objects.all():
            MissionOptionRouteFactory(option=dig, outcome_tier=tier, outcome_text=f"<{tier}>")
        MissionNodeSupportOptionFactory(
            node=bank,
            capability=CapabilityTypeFactory(name="<rope work>"),
            support_check_type=CheckTypeFactory(name="<Steady Hands>"),
            flavor_template="[Haul the mud]",
        )
        run = self.start("hobb")
        self.go_to(run, "bank")
        with self.rolled():
            self.help_with("hobb", run, "[Haul the mud]")
            self.did("ysmay", run, "group-pick", option_id=dig.pk)
            self.assertIsNotNone(self.did("ysmay", run, "group-vote", option_id=dig.pk)["resolved"])
            second = self.did("ysmay", run, "group-pick", option_id=dig.pk)["group_beat"]
            self.assertEqual((second["track"]["successes"], second["phase"]), (1, "pick"))
            self.help_with("hobb", run, "[Haul the mud]")
            self.did("ysmay", run, "group-vote", option_id=dig.pk)
        self.assertEqual(self.card("ysmay", run)["node_key"], "mill")


class ReadingWhatTheGroupDid(_TheBrokenWeir):
    def deep_pool(self, *, certain: str = "") -> MissionOption:
        """A third option at the weir, with two ways through it: "Swim" and "Dive".

        The way named ``certain`` always succeeds, and the other rolls.
        """
        pool = ChallengeTemplateFactory(name="<Deep Pool>", severity_level=1)
        mark = PropertyFactory(name="<pool mark>")
        ChallengeTemplatePropertyFactory(challenge_template=pool, property=mark)
        for words in ("Swim", "Dive"):
            ChallengeApproachFactory(
                challenge_template=pool,
                application=ApplicationFactory(name=f"<{words} way>", target_property=mark),
                check_type=CheckTypeFactory(name=f"<{words}>"),
                display_name=f"[{words}]",
                is_default=True,
                auto_succeeds=words == certain,
            )
        option = MissionOptionFactory(
            node=MissionNode.objects.get(pk=self.pks["weir"]),
            order=2,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.CHALLENGE,
            challenge=pool,
        )
        for tier in CheckOutcome.objects.all():
            MissionOptionRouteFactory(option=option, outcome_tier=tier, outcome_text="<Under>")
        return option

    def pick_way(self, name: str, run: MissionInstance, words: str) -> None:
        """``name`` picks the way through the pool that their card calls ``words``."""
        way = next(o for o in self.card(name, run)["options"] if o["label"] == words)
        self.did(
            name,
            run,
            "group-pick",
            option_id=way["option_id"],
            approach_id=way["approach_id"],
        )

    @tag("regression")
    def test_the_last_vote_reads_the_written_outcome_on_telnet(self) -> None:
        """Regression for #5780. The other players are told the same words."""
        run = self.start("hobb", "wren")
        ysmay, hobb, wren = self.party
        for player in self.party:
            self.telnet(player, f"mission pick {run.pk} option=1")
        for player in (hobb, wren):
            self.telnet(player, f"mission vote {run.pk} option=1")
        told = self.telnet(ysmay, f"mission vote {run.pk} option=1")
        self.assertIn("You vote for '[Wade across]'.", told)
        self.assertIn(WADED, told)
        self.assertNotIn(FILLER, self.said(ysmay))
        for name in ("hobb", "wren"):
            self.assertIn(WADED, self.story_of(name))

    @tag("regression")
    def test_everybody_reads_the_beat_that_everybody_played(self) -> None:
        """Regression for #5780. The helper is told what the group's effort came to."""
        run = self.start("hobb")
        self.go_to(run, "mill")
        with self.rolled():
            self.help_with("hobb", run, "[Brace the door]")
            self.pick("ysmay", run, "door")
        for name in ("ysmay", "hobb"):
            self.assertIn(DOOR_BREAKS, self.story_of(name))

    @tag("regression")
    def test_a_player_who_failed_also_reads_that_the_group_succeeded(self) -> None:
        """Regression for #5780. One success is enough at the mill, and Hobb read only his own."""
        run = self.start("hobb")
        self.go_to(run, "mill")
        success = CheckOutcome.objects.filter(success_level=1).order_by("pk").first()
        failure = CheckOutcome.objects.filter(success_level=-1).order_by("pk").first()
        self.pick("ysmay", run, "door")
        with force_check_outcome(success, failure):
            resolved = self.pick("hobb", run, "door")["resolved"]
        self.assertEqual(resolved["story_text"], f"{DOOR_HOLDS}\n\n{DOOR_BREAKS}")
        self.assertIn(DOOR_BREAKS, self.story_of("ysmay"))
        self.assertNotIn(DOOR_HOLDS, self.story_of("ysmay"))

    def test_an_answer_that_comes_as_the_beat_resolves_is_still_answered(self) -> None:
        """Somebody else's answer resolved the beat between this one's check and its turn."""
        run = self.start("hobb")
        self.pick("ysmay", run, "wade")
        self.pick("hobb", run, "wade")
        self.vote("ysmay", run, "wade")
        with patch("world.missions.services.play.resolve_group_node", return_value=[]):
            resolved = self.vote("hobb", run, "wade")["resolved"]
        self.assertEqual(resolved["story_text"], FILLER)

    @tag("regression")
    def test_while_picking_each_player_sees_their_own_options_once(self) -> None:
        """Regression for #5780. Every option was listed once per player."""
        run = self.start("hobb", "wren")
        ferry = MissionOption.objects.get(pk=self.pks["ferry"])
        # Only Wren knows the ferryman.
        ferry.visibility_rule = {
            "leaf": "min_character_level",
            "params": {"level": PARTY_LEVEL + 1},
        }
        ferry.save()
        level = self.who("wren").sheet_data.character_class_levels.get()
        level.level = PARTY_LEVEL + 1
        level.save()
        self.who("wren").sheet_data.invalidate_class_level_cache()

        self.assertEqual(self.labels("ysmay", run), ["[Wade across]"])
        self.assertEqual(self.labels("hobb", run), ["[Wade across]"])
        self.assertEqual(self.labels("wren", run), ["[Wade across]", "[Call the ferryman]"])
        # Each option on the card is one that its reader may pick.
        self.assertEqual(
            [o["label"] for o in self.pick("wren", run, "ferry")["group_beat"]["options"]],
            ["[Wade across]", "[Call the ferryman]"],
        )
        self.pick("ysmay", run, "wade")
        # While voting, everybody sees what was picked, once each.
        self.pick("hobb", run, "wade")
        for name in ("ysmay", "hobb", "wren"):
            self.assertEqual(self.labels(name, run), ["[Wade across]", "[Call the ferryman]"])

    @tag("regression")
    def test_the_way_a_player_picked_is_the_way_that_is_rolled(self) -> None:
        """Regression for #5780. The vote showed one way through and the roll took another."""
        option = self.deep_pool()
        run = self.start("hobb")
        self.pick_way("ysmay", run, "[Dive]")
        self.pick("hobb", run, "wade")
        shown = self.labels("hobb", run)
        self.did("ysmay", run, "group-vote", option_id=option.pk)
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            self.did("hobb", run, "group-vote", option_id=option.pk)
        self.assertRegex(self.story_of("hobb"), r"\[<Dive> · [^\]]+\] Ysmay: Success\.")
        self.assertEqual(shown, ["[Wade across]", "[Dive]"])

    @tag("regression")
    def test_a_roll_is_told_when_the_other_way_always_succeeds(self) -> None:
        """Regression for #5780. Nobody was told how Ysmay's dive went."""
        option = self.deep_pool(certain="Swim")
        run = self.start("hobb")
        self.pick_way("ysmay", run, "[Dive]")
        self.pick("hobb", run, "wade")
        self.did("ysmay", run, "group-vote", option_id=option.pk)
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            self.did("hobb", run, "group-vote", option_id=option.pk)
        self.assertRegex(self.story_of("hobb"), r"\[<Dive> · [^\]]+\] Ysmay: Success\.")

    @tag("regression")
    def test_a_pick_stands_when_its_player_has_walked_away(self) -> None:
        """Regression for #5780. The vote offered the dive, and the last vote for it failed."""
        option = self.deep_pool()
        weir = MissionNode.objects.get(pk=self.pks["weir"])
        weir.location_mode = NodeLocationMode.ROOMS
        weir.save()
        weir.locations.add(RoomProfile.objects.get(pk=self.pks["room"]))
        run = self.start("hobb")
        self.pick_way("ysmay", run, "[Dive]")
        self.who("ysmay").move_to(self.make_room("<The Road>"), quiet=True)
        self.pick("hobb", run, "wade")
        self.assertEqual(self.labels("hobb", run), ["[Wade across]", "[Dive]"])
        self.did("ysmay", run, "group-vote", option_id=option.pk)
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            resolved = self.did("hobb", run, "group-vote", option_id=option.pk)["resolved"]
        self.assertEqual(resolved["story_text"], "<Under>")
        self.assertRegex(self.story_of("hobb"), r"\[<Dive> · [^\]]+\] Ysmay: Success\.")


class ChoosingForTheWholeGroup(_TheBrokenWeir):
    @tag("regression")
    def test_a_page_that_shows_the_card_for_one_player_cannot_choose_for_two(self) -> None:
        """Regression for #5780. Ysmay's page was open before Hobb joined."""
        run = self.start()
        share_mission(run, self.who("hobb"))
        refused = self.post("ysmay", run, "resolve", option_id=self.pks["wade"])
        typed = self.telnet(self.who("ysmay"), f"mission resolve {run.pk} option=1")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("is a group decision", typed)
        self.assertEqual(refused.json(), [typed.strip()])
        self.assertEqual(self.card("ysmay", run)["node_key"], "weir")


class PayingWhatStaffWrote(_TheBrokenWeir):
    def play_to_the_mill(self, run: MissionInstance, *names: str) -> None:
        for option in ("wade", "search"):
            for name in names:
                self.pick(name, run, option)
            for name in names:
                self.vote(name, run, option)

    @tag("regression")
    def test_a_reward_won_halfway_is_paid_with_the_one_at_the_end(self) -> None:
        """Regression for #5780. The report paid the last reward and lost the first."""
        run = self.start("hobb", "wren")
        fame = self.fame()
        with self.rolled():
            self.play_to_the_mill(run, "ysmay", "hobb", "wren")
            for name in ("ysmay", "hobb", "wren"):
                self.pick(name, run, "door")
        self.assertEqual(run.status, MissionStatus.RESOLVED)
        self.assertEqual(
            [after - before for before, after in zip(fame, self.fame(), strict=True)],
            [MAGNITUDE_FAME_AWARDS["moderate"]] * 3,
        )
        self.assertEqual(self.purses(), [0, 0, 0])
        # Hobb reports, not the one who took the job.
        self.did("hobb", run, "report", style="accurate")
        self.assertEqual(self.purses(), [TURN_MONEY + END_MONEY] * 3)

        # A second report, by anybody, pays nothing.
        for name in ("hobb", "ysmay"):
            again = self.post(name, run, "report", style="accurate")
            self.assertEqual(again.status_code, 400, again.content)
        self.assertEqual(self.purses(), [TURN_MONEY + END_MONEY] * 3)

    @tag("regression")
    def test_a_boast_doubles_every_reward_of_the_mission(self) -> None:
        """Regression for #5780. The bonus was reckoned on the last reward alone."""
        from world.skills.factories import SkillFactory, SkillRatingFactory

        CheckTypeFactory(name="Persuasion")
        SkillRatingFactory(
            character=self.who("ysmay").sheet_data, skill=SkillFactory(name="Persuasion"), value=30
        )
        run = self.start("hobb")
        with self.rolled():
            self.play_to_the_mill(run, "ysmay", "hobb")
            self.pick("ysmay", run, "door")
            self.pick("hobb", run, "door")
            self.did("ysmay", run, "report", style="embellished")
        promised = TURN_MONEY + END_MONEY
        self.assertEqual(self.purses(), [promised * 2, promised, 0])

    def test_a_random_turn_that_comes_up_again_is_paid_once(self) -> None:
        """The issue's rule: the report pays each reward of the mission once."""
        turn = MissionOption.objects.get(pk=self.pks["search"]).routes.get().candidates.get()
        turn.target_node_id = self.pks["bank"]
        turn.save()
        run = self.start()
        self.go_to(run, "bank")
        for _lap in range(3):
            self.did("ysmay", run, "resolve", option_id=self.pks["search"])
        self.go_to(run, "mill")
        with self.rolled():
            self.did("ysmay", run, "resolve", option_id=self.pks["door"])
        self.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.purses(), [TURN_MONEY + END_MONEY, 0, 0])

    @tag("regression")
    def test_a_friend_who_joins_before_a_turn_comes_up_again_is_paid_for_it(self) -> None:
        """Regression for #5780. Hobb was told of the purse in the reeds and never got it."""
        turn = MissionOption.objects.get(pk=self.pks["search"]).routes.get().candidates.get()
        turn.target_node_id = self.pks["bank"]
        turn.save()
        run = self.start()
        self.go_to(run, "bank")
        self.did("ysmay", run, "resolve", option_id=self.pks["search"])
        share_mission(run, self.who("hobb"))
        for act in (self.pick, self.vote):
            for name in ("ysmay", "hobb"):
                act(name, run, "search")
        self.go_to(run, "mill")
        with self.rolled():
            self.pick("ysmay", run, "door")
            self.pick("hobb", run, "door")
        self.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.purses(), [TURN_MONEY + END_MONEY, TURN_MONEY + END_MONEY, 0])

    @tag("regression")
    def test_what_was_won_halfway_belongs_to_the_deed_the_run_is_known_for(self) -> None:
        """Regression for #5780. The keepsake came from the reeds and the legend from the mill."""
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        template.risk_tier = 4
        template.save()
        MissionRenownAward.objects.filter(route__option_id=self.pks["door"]).delete()
        for route in MissionOption.objects.get(pk=self.pks["door"]).routes.filter(
            outcome_tier__success_level__gte=1
        ):
            MissionRenownAward.objects.create(
                route=route, magnitude=RenownMagnitude.HIGH, risk=RenownRisk.HIGH
            )
        turn = MissionOption.objects.get(pk=self.pks["search"]).routes.get().candidates.get()
        MissionOptionRouteRewardFactory(
            route=None,
            candidate=turn,
            sink=DeedRewardSink.ITEM,
            amount=None,
            item_template=ItemTemplateFactory(name="<A Drowned Ring>"),
        )
        theft = CrimeKindFactory(slug="weir-theft", name="<Theft>")
        MissionOptionRouteRewardFactory(
            route=None,
            candidate=turn,
            kind=DeedRewardKind.PROPAGATION,
            sink=DeedRewardSink.CRIME_WATCH,
            amount=None,
            ref=theft.slug,
        )
        run = self.start()
        with self.rolled():
            for option in ("wade", "search", "door"):
                self.did("ysmay", run, "resolve", option_id=self.pks[option])
        (legend,) = LegendEntry.objects.filter(persona=self.who("ysmay").sheet_data.primary_persona)
        self.assertEqual([crime.crime_kind for crime in legend.crime_tags.all()], [theft])
        self.did("ysmay", run, "report", style="accurate")
        ring = ItemInstance.objects.get(template__name="<A Drowned Ring>")
        self.assertEqual(list(ring.legend_deeds.all()), [legend])

    @tag("regression")
    def test_a_report_sent_while_another_is_paid_pays_nothing(self) -> None:
        """Regression for #5780. The second report had read the run before the first paid it."""
        run = self.start("hobb")
        self.make_wading_the_ending()
        for act in (self.pick, self.vote):
            for name in ("ysmay", "hobb"):
                act(name, run, "wade")
        self.did("ysmay", run, "report", style="accurate")
        # The second request read the run while it still waited for a report.
        run.status = MissionStatus.RESOLVED
        late = self.post("hobb", run, "report", style="accurate")
        self.assertEqual(late.status_code, 400, late.content)
        self.assertEqual(late.json(), ["This mission is not awaiting a report."])
        self.assertEqual(self.purses(), [END_MONEY, END_MONEY, 0])

    def test_one_player_and_a_vote_reach_the_same_ending(self) -> None:
        """The same route pays the same renown and money, whoever reaches it."""
        self.make_wading_the_ending()
        gains = []
        for others in ((), ("hobb",)):
            fame, purses = self.fame()[0], self.purses()[0]
            run = self.start(*others)
            if others:
                for act in (self.pick, self.vote):
                    for name in ("ysmay", *others):
                        act(name, run, "wade")
            else:
                self.did("ysmay", run, "resolve", option_id=self.pks["wade"])
            self.did("ysmay", run, "report", style="accurate")
            gains.append((self.fame()[0] - fame, self.purses()[0] - purses))
        self.assertEqual(gains, [(MAGNITUDE_FAME_AWARDS["moderate"], END_MONEY)] * 2)


class ChoosingWithoutDice(_TheBrokenWeir):
    def wet(self, name: str) -> bool:
        return ConditionInstance.objects.filter(
            target_id=self.pks[name], condition_id=self.pks["wet"]
        ).exists()

    @tag("regression")
    def test_the_consequence_staff_put_on_a_route_happens(self) -> None:
        """Regression for #5780. Wading left the boots dry."""
        route = MissionOptionRoute.objects.get(pk=self.pks["wade_route"])
        route.consequence_id = self.pks["soaked"]
        route.save()
        run = self.start()
        resolved = self.did("ysmay", run, "resolve", option_id=self.pks["wade"])
        self.assertEqual(resolved["story_text"], WADED)
        self.assertTrue(self.wet("ysmay"))
        self.assertIn("Condition: <Wet Boots> (severity 1).", self.story_of("ysmay"))

    @tag("regression")
    def test_a_random_turns_own_consequence_comes_before_its_routes(self) -> None:
        """Regression for #5780. The random turn carried a consequence that never came."""
        dry = ConsequenceFactory(label="<Dry>", character_loss=False)
        ConsequenceEffectFactory(
            consequence=dry,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=ConditionTemplateFactory(name="<Dry Boots>"),
            condition_severity=1,
        )
        route = MissionOption.objects.get(pk=self.pks["search"]).routes.get()
        route.consequence = dry
        route.save()
        run = self.start()
        self.go_to(run, "bank")
        self.did("ysmay", run, "resolve", option_id=self.pks["search"])
        self.assertTrue(self.wet("ysmay"))
        self.assertNotIn("<Dry Boots>", self.story_of("ysmay"))


class PlayingForStakes(_TheBrokenWeir):
    """A GM ties the run to a beat whose stake pays 300 to everybody who won it."""

    def staked_beat(self) -> Beat:
        """A High beat that is ready: its failure leads to an episode that can kill."""
        story = StoryFactory(owner=StoryOwner.GROUP, primary_table=GMTableFactory())
        chapter = ChapterFactory(story=story)
        episode = EpisodeFactory(chapter=chapter)
        beat = BeatFactory(
            episode=episode,
            risk=RenownRisk.HIGH,
            target_level=PARTY_LEVEL,
            predicate_type=BeatPredicateType.OUTCOME_TIER,
        )
        GroupStoryProgressFactory(
            story=story, gm_table=story.primary_table, current_episode=episode
        )
        stake = StakeFactory(beat=beat, severity=StakeSeverity.DIRE)
        win = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
        StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.LOSS)
        StakeRewardLineFactory(resolution=win, sink=StakeRewardSink.MONEY, amount=STAKE_MONEY)
        fight = EpisodeFactory(chapter=chapter, maturity=StoryMaturity.OUTLINE)
        transition = TransitionFactory(source_episode=episode, target_episode=fight)
        TransitionRequiredOutcome.objects.create(
            transition=transition, beat=beat, required_outcome=BeatOutcome.FAILURE
        )
        StakeFactory(
            beat=BeatFactory(episode=fight, risk=RenownRisk.EXTREME),
            severity=StakeSeverity.REMOVAL,
        )
        return beat

    def held(self, beat: Beat) -> set[int]:
        activation = StakeContractActivation.objects.filter(beat=beat).first()
        if activation is None:
            return set()
        return set(activation.participant_sheets.values_list("pk", flat=True))

    @tag("regression")
    def test_the_first_choice_that_ends_the_mission_wins_the_stake(self) -> None:
        """Regression for #5780. The stake was locked in after the result."""
        self.make_wading_the_ending()
        beat = self.staked_beat()
        run = self.start(beat=beat)
        self.assertEqual(self.held(beat), set())
        self.did("ysmay", run, "resolve", option_id=self.pks["wade"])
        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, BeatOutcome.SUCCESS)
        self.assertEqual(self.purses(), [STAKE_MONEY, 0, 0])

    @tag("regression")
    def test_a_group_locks_in_at_its_first_pick_and_everybody_wins(self) -> None:
        """Regression for #5780. A group never locked its stakes in."""
        self.make_wading_the_ending()
        beat = self.staked_beat()
        run = self.start("hobb", "wren", beat=beat)
        refused = self.post("hobb", run, "group-pick", option_id=self.pks["door"])
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(self.held(beat), set(), "a refused pick locks nothing in")
        self.pick("hobb", run, "wade")
        self.assertEqual(self.held(beat), {player.pk for player in self.party})
        self.pick("ysmay", run, "wade")
        self.pick("wren", run, "wade")
        for name in ("ysmay", "hobb", "wren"):
            self.vote(name, run, "wade")
        self.assertEqual(self.purses(), [STAKE_MONEY] * 3)

    @tag("regression")
    def test_help_is_a_first_act_too(self) -> None:
        """Regression for #5780. The helper was the first of the group to act."""
        beat = self.staked_beat()
        run = self.start("hobb", beat=beat)
        self.go_to(run, "weir")
        with self.rolled():
            self.help_with("hobb", run, "[Hold the rope]")
        self.assertEqual(self.held(beat), {self.pks["ysmay"], self.pks["hobb"]})

    @tag("regression")
    def test_an_act_outside_the_mission_that_ends_it_wins_the_stake(self) -> None:
        """Regression for #5780. A mission can wait for an act done elsewhere, such as a cast."""
        self.make_wading_the_ending()
        MissionOption.objects.filter(pk=self.pks["ferry"]).delete()
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.option_kind = OptionKind.EXTERNAL_ACT
        wade.required_act = ExternalAct.TECHNIQUE_CAST
        wade.save()
        beat = self.staked_beat()
        self.start(beat=beat)
        self.assertEqual(self.held(beat), set())
        notify_external_act(self.who("ysmay").sheet_data, ExternalAct.TECHNIQUE_CAST)
        self.assertEqual(self.purses(), [STAKE_MONEY, 0, 0])


class AFightThatOpensItsOwnRoom(_TheBrokenWeir):
    """Wading leads into a room of its own, which is opened for this run."""

    def wading_opens_a_room(self, **fields: Any) -> MissionInstance:
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.spawns_instance = True
        wade.instance_name = "<Under the Weir>"
        for name, value in fields.items():
            setattr(wade, name, value)
        wade.save()
        return self.start()

    def assertNothingHappened(self, run: MissionInstance) -> None:  # noqa: N802 - unittest style
        """Ysmay stands where she stood, and the server holds the run as the table does."""
        self.assertEqual(self.who("ysmay").location.pk, self.pks["room"])
        self.assertIn(self.who("ysmay"), self.who("room").contents)
        self.assertFalse(ObjectDB.objects.filter(db_key="<Under the Weir>").exists())
        held = MissionInstance.objects.get(pk=run.pk)
        self.assertEqual(
            (held.spawned_room_id, held.current_node_id, held.is_paused),
            (None, self.pks["weir"], False),
        )

    @tag("regression")
    def test_a_fight_with_no_scene_is_refused_in_words(self) -> None:
        """Regression for #5780. She got a server error and stood in a room that was gone."""
        run = self.wading_opens_a_room(
            option_kind=OptionKind.ENCOUNTER, encounter_risk_level=RiskLevel.MODERATE
        )
        refused = self.post("ysmay", run, "resolve", option_id=self.pks["wade"])
        self.assertEqual(
            (refused.status_code, refused.json()),
            (400, ["There is no active scene for this fight."]),
        )
        self.assertNothingHappened(run)

    @tag("regression")
    def test_a_choice_that_fails_leaves_the_run_and_the_player_where_they_were(self) -> None:
        """Regression for #5780. Staff wrote no route for what is rolled, which only the roll
        finds out, after the room has opened."""
        run = self.wading_opens_a_room(
            option_kind=OptionKind.CHECK, authored_check_type=CheckTypeFactory(name="<Swim>")
        )
        failed = self.post("ysmay", run, "resolve", option_id=self.pks["wade"])
        self.assertEqual(failed.status_code, 500, failed.content)
        self.assertNothingHappened(run)

    @tag("regression")
    def test_a_fight_holds_everybody_in_its_own_room_and_lets_them_go(self) -> None:
        """Regression for #5780. The one who acted stood alone in the new room, and the
        enemies and the others stayed at the weir.

        Wren's player loses the connection during the fight. There is no way out of the room
        afterwards, so she is not left to wake there."""
        seed_scaling_defaults()
        SceneFactory(room=self.who("room"), is_active=True)
        run = self.wading_opens_a_room(
            option_kind=OptionKind.ENCOUNTER, encounter_risk_level=RiskLevel.MODERATE
        )
        MissionOptionOpponentLineFactory(
            option=MissionOption.objects.get(pk=self.pks["wade"]),
            creature_template=CreatureTemplateFactory(name="<Weir Eel>"),
            count=1,
        )
        for name in ("hobb", "wren"):
            share_mission(run, self.who(name))
        for who in self.party:
            self.plays(who, [self.connect_session(self.account_of(who))])
        for name in ("ysmay", "hobb", "wren"):
            self.pick(name, run, "wade")
        for name in ("ysmay", "hobb", "wren"):
            self.vote(name, run, "wade")

        fight = CombatEncounter.objects.get()
        eel = fight.opponents.get().objectdb
        self.assertEqual([who.location.key for who in (*self.party, eel)], ["<Under the Weir>"] * 4)
        self.assertEqual(fight.room, eel.location)

        self.plays(self.who("wren"), [])
        self.who("wren").at_post_unpuppet()
        self.finish_with_a_gm(fight)

        self.assertEqual(MissionInstance.objects.get(pk=run.pk).status, MissionStatus.RESOLVED)
        self.assertEqual(
            [self.who(name).location.pk for name in ("ysmay", "hobb")], [self.pks["room"]] * 2
        )
        wren = self.who("wren")
        wren.at_pre_puppet(self.account_of(wren), session=None)
        self.assertEqual(wren.location, wren.home)

    def plays(self, who: ObjectDB, sessions: list[Any]) -> None:
        """``who`` has these connections on them, and no other."""
        connected = patch.object(who.sessions, "all", return_value=sessions)
        connected.start()
        self.addCleanup(connected.stop)

    def finish_with_a_gm(self, fight: CombatEncounter) -> None:
        """A GM ends the fight, and staff wrote that such an ending ends the mission."""
        tier = CheckOutcome.objects.order_by("pk").first()
        EncounterOutcomeMapping.objects.create(
            outcome=EncounterOutcome.ABANDONED,
            risk_level=RiskLevel.MODERATE,
            check_outcome=tier,
        )
        MissionOptionRouteFactory(
            option=MissionOption.objects.get(pk=self.pks["wade"]),
            outcome_tier=tier,
            target_node=None,
        )
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_encounter_beat_triggers()
        ended = self.api(AccountFactory(is_staff=True)).post(f"/api/combat/{fight.pk}/end/")
        self.assertEqual(ended.status_code, 200, ended.content)


class ReadingANoticeBoard(_TheBrokenWeir):
    def board_with_a_wait_of(self, wait: timedelta) -> ObjectDB:
        """A notice board at the weir that posts the mission, with ``wait`` after a take."""
        board = ObjectDBFactory(
            db_key="<a wet notice board>",
            db_typeclass_path="typeclasses.objects.Object",
            location=ObjectDB.objects.get(pk=self.pks["room"]),
        )
        giver = MissionGiverFactory(name="<Weir Board>", giver_kind=GiverKind.BOARD, target=board)
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        template.visibility = "open"
        template.cooldown = wait
        template.save()
        giver.templates.add(template)
        return board

    def listed(self, board: ObjectDB, name: str) -> int:
        response = self.api(self.account_of(self.who(name))).get(
            f"/api/missions/boards/{board.pk}/postings/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["count"]

    @tag("regression")
    def test_a_board_lists_nothing_while_its_wait_runs(self) -> None:
        """Regression for #5780. The posting she took was still listed."""
        board = self.board_with_a_wait_of(timedelta(hours=1))
        self.assertEqual((self.listed(board, "ysmay"), self.listed(board, "hobb")), (1, 1))
        told = self.telnet(self.who("ysmay"), "mission take 1")
        self.assertIn("You accept the posting: <The Broken Weir>.", told)
        self.assertEqual((self.listed(board, "ysmay"), self.listed(board, "hobb")), (0, 1))
        come_back = "You took a posting from this board recently. Come back in 1 hour."
        self.assertEqual(self.telnet(self.who("ysmay"), "mission take 1"), come_back)
        a_month_on = timezone.now() + timedelta(days=30)
        with patch("world.missions.services.boards.timezone.now") as later:
            later.return_value = a_month_on
            self.assertEqual(self.listed(board, "ysmay"), 1)

    @tag("regression")
    def test_a_place_with_no_wait_gives_its_mission_again_at_once(self) -> None:
        """Regression for a wait that staff set to zero: the place kept her waiting 12 hours."""
        ysmay = self.who("ysmay")
        door = MissionGiverFactory(
            name="<Weir Door>", giver_kind=GiverKind.ROOM_TRIGGER, target=self.make_room("Mill")
        )
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        template.visibility = "open"
        template.cooldown = timedelta(0)
        template.save()
        door.templates.add(template)
        weir = ysmay.location
        for visits in (1, 2):
            ysmay.move_to(door.target, quiet=True)
            runs = MissionInstance.objects.filter(
                participants__character=ysmay.sheet_data, source_offer__isnull=True
            )
            self.assertEqual(runs.count(), visits)
            run = runs.get(status=MissionStatus.ACTIVE)
            run.status = MissionStatus.COMPLETE
            run.save(update_fields=["status"])
            ysmay.move_to(weir, quiet=True)

    @tag("regression")
    def test_a_page_that_was_open_before_cannot_take_during_the_wait(self) -> None:
        """Regression for #5780. The website gave her the posting again."""
        board = self.board_with_a_wait_of(timedelta(hours=1))
        self.telnet(self.who("ysmay"), "mission take 1")
        refused = self.api(self.account_of(self.who("ysmay"))).post(
            f"/api/missions/boards/{board.pk}/take/",
            {"template_id": self.pks["template"]},
            format="json",
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json(),
            ["You took a posting from this board recently. Come back in 1 hour."],
        )
        self.assertEqual(MissionInstance.objects.count(), 1)

    @tag("regression")
    def test_a_posting_without_a_wait_leaves_the_board_open(self) -> None:
        """Regression for #5780. Staff wrote no wait, and the board was shut for 12 hours."""
        board = self.board_with_a_wait_of(timedelta(0))
        told = self.telnet(self.who("ysmay"), "mission take 1")
        self.assertIn("You accept the posting: <The Broken Weir>.", told)
        self.assertEqual(self.listed(board, "ysmay"), 1)


class ReadingHowItEnded(_TheBrokenWeir):
    """Staff wrote ``ENDING`` as the mission's closing text (#5686).

    The one whose request ends the mission reads it in the answer. Everybody else on the
    mission is sent it after the text of the last step.
    """

    def start(self, *others: str, beat: Beat | None = None) -> MissionInstance:
        self.write_the_ending()
        return super().start(*others, beat=beat)

    def write_the_ending(self) -> None:
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        template.epilogue = ENDING
        template.save()

    def assert_sent_the_ending_last(self, name: str, step: str) -> None:
        """``name`` was sent ``step`` and then, once, the closing text."""
        sent = self.sent_to(name)
        self.assertEqual(sent.count(ENDING), 1, sent)
        self.assertLess(sent.index(step), sent.index(ENDING))

    def sent_to(self, name: str) -> list[str]:
        """The story messages ``name`` was sent, oldest first."""
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet_id=self.pks[name])
            .order_by("pk")
            .values_list("message__body", flat=True)
        )

    def everybody_picks_wading(self, run: MissionInstance, *names: str) -> None:
        for name in names:
            self.pick(name, run, "wade")

    @tag("regression")
    def test_a_vote_that_ends_the_mission_tells_everybody_on_telnet(self) -> None:
        """Regression for #5686. Only the last voter read how the mission ended."""
        self.make_wading_the_ending()
        run = self.start("hobb", "wren")
        for player in self.party:
            self.connect_telnet(player)
        for act in ("pick", "vote"):
            for player in reversed(self.party):
                told = self.telnet(player, f"mission {act} {run.pk} option=1")
        self.assertIn("This mission is complete.", told)
        for player in self.party:
            said = self.said(player)
            self.assertEqual(said.count(ENDING), 1, f"{player.key} read:\n{said}")
            self.assertLess(said.index(WADED), said.index(ENDING))

    @tag("regression")
    def test_a_vote_that_ends_the_mission_tells_everybody_on_the_web(self) -> None:
        """Regression for #5686. The voter's card has the text, so no message repeats it."""
        self.make_wading_the_ending()
        run = self.start("hobb", "wren")
        self.connect_telnet(self.who("hobb"))
        hobb = self.mailbox(self.who("hobb"))
        self.everybody_picks_wading(run, "ysmay", "hobb", "wren")
        self.vote("hobb", run, "wade")
        self.vote("wren", run, "wade")
        resolved = self.vote("ysmay", run, "wade")["resolved"]
        self.assertEqual((resolved["story_text"], resolved["epilogue"]), (WADED, ENDING))
        self.assertNotIn(ENDING, self.sent_to("ysmay"))
        for name in ("hobb", "wren"):
            self.assert_sent_the_ending_last(name, WADED)
        # The page reads the journal again, and a wheel still turning holds the text back.
        (frame,) = [call for call in hobb.calls if ENDING in str(call)]
        self.assertIn("'missions_changed': True", str(frame))

    @tag("regression")
    def test_a_beat_that_everybody_plays_tells_everybody(self) -> None:
        """Regression for #5686. The player who picked first never read how it ended."""
        run = self.start("hobb")
        self.go_to(run, "mill")
        with self.rolled():
            self.pick("ysmay", run, "door")
            resolved = self.pick("hobb", run, "door")["resolved"]
        self.assertEqual(resolved["epilogue"], ENDING)
        self.assertNotIn(ENDING, self.sent_to("hobb"))
        self.assert_sent_the_ending_last("ysmay", DOOR_BREAKS)

    def let_the_window_end(self, run: MissionInstance) -> None:
        for ballot in run.group_ballots.all():
            ballot.created_at = timezone.now() - timedelta(minutes=5)
            ballot.save()

    @tag("regression")
    def test_a_window_that_runs_out_tells_everybody(self) -> None:
        """Regression for #5686. Nobody asked, so nobody read how it ended."""
        self.make_wading_the_ending()
        run = self.start("hobb")
        self.pick("ysmay", run, "wade")
        self.let_the_window_end(run)
        self.assertEqual(resolve_expired_group_votes(), 1)
        for name in ("ysmay", "hobb"):
            self.assert_sent_the_ending_last(name, WADED)

    @tag("regression")
    def test_a_choice_typed_after_the_window_reads_how_it_ended(self) -> None:
        """Regression for #5686. The line resolved the beat and then answered with a refusal."""
        for line in ("pick", "vote", "support"):
            with self.subTest(line):
                self.make_wading_the_ending()
                run = self.start("hobb")
                self.pick("ysmay", run, "wade")
                self.let_the_window_end(run)
                told = self.telnet(self.who("hobb"), f"mission {line} {run.pk} option=1")
                self.assertIn(WADED, told)
                self.assertEqual(told.count(ENDING), 1, told)
                self.assertNotIn(ENDING, self.sent_to("hobb"))

    @tag("regression")
    def test_a_scene_page_that_ends_the_window_leaves_the_message(self) -> None:
        """Regression for #5686. The scene page reads the run, and shows no ending of its own."""
        self.make_wading_the_ending()
        beat = BeatFactory()
        run = self.start("hobb", beat=beat)
        scene = SceneFactory(location_id=self.pks["room"], running_beat=beat)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.who("hobb")))
        self.pick("ysmay", run, "wade")
        self.let_the_window_end(run)
        payload = build_scene_scenario_payload(scene, self.account_of(self.who("hobb")))
        self.assertTrue(payload["viewer_is_participant"])
        for name in ("ysmay", "hobb"):
            self.assert_sent_the_ending_last(name, WADED)

    def make_wading_an_outside_act(self, act: ExternalAct) -> None:
        self.make_wading_the_ending()
        MissionOption.objects.filter(pk=self.pks["ferry"]).delete()
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.option_kind = OptionKind.EXTERNAL_ACT
        wade.required_act = act
        wade.save()

    @tag("regression")
    def test_an_act_outside_the_mission_tells_everybody(self) -> None:
        """Regression for #5686. Ysmay read the last step and no ending, and Hobb nothing."""
        self.make_wading_an_outside_act(ExternalAct.TECHNIQUE_CAST)
        run = self.start("hobb")
        notify_external_act(self.who("ysmay").sheet_data, ExternalAct.TECHNIQUE_CAST)
        self.assertEqual(run.status, MissionStatus.RESOLVED)
        self.assert_sent_the_ending_last("ysmay", WADED)
        # What Ysmay did elsewhere stays hers to tell: Hobb learns only that it ended.
        self.assertNotIn(WADED, self.sent_to("hobb"))
        self.assertEqual(self.sent_to("hobb").count(ENDING), 1)

    @tag("regression")
    def test_steps_that_were_already_done_send_the_ending_once(self) -> None:
        """Regression for #5686. Ysmay wove a thread before she took the job."""
        self.make_wading_an_outside_act(ExternalAct.THREAD_WOVEN)
        ThreadFactory(owner=self.who("ysmay").sheet_data)
        # Such a step is written on the first node of a mission. Staff wrote this one first and
        # put the weir before it later.
        first = MissionNode.objects.get(pk=self.pks["weir"])
        first.is_entry = False
        first.save()
        second = MissionNodeFactory(template=first.template, key="weir-again", is_entry=True)
        again = MissionOptionFactory(
            node=second,
            option_kind=OptionKind.EXTERNAL_ACT,
            required_act=ExternalAct.THREAD_WOVEN,
        )
        MissionOptionRouteFactory(option=again, outcome_text=FERRIED)
        second.is_entry = False
        second.save()
        first.is_entry = True
        first.save()
        route = MissionOptionRoute.objects.get(pk=self.pks["wade_route"])
        route.target_node = second
        route.save()
        run = self.start()
        self.assertEqual(run.status, MissionStatus.RESOLVED)
        self.assertEqual(self.sent_to("ysmay"), [WADED, FERRIED, ENDING])

    def dig_to_a_step_already_done(self, *others: str) -> tuple[MissionInstance, MissionOption]:
        """One roll at the bank leads to a step that Ysmay did meanwhile, and that ends it."""
        self.make_wading_an_outside_act(ExternalAct.THREAD_WOVEN)
        bank = MissionNode.objects.get(pk=self.pks["bank"])
        bank.track_successes, bank.track_failures = 1, 1
        bank.track_success_target_id = bank.track_failure_target_id = self.pks["weir"]
        bank.save()
        bank.options.all().delete()
        dig = MissionOptionFactory(
            node=bank,
            option_kind=OptionKind.CHECK,
            authored_check_type=CheckTypeFactory(name="<Dig>"),
            authored_ic_framing="[Dig at the bank]",
        )
        for tier in CheckOutcome.objects.all():
            MissionOptionRouteFactory(option=dig, outcome_tier=tier, outcome_text="<Mud flies.>")
        run = self.start(*others)
        self.go_to(run, "bank")
        ThreadFactory(owner=self.who("ysmay").sheet_data)
        return run, dig

    def test_one_players_long_task_that_leads_to_a_step_already_done_ends_once(self) -> None:
        """The answer has the text, so the step that was already done does not send it."""
        run, dig = self.dig_to_a_step_already_done()
        with self.rolled():
            resolved = self.did("ysmay", run, "resolve", option_id=dig.pk)
        self.assertEqual(resolved["epilogue"], ENDING)
        self.assertIn(WADED, self.sent_to("ysmay"))
        self.assertNotIn(ENDING, self.sent_to("ysmay"))

    @tag("regression")
    def test_a_groups_long_task_that_leads_to_a_step_already_done_ends_once(self) -> None:
        """Regression for #5686. The last roll of the task ends the mission two steps on."""
        run, dig = self.dig_to_a_step_already_done("hobb")
        with self.rolled():
            for act in ("group-pick", "group-vote"):
                for name in ("hobb", "ysmay"):
                    answer = self.did(name, run, act, option_id=dig.pk)
        self.assertEqual(answer["resolved"]["epilogue"], ENDING)
        self.assertNotIn(ENDING, self.sent_to("ysmay"))
        self.assert_sent_the_ending_last("hobb", "<Mud flies.>")

    @tag("regression")
    def test_a_fight_that_ends_the_mission_tells_everybody(self) -> None:
        """Regression for #5686. The fight's own text came and the closing text did not."""
        route = self.make_wading_the_ending()
        won = CheckOutcome.objects.filter(success_level=1).order_by("pk").first()
        route.outcome_tier = won
        route.save()
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.option_kind = OptionKind.ENCOUNTER
        wade.encounter_risk_level = RiskLevel.MODERATE
        wade.save()
        EncounterOutcomeMapping.objects.update_or_create(
            outcome=EncounterOutcome.VICTORY,
            risk_level=RiskLevel.MODERATE,
            defaults={"check_outcome": won},
        )
        seed_scaling_defaults()
        SceneFactory(location_id=self.pks["room"])
        run = self.start("hobb")
        self.everybody_picks_wading(run, "ysmay", "hobb")
        self.vote("ysmay", run, "wade")
        self.assertEqual(self.vote("hobb", run, "wade")["resolved"]["epilogue"], "")
        fight = CombatEncounter.objects.get(scenario_deed__instance=run)
        fight.outcome = EncounterOutcome.VICTORY
        fight.save()
        complete_encounter_for_option(fight)
        self.assertEqual(run.status, MissionStatus.RESOLVED)
        for name in ("ysmay", "hobb"):
            self.assert_sent_the_ending_last(name, WADED)

    def in_the_web_journal(self, name: str) -> tuple[str, str]:
        rows = self.api(self.account_of(self.who(name))).get("/api/missions/journal/")
        (entry,) = rows.json()["results"]
        return entry["status"], entry["epilogue"]

    @tag("regression")
    def test_the_journal_shows_the_ending_before_and_after_the_report(self) -> None:
        """Regression for #5686. It was blank until somebody made the report."""
        self.make_wading_the_ending()
        run = self.start("hobb")
        hobb = self.who("hobb")
        self.assertEqual(self.in_the_web_journal("hobb"), ("active", ""))
        self.assertNotIn(ENDING, self.telnet(hobb, "mission"))
        for act in (self.pick, self.vote):
            for name in ("hobb", "ysmay"):
                act(name, run, "wade")
        self.assertEqual(self.in_the_web_journal("hobb"), ("resolved", ENDING))
        self.assertIn(ENDING, self.telnet(hobb, "mission"))
        self.assertIn(ENDING, self.telnet(hobb, f"mission beat {run.pk}"))
        self.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.in_the_web_journal("hobb"), ("complete", ENDING))
        self.assertIn(ENDING, self.telnet(hobb, "mission"))
        self.assertIn(ENDING, self.telnet(hobb, f"mission beat {run.pk}"))

    def test_a_mission_without_a_closing_text_sends_no_empty_message(self) -> None:
        self.make_wading_the_ending()
        run = super().start("hobb")
        for act in (self.pick, self.vote):
            for name in ("hobb", "ysmay"):
                act(name, run, "wade")
        self.assertEqual(self.sent_to("hobb").count(WADED), 1)
        self.assertNotIn("", self.sent_to("hobb"))

    def test_a_mission_that_was_abandoned_shows_no_ending(self) -> None:
        run = self.start("hobb")
        self.did("ysmay", run, "abandon")
        self.assertEqual(self.in_the_web_journal("hobb"), ("abandoned", ""))
        self.assertNotIn(ENDING, self.telnet(self.who("hobb"), "mission"))


class HelpingFromTheWeb(_TheBrokenWeir):
    """The card a web player reads lists the ways to help and who has answered (#5786)."""

    def gem(self, node: str) -> MissionNodeSupportOption:
        return MissionNodeSupportOption.objects.get(node_id=self.pks[node])

    def members(self, name: str, run: MissionInstance) -> dict[str, str]:
        """Everybody on ``name``'s card, and what the card says each has done."""
        return {
            row["character_name"]: row["answer"] for row in self.card(name, run).get("members", [])
        }

    @tag("regression")
    def test_a_player_helps_from_the_card_and_both_read_the_outcome(self) -> None:
        """Regression for #5786. The card listed no way to help."""
        run = self.start("hobb")
        card = self.card("hobb", run)
        (way,) = card.get("support_moves", [{}])
        self.assertEqual(way.get("label"), "[Hold the rope]")
        self.assertEqual(way["check_card"]["check_name"], "<Steady Hands>")
        self.assertTrue(way["check_card"]["difficulty_word"])
        with self.rolled():
            helped = self.did(
                "hobb",
                run,
                "support",
                source_kind=way["source_kind"],
                source_id=way["source_id"],
            )["group_beat"]
            (given,) = helped["declared_supports"]
            self.assertEqual((given["character_name"], given["label"]), ("Hobb", "[Hold the rope]"))
            self.assertEqual(helped["support_moves"], [])
            self.pick("ysmay", run, "wade")
            resolved = self.vote("ysmay", run, "wade")["resolved"]
        self.assertEqual(resolved["story_text"], WADED)
        self.assertIn(WADED, self.story_of("hobb"))

    @tag("regression")
    def test_a_player_alone_is_offered_no_way_to_help(self) -> None:
        """Regression for #5786. Ysmay could help herself, and the help eased her own pick."""
        run = self.start()
        self.assertEqual(self.card("ysmay", run)["support_moves"], [])
        refused = self.post(
            "ysmay", run, "support", source_kind="gem", source_id=self.gem("weir").pk
        )
        self.assertEqual(
            (refused.status_code, refused.json()), (400, ["Nobody is here with you to help."])
        )

    @tag("regression")
    def test_help_takes_the_place_of_the_helpers_pick(self) -> None:
        """Regression for #5786. Hobb helped, and his earlier pick was rolled as well."""
        run = self.start("hobb")
        self.go_to(run, "mill")
        self.pick("hobb", run, "door")
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            self.help_with("hobb", run, "[Brace the door]")
            self.pick("ysmay", run, "door")
        self.assertRegex(self.story_of("ysmay"), r"\[<Force> · [^\]]+\] Ysmay: Success\.")
        self.assertNotRegex(self.story_of("ysmay"), r"\[<Force> · [^\]]+\] Hobb:")

    @tag("regression")
    def test_a_helper_who_is_not_asked_cannot_pick_as_well(self) -> None:
        """Regression for #5786. A pick after the help was taken, and rolled beside it."""
        run = self.start("hobb")
        self.go_to(run, "mill")
        with self.rolled():
            self.help_with("hobb", run, "[Brace the door]")
        refused = self.post("hobb", run, "group-pick", option_id=self.pks["door"])
        self.assertEqual(
            (refused.status_code, refused.json()),
            (400, ["You helped here, and your help is your pick."]),
        )

    @tag("regression")
    def test_a_rumored_way_sends_its_rumor_and_nothing_else(self) -> None:
        """Regression for #5786. Hobb cannot do it, and the card says only that it exists."""
        rumored = self.gem("weir")
        rumored.rumor_text = "<Somebody who knew the old ford could help here.>"
        rumored.minimum_value = 50
        rumored.save()
        run = self.start("hobb")
        self.assertEqual(
            self.card("hobb", run).get("support_moves"),
            [{"rumor_text": "<Somebody who knew the old ford could help here.>"}],
        )

    @tag("regression")
    def test_the_card_names_everybody_and_what_each_has_done(self) -> None:
        """Regression for #5786. Whoever had not picked, or had helped, was missing."""
        run = self.start("hobb", "wren")
        self.assertEqual(
            self.members("wren", run), {"Ysmay": "none", "Hobb": "none", "Wren": "none"}
        )
        with self.rolled():
            self.help_with("wren", run, "[Hold the rope]")
        self.pick("hobb", run, "wade")
        self.assertEqual(
            self.members("ysmay", run), {"Ysmay": "none", "Hobb": "picked", "Wren": "helped"}
        )
        self.pick("ysmay", run, "wade")
        self.vote("ysmay", run, "wade")
        self.assertEqual(
            self.members("hobb", run), {"Ysmay": "voted", "Hobb": "picked", "Wren": "helped"}
        )

    @tag("regression")
    def test_a_player_who_helped_is_not_asked_to_pick_or_vote(self) -> None:
        """Regression for #5786. The card went on offering the options."""
        run = self.start("hobb")
        self.assertIs(self.card("hobb", run).get("asks_reader"), True)
        with self.rolled():
            told = self.help_with("hobb", run, "[Hold the rope]")
        self.assertNotIn("Use 'mission pick", told)
        self.assertIs(self.card("hobb", run)["asks_reader"], False)
        self.assertIs(self.card("ysmay", run)["asks_reader"], True)
        self.pick("ysmay", run, "wade")
        self.assertIs(self.card("hobb", run)["asks_reader"], False)
        self.assertNotIn(
            "Use 'mission vote", self.telnet(self.who("hobb"), f"mission beat {run.pk}")
        )

    @tag("regression")
    def test_when_everybody_helped_the_card_asks_for_a_pick(self) -> None:
        """Regression for #5786. Without a pick the mission would stand still."""
        run = self.start("hobb")
        with self.rolled():
            self.help_with("ysmay", run, "[Hold the rope]")
            self.help_with("hobb", run, "[Hold the rope]")
            for name in ("ysmay", "hobb"):
                self.assertIs(self.card(name, run).get("asks_reader"), True)
            resolved = self.pick("hobb", run, "ferry")["resolved"]
        self.assertEqual(resolved["story_text"], FERRIED)

    @tag("regression")
    def test_a_beat_with_all_the_help_it_takes_offers_no_more(self) -> None:
        """Regression for #5786. A way to help that is refused is not listed."""
        weir = MissionNode.objects.get(pk=self.pks["weir"])
        weir.max_support = 1
        weir.save()
        run = self.start("hobb")
        self.assertEqual(len(self.card("ysmay", run).get("support_moves", [])), 1)
        with self.rolled():
            self.help_with("hobb", run, "[Hold the rope]")
        self.assertEqual(self.card("ysmay", run)["support_moves"], [])
        self.assertNotIn("You can help", self.telnet(self.who("ysmay"), f"mission beat {run.pk}"))

    @tag("regression")
    def test_a_way_to_help_shows_what_a_failure_can_do(self) -> None:
        """Regression for #5786. A failed roll soaks the helper, and the roll's card says so."""
        rope = self.gem("weir")
        rope.complication_consequence_id = self.pks["soaked"]
        rope.save()
        run = self.start("hobb")
        (way,) = self.card("hobb", run).get("support_moves", [{}])
        outcomes = {
            row["success_level"] >= 1: [outcome["label"] for outcome in row["outcomes"]]
            for row in way.get("check_card", {"results": []})["results"]
        }
        self.assertEqual(outcomes, {True: [], False: ["<Soaked>"]})

    @tag("regression")
    def test_two_ways_to_help_cost_one_question_for_the_levels(self) -> None:
        """Regression for #5786. The card asked the database again for each way to help."""
        rope = self.gem("weir")
        rope.complication_consequence_id = self.pks["soaked"]
        rope.save()
        MissionNodeSupportOptionFactory(
            node_id=self.pks["weir"],
            capability=rope.capability,
            support_check_type=rope.support_check_type,
            flavor_template="[Brace the post]",
            complication_consequence=rope.complication_consequence,
        )
        run = self.start("hobb")
        with CaptureQueriesContext(connection) as asked:
            ways = self.card("hobb", run)["support_moves"]
        self.assertEqual({way["label"] for way in ways}, {"[Hold the rope]", "[Brace the post]"})
        for way in ways:
            failed = [row for row in way["check_card"]["results"] if row["success_level"] < 1]
            self.assertTrue(failed)
            self.assertTrue(all(row["outcomes"] for row in failed), way["label"])
        levels = [
            query for query in asked if '"arxii_checkoutcome"."success_level" <' in query["sql"]
        ]
        self.assertEqual(len(levels), 1)

    @tag("regression")
    def test_help_that_ends_the_beat_tells_the_helper_how_it_went(self) -> None:
        """Regression for #5786. The answer told only what the group came to."""
        run = self.start("hobb")
        self.pick("ysmay", run, "wade")
        self.pick("hobb", run, "wade")
        self.vote("ysmay", run, "wade")
        with self.rolled(-1):
            self.assertIn("The group decides.", self.help_with("hobb", run, "[Hold the rope]"))
        self.assertRegex(self.story_of("hobb"), r"\[<Steady Hands> · [^\]]+\] You: Failure\.")

    @tag("regression")
    def test_a_helper_is_asked_for_a_pick_that_nobody_makes(self) -> None:
        """Regression for #5786. The window opens with the first pick, and Ysmay is away."""
        run = self.start("hobb")
        with self.rolled():
            self.help_with("hobb", run, "[Hold the rope]")
        self.assertIs(self.card("hobb", run).get("asks_reader"), False)
        for help_given in run.support_declarations.all():
            help_given.created_at = timezone.now() - timedelta(minutes=5)
            help_given.save()
        self.assertIs(self.card("hobb", run)["asks_reader"], True)
        self.assertIsNotNone(self.pick("hobb", run, "ferry")["group_beat"]["expires_at"])
        self.assertIs(self.card("hobb", run)["asks_reader"], False)

    @tag("regression")
    def test_no_help_is_taken_during_a_fight(self) -> None:
        """Regression for #5786. The fight settles the beat, so the roll was for nothing."""
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.option_kind = OptionKind.ENCOUNTER
        wade.encounter_risk_level = RiskLevel.MODERATE
        wade.save()
        seed_scaling_defaults()
        SceneFactory(location_id=self.pks["room"])
        run = self.start("hobb")
        for act in (self.pick, self.vote):
            for name in ("ysmay", "hobb"):
                act(name, run, "wade")
        refused = self.post(
            "hobb", run, "support", source_kind="gem", source_id=self.gem("weir").pk
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json(), ["A fight is in progress; the scenario continues when it ends."]
        )
        self.assertEqual(self.card("hobb", run)["support_moves"], [])

    @tag("regression")
    def test_a_way_to_help_names_the_technique_it_casts(self) -> None:
        """Regression for #5786. Helping can cast a technique, and nothing said so."""
        rope = self.gem("weir")
        rope.capability = CapabilityTypeFactory(name="<river sense>", innate_level_tenths=0)
        rope.save()
        technique = TechniqueFactory(name="<Still Water>")
        TechniqueCapabilityGrantFactory(
            technique=technique, capability=rope.capability, base_value=5
        )
        CharacterTechniqueFactory(character=self.who("hobb").sheet_data, technique=technique)
        run = self.start("hobb")
        (way,) = self.card("hobb", run).get("support_moves", [{}])
        self.assertEqual(way.get("casts"), "<Still Water>")
        told = self.telnet(self.who("hobb"), f"mission beat {run.pk}")
        self.assertIn("1) [Hold the rope] (rolls <Steady Hands>, casts <Still Water>)", told)


class LeavingABeatBeforeItIsAnswered(_TheBrokenWeir):
    """A fight, or an act outside the mission, comes between the group and its answers."""

    def make_the_ferry_an_act_elsewhere(self) -> None:
        ferry = MissionOption.objects.get(pk=self.pks["ferry"])
        ferry.option_kind = OptionKind.EXTERNAL_ACT
        ferry.required_act = ExternalAct.TECHNIQUE_CAST
        ferry.save()

    def make_wading_a_fight(self) -> None:
        wade = MissionOption.objects.get(pk=self.pks["wade"])
        wade.option_kind = OptionKind.ENCOUNTER
        wade.encounter_risk_level = RiskLevel.MODERATE
        wade.save()
        seed_scaling_defaults()

    @tag("regression")
    def test_a_pick_is_not_kept_for_the_next_visit(self) -> None:
        """Regression for a pick that stayed when an act elsewhere moved the group on.

        When they came back, the card said that Ysmay had already picked."""
        self.make_the_ferry_an_act_elsewhere()
        run = self.start("hobb")
        self.pick("ysmay", run, "wade")
        notify_external_act(self.who("hobb").sheet_data, ExternalAct.TECHNIQUE_CAST)
        self.assertEqual(self.card("hobb", run)["node_key"], "bank")
        self.go_to(run, "weir")
        card = self.card("hobb", run)
        self.assertEqual([member["answer"] for member in card["members"]], ["none", "none"])
        self.assertIsNone(card["expires_at"])

    @tag("regression")
    def test_an_act_during_the_fight_does_not_move_the_mission(self) -> None:
        """Regression for a spell cast in the mission's own fight, which took the mission to
        its next step before the fight was settled."""
        self.make_the_ferry_an_act_elsewhere()
        self.make_wading_a_fight()
        SceneFactory(location_id=self.pks["room"])
        run = self.start()
        self.did("ysmay", run, "resolve", option_id=self.pks["wade"])
        notify_external_act(self.who("ysmay").sheet_data, ExternalAct.TECHNIQUE_CAST)
        held = MissionInstance.objects.get(pk=run.pk)
        self.assertEqual((held.current_node_id, held.is_paused), (self.pks["weir"], True))

    @tag("regression")
    def test_no_pick_or_vote_is_taken_during_a_fight(self) -> None:
        """Regression for an answer that was taken while the fight settled the beat."""
        self.make_wading_a_fight()
        SceneFactory(location_id=self.pks["room"])
        run = self.start("hobb")
        for act in (self.pick, self.vote):
            for name in ("ysmay", "hobb"):
                act(name, run, "wade")
        for act in ("group-pick", "group-vote"):
            refused = self.post("hobb", run, act, option_id=self.pks["ferry"])
            self.assertEqual(
                (refused.status_code, refused.json()),
                (400, ["A fight is in progress; the scenario continues when it ends."]),
            )

    def run_out_the_window(self, run: MissionInstance) -> None:
        for ballot in run.group_ballots.all():
            ballot.created_at = timezone.now() - timedelta(minutes=5)
            ballot.save()

    @tag("regression")
    def test_a_fight_that_cannot_begin_leaves_the_card_open(self) -> None:
        """Regression for a group whose card was refused for good once its window ran out.

        They chose a fight and no scene was open. They read the card and choose again."""
        self.make_wading_a_fight()
        run = self.start("hobb")
        self.pick("ysmay", run, "wade")
        self.run_out_the_window(run)
        self.assertEqual(self.card("hobb", run)["node_key"], "weir")
        self.assertIn("[Wade across]", self.telnet(self.who("hobb"), f"mission beat {run.pk}"))
        for name, act in (("hobb", "group-pick"), ("ysmay", "group-vote"), ("hobb", "group-vote")):
            refused = self.post(name, run, act, option_id=self.pks["wade"])
            self.assertEqual(
                (refused.status_code, refused.json()),
                (400, ["There is no active scene for this fight."]),
            )
        # Hobb's vote for the fight still stands, so Ysmay's new pick alone does not move them.
        self.post("ysmay", run, "group-pick", option_id=self.pks["ferry"])
        resolved = self.pick("hobb", run, "ferry")["resolved"]
        self.assertEqual(resolved["story_text"], FERRIED)

    @tag("regression")
    def test_an_answer_after_the_window_reads_why_while_a_member_is_silent(self) -> None:
        """Regression for an answer that was not told why the group's fight could not begin,
        because another member had not answered."""
        self.make_wading_a_fight()
        run = self.start("hobb", "wren")
        self.pick("ysmay", run, "wade")
        self.run_out_the_window(run)
        self.assertEqual(self.card("wren", run)["node_key"], "weir")
        refused = self.post("hobb", run, "group-pick", option_id=self.pks["wade"])
        self.assertEqual(
            (refused.status_code, refused.json()),
            (400, ["There is no active scene for this fight."]),
        )
        answers = {m["character_name"]: m["answer"] for m in self.card("hobb", run)["members"]}
        self.assertEqual(answers, {"Ysmay": "picked", "Hobb": "picked", "Wren": "none"})


class ReadingWhoRolled(_TheBrokenWeir):
    @tag("regression")
    def test_a_roll_is_told_under_the_name_on_the_card(self) -> None:
        """Regression for a roll line that named another face than the group's card did."""
        run = self.start()
        hobb = self.who("hobb")
        mask = PersonaFactory(
            character_sheet=hobb.sheet_data,
            name="<Grey Mask>",
            persona_type=PersonaType.TEMPORARY,
        )
        share_mission(run, hobb, invited_as=mask)
        self.go_to(run, "mill")
        names = [member["character_name"] for member in self.card("ysmay", run)["members"]]
        self.assertEqual(names, ["Ysmay", "<Grey Mask>"])
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            self.pick("ysmay", run, "door")
            self.pick("hobb", run, "door")
        read = self.story_of("ysmay")
        self.assertRegex(read, r"\[<Force> · [^\]]+\] <Grey Mask>: Success\.")
        self.assertNotIn("Hobb", read)

    @tag("regression")
    def test_a_call_on_favor_is_told_under_the_name_on_the_card(self) -> None:
        """Regression for a call on favor that named another face than the group's card did."""
        ysmay = self.who("ysmay")
        mask = PersonaFactory(
            character_sheet=ysmay.sheet_data,
            name="<Grey Mask>",
            persona_type=PersonaType.TEMPORARY,
        )
        DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="<Invocation>"))
        being = WorshippedBeingFactory(name="<Ombrin>")
        ensure_being_modifier_targets(being)
        DevotionStandingFactory(character_sheet=ysmay.sheet_data, being=being, favor=10)
        template = MissionTemplate.objects.get(pk=self.pks["template"])
        run = staff_assign_mission(template, ysmay, persona=mask)
        share_mission(run, self.who("hobb"))
        self.go_to(run, "mill")
        with self.rolled(), self.captureOnCommitCallbacks(execute=True):
            self.did(
                "ysmay", run, "group-pick", option_id=self.pks["door"], invoke_being_id=being.pk
            )
            self.pick("hobb", run, "door")
        read = self.story_of("hobb")
        self.assertRegex(read, r"<Grey Mask> [^\n]*<Ombrin>")
        self.assertNotIn("Ysmay", read)


class AbandoningAMissionThatHasEnded(_TheBrokenWeir):
    @tag("regression")
    def test_the_reward_stays_when_the_mission_ended_a_moment_before(self) -> None:
        """Regression for a mission that was won and then written down as abandoned."""
        self.make_wading_the_ending()
        run = self.start("hobb")
        for act in (self.pick, self.vote):
            for name in ("ysmay", "hobb"):
                act(name, run, "wade")
        # Her request read the run while the last vote was still on its way.
        run.status = MissionStatus.ACTIVE
        late = self.post("ysmay", run, "abandon")
        self.assertEqual(
            (late.status_code, late.json()), (400, ["That mission is no longer in progress."])
        )
        run.status = MissionStatus.RESOLVED
        self.did("hobb", run, "report", style="accurate")
        self.assertEqual(self.purses(), [END_MONEY, END_MONEY, 0])

    @tag("regression")
    def test_only_the_holder_abandons_while_an_ending_is_on_its_way(self) -> None:
        """Regression for a player without the contract who abandoned the mission."""
        run = self.start("hobb")
        # An ending that had not been written yet was already on the run his request read.
        run.status = MissionStatus.RESOLVED
        refused = self.post("hobb", run, "abandon")
        self.assertEqual(
            (refused.status_code, refused.json()),
            (400, ["Only the mission's contract holder can abandon it."]),
        )


class AnsweringAtTheSameMoment(TransactionTestCase):
    """Two answers arrive together, each on its own database connection.

    ``JourneyCase`` keeps a test inside one transaction, which a second connection cannot
    see, so this class holds the weir and its players as ``self.weir`` and commits them.
    """

    def setUp(self) -> None:
        super().setUp()
        _TheBrokenWeir.setUpTestData()
        self.weir = _TheBrokenWeir()
        self.weir.setUp()
        self.addCleanup(self.weir.doCleanups)
        self.weir.make_wading_the_ending()

    def together(
        self, seam: str, *requests: Callable[[], Any], one_by_one: bool = False
    ) -> list[Any]:
        """Send ``requests`` at once, each held where it calls ``seam`` until all have come.

        A request that waits for another one's lock never comes, so the wait ends after two
        seconds and the request that holds the lock goes on. ``one_by_one`` lets the first
        one be answered before the others go on.
        """
        meeting = threading.Barrier(len(requests))
        first: list[int] = []
        answered = threading.Event()
        module, _, name = seam.rpartition(".")
        real = getattr(import_module(module), name)

        def held(*args: Any, **kwargs: Any) -> Any:
            with contextlib.suppress(threading.BrokenBarrierError):
                if meeting.wait(timeout=2) == 0:
                    first.append(threading.get_ident())
                elif one_by_one:
                    answered.wait(timeout=20)
            return real(*args, **kwargs)

        def send(request: Callable[[], Any]) -> Any:
            try:
                return request()
            finally:
                connection.close()
                if threading.get_ident() in first:
                    answered.set()

        with patch(seam, held), ThreadPoolExecutor(len(requests)) as pool:
            return [done.result() for done in [pool.submit(send, r) for r in requests]]

    @tag("postgres", "regression")
    def test_two_open_cards_end_a_beat_once(self) -> None:
        """Regression for #5780. Two cards asked again after the window, and it paid twice.

        Each player reads the closing text once, in the answer or as a message (#5786).
        """
        template = MissionTemplate.objects.get(pk=self.weir.pks["template"])
        template.epilogue = ENDING
        template.save()
        run = self.weir.start("hobb")
        for name in ("ysmay", "hobb"):
            self.weir.pick(name, run, "wade")
        self.weir.vote("ysmay", run, "wade")
        MissionGroupBallot.objects.filter(instance=run).update_with_reason(
            reason="the window ran out", created_at=timezone.now() - timedelta(hours=1)
        )

        def ask_again(name: str) -> str:
            card = self.weir.api(self.weir.account_of(self.weir.who(name))).get(
                f"/api/missions/journal/{run.pk}/group-beat/"
            )
            return card.json()["resolved"]["epilogue"]

        shown = self.together(
            "world.missions.services.multiplayer._tally_group_winner",
            lambda: ask_again("ysmay"),
            lambda: ask_again("hobb"),
        )
        for name, answer in zip(("ysmay", "hobb"), shown, strict=True):
            read = f"{answer}\n{self.weir.story_of(name)}"
            self.assertEqual(read.count(ENDING), 1, read)
        self.weir.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.weir.purses(), [END_MONEY, END_MONEY, 0])
        self.assertEqual(self.weir.story_of("hobb").count(WADED), 1)

    @tag("postgres", "regression")
    def test_the_last_answer_sent_twice_at_once_ends_a_beat_once(self) -> None:
        """Regression for #5780. Hobb had helped, so Ysmay's pick was all that the beat waited
        for. When it arrived a second time, the mission ended a second time."""
        run = self.weir.start("hobb")
        self.weir.go_to(run, "mill")

        def pick() -> Any:
            with self.weir.rolled():
                return self.weir.post("ysmay", run, "group-pick", option_id=self.weir.pks["door"])

        with self.weir.rolled():
            self.weir.help_with("hobb", run, "[Brace the door]")
        answers = self.together(
            "world.missions.services.play.activate_stakes_for_party", pick, pick, one_by_one=True
        )
        self.assertEqual([answer.status_code for answer in answers], [200, 200])
        her_deeds = MissionDeedRecord.objects.filter(actor=self.weir.who("ysmay").sheet_data)
        self.assertEqual(her_deeds.count(), 1)
        self.weir.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.weir.purses(), [END_MONEY, END_MONEY, 0])

    @tag("postgres", "regression")
    def test_a_choice_sent_twice_at_once_counts_once(self) -> None:
        """Regression for #5780. A player alone sent the same choice twice, and it paid twice."""
        run = self.weir.start()

        def choose() -> Any:
            return self.weir.post("ysmay", run, "resolve", option_id=self.weir.pks["wade"])

        answers = self.together(
            "world.missions.services.play.activate_stakes_for_party", choose, choose
        )
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 400])
        self.weir.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.weir.purses(), [END_MONEY, 0, 0])

    @tag("postgres", "regression")
    def test_a_fight_chosen_twice_at_once_starts_once(self) -> None:
        """Regression for #5780. The fight pauses the run and leaves it on its beat, so the
        second choice found nothing changed and started another fight."""
        seed_scaling_defaults()
        SceneFactory(room=self.weir.who("room"), is_active=True)
        wade = MissionOption.objects.get(pk=self.weir.pks["wade"])
        wade.option_kind = OptionKind.ENCOUNTER
        wade.encounter_risk_level = RiskLevel.MODERATE
        wade.save()
        run = self.weir.start()

        def choose() -> Any:
            return self.weir.post("ysmay", run, "resolve", option_id=self.weir.pks["wade"])

        answers = self.together(
            "world.missions.services.play.activate_stakes_for_party", choose, choose
        )
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 400])
        self.assertEqual(CombatEncounter.objects.count(), 1)
        self.assertTrue(MissionInstance.objects.get(pk=run.pk).is_paused)

    @tag("postgres", "regression")
    def test_an_act_elsewhere_done_twice_at_once_counts_once(self) -> None:
        """Regression for #5780. Each of two casts resolved the beat, and it paid twice."""
        wade = MissionOption.objects.get(pk=self.weir.pks["wade"])
        wade.option_kind = OptionKind.EXTERNAL_ACT
        wade.required_act = ExternalAct.TECHNIQUE_CAST
        wade.save()
        run = self.weir.start()

        def cast() -> None:
            notify_external_act(self.weir.who("ysmay").sheet_data, ExternalAct.TECHNIQUE_CAST)

        self.together("world.missions.services.external_acts.activate_stakes_for_party", cast, cast)
        self.weir.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.weir.purses(), [END_MONEY, 0, 0])

    @tag("postgres", "regression")
    def test_a_posting_taken_twice_at_once_is_given_once(self) -> None:
        """Regression for a double click on a notice board that gave the mission twice."""
        board = ObjectDBFactory(
            db_key="<a wet notice board>",
            db_typeclass_path="typeclasses.objects.Object",
            location=self.weir.who("room"),
        )
        template = MissionTemplate.objects.get(pk=self.weir.pks["template"])
        template.visibility = "open"
        template.cooldown = timedelta(hours=1)
        template.save()
        giver = MissionGiverFactory(name="<Weir Board>", giver_kind=GiverKind.BOARD, target=board)
        giver.templates.add(template)

        def take() -> Any:
            return self.weir.api(self.weir.account_of(self.weir.who("ysmay"))).post(
                f"/api/missions/boards/{board.pk}/take/",
                {"template_id": template.pk},
                format="json",
            )

        answers = self.together("world.missions.services.run.staff_assign_mission", take, take)
        self.assertEqual(sorted(answer.status_code for answer in answers), [201, 400])
        (refused,) = [answer for answer in answers if answer.status_code == 400]
        self.assertEqual(
            refused.json(),
            ["You took a posting from this board recently. Come back in 1 hour."],
        )
        self.assertEqual(MissionInstance.objects.count(), 1)

    @tag("postgres", "regression")
    def test_help_sent_twice_at_once_counts_once(self) -> None:
        """Regression for a double click on help that rolled twice and eased the beat twice."""
        run = self.weir.start("hobb")
        rope = MissionNodeSupportOption.objects.get(node_id=self.weir.pks["weir"])

        def helps() -> Any:
            with self.weir.rolled():
                return self.weir.post("hobb", run, "support", source_kind="gem", source_id=rope.pk)

        answers = self.together("world.missions.services.support._support_roll", helps, helps)
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 400])
        self.assertEqual(MissionSupportDeclaration.objects.count(), 1)

    @tag("postgres", "regression")
    def test_an_invitation_accepted_twice_at_once_is_answered(self) -> None:
        """Regression for a double click on Accept that got a server error."""
        run = self.weir.start()
        ysmay, hobb = (self.weir.who(name) for name in ("ysmay", "hobb"))
        invite = invite_to_mission(
            run, ysmay.sheet_data.primary_persona, hobb.sheet_data.primary_persona
        )

        def accept() -> Any:
            return self.weir.api(self.weir.account_of(hobb)).post(
                "/api/missions/journal/respond/",
                {"invite_id": invite.pk, "response": "accept"},
                format="json",
            )

        answers = self.together("world.missions.services.run.share_mission", accept, accept)
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 400])
        (refused,) = [answer for answer in answers if answer.status_code == 400]
        self.assertEqual(refused.json(), ["You have already responded to that invitation."])
        self.assertEqual(run.participants.count(), 2)

    @tag("postgres", "regression")
    def test_a_pick_sent_as_the_group_is_moved_on_is_refused(self) -> None:
        """Regression for a pick that was written for a beat the group had just left."""
        ferry = MissionOption.objects.get(pk=self.weir.pks["ferry"])
        ferry.option_kind = OptionKind.EXTERNAL_ACT
        ferry.required_act = ExternalAct.TECHNIQUE_CAST
        ferry.save()
        run = self.weir.start("hobb", beat=BeatFactory())

        def acts_elsewhere() -> None:
            notify_external_act(self.weir.who("ysmay").sheet_data, ExternalAct.TECHNIQUE_CAST)

        def picks() -> Any:
            time.sleep(0.5)  # the act is on its way first
            return self.weir.post("hobb", run, "group-pick", option_id=self.weir.pks["wade"])

        _, answer = self.together(
            "world.missions.services.beat.activate_stakes_for_instance",
            acts_elsewhere,
            picks,
            one_by_one=True,
        )
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertEqual(MissionGroupBallot.objects.filter(instance=run).count(), 0)

    @tag("postgres", "regression")
    def test_the_last_vote_sent_twice_at_once_is_answered(self) -> None:
        """Regression for a double click on the last vote that got a server error."""
        run = self.weir.start("hobb", beat=BeatFactory())
        for name in ("ysmay", "hobb"):
            self.weir.pick(name, run, "wade")
        self.weir.vote("ysmay", run, "wade")

        def votes() -> Any:
            return self.weir.post("hobb", run, "group-vote", option_id=self.weir.pks["wade"])

        answers = self.together(
            "world.missions.services.beat.activate_stakes_for_instance",
            votes,
            votes,
            one_by_one=True,
        )
        for answer in answers:
            self.assertIn(answer.status_code, (200, 400), answer.content)
        self.weir.did("ysmay", run, "report", style="accurate")
        self.assertEqual(self.weir.purses(), [END_MONEY, END_MONEY, 0])

    @tag("postgres", "regression")
    def test_help_sent_as_the_vote_opens_keeps_the_pick(self) -> None:
        """Regression for help that removed a pick the others could already vote for."""
        run = self.weir.start("hobb", beat=BeatFactory())
        self.weir.pick("hobb", run, "ferry")
        rope = MissionNodeSupportOption.objects.get(node_id=self.weir.pks["weir"])

        def picks() -> Any:
            return self.weir.post("ysmay", run, "group-pick", option_id=self.weir.pks["wade"])

        def helps() -> Any:
            time.sleep(0.5)  # her pick, which opens the vote, is on its way first
            with self.weir.rolled():
                return self.weir.post("hobb", run, "support", source_kind="gem", source_id=rope.pk)

        answers = self.together(
            "world.missions.services.beat.activate_stakes_for_instance",
            picks,
            helps,
            one_by_one=True,
        )
        self.assertEqual([answer.status_code for answer in answers], [200, 200])
        hobb = self.weir.who("hobb").sheet_data
        ballots = MissionGroupBallot.objects.filter(instance=run, participant__character=hobb)
        self.assertEqual(ballots.count(), 1)

    @tag("postgres", "regression")
    def test_help_sent_as_a_fight_starts_is_refused(self) -> None:
        """Regression for help that rolled for a beat which a fight had just taken."""
        seed_scaling_defaults()
        SceneFactory(room=self.weir.who("room"), is_active=True)
        wade = MissionOption.objects.get(pk=self.weir.pks["wade"])
        wade.option_kind = OptionKind.ENCOUNTER
        wade.encounter_risk_level = RiskLevel.MODERATE
        wade.save()
        run = self.weir.start("hobb")
        self.weir.pick("ysmay", run, "wade")
        rope = MissionNodeSupportOption.objects.get(node_id=self.weir.pks["weir"])
        seam = "world.missions.services.play._answering"
        module, _, name = seam.rpartition(".")
        real = getattr(import_module(module), name)

        def run_out_the_window() -> None:
            try:
                MissionGroupBallot.objects.filter(instance=run).update_with_reason(
                    reason="the window ran out", created_at=timezone.now() - timedelta(hours=1)
                )
                self.weir.card("ysmay", run)
            finally:
                connection.close()

        ran_out = threading.Event()

        def held(*args: Any) -> Any:
            # His help is on its way. The window runs out and the group's fight begins.
            if not ran_out.is_set():
                ran_out.set()
                with ThreadPoolExecutor(1) as pool:
                    pool.submit(run_out_the_window).result(timeout=60)
            return real(*args)

        with patch(seam, held), self.weir.rolled():
            answer = self.weir.post("hobb", run, "support", source_kind="gem", source_id=rope.pk)
        self.assertEqual(
            (answer.status_code, answer.json()),
            (400, ["A fight is in progress; the scenario continues when it ends."]),
        )
        self.assertEqual(MissionSupportDeclaration.objects.count(), 0)
        self.assertEqual(CombatEncounter.objects.count(), 1)
