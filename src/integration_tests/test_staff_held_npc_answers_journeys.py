"""Journeys for a Story NPC that a staff account holds answering for itself (#5439).

Before #5439 every Story NPC took whatever a player character did to it: a social action
resolved the moment it was sent, and no consent setting was read (ADR-4418). A staff member's
Story NPC carries other players' stories, so the owner ruled one exception: a Story NPC that a
staff account holds is asked first, as a player character is. A Story NPC that a GM or a Guide
holds, and one nobody holds, behave as before.

The scene is The Lantern, on the game's own seeded groups and social actions. Hobb and Wat are
player characters. Galleron is a Story NPC a staff member plays, Tam a Story NPC a GM plays and
Old Marta a Story NPC nobody holds. Each journey types what a player types, or sends what the
web client sends. The expected sentences and states come from the spec on #5439 and the
rulings of 2026-12-07, not from what the code prints:

- a request to a staff-held NPC waits, also while the staff member is offline;
- a closed action is absent from the sender's menu and reads "<target> is not receptive.";
- a GM-held NPC and an unheld NPC resolve at once;
- handing the NPC to a Guide ends the protection, and taking it back restores it.
"""

from __future__ import annotations

from unittest import mock

from django.test import tag
from rest_framework import status

from actions.models import ActionTemplate
from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GuideProfileFactory, seed_default_gm_level_caps
from world.roster.factories import RosterEntryFactory, RosterFactory
from world.roster.models import RosterEntry
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import create_action_request
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.consent import seed_social_consent_categories
from world.seeds.modifier_values import (
    seed_check_level_baselines,
    seed_check_scale_config,
    seed_level_seam_tables,
    seed_level_tiers,
)
from world.seeds.social_actions import ensure_social_action_templates

NOT_RECEPTIVE_GALLERON = "Galleron is not receptive."
UNTAGGED_REFUSAL = "That action can't be used on a player character yet."
WAITING = r"Awaiting their response \(request #\d+\)\."
RESIST_ONLY = "You can resist this, but not refuse it."
REGARD_LINE = "Captain Vael's regard for you warms slightly."
# The social check types the seed reads; the seed skips a template whose check is missing.
SOCIAL_CHECK_NAMES = (
    "Seduction",
    "Intimidation",
    "Persuasion",
    "Deceive",
    "Performance",
    "Presence",
    "Con",
)


def persona_of(character):
    return character.sheet_data.primary_persona


def seed_social_actions() -> None:
    """The game's own social actions and consent groups, as a fresh database gets them."""
    for name in SOCIAL_CHECK_NAMES:
        CheckTypeFactory(name=name)
    ensure_social_action_templates()
    seed_social_consent_categories()
    # A Story NPC's social action also needs the check a target resists it with, the way
    # staff author it (the "npc-resist-checks" required-content row).
    composure = CheckTypeFactory(name="Composure")
    for template in ActionTemplate.objects.filter(name__in=["Intimidate", "Flirt"]):
        template.resist_check_type = composure
        template.save()


@tag("regression")
class AStaffHeldNpcAnswersForItself(JourneyCase):
    """The Lantern: Galleron is staff-held, Tam is GM-held, Old Marta is held by nobody."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.wat = self.make_player("Wat", room=self.room)
        npc_shelf = RosterFactory(roster_type=RosterType.NPC)
        self.galleron = self.make_player("Galleron", room=self.room)
        self.galleron.sheet_data.roster_entry.move_to_roster(npc_shelf)
        staff = self.account_of(self.galleron)
        staff.is_staff = True
        staff.save()
        self.tam = self.make_player("Tam", room=self.room)
        self.tam.sheet_data.roster_entry.move_to_roster(npc_shelf)
        self.marta = CharacterFactory(db_key="Old Marta", location=self.room)
        CharacterSheetFactory(character=self.marta)
        RosterEntryFactory(character_sheet__character=self.marta, roster=npc_shelf)
        self.scene = SceneFactory(room=self.room)
        for played in (self.hobb, self.wat, self.galleron, self.tam):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(played))
        seed_social_actions()
        # An accepted action awards the social-engagement kudos, which the SQLite tier lacks.
        self.seed_social_engagement()

    # -- what each persona sees and does -------------------------------------------------

    def requests(self) -> int:
        return SceneActionRequest.objects.count()

    def listed(self, viewer, target) -> set[str]:
        """The names of the scene actions ``viewer``'s menu for ``target`` lists."""
        url = f"/api/actions/characters/{viewer.pk}/personas/{persona_of(target).pk}/menu/"
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return {row["display_name"] for row in response.json()["scene_actions"]}

    def post_request(self, sender, target, action_key: str, **extra):
        """A hand-written ``POST /api/action-requests/`` as the web client sends one."""
        return self.api(self.account_of(sender)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(sender).pk,
                "target_persona": persona_of(target).pk,
                "action_key": action_key,
                **extra,
            },
            format="json",
        )

    # -- rule 2: the prompt ---------------------------------------------------------------

    def test_a_flirt_at_a_staff_held_npc_waits_and_the_staff_member_denies_it(self) -> None:
        """Regression for #5439. Hobb's Flirt is held for Galleron's player, who says no."""
        told = self.telnet(self.hobb, "flirt Galleron")

        self.assertRegex(told, WAITING)
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)

        told = self.telnet(self.galleron, "deny")

        self.assertIn("You deny the action against you.", told)
        request.refresh_from_db()
        self.assertEqual(request.status, ActionRequestStatus.DENIED)
        self.assertIsNone(request.result_interaction_id)

    def test_the_staff_member_accepts_at_a_difficulty_of_their_own_choosing(self) -> None:
        """Regression for #5439. The staff member picks the difficulty, as a player does."""
        self.telnet(self.hobb, "flirt Galleron")
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)

        told = self.telnet(self.galleron, "accept/hard")

        self.assertIn("You accept the action against you.", told)
        request.refresh_from_db()
        self.assertNotEqual(request.status, ActionRequestStatus.PENDING)
        self.assertEqual(request.difficulty_choice, "hard")

    def test_a_plain_accept_is_as_hard_as_the_same_action_on_a_gm_held_npc(self) -> None:
        """Regression for #5439. The NPC's resist rating does not change with who holds it.

        Galleron and Tam are built alike. The staff member accepts with no difficulty and no
        resist effort, so Hobb's Flirt meets the difficulty it meets against Tam.
        """
        # A level opposes with nothing until its baseline rows exist, as on a seeded game.
        seed_level_seam_tables()
        seed_check_scale_config()
        seed_check_level_baselines()
        seed_level_tiers()
        self.telnet(self.hobb, "flirt Tam")
        self.telnet(self.hobb, "flirt Galleron")
        self.telnet(self.galleron, "accept")

        to_tam = SceneActionRequest.objects.get(target_persona=persona_of(self.tam))
        to_galleron = SceneActionRequest.objects.get(target_persona=persona_of(self.galleron))
        self.assertNotEqual(to_galleron.status, ActionRequestStatus.PENDING)
        self.assertEqual(to_galleron.resolved_difficulty, to_tam.resolved_difficulty)

    def test_a_request_sent_from_the_web_waits_too(self) -> None:
        """Regression for #5439. The web client's request is held like the typed command."""
        response = self.post_request(self.hobb, self.galleron, "flirt")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(SceneActionRequest.objects.get().status, ActionRequestStatus.PENDING)

    def test_a_request_waits_while_the_staff_member_is_offline(self) -> None:
        """Regression for #5439. Holding the NPC is what counts, not being connected."""
        # Logging off clears the puppet's account, as Evennia's ``unpuppet_object`` does.
        self.galleron.db_account = None
        self.galleron.save()

        told = self.telnet(self.hobb, "flirt Galleron")

        self.assertRegex(told, WAITING)
        self.assertEqual(SceneActionRequest.objects.get().status, ActionRequestStatus.PENDING)

    def test_a_gm_held_npc_and_an_unheld_npc_still_resolve_at_once(self) -> None:
        """The rule ADR-4418 set is unchanged for every Story NPC that staff does not hold."""
        for name in ("Tam", "Old Marta"):
            # The typed command's answer ends "Awaiting their response" for every target, so
            # the request's own state is what shows that nothing waits.
            self.telnet(self.hobb, f"flirt {name}")
        statuses = set(SceneActionRequest.objects.values_list("status", flat=True))
        self.assertEqual(self.requests(), 2)
        self.assertNotIn(ActionRequestStatus.PENDING, statuses)

    def test_a_boon_ask_waits_for_the_staff_member(self) -> None:
        """Regression for #5439. A Boon ask is answered by the staff member, not a cost band."""
        boon = {"kind": "deed", "deed_text": "Speak for me before the magistrate."}

        held = self.post_request(self.hobb, self.galleron, "boon", boon=boon)
        at_once = self.post_request(self.hobb, self.tam, "boon", boon=boon)

        self.assertEqual(held.status_code, status.HTTP_201_CREATED)
        self.assertEqual(at_once.status_code, status.HTTP_201_CREATED)
        to_galleron = SceneActionRequest.objects.get(target_persona=persona_of(self.galleron))
        to_tam = SceneActionRequest.objects.get(target_persona=persona_of(self.tam))
        self.assertEqual(to_galleron.status, ActionRequestStatus.PENDING)
        self.assertNotEqual(to_tam.status, ActionRequestStatus.PENDING)

    # -- rule 2: the consent settings -----------------------------------------------------

    def test_closing_romantic_hides_flirt_and_refuses_the_typed_command(self) -> None:
        """Regression for #5439. Galleron's Romantic setting binds the sender."""
        self.assertLessEqual({"Flirt", "Seduce"}, self.listed(self.hobb, self.galleron))

        self.telnet(self.galleron, "consent category romantic=whitelist")

        listed = self.listed(self.hobb, self.galleron)
        self.assertFalse({"Flirt", "Seduce"} & listed)
        self.assertIn("Intimidate", listed)
        told = self.telnet(self.hobb, "flirt Galleron")
        self.assertEqual(told.strip(), NOT_RECEPTIVE_GALLERON)
        refused = self.post_request(self.hobb, self.galleron, "flirt")
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(refused.json(), {"detail": [NOT_RECEPTIVE_GALLERON]})
        self.assertEqual(self.requests(), 0)

    def test_a_blacklisted_sender_reads_the_same_line_and_another_sender_is_admitted(self) -> None:
        """Regression for #5439. The staff member's blacklist holds against one sender only."""
        self.telnet(self.hobb, "flirt Galleron")
        told = self.telnet(self.galleron, "deny/blacklist")
        self.assertIn("They can no longer target you with actions of this kind.", told)

        told = self.telnet(self.hobb, "flirt Galleron")

        self.assertEqual(told.strip(), NOT_RECEPTIVE_GALLERON)
        self.assertNotIn("Flirt", self.listed(self.hobb, self.galleron))
        self.assertIn("Flirt", self.listed(self.wat, self.galleron))
        self.assertRegex(self.telnet(self.wat, "flirt Galleron"), WAITING)

    def test_the_master_switch_closes_every_social_action_on_the_npc(self) -> None:
        """Regression for #5439. The staff member's master switch reads as it does for a player."""
        self.telnet(self.galleron, "consent off")

        told = self.telnet(self.hobb, "intimidate Galleron")

        self.assertEqual(told.strip(), NOT_RECEPTIVE_GALLERON)
        self.assertEqual(self.requests(), 0)

    def test_an_action_with_no_group_is_refused_against_a_staff_held_npc(self) -> None:
        """Regression for #5439. With no group no setting stands in front of the action."""
        seduce = ActionTemplate.objects.get(name="Seduce")
        seduce.consent_category = None
        seduce.save()

        told = self.telnet(self.hobb, "seduce Galleron")
        to_tam = self.telnet(self.hobb, "seduce Tam")

        self.assertEqual(told.strip(), UNTAGGED_REFUSAL)
        self.assertNotIn(UNTAGGED_REFUSAL, to_tam)
        self.assertEqual(self.requests(), 1)

    def test_a_staff_held_npc_named_as_an_extra_target_is_asked_too(self) -> None:
        """Regression for #5439. Each target is asked or not by who holds it."""
        # No social action takes a group over the API yet, so the extra rows are set up
        # through the service; the answer is still sent to the respond endpoint.
        action_request = create_action_request(
            scene=self.scene,
            initiator_persona=persona_of(self.hobb),
            target_persona=persona_of(self.wat),
            action_key="deceive",
            additional_target_personas=[persona_of(self.galleron), persona_of(self.tam)],
        )

        rows = {row.target_persona.name: row for row in action_request.additional_targets.all()}
        self.assertEqual(rows["Galleron"].status, ActionRequestStatus.PENDING)
        self.assertNotEqual(rows["Tam"].status, ActionRequestStatus.PENDING)

        denied = self.api(self.account_of(self.galleron)).post(
            f"/api/action-requests/{action_request.pk}/respond/",
            {"decision": "deny", "target_persona_id": persona_of(self.galleron).pk},
            format="json",
        )

        self.assertEqual(denied.status_code, status.HTTP_200_OK)
        self.assertEqual(denied.json()["status"], "denied")

    # -- the Privacy page's first write -----------------------------------------------------

    def _tenure_id(self, character) -> int:
        return character.sheet_data.roster_entry.current_tenure.pk

    def test_the_pause_switch_works_for_a_character_with_no_settings_row(self) -> None:
        """Regression for #5439. The Privacy page's first write answered 500 for everyone.

        The page sends the tenure alone the first time the pause switch is used, and reads
        the row back before it sends the switch's new position. With no row made, the page
        never listed the consent groups, for a player or for a staff member's NPC.
        """
        for character in (self.hobb, self.galleron):
            created = self.api(self.account_of(character)).post(
                "/api/consent/preferences/",
                {"tenure": self._tenure_id(character)},
                format="json",
            )

            self.assertEqual(created.status_code, status.HTTP_201_CREATED)
            self.assertIs(created.json()["allow_social_actions"], True)

        paused = self.api(self.account_of(self.galleron)).patch(
            f"/api/consent/preferences/{created.json()['id']}/",
            {"allow_social_actions": False},
            format="json",
        )

        self.assertEqual(paused.status_code, status.HTTP_200_OK)
        told = self.telnet(self.hobb, "flirt Galleron")
        self.assertEqual(told.strip(), NOT_RECEPTIVE_GALLERON)

    def test_a_tenure_only_write_does_not_resume_a_paused_character(self) -> None:
        """A stale page's first write must not undo a pause (#5439).

        Hobb pauses his character in one tab. A second tab that loaded before the pause
        still believes he has no settings row, and sends the tenure alone.
        """
        self.telnet(self.hobb, "consent off")

        stale = self.api(self.account_of(self.hobb)).post(
            "/api/consent/preferences/",
            {"tenure": self._tenure_id(self.hobb)},
            format="json",
        )

        # One row per tenure: the second create is refused and the pause stands.
        self.assertEqual(stale.status_code, status.HTTP_400_BAD_REQUEST)
        told = self.telnet(self.wat, "flirt Hobb")
        self.assertEqual(told.strip(), "Hobb is not receptive.")

    # -- a GM-held NPC acting on a staff-held NPC -----------------------------------------

    def test_a_gm_held_npc_may_intimidate_a_staff_held_npc_that_closed_antagonism(self) -> None:
        """Regression for #5439. As for a player character: resisted, but not refusable."""
        self.telnet(self.galleron, "consent category antagonism=friends")

        told = self.telnet(self.tam, "intimidate Galleron")

        self.assertNotIn(NOT_RECEPTIVE_GALLERON, told)
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)
        self.assertIn(RESIST_ONLY, self.telnet(self.galleron, "deny"))
        request.refresh_from_db()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)

    def test_a_gm_held_npcs_romance_is_refused_when_romantic_is_closed(self) -> None:
        """Regression for #5439. Romantic is the one group refusable from an NPC."""
        self.telnet(self.galleron, "consent category romantic=whitelist")

        told = self.telnet(self.tam, "flirt Galleron")

        self.assertIn(NOT_RECEPTIVE_GALLERON, told)
        self.assertEqual(self.requests(), 0)

    # -- what stays: a staff-held NPC still acts as an NPC --------------------------------

    def test_a_staff_held_npc_still_acts_on_a_player_as_an_npc(self) -> None:
        """A player who closed antagonism resists Galleron's Intimidate and cannot refuse it."""
        self.telnet(self.hobb, "consent category antagonism=friends")

        told = self.telnet(self.galleron, "intimidate Hobb")

        self.assertNotIn("Hobb is not receptive.", told)
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)
        self.assertIn(RESIST_ONLY, self.telnet(self.hobb, "deny"))


@tag("regression")
class HandingAStaffHeldNpcToAGuide(JourneyCase):
    """Ravenna is staff and owns Captain Vael; Ilsa is a Guide; Ysmay is a player character."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("Low Gate")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.staff = self.account_of(self.ravenna)
        self.staff.is_staff = True
        self.staff.save()
        self.ilsa = self.make_player("Ilsa", room=self.room)
        GuideProfileFactory(account=self.account_of(self.ilsa))
        self.ysmay = self.make_player("Ysmay", room=self.room)

        minted = self.web(
            self.ravenna, "mint_story_npc", name="Captain Vael", description="A grizzled officer."
        )
        self.assertTrue(minted.detail.success, minted.detail.message)
        self.entry = RosterEntry.objects.get(pk=minted.detail.data["roster_entry_id"])
        self.vael = self.entry.character_sheet.character
        self.vael.location = self.room
        self.vael.save()

        self.scene = SceneFactory(room=self.room, name="The Siege at Low Gate")
        SceneParticipationFactory(scene=self.scene, account=self.staff, is_gm=True, is_owner=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.ysmay))
        seed_social_actions()
        self.seed_social_engagement()

    def _latest(self) -> SceneActionRequest:
        return SceneActionRequest.objects.order_by("-pk").first()

    def test_lending_ends_the_protection_and_taking_back_restores_it(self) -> None:
        """Regression for #5439. The protection follows the account that plays the NPC."""
        self.assertRegex(self.telnet(self.ysmay, "flirt Captain Vael"), WAITING)
        waiting = self._latest()
        self.assertEqual(waiting.status, ActionRequestStatus.PENDING)

        offered = self.web(
            self.ravenna,
            "offer_npc",
            roster_entry_id=self.entry.pk,
            guide_account_id=self.account_of(self.ilsa).pk,
        )
        self.assertTrue(offered.detail.success, offered.detail.message)
        loan_id = offered.detail.data["loan_id"]
        accepted = self.web(self.ilsa, "answer_npc_loan", loan_id=loan_id, accept=True)
        self.assertTrue(accepted.detail.success, accepted.detail.message)

        self.telnet(self.ysmay, "intimidate Captain Vael")

        self.assertNotEqual(self._latest().status, ActionRequestStatus.PENDING)
        # The request that was already waiting keeps waiting for whoever plays the NPC.
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, ActionRequestStatus.PENDING)

        taken = self.web(self.ravenna, "take_back_npc", loan_id=loan_id)
        self.assertTrue(taken.detail.success, taken.detail.message)

        self.assertRegex(self.telnet(self.ysmay, "persuade Captain Vael"), WAITING)
        self.assertEqual(self._latest().status, ActionRequestStatus.PENDING)


@tag("regression")
class AStaffMemberBorrowsAGmsNpc(JourneyCase):
    """Ravenna is a GM and owns Captain Vael; Ilsa is staff and a Guide; Ysmay is a player."""

    def setUp(self) -> None:
        super().setUp()
        seed_default_gm_level_caps()
        self.room = self.make_room("Low Gate")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.gm = self.account_of(self.ravenna)
        GMProfileFactory(account=self.gm, level=GMLevel.JUNIOR)
        self.ilsa = self.make_player("Ilsa", room=self.room)
        self.staff = self.account_of(self.ilsa)
        self.staff.is_staff = True
        self.staff.save()
        GuideProfileFactory(account=self.staff)
        self.ysmay = self.make_player("Ysmay", room=self.room)

        minted = self.web(
            self.ravenna, "mint_story_npc", name="Captain Vael", description="A grizzled officer."
        )
        self.assertTrue(minted.detail.success, minted.detail.message)
        self.entry = RosterEntry.objects.get(pk=minted.detail.data["roster_entry_id"])
        self.vael = self.entry.character_sheet.character
        self.vael.location = self.room
        self.vael.save()

        self.scene = SceneFactory(room=self.room, name="The Siege at Low Gate")
        SceneParticipationFactory(scene=self.scene, account=self.gm, is_gm=True, is_owner=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.ysmay))
        seed_social_actions()
        self.seed_social_engagement()

    def _latest(self) -> SceneActionRequest:
        return SceneActionRequest.objects.order_by("-pk").first()

    def test_the_borrower_is_asked_and_reads_no_line_meant_for_the_sender(self) -> None:
        """Regression for #5439. A loan to staff starts the protection, and staff answers."""
        self.telnet(self.ysmay, "flirt Captain Vael")
        self.assertNotEqual(self._latest().status, ActionRequestStatus.PENDING)

        offered = self.web(
            self.ravenna,
            "offer_npc",
            roster_entry_id=self.entry.pk,
            guide_account_id=self.staff.pk,
        )
        self.assertTrue(offered.detail.success, offered.detail.message)
        accepted = self.web(
            self.ilsa, "answer_npc_loan", loan_id=offered.detail.data["loan_id"], accept=True
        )
        self.assertTrue(accepted.detail.success, accepted.detail.message)

        self.assertRegex(self.telnet(self.ysmay, "persuade Captain Vael"), WAITING)
        waiting = self._latest()
        self.assertEqual(waiting.status, ActionRequestStatus.PENDING)

        # The line about the NPC's regard is written to the sender. The roll is stood in for
        # so that the line exists whatever the dice say.
        with mock.patch(
            "world.npc_services.social_disposition.apply_social_disposition_delta",
            return_value=REGARD_LINE,
        ):
            answered = self.api(self.staff).post(
                f"/api/action-requests/{waiting.pk}/respond/",
                {"decision": "accept"},
                format="json",
            )

        self.assertEqual(answered.status_code, status.HTTP_200_OK)
        waiting.refresh_from_db()
        self.assertNotEqual(waiting.status, ActionRequestStatus.PENDING)
        self.assertIsNone(answered.json()["result"]["disposition_message"])
