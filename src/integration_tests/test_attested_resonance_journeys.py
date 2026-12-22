"""Journeys for attested resonance (#5327): an act is marked, a witness proposes, a GM undoes.

A character gains resonance outside an authored choice only when her player marks an act her
character took, when another player's endorsement is accepted by the poser, or when a GM tags
her pose. Every sentence asserted here is a literal taken from the approved design or the spec,
never imported from the code that writes it. Two standing exceptions to the design's sample
text: a GM or staff member is never named by account name ("The scene's GM", "Staff", "A GM"),
and a character whose pronouns are not in hand is "they".

Daven, Hale, Ilsa, Marek (the scene's GM), Wren and Brannoc stand in The Lantern, in one live
scene. Staff set the numbers, which are examples:

* A Success is worth 10 when its act is marked, at the full share of the lowest strength.
* Cruelty is Abyssal ("gloat", gain fatigue 6), Mercy Celestial ("inspire", 5), Fury and Grief
  Primal ("blaze", 4). Abyssal tires the character the gain was taken from, the others tire the
  character who gains, and nobody pays when the target is a game-run opponent with no sheet.
* A fatigue pool holds 100 on a character given composure or stamina of 100. A payer with
  room r (capacity minus current minus 1) pays min(cost, r), and the gain shrinks to
  amount x r // cost, which is 10 x 3 // 6 = 5 at a room of 3 and 0 at a room of 0.
* The weekly table pays 100 percent from 0 gained and 50 percent from 10 gained, so a second
  mark in a week pays 10 x 50 // 100 = 5.

The acts are written the way a roll writes them (``award_scene_act``), except where a pool
other than social is needed, which is built directly.
"""

from __future__ import annotations

import html
import json
from unittest.mock import MagicMock, patch
import uuid

from django.core.exceptions import ValidationError
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from actions.models import ActionEnhancement
from actions.models.effect_configs import RemoveConditionOnCheckConfig
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_earning_kindled_deeds_journeys import _Gate
from world.character_sheets.factories import MoodOptionFactory
from world.character_sheets.models import MoodOption
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.constants import (
    BreakFreeMode,
    BreakFreeOutcome,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
    StackBehavior,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, get_active_conditions
from world.consent.factories import SocialConsentCategoryFactory
from world.covenants.perks.constants import Situation
from world.fatigue.services import get_fatigue_capacity, get_or_create_fatigue_pool
from world.fatigue.tests import setup_stat
from world.gm.constants import GMLevel, GMPromptStatus
from world.gm.factories import GMProfileFactory, GMPromptFactory
from world.journals.models import JournalEntry
from world.magic.constants import GainSource
from world.magic.factories import (
    AffinityFactory,
    CharacterResonanceFactory,
    DramaticMomentTypeFactory,
    KindledDeedAwardFactory,
    KindledStrengthTierFactory,
    KindlingConfigFactory,
    KindlingSituationFactory,
    PoseResonanceReachFactory,
    RecordedActFactory,
    ResonanceFactory,
    RestoreToSenseActionTemplateFactory,
    WeeklyMarkReturnFactory,
    ensure_canonical_affinities,
    ensure_conversion_pairs,
    kindle_resonance,
)
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    CharacterResonance,
    KindlingSituation,
    MoodDeclaration,
    PoseEndorsement,
    RecordedAct,
    ResonanceGrant,
    SceneEntryEndorsement,
)
from world.magic.models.dramatic_moment import DramaticMomentTag
from world.magic.services.gain import get_resonance_gain_config, settle_weekly_pot
from world.magic.services.kindling import award_scene_act
from world.magic.services.moods import mood_words
from world.mechanics.factories import PropertyFactory
from world.narrative.models import NarrativeMessageDelivery
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory
from world.scenes.constants import (
    InteractionMode,
    InteractionVisibility,
    PoseKind,
    ScenePrivacyMode,
)
from world.scenes.factories import (
    InteractionFactory,
    PersonaDiscoveryFactory,
    SceneFactory,
    SceneGMParticipationFactory,
    SceneOwnerParticipationFactory,
    SceneParticipationFactory,
)
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.scene_admin_services import finish_scene_full
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import ResultChart, TraitCategory
from world.traits.services import ensure_canonical_check_outcome

SUBMIT_POSE = "/api/interactions/submit-pose/"
JOURNAL_ENTRIES = "/api/journals/entries/"
POSE_ENDORSEMENTS = "/api/magic/pose-endorsements/"
RECORDED_ACTS = "/api/magic/recorded-acts/"
KINDLED = "/api/magic/kindled-resonances/"
GRANTS = "/api/magic/resonance-grants/"
ONE_PLAYER_TIRED = "Daven marked Cruelty on what they did to you. You are wearier."
PICK_ON_THE_BELL = "sets the cracked bell back on its hook and does not look at the empty pew."


class _Seams(JourneyCase):
    """The seams a player reaches the game by, which the two scenarios below both read.

    Not a scenario: each base builds its own world, and this holds only what they share.
    """

    def telnet(self, character, line: str) -> str:
        """A typed line, with the lines the game sends once it commits sent too."""
        with self.captureOnCommitCallbacks(execute=True):
            return super().telnet(character, line)

    def rest(self, character):
        """A REST client signed in as ``character``'s player (Django owns the name ``client``)."""
        return self.api(self.account_of(character))

    def frames(self, character, name: str) -> list[dict]:
        """The payload of each ``name`` frame the game sent ``character``'s browser."""
        return [
            kwargs[name][1] for _args, kwargs in self.mailbox(character).calls if name in kwargs
        ]

    def kindled(self, character) -> dict[str, dict]:
        """The kindled panel as ``character``'s own player reads it, by resonance name, only
        for the resonances that are kindled."""
        response = self.rest(character).get(KINDLED, {"character_sheet": character.sheet_data.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return {row["name"]: row for row in response.json()["results"] if row["kindled"]}


class _Attested(_Seams):
    """The Lantern, its live scene, six players and the numbers above."""

    def setUp(self) -> None:
        super().setUp()
        Affinity.objects.clear_cache()
        AffinityInteraction.objects.clear_cache()
        self.celestial, self.primal, self.abyssal = ensure_conversion_pairs()
        for affinity, verb, cost in (
            (self.abyssal, "gloat", 6),
            (self.celestial, "inspire", 5),
            (self.primal, "blaze", 4),
        ):
            affinity.claim_verb = verb
            affinity.gain_fatigue = cost
            affinity.save()
        Affinity.objects.clear_cache()
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)
        self.mercy = ResonanceFactory(name="Mercy", affinity=self.celestial)
        self.fury = ResonanceFactory(name="Fury", affinity=self.primal)
        self.grief = ResonanceFactory(name="Grief", affinity=self.primal)
        self.success = ensure_canonical_check_outcome("Success")
        KindledDeedAwardFactory(outcome_tier=self.success, amount=10)
        self.faint = KindledStrengthTierFactory(rank=1, name="Faint", earn_percent=100)

        self.room = self.make_room("The Lantern")
        self.scene = SceneFactory(room=self.room, name="Supper at the Lantern")
        invalidate_active_scene_cache(self.room)
        self.daven = self.make_player("Daven", room=self.room)
        self.hale = self.make_player("Hale", room=self.room)
        self.ilsa = self.make_player("Ilsa", room=self.room)
        self.marek = self.make_player("Marek", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.brannoc = self.make_player("Brannoc", room=self.room)
        for player in (self.daven, self.hale, self.wren, self.brannoc):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        # Ilsa is a co-owner of the scene and not its GM; Marek is its GM.
        SceneOwnerParticipationFactory(scene=self.scene, account=self.account_of(self.ilsa))
        SceneGMParticipationFactory(scene=self.scene, account=self.account_of(self.marek))
        GMProfileFactory(account=self.account_of(self.marek), level=GMLevel.GM)
        for player in (
            self.daven,
            self.hale,
            self.ilsa,
            self.marek,
            self.wren,
            self.brannoc,
        ):
            self.watch(player)
            self.connect_telnet(player)

    # -- building ---------------------------------------------------------------

    def notices(self, character) -> str:
        """Every private line the game sent ``character``'s player as a narrative message,
        oldest first, read from the delivery rows so an offline player's lines count too."""
        return "\n".join(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=character.sheet_data)
            .order_by("pk")
            .values_list("message__body", flat=True)
        )

    def take_act(self, actor, target, what: str) -> RecordedAct:
        """``actor`` takes an act the way a roll records it: a scene action, a Success, aimed at
        ``target`` (a played character) or at a game-run opponent (None). Returns the act."""
        award_scene_act(
            actor.sheet_data,
            target.sheet_data if target is not None else None,
            None,
            self.success,
            action_name=what,
        )
        return RecordedAct.objects.filter(character_sheet=actor.sheet_data).latest("pk")

    def give_capacity(self, character, category: str = ActionCategory.SOCIAL) -> int:
        """Make ``character``'s ``category`` pool hold 100 and return what it holds."""
        stat = "composure" if category == ActionCategory.SOCIAL else "stamina"
        trait_category = (
            TraitCategory.SOCIAL if category == ActionCategory.SOCIAL else TraitCategory.PHYSICAL
        )
        setup_stat(character, stat, 100, trait_category)
        return get_fatigue_capacity(character.sheet_data, category)

    def fatigue_of(self, character, category: str = ActionCategory.SOCIAL) -> int:
        return get_or_create_fatigue_pool(character.sheet_data).get_current(category)

    def leave_room_for(self, character, room: int) -> None:
        """Wear ``character``'s social pool until only ``room`` more can be added to it."""
        capacity = self.give_capacity(character)
        pool = get_or_create_fatigue_pool(character.sheet_data)
        pool.set_current(ActionCategory.SOCIAL, capacity - 1 - room)
        pool.save()

    def balance(self, character, resonance) -> int:
        row = CharacterResonance.objects.filter(
            character_sheet=character.sheet_data, resonance=resonance
        ).first()
        return row.balance if row is not None else 0

    def mark_by_telnet(self, character, resonance: str, act: RecordedAct, text: str) -> str:
        return self.telnet(character, f"pose/reach {resonance}:{act.pk}={text}")

    def pose_row(self, viewer, pose_id: int) -> dict:
        """The pose as ``viewer``'s own feed read shows it."""
        response = self.rest(viewer).get(f"/api/interactions/{pose_id}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def web_pose(self, character, text: str, **extra) -> dict:
        with self.captureOnCommitCallbacks(execute=True):
            response = self.rest(character).post(
                SUBMIT_POSE,
                {
                    "persona_id": character.sheet_data.primary_persona.pk,
                    "scene_id": self.scene.pk,
                    "content": text,
                    "client_request_id": str(uuid.uuid4()),
                    **extra,
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        return response.json()


class ListingAndMarkingActsByTelnet(_Attested):
    """``acts`` lists what Daven did, and ``pose/reach <resonance>:<id>=<text>`` marks one."""

    def test_acts_lists_the_newest_first_with_what_a_situation_suggested_and_pays_nothing(
        self,
    ) -> None:
        self.assertIn("You have no acts to mark.", self.telnet(self.daven, "acts"))
        searched = self.take_act(self.daven, None, "Searched the cellar")
        # Cruelty is kindled by a feeling Daven carries, so it is suggested beside what he does
        # next; nothing is paid for it.
        kindle_resonance(self.daven.sheet_data, self.cruelty, self.faint)
        intimidated = self.take_act(self.daven, self.hale, "Intimidated")

        told = self.telnet(self.daven, "acts")

        self.assertIn("Unmarked acts:", told)
        newest = told.index(f"{intimidated.pk}. Intimidated Hale (")
        older = told.index(f"{searched.pk}. Searched the cellar (")
        self.assertLess(newest, older)
        self.assertIn("Cruelty: You carry ", told)
        self.assertIn("No resonance suggested.", told)
        self.assertIn("Mark one with: pose/reach", told)
        self.assertFalse(ResonanceGrant.objects.exists())

    def test_marking_an_act_pays_him_privately_and_tires_the_target_and_the_room_sees_a_pose(
        self,
    ) -> None:
        capacity = self.give_capacity(self.hale)
        act = self.take_act(self.daven, self.hale, "Intimidated")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "leans over Hale. He is smiling.")

        # What Daven reads: the affinity's verb and what grew, never a number of fatigue.
        self.assertIn("You gloat. Your Cruelty grows by 10.", told)
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        # Hale reads who marked what on him, and the target is the one who is wearier.
        self.assertIn(ONE_PLAYER_TIRED, self.notices(self.hale))
        self.assertEqual(self.fatigue_of(self.hale), 6)
        self.assertLess(self.fatigue_of(self.hale), capacity)
        # Ilsa reads the pose and none of it.
        self.assertTold(self.ilsa, "leans over Hale. He is smiling.")
        for private in ("gloat", "grows by", "wearier", "marked Cruelty"):
            self.assertNotTold(self.ilsa, private)
        # The marked act is off his list.
        self.assertNotIn("Intimidated Hale", self.telnet(self.daven, "acts"))

    def test_a_mark_in_an_ephemeral_scene_pays_nothing_and_says_so(self) -> None:
        road = self.make_room("The Road")
        # An ephemeral scene may only be held in a room that is not publicly listed (#1287).
        road.room_profile.is_public = False
        road.room_profile.save()
        SceneFactory(room=road, privacy_mode=ScenePrivacyMode.EPHEMERAL)
        invalidate_active_scene_cache(road)
        self.daven.move_to(road, quiet=True)
        act = self.take_act(self.daven, None, "Frightened the grave-wight")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "snarls at the grave-wight.")

        self.assertIn(
            "This scene is ephemeral and stores nothing, so a mark here pays nothing. Mark the "
            "act later, in a pose in another scene or from a journal entry.",
            told,
        )
        self.assertEqual(self.balance(self.daven, self.cruelty), 0)
        self.assertIn("Frightened the grave-wight", self.telnet(self.daven, "acts"))

    def test_a_lent_characters_acts_are_read_by_the_borrower_and_not_by_the_holder(self) -> None:
        act = self.take_act(self.daven, None, "Frightened the grave-wight")
        holder, borrower = self.account_of(self.daven), AccountFactory()
        NPCLoanFactory(
            roster_entry=self.daven.sheet_data.roster_entry,
            borrower=borrower,
            offered_by=holder,
            status=NPCLoanStatus.ACTIVE,
        )
        url = f"{RECORDED_ACTS}?character_sheet={self.daven.sheet_data.pk}"

        borrowed = self.api(borrower).get(url)
        held = self.api(holder).get(url)

        self.assertEqual([row["id"] for row in borrowed.json()["results"]], [act.pk])
        self.assertEqual(held.json()["results"], [])

    def test_the_recorded_acts_list_shows_the_player_her_own_acts_with_suggestions_only(
        self,
    ) -> None:
        kindle_resonance(self.daven.sheet_data, self.cruelty, self.faint)
        act = self.take_act(self.daven, self.hale, "Intimidated")
        url = f"{RECORDED_ACTS}?character_sheet={self.daven.sheet_data.pk}"

        mine = self.rest(self.daven).get(url)
        theirs = self.rest(self.ilsa).get(url)

        self.assertEqual(mine.status_code, status.HTTP_200_OK, mine.content)
        (row,) = mine.json()["results"]
        self.assertEqual((row["id"], row["label"]), (act.pk, "Intimidated Hale"))
        self.assertEqual([s["resonance_name"] for s in row["suggestions"]], ["Cruelty"])
        # No strength or amount leaves the server.
        self.assertEqual(set(row["suggestions"][0]), {"resonance_id", "resonance_name", "reason"})
        self.assertEqual(theirs.json()["results"], [])


class DavenIntimidatesHaleAndMarksTheAct(_Attested):
    """The whole story on the real seams: a real social action, the act it leaves, the mark.

    Daven types ``intimidate Hale``, Hale accepts, the roll lands on a Success, and the game
    writes the act down with Cruelty suggested (it is kindled by a feeling he carries). Daven
    reads it in ``acts``, marks it with ``pose/reach`` and reads what he gained, and Hale reads
    that he is wearier. Nothing is paid until the mark.
    """

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ActionTemplateFactory(
            name="Intimidate",
            category="social",
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="Intimidation"),
            consent_category=SocialConsentCategoryFactory(key="menace", name="Menace"),
        )
        kindle_resonance(self.daven.sheet_data, self.cruelty, self.faint)
        self.give_capacity(self.hale)

    def test_a_real_intimidation_leaves_an_act_that_a_mark_pays(self) -> None:
        asked = self.telnet(self.daven, "intimidate Hale")
        self.assertIn("You try to intimidate Hale. Awaiting their response", asked)
        with force_every_check_outcome(self.success):
            self.telnet(self.hale, "accept")

        # The roll wrote the act down and paid nothing, though Cruelty is kindled.
        act = RecordedAct.objects.get(character_sheet=self.daven.sheet_data)
        self.assertEqual(act.label, "Intimidate Hale")
        self.assertFalse(ResonanceGrant.objects.exists())
        listed = self.telnet(self.daven, "acts")
        self.assertIn(f"{act.pk}. Intimidate Hale (", listed)
        self.assertIn("Cruelty: You carry ", listed)

        told = self.mark_by_telnet(self.daven, "cruelty", act, "leans over Hale. He is smiling.")

        self.assertIn("You gloat. Your Cruelty grows by 10.", told)
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        self.assertIn(ONE_PLAYER_TIRED, self.notices(self.hale))
        self.assertNotIn("Intimidate Hale", self.telnet(self.daven, "acts"))


class MarkingByTheWebAndAJournalEntry(_Attested):
    """The same mark through a web pose and through a journal entry, and what each reads."""

    def test_a_web_pose_pays_the_same_mark_and_the_room_reads_a_chip_never_the_amount(
        self,
    ) -> None:
        self.give_capacity(self.hale)
        act = self.take_act(self.daven, self.hale, "Intimidated")

        posed = self.web_pose(
            self.daven,
            "leans over Hale until the lantern light shakes in his eyes.",
            reach_act_id=act.pk,
            reach_resonance_id=self.cruelty.pk,
        )

        self.assertEqual(posed["mark_line"], "You gloat. Your Cruelty grows by 10.")
        self.assertTrue(posed["mark_recorded"])
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        self.assertIn(ONE_PLAYER_TIRED, self.notices(self.hale))
        # The live frame is one frame for the whole room: it carries no mark and no waiting pick,
        # and each browser is told the pose changed so it refetches its own view.
        for watcher in (self.hale, self.ilsa, self.marek):
            (live,) = self.frames(watcher, "interaction")
            self.assertEqual((live["act_marks"], live["pending_picks"]), ([], []))
            self.assertIn(
                posed["id"],
                [f["interaction_id"] for f in self.frames(watcher, "interaction_changed")],
            )
        # Ilsa's refetch shows the chip: the resonance and the act, and no amount.
        chip = self.pose_row(self.ilsa, posed["id"])["act_marks"]
        self.assertEqual([(c["resonance_name"], c["undone"]) for c in chip], [("Cruelty", False)])
        self.assertEqual(chip[0]["act_label"], "Intimidated Hale")
        self.assertNotIn("amount", chip[0])
        self.assertFalse(chip[0]["can_undo"])

    def test_the_chip_names_the_target_as_each_reader_knows_them_and_a_mask_stays_a_mask(
        self,
    ) -> None:
        # Daven takes the act while Hale wears the Owl Mask, which Daven has not seen through.
        self.assertIn("You don a mask: 'Owl Mask'", self.telnet(self.hale, "persona mask Owl Mask"))
        act = self.take_act(self.daven, self.hale, "Intimidated")
        self.assertEqual(act.label, "Intimidated a person wearing an Owl Mask")
        # The mask is off by the time the pose is read: the act stays the mask's (#5403).
        own = self.hale.sheet_data.primary_persona
        self.web(self.hale, "set_active_persona", persona_id=own.pk)
        posed = self.web_pose(
            self.daven,
            "remembers the masked man.",
            reach_act_id=act.pk,
            reach_resonance_id=self.cruelty.pk,
        )

        daven_reads = self.pose_row(self.daven, posed["id"])["act_marks"][0]["act_label"]
        ilsa_reads = self.pose_row(self.ilsa, posed["id"])["act_marks"][0]["act_label"]

        # A reader who has not seen through the mask reads the mask as the game words a
        # stranger's view of one, never "Hale".
        self.assertEqual(daven_reads, "Intimidated a person wearing an Owl Mask")
        self.assertEqual(ilsa_reads, "Intimidated a person wearing an Owl Mask")
        self.assertNotIn("Hale", json.dumps(self.pose_row(self.ilsa, posed["id"]), default=str))
        # A reader who has seen through it, and staff, read the real name beside the mask.
        mask = Persona.objects.get(character_sheet=self.hale.sheet_data, name="Owl Mask")
        PersonaDiscoveryFactory(
            persona=mask,
            linked_to=self.hale.sheet_data.primary_persona,
            discovered_by=self.wren.sheet_data,
        )
        wren_reads = self.pose_row(self.wren, posed["id"])["act_marks"][0]["act_label"]
        staff = self.api(AccountFactory(is_staff=True))
        staff_reads = staff.get(f"/api/interactions/{posed['id']}/").json()["act_marks"][0]
        self.assertEqual(wren_reads, "Intimidated Owl Mask (Hale)")
        self.assertEqual(staff_reads["act_label"], "Intimidated Owl Mask (Hale)")

    def test_a_target_with_no_sheet_keeps_its_name_for_every_reader(self) -> None:
        act = self.take_act(self.daven, None, "Frightened the grave-wight")

        posed = self.web_pose(
            self.daven,
            "snarls at the grave-wight.",
            reach_act_id=act.pk,
            reach_resonance_id=self.cruelty.pk,
        )

        for reader in (self.daven, self.ilsa, self.marek):
            chip = self.pose_row(reader, posed["id"])["act_marks"][0]
            self.assertEqual(chip["act_label"], "Frightened the grave-wight", reader.key)

    def test_a_journal_entry_pays_the_same_mark_and_carries_the_tiredness_of_a_celestial(
        self,
    ) -> None:
        self.give_capacity(self.wren)
        act = self.take_act(self.wren, None, "Tended the stranger")

        response = self.rest(self.wren).post(
            JOURNAL_ENTRIES,
            {
                "title": "The stranger at the tollgate",
                "body": "I should have stopped sooner.",
                "is_public": False,
                "reach_act_id": act.pk,
                "reach_resonance_id": self.mercy.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(self.wren.pk),
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(
            response.json()["mark_line"],
            "You inspire. Your Mercy grows by 10, and you are wearier.",
        )
        self.assertTrue(response.json()["mark_recorded"])
        self.assertEqual(self.balance(self.wren, self.mercy), 10)
        self.assertEqual(self.fatigue_of(self.wren), 5)

    def test_a_journal_entry_whose_mark_is_refused_stays_posted_and_the_act_stays_listed(
        self,
    ) -> None:
        WeeklyMarkReturnFactory(gained_at_least=0, percent_paid=0)
        act = self.take_act(self.wren, None, "Tended the stranger")

        response = self.rest(self.wren).post(
            JOURNAL_ENTRIES,
            {
                "title": "Too late",
                "body": "Nothing is paid.",
                "is_public": False,
                "reach_act_id": act.pk,
                "reach_resonance_id": self.mercy.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(self.wren.pk),
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertTrue(JournalEntry.objects.filter(title="Too late").exists())
        self.assertIn("so this one would pay nothing", response.json()["mark_line"])
        self.assertFalse(response.json()["mark_recorded"])
        self.assertEqual(self.balance(self.wren, self.mercy), 0)
        self.assertIn("Tended the stranger", self.telnet(self.wren, "acts"))


class WhoPaysTheFatigueOfAGain(_Attested):
    """Abyssal tires the target, the others the gainer, and a game-run opponent no one."""

    def test_a_target_with_little_left_pays_part_and_both_are_told_why(self) -> None:
        self.leave_room_for(self.hale, 3)
        act = self.take_act(self.daven, self.hale, "Intimidated")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "leans over Hale.")

        self.assertIn(
            "You gloat. Your Cruelty grows by 5 instead of 10, because Hale had little left to "
            "give. Marks against Hale stay small until they have recovered.",
            told,
        )
        self.assertEqual(self.balance(self.daven, self.cruelty), 5)
        self.assertIn(
            f"{ONE_PLAYER_TIRED} You had little left to give, so it took only part.",
            self.notices(self.hale),
        )

    def test_a_target_with_nothing_left_refuses_the_gain_and_the_act_stays_on_the_list(
        self,
    ) -> None:
        self.leave_room_for(self.hale, 0)
        act = self.take_act(self.daven, self.hale, "Intimidated")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "leans over Hale again.")

        self.assertIn(
            "Hale is too worn to pay for this, so your Cruelty does not grow. The act stays on "
            "your list. Mark it again once Hale has recovered, or mark another act.",
            told,
        )
        self.assertEqual(self.balance(self.daven, self.cruelty), 0)
        # The pose still posted, Hale is not wearier and told nothing, and the act is listed.
        self.assertTold(self.ilsa, "leans over Hale again.")
        self.assertNotIn("marked Cruelty", self.notices(self.hale))
        self.assertIn("Intimidated Hale", self.telnet(self.daven, "acts"))

    def test_a_game_run_opponent_pays_in_full_and_tires_no_one(self) -> None:
        self.give_capacity(self.hale)
        self.give_capacity(self.daven)
        act = self.take_act(self.daven, None, "Frightened the grave-wight")

        told = self.mark_by_telnet(self.daven, "cruelty", act, "snarls at the grave-wight.")

        self.assertIn("You gloat. Your Cruelty grows by 10.", told)
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        self.assertEqual((self.fatigue_of(self.hale), self.fatigue_of(self.daven)), (0, 0))

    def test_a_primal_gain_tires_the_character_who_gains_in_the_pool_of_the_act(self) -> None:
        self.give_capacity(self.daven, ActionCategory.PHYSICAL)
        act = RecordedActFactory(
            character_sheet=self.daven.sheet_data,
            outcome=self.success,
            label="Struck the raider",
            fatigue_category=ActionCategory.PHYSICAL,
        )

        told = self.mark_by_telnet(self.daven, "fury", act, "drives a shoulder into the raider.")

        self.assertIn("You blaze. Your Fury grows by 10, and you are wearier.", told)
        self.assertEqual(self.fatigue_of(self.daven, ActionCategory.PHYSICAL), 4)
        self.assertEqual(self.fatigue_of(self.daven), 0)


class TheWeeklyTableOfMarks(_Attested):
    """Each further mark in a game week pays less, and a row that pays 0 refuses the mark."""

    def test_a_second_mark_in_the_week_pays_the_reduced_percent_and_says_so(self) -> None:
        WeeklyMarkReturnFactory(gained_at_least=0, percent_paid=100)
        WeeklyMarkReturnFactory(gained_at_least=10, percent_paid=50)
        first = self.take_act(self.daven, None, "Frightened the grave-wight")
        second = self.take_act(self.daven, None, "Frightened the child")

        self.assertIn(
            "You gloat. Your Cruelty grows by 10.",
            self.mark_by_telnet(self.daven, "cruelty", first, "snarls."),
        )
        told = self.mark_by_telnet(self.daven, "cruelty", second, "snarls again.")

        self.assertIn(
            "You gloat. Your Cruelty grows by 5. This is your second mark this week, so it paid "
            "50 percent. Marks pay in full again next week.",
            told,
        )
        self.assertEqual(self.balance(self.daven, self.cruelty), 15)

    def test_a_row_that_pays_nothing_refuses_the_mark_and_the_act_stays_on_the_list(self) -> None:
        WeeklyMarkReturnFactory(gained_at_least=0, percent_paid=100)
        WeeklyMarkReturnFactory(gained_at_least=10, percent_paid=0)
        first = self.take_act(self.daven, None, "Frightened the grave-wight")
        second = self.take_act(self.daven, None, "Frightened the child")
        self.mark_by_telnet(self.daven, "cruelty", first, "snarls.")

        told = self.mark_by_telnet(self.daven, "cruelty", second, "snarls again.")

        self.assertIn(
            "Your marks this week have already paid all they will, so this one would pay "
            "nothing. The act stays on your list: mark it next week, when marks pay in full "
            "again.",
            told,
        )
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        self.assertIn("Frightened the child", self.telnet(self.daven, "acts"))


class AWitnessProposesAndThePoserDecides(_Attested):
    """On a pose that named no resonance, a witness picks from every resonance and the poser
    accepts. The pick can be changed and withdrawn until it pays."""

    def setUp(self) -> None:
        super().setUp()
        CharacterResonance.objects.create(
            character_sheet=self.brannoc.sheet_data, resonance=self.fury, balance=0
        )
        self.telnet(self.brannoc, f"pose {PICK_ON_THE_BELL}")

    def test_a_pick_waits_is_changed_is_accepted_and_pays_at_the_weekly_settlement(self) -> None:
        picked = self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=grief")
        self.assertIn(
            "You endorse Brannoc's pose #1 with Grief. It pays only if Brannoc accepts.", picked
        )
        self.assertIn(
            "Ilsa proposed Grief on your pose #1. "
            "Use endorse accept Ilsa pose=1 or endorse decline Ilsa pose=1.",
            self.notices(self.brannoc),
        )

        changed = self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=mercy")
        self.assertIn(
            "You change your pick on Brannoc's pose #1 from Grief to Mercy. "
            "It pays only if Brannoc accepts.",
            changed,
        )
        # Changing the pick does not message the poser again.
        self.assertEqual(self.notices(self.brannoc).count("proposed"), 1)
        self.assertEqual(PoseEndorsement.objects.get().resonance, self.mercy)

        # While it waits, the weekly settlement pays nothing and leaves the pick unsettled.
        settle_weekly_pot(self.ilsa.sheet_data)
        self.assertEqual(self.balance(self.brannoc, self.mercy), 0)
        self.assertIsNone(PoseEndorsement.objects.get().settled_at)

        accepted = self.telnet(self.brannoc, "endorse accept Ilsa pose=1")
        self.assertIn(
            "You accept Ilsa's Mercy on your pose #1. It pays at the weekly settlement.", accepted
        )
        settle_weekly_pot(self.ilsa.sheet_data)
        pot = get_resonance_gain_config().weekly_pot_per_character
        self.assertEqual(self.balance(self.brannoc, self.mercy), pot)
        # Neither Mercy nor Grief is in Brannoc's aura, and nothing Ilsa read named what is.
        self.assertNotIn("Fury", self.said(self.ilsa))

    def test_a_declined_pick_pays_nothing_and_a_withdrawn_one_is_gone(self) -> None:
        self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=grief")

        declined = self.telnet(self.brannoc, "endorse decline Ilsa pose=1")

        self.assertIn("You decline Ilsa's Grief on your pose #1. It pays nothing.", declined)
        self.assertFalse(PoseEndorsement.objects.exists())

        self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=mercy")
        withdrawn = self.telnet(self.ilsa, "endorse withdraw Brannoc pose=1")

        self.assertIn("You withdraw your Mercy endorsement of Brannoc's pose #1.", withdrawn)
        self.assertFalse(PoseEndorsement.objects.exists())
        # With nothing left to withdraw the command says so and changes nothing.
        again = self.telnet(self.ilsa, "endorse withdraw Brannoc pose=1")
        self.assertIn("You have no endorsement waiting on that pose of Brannoc.", again)
        settle_weekly_pot(self.ilsa.sheet_data)
        self.assertEqual(self.balance(self.brannoc, self.mercy), 0)

    def test_a_witness_cannot_answer_her_own_pick_and_a_stranger_cannot_withdraw_it(self) -> None:
        self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=grief")
        pick = PoseEndorsement.objects.get()

        # Only the witness's own player may withdraw over the web: another player's pick is a 404.
        hale_delete = self.rest(self.hale).delete(f"{POSE_ENDORSEMENTS}{pick.pk}/")
        self.assertEqual(hale_delete.status_code, status.HTTP_404_NOT_FOUND)
        # She cannot accept the resonance she proposed herself.
        own = self.rest(self.ilsa).post(f"{POSE_ENDORSEMENTS}{pick.pk}/accept/")
        self.assertIn(own.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_404_NOT_FOUND))
        pick.refresh_from_db()
        self.assertTrue(pick.awaiting_acceptance)

    def test_a_pick_the_poser_cannot_pay_for_this_week_stays_unsettled_and_pays_the_next(
        self,
    ) -> None:
        self.telnet(self.ilsa, "endorse pose Brannoc pose=1 resonance=mercy")
        self.telnet(self.brannoc, "endorse accept Ilsa pose=1")
        # Mercy is Celestial, so Brannoc pays for it, and she has nothing left this week.
        self.leave_room_for(self.brannoc, 0)

        with self.captureOnCommitCallbacks(execute=True):
            settle_weekly_pot(self.ilsa.sheet_data)

        self.assertIsNone(PoseEndorsement.objects.get().settled_at)
        self.assertEqual(self.balance(self.brannoc, self.mercy), 0)
        self.assertIn(
            "You were too worn to pay for this, so your Mercy does not grow from that "
            "endorsement. It will be tried again at next week's settlement.",
            self.notices(self.brannoc),
        )

        # Next week she has recovered, and the same endorsement pays.
        pool = get_or_create_fatigue_pool(self.brannoc.sheet_data)
        pool.set_current(ActionCategory.SOCIAL, 0)
        pool.save()
        settle_weekly_pot(self.ilsa.sheet_data)

        self.assertIsNotNone(PoseEndorsement.objects.get().settled_at)
        pot = get_resonance_gain_config().weekly_pot_per_character
        self.assertEqual(self.balance(self.brannoc, self.mercy), pot)
        self.assertEqual(self.fatigue_of(self.brannoc), 5)

    def test_over_the_web_each_viewer_reads_only_the_picks_that_are_theirs_to_see(self) -> None:
        pose = self.pose_row_id()
        picked = self.rest(self.ilsa).post(
            POSE_ENDORSEMENTS,
            {"interaction": pose, "resonance": self.grief.pk},
            format="json",
        )
        self.assertEqual(picked.status_code, status.HTTP_201_CREATED, picked.content)
        self.assertTrue(picked.json()["awaiting_acceptance"])
        pick_id = picked.json()["id"]

        by = {name: self.pose_row(who, pose)["pending_picks"] for name, who in self.viewers()}
        # The witness reads her own pick as hers, the poser and the scene's GM read it as theirs
        # to answer, and Hale, who has no part in it, reads nothing.
        self.assertEqual(
            [
                (p["resonance_name"], p["endorser_name"], p["mine"], p["can_answer"])
                for p in by["ilsa"]
            ],
            [("Grief", "Ilsa", True, False)],
        )
        self.assertEqual([(p["mine"], p["can_answer"]) for p in by["brannoc"]], [(False, True)])
        self.assertEqual([(p["mine"], p["can_answer"]) for p in by["marek"]], [(False, True)])
        self.assertEqual(by["hale"], [])
        # A pick that is waiting is not counted among the pose's endorsers.
        self.assertEqual(self.pose_row(self.hale, pose)["pose_endorsers"], [])

        # The witness changes it; a stranger to the pick cannot answer it.
        changed = self.rest(self.ilsa).post(
            f"{POSE_ENDORSEMENTS}{pick_id}/change/", {"resonance": self.mercy.pk}, format="json"
        )
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.content)
        self.assertEqual(changed.json()["resonance"], self.mercy.pk)
        self.assertTrue(changed.json()["awaiting_acceptance"])
        refused = self.rest(self.hale).post(f"{POSE_ENDORSEMENTS}{pick_id}/accept/")
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)

        # The poser accepts; it is now counted, and her player can no longer be asked.
        accepted = self.rest(self.brannoc).post(f"{POSE_ENDORSEMENTS}{pick_id}/accept/")
        self.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.content)
        row = self.pose_row(self.hale, pose)
        self.assertEqual([e["resonance_id"] for e in row["pose_endorsers"]], [self.mercy.pk])
        self.assertEqual(row["pending_picks"], [])

    def test_a_decline_over_the_web_deletes_the_pick(self) -> None:
        pose = self.pose_row_id()
        picked = self.rest(self.ilsa).post(
            POSE_ENDORSEMENTS, {"interaction": pose, "resonance": self.grief.pk}, format="json"
        )
        declined = self.rest(self.brannoc).post(
            f"{POSE_ENDORSEMENTS}{picked.json()['id']}/decline/"
        )
        self.assertEqual(declined.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(PoseEndorsement.objects.exists())

    def pose_row_id(self) -> int:
        """The id of Brannoc's pose, read from the scene feed as Ilsa sees it."""
        feed = self.rest(self.ilsa).get(f"/api/interactions/?scene={self.scene.pk}")
        data = feed.json()
        rows = data["results"] if isinstance(data, dict) else data
        return next(row["id"] for row in rows if PICK_ON_THE_BELL in row["content"])

    def viewers(self):
        return (
            ("ilsa", self.ilsa),
            ("brannoc", self.brannoc),
            ("marek", self.marek),
            ("hale", self.hale),
        )


class EndorsingByTelnet(_Attested):
    """The endorsement commands a player types: ``endorse poses``,
    ``endorse pose``, ``endorse entry``.

    Brannoc has two poses in the scene, a plain one (#1) and his entrance (#2), and holds Fury.
    """

    def setUp(self) -> None:
        super().setUp()
        CharacterResonanceFactory(
            character_sheet=self.brannoc.sheet_data,
            resonance=self.fury,
            balance=0,
            lifetime_earned=0,
        )
        persona = self.brannoc.sheet_data.primary_persona
        self.plain = InteractionFactory(
            scene=self.scene,
            persona=persona,
            mode=InteractionMode.POSE,
            visibility=InteractionVisibility.DEFAULT,
            content="polishes the cracked bell.",
        )
        self.entrance = InteractionFactory(
            scene=self.scene,
            persona=persona,
            mode=InteractionMode.POSE,
            visibility=InteractionVisibility.DEFAULT,
            pose_kind=PoseKind.ENTRY,
            content="walks in and shakes the rain from his coat.",
        )

    def test_poses_lists_each_pose_with_the_number_endorse_takes(self) -> None:
        told = self.telnet(self.ilsa, "endorse poses Brannoc")

        self.assertIn("Endorseable poses from Brannoc in this scene:", told)
        self.assertIn("#1: polishes the cracked bell.", told)
        self.assertIn("#2: walks in and shakes the rain from his coat.", told)
        self.assertIn("Use: endorse pose <char> pose=N resonance=<name>", told)

    def test_a_number_picks_which_pose_and_the_pick_waits_for_the_poser(self) -> None:
        told = self.telnet(self.ilsa, "endorse pose Brannoc pose=2 resonance=fury")

        self.assertIn(
            "You endorse Brannoc's pose #2 with Fury. It pays only if Brannoc accepts.", told
        )
        pick = PoseEndorsement.objects.get()
        self.assertEqual((pick.interaction, pick.resonance), (self.entrance, self.fury))
        self.assertTrue(pick.awaiting_acceptance)

    def test_a_pose_that_named_its_resonance_is_previewed_then_confirmed_once(self) -> None:
        PoseResonanceReachFactory(interaction=self.plain, resonance=self.fury)

        preview = self.telnet(self.ilsa, "endorse pose Brannoc pose=1")
        self.assertIn("confirm", preview.lower())
        self.assertFalse(PoseEndorsement.objects.exists())

        confirmed = self.telnet(self.ilsa, "endorse/confirm pose Brannoc pose=1")
        self.assertIn(
            "You endorse the pose for Fury. It will count toward the weekly pot.", confirmed
        )
        self.assertFalse(PoseEndorsement.objects.get().awaiting_acceptance)

        again = self.telnet(self.ilsa, "endorse/confirm pose Brannoc pose=1")
        self.assertIn("Already endorsed this pose", again)
        self.assertEqual(PoseEndorsement.objects.count(), 1)

    def test_endorsing_an_entrance_pays_at_once(self) -> None:
        told = self.telnet(self.ilsa, "endorse entry Brannoc resonance=fury")

        self.assertIn(
            "You endorse Brannoc's scene entry for Fury. The grant fires immediately.", told
        )
        endorsement = SceneEntryEndorsement.objects.get()
        self.assertEqual(
            (endorsement.endorser_sheet, endorsement.endorsee_sheet, endorsement.scene),
            (self.ilsa.sheet_data, self.brannoc.sheet_data, self.scene),
        )
        self.assertEqual(
            self.balance(self.brannoc, self.fury), get_resonance_gain_config().scene_entry_grant
        )

    def test_outside_a_live_scene_poses_says_there_is_none(self) -> None:
        elsewhere = self.make_room("The Cellar")
        self.ilsa.move_to(elsewhere, quiet=True)
        self.brannoc.move_to(elsewhere, quiet=True)

        told = self.telnet(self.ilsa, "endorse poses Brannoc")

        self.assertIn("There is no active scene here.", told)


class AMarkedPoseCannotBeEndorsedAndTheGMCanUndoIt(_Attested):
    """The scene's GM undoes a reward; a scene co-owner who is not the GM cannot."""

    def setUp(self) -> None:
        super().setUp()
        act = self.take_act(self.daven, None, "Frightened the child")
        self.posed = self.web_pose(
            self.daven,
            "catches the child by the collar and lets her see the knife.",
            reach_act_id=act.pk,
            reach_resonance_id=self.cruelty.pk,
        )
        self.grant = ResonanceGrant.objects.get(source=GainSource.MARKED_ACT)

    def test_each_viewer_reads_whether_they_may_undo_and_a_marked_pose_is_not_endorsable(
        self,
    ) -> None:
        reads = {
            name: self.pose_row(who, self.posed["id"])["act_marks"][0]
            for name, who in (("marek", self.marek), ("ilsa", self.ilsa), ("daven", self.daven))
        }

        self.assertEqual(
            {name: row["can_undo"] for name, row in reads.items()},
            {"marek": True, "ilsa": False, "daven": False},
        )
        endorsed = self.rest(self.ilsa).post(
            POSE_ENDORSEMENTS,
            {"interaction": self.posed["id"], "resonance": self.cruelty.pk},
            format="json",
        )
        self.assertEqual(endorsed.status_code, status.HTTP_400_BAD_REQUEST, endorsed.content)

    def test_the_gm_undoes_it_and_the_player_reads_who_undid_what_and_how_much_it_fell(
        self,
    ) -> None:
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)

        with self.captureOnCommitCallbacks(execute=True):
            undone = self.rest(self.marek).post(f"{GRANTS}{self.grant.pk}/undo/")

        self.assertEqual(undone.status_code, status.HTTP_200_OK, undone.content)
        self.assertEqual(set(undone.json()), {"id", "nullified_at"})
        self.assertEqual(undone.json()["id"], self.grant.pk)
        self.assertEqual(self.balance(self.daven, self.cruelty), 0)
        # The role is named, never the account.
        self.assertIn(
            "The scene's GM undid your Cruelty reward for Frightened the child. "
            "Your Cruelty falls by 10.",
            self.notices(self.daven),
        )
        self.assertNotIn("Marek", self.notices(self.daven))
        # The chip stays, struck through, naming the role; nobody can undo it twice.
        chip = self.pose_row(self.ilsa, self.posed["id"])["act_marks"][0]
        self.assertEqual((chip["undone"], chip["undone_by"], chip["can_undo"]), (True, "gm", False))
        again = self.rest(self.marek).post(f"{GRANTS}{self.grant.pk}/undo/")
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST, again.content)
        # The act cannot be marked again.
        self.assertNotIn("Frightened the child", self.telnet(self.daven, "acts"))

    def test_a_staff_undo_reads_as_staff_and_a_gm_whose_account_is_gone_still_reads_as_gm(
        self,
    ) -> None:
        staff_chip = self.undo_as(AccountFactory(is_staff=True))
        self.assertEqual((staff_chip["undone"], staff_chip["undone_by"]), (True, "staff"))

        # A second reward, undone by a GM whose account is deleted afterwards.
        act = self.take_act(self.daven, None, "Frightened the grave-wight")
        posed = self.web_pose(
            self.daven,
            "snarls at the grave-wight.",
            reach_act_id=act.pk,
            reach_resonance_id=self.cruelty.pk,
        )
        grant = ResonanceGrant.objects.get(marked_act=act)
        gm = AccountFactory()
        SceneGMParticipationFactory(scene=self.scene, account=gm)
        undone = self.api(gm).post(f"{GRANTS}{grant.pk}/undo/")
        self.assertEqual(undone.status_code, status.HTTP_200_OK, undone.content)
        gm.delete()
        flush_cache()

        chip = self.pose_row(self.ilsa, posed["id"])["act_marks"][0]
        self.assertEqual((chip["undone"], chip["undone_by"]), (True, "gm"))

    def undo_as(self, account) -> dict:
        """Undo the setUp mark as ``account`` and read the chip as Ilsa now reads it."""
        undone = self.api(account).post(f"{GRANTS}{self.grant.pk}/undo/")
        self.assertEqual(undone.status_code, status.HTTP_200_OK, undone.content)
        return self.pose_row(self.ilsa, self.posed["id"])["act_marks"][0]

    def test_a_scene_co_owner_who_is_not_the_gm_is_refused_and_nothing_changes(self) -> None:
        refused = self.rest(self.ilsa).post(f"{GRANTS}{self.grant.pk}/undo/")

        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.balance(self.daven, self.cruelty), 10)
        self.grant.refresh_from_db()
        self.assertIsNone(self.grant.nullified_at)

    def test_another_players_account_cannot_undo_it_either(self) -> None:
        stranger = self.api(AccountFactory())

        refused = stranger.post(f"{GRANTS}{self.grant.pk}/undo/")

        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)


class AGMsTagNamesAResonanceOutsideHerAura(_Attested):
    """Marek, the scene's GM, tags Daven's pose and names Grief, which is not in Daven's aura.
    Only the scene's GM and staff name a resonance outside the aura: a co-owner's named
    resonance counts only when the character already has it. Nobody tags her own character."""

    def defiant_stand(self, resonance=None):
        return DramaticMomentTypeFactory(
            label="Defiant stand", resonance=resonance, resonance_amount=10, per_scene_cap=1
        )

    def test_a_co_owner_who_is_not_the_gm_names_a_resonance_outside_her_aura_and_gets_the_default(
        self,
    ) -> None:
        self.defiant_stand(self.fury)
        CharacterResonanceFactory(character_sheet=self.daven.sheet_data, resonance=self.fury)

        tagged = self.telnet(self.ilsa, "moment tag Daven=Defiant stand resonance=Grief")

        # Her named Grief is ignored, so the tag never says whether Daven has it; the type's own
        # Fury, which she holds, pays, and her player is told by whom, as a role.
        self.assertIn("You tagged Daven with 'Defiant stand'. 10 Fury and renown awarded.", tagged)
        self.assertEqual(
            (self.balance(self.daven, self.fury), self.balance(self.daven, self.grief)), (10, 0)
        )
        self.assertIn(
            "Someone tagged your pose: Defiant stand. It paid you Fury.",
            self.notices(self.daven),
        )
        self.assertNotIn("Ilsa", self.notices(self.daven))

    def test_nobody_tags_her_own_character_and_no_tag_is_written(self) -> None:
        self.defiant_stand(self.fury)

        refused = self.telnet(self.marek, "moment tag Marek=Defiant stand")

        self.assertIn("You cannot tag a moment for your own character.", refused)
        self.assertFalse(DramaticMomentTag.objects.exists())

    def test_a_character_who_is_not_part_of_the_scene_is_refused(self) -> None:
        self.defiant_stand(self.fury)
        elsewhere = self.make_room("The Cellar")
        self.make_player("Wolf", room=elsewhere)

        refused = self.telnet(self.marek, "moment tag Wolf=Defiant stand")

        self.assertIn("That character is not part of this scene.", refused)
        self.assertFalse(DramaticMomentTag.objects.exists())

    def test_a_gm_confirming_a_suggestion_for_her_own_character_is_refused(self) -> None:
        moment = self.defiant_stand(self.fury)
        suggestion = GMPromptFactory(
            moment_type=moment, character_sheet=self.marek.sheet_data, scene=self.scene
        )

        refused = self.telnet(self.marek, f"moment confirm {suggestion.pk}")

        self.assertIn("You cannot tag a moment for your own character.", refused)
        suggestion.refresh_from_db()
        self.assertEqual(suggestion.status, GMPromptStatus.PENDING)
        self.assertFalse(DramaticMomentTag.objects.exists())

    def test_a_tag_a_worn_payer_cannot_pay_is_refused_before_it_is_written(self) -> None:
        self.defiant_stand(self.fury)
        CharacterResonanceFactory(character_sheet=self.daven.sheet_data, resonance=self.fury)
        self.leave_room_for(self.daven, 0)

        refused = self.telnet(self.marek, "moment tag Daven=Defiant stand")

        self.assertIn(
            "Daven is too worn for this tag to pay. Tag another pose, or wait until Daven has "
            "recovered.",
            refused,
        )
        # Nothing was written, so the scene's cap on this moment is unspent.
        self.assertFalse(DramaticMomentTag.objects.exists())
        pool = get_or_create_fatigue_pool(self.daven.sheet_data)
        pool.set_current(ActionCategory.SOCIAL, 0)
        pool.save()
        paid = self.telnet(self.marek, "moment tag Daven=Defiant stand")
        self.assertIn("You tagged Daven with 'Defiant stand'. 10 Fury and renown awarded.", paid)

    def test_the_tag_pays_it_and_the_tagged_player_is_told_which_resonance_it_paid(self) -> None:
        self.defiant_stand()
        self.assertEqual(self.balance(self.daven, self.grief), 0)

        tagged = self.telnet(self.marek, "moment tag Daven=Defiant stand resonance=Grief")

        self.assertIn("You tagged Daven with 'Defiant stand'. 10 Grief and renown awarded.", tagged)
        self.assertEqual(self.balance(self.daven, self.grief), 10)
        self.assertIn(
            "The scene's GM tagged your pose: Defiant stand. It paid you Grief.",
            self.notices(self.daven),
        )
        self.assertNotIn("Marek", self.notices(self.daven))


class AMissionOptionThatNamesItsResonancePaysItAtOnce(_Gate):
    """The beat says what an option pays before she picks, and the roll pays it at once."""

    def setUp(self) -> None:
        super().setUp()
        celestial, primal, _abyssal = ensure_conversion_pairs()
        self.mercy = ResonanceFactory(name="Mercy", affinity=celestial)
        self.fury = ResonanceFactory(name="Fury", affinity=primal)

    def test_a_celestial_resonance_not_in_her_aura_is_shown_and_paid_with_no_pose(self) -> None:
        self.theme_row(
            self.captives,
            strength=2,
            resonance=self.mercy,
            theme_text="This option is about sparing them.",
        )
        self.check_option(self.captives)
        self.start()
        self.assertFalse(
            CharacterResonance.objects.filter(
                character_sheet=self.sheet, resonance=self.mercy
            ).exists()
        )

        beat = self.telnet(self.mira, f"mission beat {self.mission.pk}")
        self.take(1, self.success)

        self.assertIn("Pays you Mercy at once: This option is about sparing them.", beat)
        # The line never shows an amount, and the roll paid her with no pose written.
        (line,) = [row for row in beat.splitlines() if "Pays you Mercy" in row]
        self.assertFalse(any(char.isdigit() for char in line), line)
        self.assertFalse(Interaction.objects.exists())
        self.assertTold(self.mira, "You earned 10 Mercy.")
        self.assertNotTold(self.tomas, "You earned")
        row = CharacterResonance.objects.get(character_sheet=self.sheet, resonance=self.mercy)
        self.assertEqual(row.balance, 10)

    def test_a_primal_resonance_she_does_not_have_is_neither_shown_nor_paid(self) -> None:
        self.theme_row(self.captives, strength=2, resonance=self.fury)
        self.check_option(self.captives)
        self.start()

        beat = self.telnet(self.mira, f"mission beat {self.mission.pk}")
        self.take(1, self.success)

        self.assertNotIn("Pays you Fury", beat)
        self.assertFalse(ResonanceGrant.objects.exists())
        self.assertNotTold(self.mira, "You earned")


class StaffSeeWhatMarksNeedBeforeTheyWork(JourneyCase):
    """The Required content page tells staff what to author for marks, in words, until they do."""

    WEEKLY_CONSEQUENCE = (
        "With no rows, a character's marks are never reduced within a week: the tenth mark "
        "of the week pays as much as the first, so marking every act is the best way to earn."
    )

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff("warden5327")

    def page(self) -> str:
        response = self.client.get(reverse("admin_ops_required_content"))
        self.assertEqual(response.status_code, 200)
        return html.unescape(response.content.decode())

    def test_an_empty_weekly_table_reads_as_missing_with_its_consequence_until_a_row_is_added(
        self,
    ) -> None:
        self.assertIn("The weekly table of mark returns", self.page())
        self.assertIn(self.WEEKLY_CONSEQUENCE, self.page())

        WeeklyMarkReturnFactory(gained_at_least=9, percent_paid=85)

        self.assertNotIn(self.WEEKLY_CONSEQUENCE, self.page())

    def test_an_affinity_with_no_gain_fatigue_is_named_until_it_is_set(self) -> None:
        weightless = AffinityFactory(name="Weightless", gain_fatigue=0, claim_verb="relish")

        self.assertIn("A gain fatigue above 0 on every affinity", self.page())
        self.assertIn("Gain fatigue is 0 for affinity(ies): Weightless.", self.page())

        weightless.gain_fatigue = 4
        weightless.save()

        self.assertNotIn("Gain fatigue is 0 for affinity(ies)", self.page())


class ARollAtLongOddsKindlesTheResonanceItReaches(_Attested):
    """A roll at long odds kindles a resonance in her aura with nothing picked (#5614).

    Daven holds Fury, and Grief joins his aura in the journey. A row on a resonance says how
    long the odds must be for it to kindle.
    """

    def setUp(self) -> None:
        super().setUp()
        KindlingConfigFactory()
        self.strong = KindledStrengthTierFactory(rank=2, name="Strong", earn_percent=100)
        CharacterResonanceFactory(character_sheet=self.daven.sheet_data, resonance=self.fury)
        flush_cache()

    def test_a_roll_at_long_odds_kindles_with_nothing_picked_and_a_surer_roll_does_not(
        self,
    ) -> None:
        # A real intimidation, accepted by Hale, rolls on the seeded charts. Their Success or
        # better bands hold at least 15 percent (the hardest charts give 86 to 100) and at most
        # 100, so Fury's row (100 percent or under) always counts and Grief's (10 percent or
        # under) never does. The roll is forced to a Failure, which the Rally table has no row for.
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        failure = CheckSystemSetupFactory.create()["outcomes"]["failure"]
        ActionTemplateFactory(
            name="Intimidate",
            category="social",
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="Intimidation"),
            consent_category=SocialConsentCategoryFactory(key="menace", name="Menace"),
        )
        self.give_capacity(self.hale)
        CharacterResonanceFactory(character_sheet=self.daven.sheet_data, resonance=self.grief)
        flush_cache()
        for resonance, percent, text in ((self.fury, 100, "A long shot"), (self.grief, 10, "")):
            KindlingSituationFactory(
                resonance=resonance,
                situation=Situation.ROLL_AT_LONG_ODDS,
                threshold_percent=percent,
                strength=2,
                reason_text=text,
            )
        self.assertEqual(self.kindled(self.daven), {})

        self.telnet(self.daven, "intimidate Hale")
        with force_every_check_outcome(failure):
            self.telnet(self.hale, "accept")

        kindled = self.kindled(self.daven)
        self.assertEqual(list(kindled), ["Fury"])
        self.assertEqual(kindled["Fury"]["strength_name"], "Strong")
        self.assertEqual(kindled["Fury"]["reasons"], ["A long shot"])

        # Staff delete the row while the kindling is live: the panel still answers (#5618).
        with self.captureOnCommitCallbacks(execute=True):
            KindlingSituation.objects.get(resonance=self.fury).delete()

        self.assertEqual(self.kindled(self.daven)["Fury"]["reasons"], ["Your Fury is kindled"])


MOOD_CHOICES = "/api/magic/mood-choices/"
SEETHING_TEXT = "Anger held in and kept hot."
ONE_LEVEL = 3
HE_STRUCK_HER = "He struck her in front of the whole room and the room laughed."
THE_TOAST_WAS_A_LIE = "The toast was a lie and everyone at the table knew it."


class _Feeling(_Seams):
    """Isaure and Tamsin in The Lantern, in one live scene, and a feeling Isaure can declare.

    Fury is a Primal resonance in Isaure's aura. Its feeling is a property, and "Their own
    feeling" kindles it from a hidden condition that carries the property, lasts the scene and
    stacks to 3. Two words name that condition (Seething and Quiet Fury, both mental) and a
    third (Content) names none. A level costs 3 mental fatigue. Faint, Strong and Blazing are
    reached at a depth of 1, 2 and 3. The numbers are examples staff set.

    Built once; each test changes one piece inside its own savepoint, and the class holds only
    primary keys.
    """

    isaure_pk: int
    tamsin_pk: int
    scene_pk: int
    fury_pk: int
    word_pks: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        Affinity.objects.clear_cache()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        feeling = PropertyFactory(name="Fury Feeling")
        fury = ResonanceFactory(name="Fury", affinity=primal, feeling=feeling)
        for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name, min_severity=rank)
        KindlingSituationFactory(resonance=fury, situation=Situation.OWN_FEELING, strength=None)
        condition = ConditionTemplateFactory(
            name="Seething Heart",
            default_duration_type=DurationType.SCENE,
            max_stacks=3,
            stack_behavior=StackBehavior.INTENSITY,
            is_visible_to_others=False,
        )
        condition.properties.add(feeling)
        words = {
            "Seething": MoodOptionFactory(
                name="Seething",
                sort_order=1,
                description=SEETHING_TEXT,
                condition=condition,
                fatigue_category=ActionCategory.MENTAL,
            ),
            "Quiet Fury": MoodOptionFactory(
                name="Quiet Fury",
                sort_order=2,
                condition=condition,
                fatigue_category=ActionCategory.MENTAL,
            ),
            "Content": MoodOptionFactory(name="Content", sort_order=3, description=""),
        }
        KindlingConfigFactory(mood_fatigue_cost=ONE_LEVEL)

        room = cls.make_room("The Lantern")
        scene = SceneFactory(room=room, name="Supper at the Lantern")
        invalidate_active_scene_cache(room)
        isaure = cls.make_player("Isaure", room=room)
        tamsin = cls.make_player("Tamsin", room=room)
        for player in (isaure, tamsin):
            SceneParticipationFactory(scene=scene, account=cls.account_of(player))
        CharacterResonanceFactory(character_sheet=isaure.sheet_data, resonance=fury)

        cls.isaure_pk = isaure.pk
        cls.tamsin_pk = tamsin.pk
        cls.scene_pk = scene.pk
        cls.fury_pk = fury.pk
        cls.word_pks = {name: word.pk for name, word in words.items()}
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        invalidate_active_scene_cache(self.isaure().location)
        for player in (self.isaure(), self.tamsin()):
            self.watch(player)
            self.connect_telnet(player)

    # -- who and what ----------------------------------------------------------

    def isaure(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.isaure_pk)

    def tamsin(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.tamsin_pk)

    def scene(self) -> Scene:
        return Scene.objects.get(pk=self.scene_pk)

    # -- the seams a player reaches the game by ------------------------------------

    def pose(self, character, text: str, **extra):
        """A pose through the REST door, as the composer sends it. Returns the response."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.rest(character).post(
                SUBMIT_POSE,
                {
                    "persona_id": character.sheet_data.primary_persona.pk,
                    "scene_id": self.scene_pk,
                    "content": text,
                    "client_request_id": str(uuid.uuid4()),
                    **extra,
                },
                format="json",
            )

    def feel_on_a_pose(self, word: str, why: str, depth: int | None = None):
        """Isaure poses and says what she feels, as the composer's Feeling row sends it."""
        extra: dict[str, object] = {"mood_id": self.word_pks[word], "mood_reason": why}
        if depth is not None:
            extra["mood_depth"] = depth
        return self.pose(self.isaure(), "grips the edge of the table.", **extra)

    def numb(self) -> None:
        """Make the Seething feeling unable to land on Isaure: a hidden condition she carries
        (Numbness) prevents it from being applied, as an authored condition interaction can."""
        seething = MoodOption.objects.get(pk=self.word_pks["Seething"]).condition
        numbness = ConditionTemplateFactory(
            name="Numbness", default_duration_type=DurationType.SCENE, is_visible_to_others=False
        )
        ConditionConditionInteractionFactory(
            condition=numbness,
            other_condition=seething,
            trigger=ConditionInteractionTrigger.ON_OTHER_APPLIED,
            outcome=ConditionInteractionOutcome.PREVENT_OTHER,
        )
        apply_condition(self.isaure(), numbness)

    # -- what a player reads -------------------------------------------------------------

    def tired(self, character) -> int:
        """The mental fatigue ``character`` carries."""
        return get_or_create_fatigue_pool(character.sheet_data).get_current(ActionCategory.MENTAL)

    def declarations(self) -> list[tuple[str, int, str]]:
        """What the game wrote for each declaration, oldest first: word, levels, reason."""
        return [
            (row.mood.name, row.depth_added, row.reason)
            for row in MoodDeclaration.objects.filter(character_sheet=self.isaure().sheet_data)
            .select_related("mood")
            .order_by("pk")
        ]


class ASetWordAndReasonKindleHerResonance(_Feeling):
    """Rulings 1 to 4 and 7 of #5614: she says what she feels and why, on a pose."""

    def test_a_pose_with_a_word_and_a_reason_kindles_fury_at_the_lowest_strength(self) -> None:
        isaure = self.isaure()
        self.assertEqual(self.kindled(isaure), {})
        self.assertEqual(self.tired(isaure), 0)

        response = self.feel_on_a_pose("Seething", HE_STRUCK_HER)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        fury = self.kindled(isaure)["Fury"]
        self.assertEqual(fury["strength_name"], "Faint")
        self.assertEqual(fury["reasons"], [f"Seething: {HE_STRUCK_HER}"])
        self.assertEqual(self.tired(isaure), ONE_LEVEL)
        self.assertEqual(self.declarations(), [("Seething", 1, HE_STRUCK_HER)])

    def test_another_player_reads_the_pose_and_nothing_of_the_feeling(self) -> None:
        response = self.feel_on_a_pose("Seething", HE_STRUCK_HER, depth=2)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        posed = response.json()

        tamsin = self.tamsin()
        seen = self.rest(tamsin).get(f"/api/interactions/{posed['id']}/")
        self.assertEqual(seen.status_code, status.HTTP_200_OK, seen.content)
        everything_she_can_read = json.dumps(
            [seen.json(), self.frames(tamsin, "interaction"), self.said(tamsin)], default=str
        )
        for secret in ("mood", "Seething", HE_STRUCK_HER, "Seething Heart"):
            self.assertNotIn(secret, everything_she_can_read)
        self.assertIn("grips the edge of the table.", everything_she_can_read)
        # Nor does the panel, or the Feeling row's words, answer for Isaure's sheet to her.
        for url in (KINDLED, MOOD_CHOICES):
            other = self.rest(tamsin).get(url, {"character_sheet": self.isaure().sheet_data.pk})
            self.assertEqual(other.json()["results"], [])

    def test_a_second_declaration_goes_deeper_and_costs_for_each_level(self) -> None:
        isaure = self.isaure()
        self.feel_on_a_pose("Seething", HE_STRUCK_HER)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")

        second = self.feel_on_a_pose("Seething", THE_TOAST_WAS_A_LIE, depth=2)

        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.content)
        fury = self.kindled(isaure)["Fury"]
        self.assertEqual(fury["strength_name"], "Blazing")
        self.assertEqual(fury["reasons"], [f"Seething: {THE_TOAST_WAS_A_LIE}"])
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)
        self.assertEqual(
            self.declarations(),
            [("Seething", 1, HE_STRUCK_HER), ("Seething", 2, THE_TOAST_WAS_A_LIE)],
        )

    def test_a_depth_past_the_cap_adds_the_levels_that_fit_and_the_cap_refuses_the_next(
        self,
    ) -> None:
        isaure = self.isaure()
        first = self.feel_on_a_pose("Seething", HE_STRUCK_HER, depth=5)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.content)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Blazing")
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)
        posed = Interaction.objects.count()

        refused = self.feel_on_a_pose("Quiet Fury", THE_TOAST_WAS_A_LIE)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(refused.json()["detail"], "That cannot be done now.")
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)
        self.assertEqual(Interaction.objects.count(), posed)
        self.assertEqual(self.declarations(), [("Seething", 3, HE_STRUCK_HER)])

    def test_a_word_with_no_reason_is_a_free_feeling_and_kindles_nothing(self) -> None:
        response = self.pose(self.isaure(), "sits very still.", mood_id=self.word_pks["Seething"])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(mood_words(self.isaure().sheet_data), ["Seething"])
        self.assertEqual(self.kindled(self.isaure()), {})
        self.assertEqual(self.tired(self.isaure()), 0)
        self.assertEqual(self.declarations(), [])

    def test_a_reach_on_a_pose_kindles_nothing(self) -> None:
        response = self.pose(
            self.isaure(), "reaches for the flame.", reach_resonance_id=self.fury_pk
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(self.kindled(self.isaure()), {})

    def test_a_pose_that_posts_while_the_feeling_cannot_land_says_so_over_rest(self) -> None:
        isaure = self.isaure()
        self.numb()

        response = self.feel_on_a_pose("Seething", HE_STRUCK_HER)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        body = response.json()
        self.assertIs(body["mood_recorded"], False)
        self.assertEqual(body["mood_line"], "That cannot be done now.")
        self.assertEqual(self.tired(isaure), 0)
        self.assertEqual(self.declarations(), [])
        self.assertEqual(self.kindled(isaure), {})
        tamsin = self.tamsin()
        seen = self.rest(tamsin).get(f"/api/interactions/{body['id']}/")
        self.assertEqual(seen.status_code, status.HTTP_200_OK, seen.content)
        everything_she_can_read = json.dumps(
            [seen.json(), self.frames(tamsin, "interaction"), self.said(tamsin)], default=str
        )
        self.assertIn("grips the edge of the table.", everything_she_can_read)
        for secret in ("mood", "cannot be done", "Seething", "Numbness", HE_STRUCK_HER):
            self.assertNotIn(secret, everything_she_can_read)

    def test_a_pose_that_posts_while_the_feeling_cannot_land_says_so_over_the_websocket(
        self,
    ) -> None:
        isaure = self.isaure()
        self.numb()

        posed = self.web(
            isaure,
            "pose",
            text="grips the edge of the table.",
            mood_id=self.word_pks["Seething"],
            mood_reason=HE_STRUCK_HER,
        )

        self.assertTrue(posed.detail.success, posed.detail.message)
        self.assertIs(posed.detail.data["mood_recorded"], False)
        self.assertEqual(posed.detail.data["mood_line"], "That cannot be done now.")
        self.assertEqual(self.tired(isaure), 0)
        self.assertEqual(self.declarations(), [])
        self.assertEqual(self.kindled(isaure), {})
        tamsin = self.tamsin()
        everything_she_can_read = json.dumps(
            [self.frames(tamsin, "interaction"), self.said(tamsin)], default=str
        )
        self.assertIn("grips the edge of the table.", everything_she_can_read)
        for secret in ("mood", "cannot be done", "Seething", "Numbness", HE_STRUCK_HER):
            self.assertNotIn(secret, everything_she_can_read)

    def test_a_depth_above_one_with_no_reason_is_refused_on_set_mood(self) -> None:
        isaure = self.isaure()

        felt = self.web(isaure, "set_mood", mood_id=self.word_pks["Seething"], depth=2)

        self.assertFalse(felt.detail.success)
        self.assertEqual(felt.detail.message, "That cannot be done now.")
        self.assertEqual(self.tired(isaure), 0)
        self.assertEqual(self.declarations(), [])
        self.assertEqual(mood_words(self.isaure().sheet_data), [])

    def test_the_websocket_door_declares_on_a_pose_and_through_set_mood(self) -> None:
        isaure = self.isaure()

        posed = self.web(
            isaure,
            "pose",
            text="grips the edge of the table.",
            mood_id=self.word_pks["Seething"],
            mood_reason=HE_STRUCK_HER,
        )
        self.assertTrue(posed.detail.success, posed.detail.message)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")

        felt = self.web(
            isaure,
            "set_mood",
            mood_id=self.word_pks["Quiet Fury"],
            reason=THE_TOAST_WAS_A_LIE,
            depth=1,
        )
        self.assertTrue(felt.detail.success, felt.detail.message)
        # Seething laid her first level, so this second level is depth 2/3, one level paid.
        self.assertEqual(
            felt.detail.message,
            f"You feel quiet fury. Depth 2/3. Cost: {ONE_LEVEL} mental fatigue.",
        )
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Strong")
        self.assertEqual(self.tired(isaure), 2 * ONE_LEVEL)


class TheFeelCommandDeclaresAFeeling(_Feeling):
    """The telnet face of the same function, and what ends the feeling."""

    def test_feel_with_a_reason_kindles_and_feel_alone_lists_it(self) -> None:
        isaure = self.isaure()

        told = self.telnet(isaure, f"feel Seething because {HE_STRUCK_HER}")

        # One level of a cap of 3, and one level's cost in mental fatigue, from the scenario.
        self.assertIn(f"You feel seething. Depth 1/3. Cost: {ONE_LEVEL} mental fatigue.", told)
        fury = self.kindled(isaure)["Fury"]
        self.assertEqual(fury["strength_name"], "Faint")
        self.assertEqual(fury["reasons"], [f"Seething: {HE_STRUCK_HER}"])
        self.assertEqual(self.tired(isaure), ONE_LEVEL)

        # ``feel`` alone lists what she feels and lets nothing go (owner ruling 2026-12-21).
        listed = self.telnet(isaure, "feel")
        # Her mood in one sentence, then each feeling that has depth.
        self.assertIn("You feel seething.", listed)
        self.assertIn(f"Seething: depth 1/3. {HE_STRUCK_HER}", listed)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")
        self.assertEqual(self.tired(isaure), ONE_LEVEL)
        self.assertEqual(self.declarations(), [("Seething", 1, HE_STRUCK_HER)])

    def test_feel_alone_lists_a_feeling_a_gm_laid_under_its_first_word(self) -> None:
        isaure = self.isaure()
        brooding = ConditionTemplateFactory(
            name="Brooding Hollow",
            default_duration_type=DurationType.SCENE,
            is_visible_to_others=False,
        )
        MoodOptionFactory(
            name="Brooding",
            sort_order=4,
            condition=brooding,
            fatigue_category=ActionCategory.SOCIAL,
        )
        # A GM lays it on her; she never says the word Brooding.
        apply_condition(isaure, brooding, source_description="The GM's note")
        self.telnet(isaure, f"feel Seething because {HE_STRUCK_HER}")

        listed = self.telnet(isaure, "feel")

        self.assertIn("You feel brooding and seething.", listed)
        self.assertIn(f"Seething: depth 1/3. {HE_STRUCK_HER}", listed)
        self.assertIn("Brooding: depth 1/1.", listed)

    def test_she_feels_several_things_at_once_and_each_is_listed(self) -> None:
        isaure = self.isaure()
        gladness = ConditionTemplateFactory(
            name="Glad Heart",
            default_duration_type=DurationType.SCENE,
            max_stacks=3,
            stack_behavior=StackBehavior.INTENSITY,
            is_visible_to_others=False,
        )
        MoodOptionFactory(
            name="Delighted",
            sort_order=4,
            condition=gladness,
            fatigue_category=ActionCategory.SOCIAL,
        )
        self.telnet(isaure, f"feel Seething depth 2 because {HE_STRUCK_HER}")
        self.telnet(isaure, f"feel Delighted because {THE_TOAST_WAS_A_LIE}")
        self.telnet(isaure, "feel Content")

        listed = self.telnet(isaure, "feel").splitlines()

        # Her mood is every feeling she carries, deepest first and the free one last; then
        # each feeling that has depth. A new feeling replaces nothing.
        self.assertEqual(
            [line for line in listed if line.strip()][-3:],
            [
                "You feel seething, delighted, and content.",
                f"Seething: depth 2/3. {HE_STRUCK_HER}",
                f"Delighted: depth 1/3. {THE_TOAST_WAS_A_LIE}",
            ],
        )
        self.assertEqual(mood_words(self.isaure().sheet_data), ["Seething", "Delighted", "Content"])
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Strong")

    def test_a_word_that_is_not_on_the_list_is_refused_with_the_list(self) -> None:
        isaure = self.isaure()
        words = list(
            MoodOption.objects.filter(is_active=True)
            .order_by("sort_order", "name")
            .values_list("name", flat=True)
        )
        listed = ", ".join(words[:-1]) + f", and {words[-1]}"

        told = self.telnet(isaure, f"feel adhfskhfa because {HE_STRUCK_HER}")

        self.assertGreater(len(words), 2)
        self.assertIn(f"'adhfskhfa' not found. Choices: {listed}.", told)
        self.assertEqual(self.tired(isaure), 0)
        self.assertEqual(self.declarations(), [])

    def test_the_help_lists_each_way_to_type_it(self) -> None:
        isaure = self.isaure()
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        with patch.object(isaure.sessions, "get", return_value=[session]):
            told = self.telnet(isaure, "help feel")

        for line in (
            "feel",
            "feel clear",
            "feel <mood> depth <depth> because <reason>",
            "feel <mood> because <reason>",
            "feel <mood>",
        ):
            self.assertIn(line, told)
        self.assertNotIn("depth=", told)
        self.assertNotIn("[/clear]", told)

    def test_feel_clear_drops_a_free_feeling_and_leaves_one_with_depth(self) -> None:
        isaure = self.isaure()
        self.assertIn("No feeling declared.", self.telnet(isaure, "feel"))
        self.telnet(isaure, f"feel Seething because {HE_STRUCK_HER}")
        self.telnet(isaure, "feel Content")
        self.assertIn("You feel seething and content.", self.telnet(isaure, "feel"))

        self.assertIn(
            "Feelings with no depth have been removed.", self.telnet(isaure, "feel clear")
        )

        listed = self.telnet(isaure, "feel")
        self.assertIn("You feel seething.", listed)
        self.assertNotIn("content", listed)
        self.assertIn(f"Seething: depth 1/3. {HE_STRUCK_HER}", listed)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")

    def test_a_feeling_is_refused_where_no_scene_runs(self) -> None:
        isaure = self.isaure()
        with self.captureOnCommitCallbacks(execute=True):
            finish_scene_full(self.scene())

        told = self.telnet(self.isaure(), f"feel Seething because {HE_STRUCK_HER}")

        self.assertIn("That cannot be done now. No scene is running here.", told)
        self.assertEqual(self.kindled(self.isaure()), {})
        self.assertEqual(self.tired(isaure), 0)
        self.assertEqual(self.declarations(), [])

    def test_a_mood_with_a_space_in_its_name_takes_a_depth_and_a_reason(self) -> None:
        isaure = self.isaure()

        told = self.telnet(isaure, f"feel Quiet Fury depth 2 because {THE_TOAST_WAS_A_LIE}")

        self.assertIn("You feel quiet fury.", told)
        fury = self.kindled(isaure)["Fury"]
        self.assertEqual(fury["strength_name"], "Strong")
        self.assertEqual(fury["reasons"], [f"Quiet Fury: {THE_TOAST_WAS_A_LIE}"])
        self.assertEqual(self.tired(isaure), 2 * ONE_LEVEL)
        self.assertEqual(self.declarations(), [("Quiet Fury", 2, THE_TOAST_WAS_A_LIE)])

    def test_a_declaration_at_the_cap_is_refused_and_costs_nothing(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)

        told = self.telnet(isaure, f"feel Quiet Fury because {THE_TOAST_WAS_A_LIE}")

        self.assertIn("That cannot be done now.", told)
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)
        self.assertEqual(self.declarations(), [("Seething", 3, HE_STRUCK_HER)])

    def test_a_plain_word_leaves_a_feeling_she_carries_as_it_is(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething because {HE_STRUCK_HER}")

        self.assertIn("You feel content.", self.telnet(isaure, "feel Content"))

        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")
        self.assertEqual(self.tired(isaure), ONE_LEVEL)

    def test_finishing_the_scene_ends_the_feeling_and_keeps_both_reasons(self) -> None:
        isaure = self.isaure()
        self.feel_on_a_pose("Seething", HE_STRUCK_HER)
        self.feel_on_a_pose("Seething", THE_TOAST_WAS_A_LIE)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Strong")

        with self.captureOnCommitCallbacks(execute=True):
            finish_scene_full(self.scene())

        self.assertEqual(self.kindled(isaure), {})
        self.assertEqual(
            self.declarations(),
            [("Seething", 1, HE_STRUCK_HER), ("Seething", 1, THE_TOAST_WAS_A_LIE)],
        )


class EveryFeelingEndsWithTheScene(_Feeling):
    """Nobody has to calm down for a feeling to end (owner ruling 2026-12-21)."""

    def test_a_feeling_declared_without_posing_ends_with_the_scene(self) -> None:
        isaure = self.isaure()
        # ``feel`` is silent: Isaure writes no pose, so the scene's log never names her.
        self.telnet(isaure, f"feel Seething depth 2 because {HE_STRUCK_HER}")
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Strong")

        with self.captureOnCommitCallbacks(execute=True):
            finish_scene_full(self.scene())

        self.assertEqual(self.kindled(self.isaure()), {})
        self.assertIn("No feeling declared.", self.telnet(self.isaure(), "feel"))
        self.assertEqual(self.declarations(), [("Seething", 2, HE_STRUCK_HER)])

    def test_a_plain_mood_ends_with_the_scene_too(self) -> None:
        tamsin = self.tamsin()
        self.assertIn("You feel content.", self.telnet(tamsin, "feel Content"))

        with self.captureOnCommitCallbacks(execute=True):
            finish_scene_full(self.scene())

        self.assertIn("No feeling declared.", self.telnet(self.tamsin(), "feel"))

    def test_staff_cannot_give_a_mood_a_condition_that_outlasts_the_scene(self) -> None:
        lasting = ConditionTemplateFactory(
            name="Old Grudge",
            default_duration_type=DurationType.PERMANENT,
            is_visible_to_others=False,
        )
        word = MoodOption(name="Grudging", condition=lasting, fatigue_category="mental")

        with self.assertRaises(ValidationError) as refused:
            word.full_clean()

        self.assertEqual(
            refused.exception.message_dict["condition"],
            ["This condition does not end with the scene. Pick one that does."],
        )


class CalmingAFeelingDown(_Feeling):
    """A declared feeling comes down by calming (owner rulings 2026-12-21).

    Staff put the feeling's condition on Calm's list and gave it a roll of her own: Composure,
    against the condition's own difficulty. With no band of its own the condition follows the
    general Break Free rows: a Success eases one level, a Failure holds.
    """

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        seething = MoodOption.objects.get(pk=self.word_pks["Seething"]).condition
        seething.break_free_mode = BreakFreeMode.SELF_INITIATED
        seething.break_free_check_type = CheckTypeFactory(name="Composure")
        seething.break_free_difficulty_tenths = 10
        seething.save()
        RestoreToSenseActionTemplateFactory(check_type=CheckTypeFactory(name="Persuasion"))
        calm = ActionEnhancement.objects.get(base_action_key="restore_sense")
        RemoveConditionOnCheckConfig.objects.create(
            enhancement=calm, condition=seething, check_type=CheckTypeFactory(name="Persuasion")
        )
        self.seething_pk = seething.pk
        self.success = ensure_canonical_check_outcome("Success")
        self.failure = ensure_canonical_check_outcome("Failure")
        self.critical = ensure_canonical_check_outcome("Critical Success")

    def band(self, outcome, result: str, levels: int = 0) -> None:
        """Staff write what one roll outcome does to the feeling's condition."""
        ConditionStruggleBandFactory(
            condition_id=self.seething_pk,
            outcome=outcome,
            break_free_result=result,
            break_free_severity=levels,
        )

    def depth(self) -> int:
        """How deep the feeling is, as the database holds it; 0 when it is gone."""
        rows = get_active_conditions(self.isaure()).filter(condition_id=self.seething_pk)
        return rows.values_list("severity", flat=True).first() or 0

    def own_row(self) -> dict:
        """The feeling as her own conditions list sends it to her page."""
        isaure = self.isaure()
        response = self.rest(isaure).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(isaure.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return next(row for row in response.json() if row["condition_name"] == "Seething Heart")

    def test_calm_alone_rolls_for_her_and_a_success_eases_one_level(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Blazing")

        with force_every_check_outcome(self.success) as rolled:
            told = self.telnet(isaure, "calm")

        self.assertIn("You calm down a little.", told)
        self.assertEqual([call.check_type.name for call in rolled.calls], ["Composure"])
        self.assertEqual(self.depth(), 2)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Strong")
        self.assertIn(f"Seething: depth 2/3. {HE_STRUCK_HER}", self.telnet(isaure, "feel"))
        # Calming gives no fatigue back, and Tamsin is told nothing.
        self.assertEqual(self.tired(isaure), 3 * ONE_LEVEL)
        self.assertNotTold(self.tamsin(), "calm down")

    def test_a_failed_roll_leaves_the_feeling_and_the_next_try_waits(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething depth 2 because {HE_STRUCK_HER}")

        with force_every_check_outcome(self.failure):
            told = self.telnet(isaure, "calm")

        self.assertIn("You do not calm down.", told)
        self.assertEqual(self.depth(), 2)
        again = self.telnet(isaure, "calm")
        self.assertRegex(
            again, r"That cannot be done now\. Calm is still on cooldown for (59|60) seconds\."
        )
        self.assertEqual(self.depth(), 2)

    def test_the_last_level_eased_ends_the_feeling_and_keeps_her_reason(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething because {HE_STRUCK_HER}")

        with force_every_check_outcome(self.success):
            told = self.telnet(isaure, "calm")

        self.assertIn("You are calm again.", told)
        self.assertEqual(self.depth(), 0)
        self.assertEqual(self.kindled(isaure), {})
        self.assertEqual(self.declarations(), [("Seething", 1, HE_STRUCK_HER)])

    def test_a_feeling_she_eased_can_be_deepened_again_for_the_usual_cost(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")
        with force_every_check_outcome(self.success):
            self.telnet(isaure, "calm")
        self.assertEqual(self.depth(), 2)

        told = self.telnet(isaure, f"feel Seething because {THE_TOAST_WAS_A_LIE}")

        self.assertIn(f"You feel seething. Depth 3/3. Cost: {ONE_LEVEL} mental fatigue.", told)
        self.assertEqual(self.depth(), 3)
        self.assertEqual(self.tired(isaure), 4 * ONE_LEVEL)

    def test_someone_with_nothing_to_calm_is_refused(self) -> None:
        self.assertIn("That cannot be done now.", self.telnet(self.tamsin(), "calm"))

    def test_her_page_lists_the_feeling_and_its_calm_button_rolls(self) -> None:
        isaure = self.isaure()
        self.telnet(isaure, f"feel Seething depth 2 because {HE_STRUCK_HER}")

        row = self.own_row()
        self.assertEqual(
            (row["is_feeling"], row["severity"], row["max_stacks"], row["feeling_reason"]),
            (True, 2, 3, HE_STRUCK_HER),
        )
        self.assertTrue(row["can_calm"])
        self.assertFalse(row["can_break_free"])

        with force_every_check_outcome(self.success):
            calmed = self.web(isaure, "calm_self", condition_name="Seething Heart")

        self.assertTrue(calmed.detail.success, calmed.detail.message)
        self.assertEqual(calmed.detail.message, "You calm down a little.")
        self.assertEqual(self.own_row()["severity"], 1)

    def test_a_friends_calm_eases_as_far_as_the_staff_row_says(self) -> None:
        isaure, tamsin = self.isaure(), self.tamsin()
        self.band(self.success, BreakFreeOutcome.WEAKENED, 2)
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")

        asked = self.telnet(tamsin, "calm Isaure")
        self.assertIn("Awaiting their response", asked)
        with force_every_check_outcome(self.success):
            self.telnet(isaure, "accept")

        self.assertEqual(self.depth(), 1)
        self.assertEqual(self.kindled(isaure)["Fury"]["strength_name"], "Faint")

    def test_a_friends_great_roll_ends_the_feeling_when_the_row_says_free(self) -> None:
        isaure, tamsin = self.isaure(), self.tamsin()
        self.band(self.critical, BreakFreeOutcome.SHATTERED)
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")

        self.telnet(tamsin, "calm Isaure")
        with force_every_check_outcome(self.critical):
            self.telnet(isaure, "accept")

        self.assertEqual(self.depth(), 0)
        self.assertEqual(self.kindled(isaure), {})

    def test_a_friends_failed_calm_holds_when_the_row_says_holds(self) -> None:
        isaure, tamsin = self.isaure(), self.tamsin()
        self.band(self.failure, BreakFreeOutcome.HELD)
        self.telnet(isaure, f"feel Seething depth 2 because {HE_STRUCK_HER}")

        self.telnet(tamsin, "calm Isaure")
        with force_every_check_outcome(self.failure):
            self.telnet(isaure, "accept")

        self.assertEqual(self.depth(), 2)

    def test_with_no_row_a_friends_success_ends_the_feeling_as_it_ends_berserk(self) -> None:
        isaure, tamsin = self.isaure(), self.tamsin()
        self.telnet(isaure, f"feel Seething depth 3 because {HE_STRUCK_HER}")

        self.telnet(tamsin, "calm Isaure")
        with force_every_check_outcome(self.success):
            self.telnet(isaure, "accept")

        self.assertEqual(self.depth(), 0)


class TheFeelingRowReadsHerWords(_Feeling):
    """The read that fills the composer's Feeling row (#5614)."""

    def words(self, character) -> dict[str, dict]:
        response = self.rest(character).get(
            MOOD_CHOICES, {"character_sheet": self.isaure().sheet_data.pk}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return {row["name"]: row for row in response.json()["results"]}

    def test_each_word_says_its_kind_its_cost_what_it_kindles_and_how_deep_she_is(self) -> None:
        isaure = self.isaure()
        self.assertEqual(
            self.words(isaure)["Seething"],
            {
                "id": self.word_pks["Seething"],
                "name": "Seething",
                "fatigue_category": "mental",
                "level_cost": ONE_LEVEL,
                "description": SEETHING_TEXT,
                "resonance_names": ["Fury"],
                "carried": 0,
                "cap": 3,
            },
        )
        self.assertEqual(
            self.words(isaure)["Content"],
            {
                "id": self.word_pks["Content"],
                "name": "Content",
                "fatigue_category": "",
                "level_cost": 0,
                "description": "",
                "resonance_names": [],
                "carried": 0,
                "cap": 0,
            },
        )

        self.feel_on_a_pose("Seething", HE_STRUCK_HER, depth=2)

        self.assertEqual(self.words(isaure)["Quiet Fury"]["carried"], 2)
        self.assertEqual(list(self.words(isaure)), ["Seething", "Quiet Fury", "Content"])

    def test_a_resonance_no_own_feeling_row_reaches_is_not_named(self) -> None:
        for row in KindlingSituation.objects.filter(situation=Situation.OWN_FEELING):
            row.is_active = False
            row.save()

        self.assertEqual(self.words(self.isaure())["Seething"]["resonance_names"], [])

    def test_staff_read_anyones_words(self) -> None:
        staff = self.api(AccountFactory(is_staff=True))

        response = staff.get(MOOD_CHOICES, {"character_sheet": self.isaure().sheet_data.pk})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(
            [row["name"] for row in response.json()["results"]],
            ["Seething", "Quiet Fury", "Content"],
        )
