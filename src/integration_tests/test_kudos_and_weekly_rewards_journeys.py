"""Journeys for the rewards other players give (kudos for a pose, kudos for being a good sport,
a nomination, a random scene) as they reach the player's browser and as she spends them there.

Ysmay, Hobb and Wren are in The Lantern. ``test_earning_your_keep_journeys`` types the same
commands on telnet; these journeys take the web's side, and the two things the telnet ones do
not reach: a second player's kudos and the weekly grant. The expected numbers and sentences
come from ``docs/systems/progression.md``, #1698 and #2161.
"""

from __future__ import annotations

from typing import Any

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from commands import pending_actions
from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.classes.factories import CharacterClassFactory
from world.events.constants import EventStatus
from world.events.factories import EventFactory, EventHostFactory
from world.game_clock.tasks import weekly_rollover_task
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.progression.constants import NominationTargetType
from world.progression.factories import (
    ExperiencePointsDataFactory,
    KudosClaimCategoryFactory,
    RandomSceneTargetFactory,
)
from world.progression.models import (
    CharacterXPTransaction,
    ClassLevelUnlock,
    ClassXPCost,
    KudosPointsData,
    Nomination,
    RandomSceneTarget,
    XPCostChart,
    XPCostEntry,
    XPTransaction,
)
from world.progression.selectors import character_xp_ledger
from world.progression.services.scene_rewards import on_scene_finished
from world.scenes.constants import ReactionWindowKind
from world.scenes.models import Interaction, SceneParticipation
from world.scenes.reaction_models import ReactionWindow
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import ensure_social_action_templates
from world.traits.factories import CheckSystemSetupFactory

DASHBOARD = "/api/progression/account/"
CLAIM = "/api/progression/claim-kudos/"
NOMINATIONS = "/api/progression/nominations/"
RANDOM_SCENES = "/api/progression/random-scenes/"


class _TheLanternAtSupper(JourneyCase):
    """Ysmay, Hobb and Wren in The Lantern, in a game week that has begun."""

    room_pk: int
    ysmay_pk: int
    hobb_pk: int
    wren_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        get_current_game_week()
        room = cls.make_room("The Lantern")
        cls.room_pk = room.pk
        cls.ysmay_pk = cls.make_player("Ysmay", room=room).pk
        cls.hobb_pk = cls.make_player("Hobb", room=room).pk
        cls.wren_pk = cls.make_player("Wren", room=room).pk
        flush_cache()

    @property
    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    def web_of(self, character: ObjectDB):
        """The browser of the player of ``character``."""
        return self.api(self.account_of(character))

    def pose_of(self, character: ObjectDB) -> Interaction:
        """The last pose ``character`` wrote."""
        return Interaction.objects.filter(persona=character.sheet_data.primary_persona).latest("pk")

    def refused(self, response: Any, sentence: str) -> None:
        """The web answered 400 and the player reads ``sentence``."""
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], sentence)


class KudosForAPose(_TheLanternAtSupper):
    """Hobb and Wren acclaim Ysmay's pose, and she turns the kudos into XP in her browser."""

    def setUp(self) -> None:
        super().setUp()
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.ysmay, "pose sings the last verse alone.")

    def test_each_player_opens_the_one_moment_and_her_browser_hears_of_each(self) -> None:
        browser = self.connect_session(self.account_of(self.ysmay))
        for character in (self.hobb, self.wren):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertIn("Reaction recorded.", self.telnet(character, "react kudos Ysmay"))

        # One moment on the pose, and one kudos from each of them.
        moments = ReactionWindow.objects.filter(kind=ReactionWindowKind.KUDOS)
        self.assertEqual(
            list(moments.values_list("interaction_id", flat=True)), [self.pose_of(self.ysmay).pk]
        )
        self.assertIn("Kudos available: 2", self.telnet(self.ysmay, "kudos"))
        # ``Account.msg`` writes to each session's ``data_out``, one keyword to a frame.
        sent = [call.kwargs for call in browser.data_out.call_args_list]
        frames = [kwargs["kudos_received"][1] for kwargs in sent if "kudos_received" in kwargs]
        self.assertEqual(
            [(frame["amount"], frame["source_category"]) for frame in frames],
            [(1, "Pose Kudos"), (1, "Pose Kudos")],
        )

    def test_everyone_who_reads_the_pose_sees_whose_kudos_it_has(self) -> None:
        """A reaction window is public by design (``world/progression/reaction_kinds.py``)."""
        self.telnet(self.hobb, "react kudos Ysmay")
        url = f"/api/interactions/{self.pose_of(self.ysmay).pk}/"
        for reader in (self.ysmay, self.wren):
            shown = self.web_of(reader).get(url)
            self.assertEqual(shown.status_code, 200, shown.content)
            (moment,) = [
                window
                for window in shown.json()["reaction_windows"]
                if window["kind"] == ReactionWindowKind.KUDOS
            ]
            self.assertEqual(
                [(row["persona_name"], row["choice"]) for row in moment["reactions"]],
                [("Hobb", "kudos")],
            )

    def test_a_pose_nobody_plays_is_refused_and_nothing_opens(self) -> None:
        tam = CharacterFactory(db_key="Tam", location=self.room)
        CharacterSheetFactory(character=tam)
        self.telnet(tam, "pose polishes a cup.")

        self.assertIn(
            "There is no player behind that pose to acclaim.",
            self.telnet(self.hobb, "react kudos Tam"),
        )

        self.assertFalse(ReactionWindow.objects.filter(kind=ReactionWindowKind.KUDOS).exists())
        self.assertFalse(KudosPointsData.objects.exists())

    def test_she_spends_them_on_xp_in_her_browser(self) -> None:
        for character in (self.hobb, self.wren):
            self.telnet(character, "react kudos Ysmay")
        fair = KudosClaimCategoryFactory(name="xp", kudos_cost=1, reward_amount=3)
        dear = KudosClaimCategoryFactory(name="dear_xp", kudos_cost=100, reward_amount=1)
        closed = KudosClaimCategoryFactory(name="closed_xp", kudos_cost=1, is_active=False)
        client = self.web_of(self.ysmay)

        shown = client.get(DASHBOARD).json()
        self.assertEqual(shown["kudos"]["current_available"], 2)
        self.assertEqual([row["amount"] for row in shown["kudos_transactions"]], [1, 1])
        self.assertCountEqual([row["id"] for row in shown["claim_categories"]], [fair.pk, dear.pk])

        def claim(category_id: int, amount: object):
            return client.post(
                CLAIM, {"claim_category_id": category_id, "amount": amount}, format="json"
            )

        self.refused(claim(fair.pk, 3), "Insufficient kudos for this conversion.")
        self.refused(claim(dear.pk, 2), "Invalid amount for this conversion rate.")
        self.refused(claim(closed.pk, 1), "Invalid or inactive claim category.")
        self.refused(claim(99999, 1), "Invalid or inactive claim category.")
        self.refused(claim(fair.pk, "all"), "amount must be an integer.")
        self.refused(
            client.post(CLAIM, {"amount": 1}, format="json"),
            "claim_category_id and amount are required.",
        )
        self.assertEqual(client.get(DASHBOARD).json()["kudos"]["current_available"], 2)

        paid = claim(fair.pk, 1)
        self.assertEqual(paid.status_code, 200, paid.content)
        shown = paid.json()
        self.assertEqual(shown["kudos"]["current_available"], 1)
        self.assertEqual(shown["xp"]["current_available"], 3)
        self.assertEqual(
            [
                (row["amount"], row["reason_display"], row["description"])
                for row in shown["xp_transactions"]
            ],
            [(3, "Kudos Claim", "Converted 1 kudos to 3 XP")],
        )
        self.assertIn(
            (-1, "Claimed 1 kudos for XP"),
            [(row["amount"], row["description"]) for row in shown["kudos_transactions"]],
        )


class KudosForBeingAGoodSport(_TheLanternAtSupper):
    """Hobb menaces Ysmay, she lets him, and the week's grant thanks her (#1698)."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        for name in ("Intimidation", "Composure"):
            CheckTypeFactory(name=name)
        ensure_social_action_templates()
        seed_social_consent_categories()
        self.seed_social_engagement()
        pending_actions._LAST_ACTED.clear()
        self.telnet(self.hobb, "scene start")

    def test_an_accepted_menace_is_worth_a_kudos_when_the_week_turns(self) -> None:
        self.assertIn("Awaiting their response", self.telnet(self.hobb, "intimidate Ysmay"))
        self.assertIn("You accept the action against you.", self.telnet(self.ysmay, "accept"))
        # The grant is the week's, and she is not told that one is coming.
        self.assertNotIn("kudos", self.said(self.ysmay).lower())
        self.assertIn("Kudos available: 0", self.telnet(self.ysmay, "kudos"))

        weekly_rollover_task()

        # The first point of a week is certain, so one act is one kudos whatever is rolled.
        self.assertIn("Kudos available: 1", self.telnet(self.ysmay, "kudos"))
        self.assertIn("Kudos available: 0", self.telnet(self.hobb, "kudos"))


class NominatingFromTheWeb(_TheLanternAtSupper):
    """Ysmay nominates Hobb from the button beside his pose."""

    def test_she_nominates_reads_her_list_and_takes_it_back(self) -> None:
        self.telnet(self.hobb, "scene start")
        self.telnet(self.hobb, "pose grins at the fire.")
        self.telnet(self.ysmay, "pose grins back.")
        client = self.web_of(self.ysmay)

        def cite(pose: Interaction):
            return client.post(
                NOMINATIONS,
                {"target_type": NominationTargetType.INTERACTION, "target_id": pose.pk},
                format="json",
            )

        made = cite(self.pose_of(self.hobb))
        self.assertEqual(made.status_code, 201, made.content)
        self.assertEqual(
            (made.json()["nominee_name"], made.json()["target_type"]), ("Hobb", "interaction")
        )
        self.assertEqual(
            [(row["id"], row["nominee_name"]) for row in client.get(NOMINATIONS).json()],
            [(made.json()["id"], "Hobb")],
        )
        self.refused(cite(self.pose_of(self.hobb)), "You already nominated this piece this week.")
        self.refused(cite(self.pose_of(self.ysmay)), "You cannot nominate your own characters.")
        self.assertNotTold(self.hobb, "ominat")

        withdrawn = client.delete(f"{NOMINATIONS}{made.json()['id']}/")
        self.assertEqual(withdrawn.status_code, 204, withdrawn.content)
        self.assertEqual(client.get(NOMINATIONS).json(), [])
        self.assertFalse(Nomination.objects.exists())


class ARandomSceneFromTheWeb(_TheLanternAtSupper):
    """Ysmay's week names Hobb; she meets him, claims it in her browser and swaps another."""

    def setUp(self) -> None:
        super().setUp()
        self.hobbs = self.target(self.hobb, slot_number=1, first_time=True)

    def target(self, other: ObjectDB, **fields: Any) -> RandomSceneTarget:
        """A row of Ysmay's list this week that names ``other``."""
        return RandomSceneTargetFactory(
            account=self.account_of(self.ysmay),
            target_persona=other.sheet_data.primary_persona,
            **fields,
        )

    def ask(self, target_pk: int, what: str) -> Any:
        """Ysmay presses Claim or Reroll on a row."""
        return self.web_of(self.ysmay).post(f"{RANDOM_SCENES}{target_pk}/{what}/")

    def test_her_list_holds_this_weeks_names_and_not_last_weeks(self) -> None:
        client = self.web_of(self.ysmay)
        fields = ("slot_number", "target_persona_name", "first_time", "claimed", "rerolled")
        self.assertEqual(
            [tuple(row[field] for field in fields) for row in client.get(RANDOM_SCENES).json()],
            [(1, "Hobb", True, False, False)],
        )

        # Last week's names leave her list with the week, and the new week's take their place.
        advance_game_week()
        self.assertEqual(client.get(RANDOM_SCENES).json(), [])
        self.target(self.wren, slot_number=1)
        names = [row["target_persona_name"] for row in client.get(RANDOM_SCENES).json()]
        self.assertEqual(names, ["Wren"])

    def test_she_claims_a_name_once_she_has_met_them_and_only_once(self) -> None:
        self.refused(
            self.ask(self.hobbs.pk, "claim"), "You have no recorded roleplay with that character."
        )
        self.refused(self.ask(99999, "claim"), "'99999' not found.")
        self.assertFalse(XPTransaction.objects.exists())

        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose nods.")
        self.telnet(self.ysmay, "pose nods back.")
        claimed = self.ask(self.hobbs.pk, "claim")

        self.assertEqual(claimed.status_code, 200, claimed.content)
        shown = claimed.json()
        self.assertEqual((shown["claimed"], shown["first_time"]), (True, True))
        self.assertIsNotNone(shown["claimed_at"])
        # Five for each of them, and ten more for her because they had never met.
        paid = [(self.account_of(self.ysmay).pk, 15), (self.account_of(self.hobb).pk, 5)]
        self.assertCountEqual(XPTransaction.objects.values_list("account_id", "amount"), paid)

        self.refused(
            self.ask(self.hobbs.pk, "claim"), "This random scene target is already claimed."
        )
        self.assertCountEqual(XPTransaction.objects.values_list("account_id", "amount"), paid)

    def test_she_swaps_one_name_a_week(self) -> None:
        # Hobb and Wren are on her list, so the reroll finds the one player left, Bram.
        self.make_player("Bram", room=self.room)
        wrens = self.target(self.wren, slot_number=2)
        moved = self.ask(wrens.pk, "reroll")
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(
            (moved.json()["slot_number"], moved.json()["target_persona_name"]), (2, "Bram")
        )
        self.assertTrue(moved.json()["rerolled"])

        # Wren and a newcomer could be drawn, and the week's one reroll is used.
        self.make_player("Marrow", room=self.room)
        self.refused(self.ask(self.hobbs.pk, "reroll"), "Already used reroll this week.")
        self.assertEqual(self.ask(99999, "reroll").status_code, 404)


class ALevelBoughtWithXP(_TheLanternAtSupper):
    """What Ysmay spends on a level is on her own tally, which a lost character's kudos are
    sized on (#3748)."""

    def test_the_purchase_is_on_the_characters_own_ledger(self) -> None:
        warrior = CharacterClassFactory(name="Warrior")
        unlock = ClassLevelUnlock.objects.create(character_class=warrior, target_level=2)
        chart = XPCostChart.objects.create(name="Standard")
        XPCostEntry.objects.create(chart=chart, level=2, xp_cost=100)
        ClassXPCost.objects.create(character_class=warrior, cost_chart=chart)
        account = self.account_of(self.ysmay)
        ExperiencePointsDataFactory(account=account, total_earned=150, total_spent=0)

        self.assertIn(
            "Successfully unlocked Warrior Level 2",
            self.telnet(self.ysmay, f"progression unlock class {unlock.pk}"),
        )

        sheet = self.ysmay.sheet_data
        self.assertIn("XP available: 50", self.telnet(self.ysmay, "progression"))
        self.assertEqual(character_xp_ledger(sheet).spent, 100)
        self.assertEqual(
            list(XPTransaction.objects.values_list("account_id", "character_id", "amount")),
            [(account.pk, sheet.pk, -100)],
        )
        self.assertEqual(
            list(CharacterXPTransaction.objects.values_list("character_id", "amount")),
            [(sheet.pk, -100)],
        )


class TheMomentsCloseWithTheScene(_TheLanternAtSupper):
    """A scene that ends settles the reactions still open in it, and so does an event's."""

    def open_moments(self) -> int:
        return ReactionWindow.objects.filter(settled_at__isnull=True).count()

    def test_finishing_a_scene_closes_its_open_moments(self) -> None:
        self.telnet(self.hobb, "scene start")
        self.telnet(self.hobb, "pose bows low.")
        self.assertIn("#entrance bows low.", self.telnet(self.ysmay, "react"))

        self.assertIn("The scene comes to a close.", self.telnet(self.hobb, "scene finish"))

        self.assertEqual(self.open_moments(), 0)
        self.assertNotIn("bows low.", self.telnet(self.ysmay, "react"))

    def test_a_scene_nobody_joined_still_closes_its_moments(self) -> None:
        self.telnet(self.hobb, "scene start")
        self.telnet(self.hobb, "pose bows low.")
        scene = self.pose_of(self.hobb).scene
        SceneParticipation.objects.filter(scene=scene).delete()
        self.assertEqual(self.open_moments(), 1)

        on_scene_finished(scene)

        self.assertEqual(self.open_moments(), 0)

    def test_completing_an_event_closes_its_scenes_moments(self) -> None:
        profile = RoomProfileFactory(objectdb=self.room)
        gala = EventFactory(name="Gala", location=profile, status=EventStatus.SCHEDULED)
        EventHostFactory(event=gala, persona=self.hobb.sheet_data.primary_persona, is_primary=True)
        self.telnet(self.hobb, f"event start {gala.pk}")
        self.telnet(self.hobb, "pose bows low.")
        self.assertIn("#entrance bows low.", self.telnet(self.ysmay, "react"))

        self.assertIn("'Gala' is complete.", self.telnet(self.hobb, f"event complete {gala.pk}"))

        self.assertEqual(self.open_moments(), 0)
        self.assertNotIn("bows low.", self.telnet(self.ysmay, "react"))
