"""Journeys for a player's consent settings binding social actions (#5412).

Ysmay sets who may use each group of social actions on her character. Before #5412 those
settings stopped nothing for a registered social action: the request service read no setting,
so a sender her settings excluded still opened a request and the target was asked anyway.

The scene is The Lantern, on the game's own seeded groups and social actions. Ysmay, Hobb and
Wat are player characters and nobody is anybody's friend. Tam is a Story NPC that a GM plays.
Each journey types what a player types, or sends what the web client sends, and asserts what
the sender was told and what the rows hold. The expected sentences come from the spec and the
maintainer's rulings, not from what the code prints:

- the refusal is the one neutral line "<target> is not receptive.", whatever closed the action;
- a closed action is absent from the sender's menu for that character, never present and grey;
- a blacklist row refuses the player in every mode, under any face of theirs (#5403);
- a whitelist and a friendship read a disguise as a stranger;
- antagonism is open until the player closes it, while framing, disfavor and theft stay closed.
"""

from __future__ import annotations

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionCategory
from actions.factories import ActionTemplateFactory
from actions.models import ActionTemplate
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.combat.models import DuelChallenge
from world.consent.models import SocialConsentBlacklist
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemInstance
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import BlockContactFlag, Persona
from world.scenes.services import record_persona_discovery
from world.secrets.models import Secret
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import ensure_social_action_templates
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import StandingDeclaration

NOT_RECEPTIVE_YSMAY = "Ysmay is not receptive."
NOT_RECEPTIVE_WAT = "Wat is not receptive."
TREAT_REASON = "Nothing you can treat on them right now."
SCANDAL_REFUSAL = (
    "Wat has not opened themselves to being antagonised. You can't manufacture a scandal "
    "against them."
)
THEFT_REFUSAL = "You can't bring yourself to take that."
DISFAVOR_REFUSAL = (
    "They have not opened themselves to being antagonised. "
    "You can declare favor, but not disfavor, without their consent."
)
UNTAGGED_REFUSAL = "That action can't be used on a player character yet."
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
# "Calm" was "Restore to Sense" until #5381.
GENERAL_ACTIONS = {"Perform", "Entrance", "Calm"}
BOON_ASKS = {"Boon", "Con a Boon", "Charm a Boon", "Menace a Boon"}


def persona_of(character):
    return character.sheet_data.primary_persona


def sheet_of(character):
    return character.sheet_data


@tag("regression")
class ConsentBindsSocialActions(JourneyCase):
    """The Lantern: Ysmay, Hobb and Wat are player characters; Tam is a Story NPC."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.wat = self.make_player("Wat", room=self.room)
        self.tam = self.make_player("Tam", room=self.room)
        self.tam.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        self.scene = SceneFactory(room=self.room)
        for player in (self.ysmay, self.hobb, self.wat, self.tam):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        for name in SOCIAL_CHECK_NAMES:
            CheckTypeFactory(name=name)
        ensure_social_action_templates()
        seed_social_consent_categories()
        # An accepted action awards the social-engagement kudos, which the SQLite tier lacks.
        self.seed_social_engagement()
        # A Story NPC's social action also needs the check a player character resists it
        # with, the way staff author it (the "npc-resist-checks" required-content row).
        composure = CheckTypeFactory(name="Composure")
        for template in ActionTemplate.objects.filter(name__in=["Intimidate", "Flirt"]):
            template.resist_check_type = composure
            template.save()

    # -- what each persona sees and does -------------------------------------------------

    def requests(self) -> int:
        return SceneActionRequest.objects.count()

    def menu(self, viewer, target) -> dict:
        """The persona menu ``viewer`` reads for ``target`` through the REST endpoint."""
        url = f"/api/actions/characters/{viewer.pk}/personas/{persona_of(target).pk}/menu/"
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.json()

    def listed(self, viewer, target) -> set[str]:
        """The names of the scene actions ``viewer``'s menu for ``target`` lists."""
        return {row["display_name"] for row in self.menu(viewer, target)["scene_actions"]}

    def post_request(self, sender, target_persona: Persona, action_key: str):
        """A hand-written ``POST /api/action-requests/`` as the web client sends one."""
        return self.api(self.account_of(sender)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(sender).pk,
                "target_persona": target_persona.pk,
                "action_key": action_key,
            },
            format="json",
        )

    def ysmay_closes_romantic_to_a_whitelist_holding_wat(self) -> None:
        """Ysmay: Romantic is her whitelist alone, and Wat is on it."""
        self.telnet(self.ysmay, "consent category romantic=whitelist")
        self.telnet(self.ysmay, "consent whitelist add Wat to romantic")

    # -- behaviour 1: a group setting closes the action on telnet -------------------------

    def test_a_closed_romantic_group_refuses_seduce_and_tells_ysmay_nothing(self) -> None:
        """Regression for #5412. Hobb is not on Ysmay's whitelist, so Seduce is refused."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()
        told_before = self.said(self.ysmay)

        told = self.telnet(self.hobb, "seduce Ysmay")

        self.assertIn(NOT_RECEPTIVE_YSMAY, told)
        self.assertNotIn("You try to seduce Ysmay.", told)
        self.assertEqual(self.requests(), 0)
        self.assertEqual(self.said(self.ysmay), told_before)

    def test_closing_antagonism_refuses_every_action_beneath_it(self) -> None:
        """Regression for #5412. One All Antagonism setting closes Intimidate, Persuade, Deceive."""
        self.telnet(self.ysmay, "consent category antagonism=friends")

        for line in ("intimidate Ysmay", "persuade Ysmay", "deceive Ysmay"):
            with self.subTest(line=line):
                told = self.telnet(self.hobb, line)
                self.assertIn(NOT_RECEPTIVE_YSMAY, told)
                self.assertNotIn("You try to", told)
        self.assertEqual(self.requests(), 0)

    # -- behaviour 2: the blacklist and the master switch give the same line --------------

    def test_a_blacklist_row_and_the_master_switch_refuse_with_the_same_line(self) -> None:
        """Regression for #5412. Whitelist mode, then Everyone, then the master switch off."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()
        # Wat is on her whitelist, so his Seduce reaches her and waits for her answer.
        told = self.telnet(self.wat, "seduce Ysmay")
        self.assertRegex(
            told, r"You try to seduce Ysmay\. Awaiting their response \(request #\d+\)\."
        )
        told = self.telnet(self.ysmay, "deny/blacklist")
        self.assertIn(
            "You deny the action against you. "
            "They can no longer target you with actions of this kind.",
            told,
        )
        refusals = [self.telnet(self.wat, "seduce Ysmay")]

        # Everyone mode: the blacklist row still beats the mode, and a stranger is admitted.
        self.telnet(self.ysmay, "consent category romantic=everyone")
        refusals.append(self.telnet(self.wat, "seduce Ysmay"))
        self.assertRegex(
            self.telnet(self.hobb, "seduce Ysmay"),
            r"You try to seduce Ysmay\. Awaiting their response \(request #\d+\)\.",
        )

        # The master switch closes every social action for everyone, Hobb included.
        self.telnet(self.ysmay, "consent off")
        refusals.append(self.telnet(self.wat, "seduce Ysmay"))
        refusals.append(self.telnet(self.hobb, "seduce Ysmay"))

        for told in refusals:
            self.assertEqual(told.strip(), NOT_RECEPTIVE_YSMAY)
        # Wat's first request and Hobb's: none was added by a refusal.
        self.assertEqual(self.requests(), 2)
        self.assertTrue(SocialConsentBlacklist.objects.filter(category__key="romantic").exists())

    # -- behaviour 3: the menu is per target and a closed action is absent ----------------

    def test_a_closed_action_is_absent_from_the_menu_for_that_target_only(self) -> None:
        """Regression for #5412. Ysmay's Romantic is closed to Hobb; Wat has changed nothing."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        for_ysmay = self.listed(self.hobb, self.ysmay)
        for_wat = self.listed(self.hobb, self.wat)

        self.assertNotIn("Flirt", for_ysmay)
        self.assertNotIn("Seduce", for_ysmay)
        self.assertLessEqual({"Intimidate", "Persuade", "Deceive"}, for_ysmay)
        self.assertLessEqual(GENERAL_ACTIONS, for_ysmay)
        self.assertLessEqual({"Flirt", "Seduce", "Intimidate"}, for_wat)

    def test_a_closed_action_is_absent_and_never_present_but_disabled(self) -> None:
        """Regression for #5412. The menu carries no row at all for a consent-closed action."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        menu = self.menu(self.hobb, self.ysmay)

        everything = [*menu["items"], *menu["scene_actions"]]
        texts = [" ".join(str(value) for value in row.values()).lower() for row in everything]
        for text in texts:
            self.assertNotIn("flirt", text)
            self.assertNotIn("seduce", text)
        # The same scan finds an action she left open, so it would have found a disabled row.
        self.assertTrue(any("intimidate" in text for text in texts))

    def test_antagonism_closed_removes_antagonism_from_the_menu(self) -> None:
        """Regression for #5412. After Ysmay closes antagonism, and then everything."""
        self.telnet(self.ysmay, "consent category antagonism=friends")
        listed = self.listed(self.hobb, self.ysmay)
        self.assertFalse({"Intimidate", "Persuade", "Deceive"} & listed)
        self.assertLessEqual({"Flirt", "Seduce"} | GENERAL_ACTIONS, listed)

        self.telnet(self.ysmay, "consent off")
        menu = self.menu(self.hobb, self.ysmay)
        self.assertEqual(menu["scene_actions"], [])
        # Only the social actions went: the menu still carries Look and its other rows.
        self.assertIn("look", {row["key"] for row in menu["items"]})
        self.assertIn(NOT_RECEPTIVE_YSMAY, self.telnet(self.hobb, "perform Ysmay"))

    # -- behaviour 4: another reason still shows ------------------------------------------

    def test_an_item_unavailable_for_another_reason_keeps_its_reason(self) -> None:
        """Regression for #5412. Treat is present, unavailable, with its own reason."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        treat = next(
            row for row in self.menu(self.hobb, self.ysmay)["items"] if row["key"] == "treat"
        )

        self.assertFalse(treat["available"])
        self.assertEqual(treat["reason"], TREAT_REASON)

    # -- behaviour 5: the request endpoint refuses and writes nothing ---------------------

    def test_a_hand_written_request_is_refused_with_the_one_line_and_writes_nothing(self) -> None:
        """Regression for #5412. Hobb posts a Flirt at Ysmay, whose Romantic is closed."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        response = self.post_request(self.hobb, persona_of(self.ysmay), "flirt")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": [NOT_RECEPTIVE_YSMAY]})
        self.assertEqual(self.requests(), 0)

    # -- behaviour 6: antagonism is open until closed, and framing is not -----------------

    def test_intimidate_is_open_by_default_and_closes_when_antagonism_closes(self) -> None:
        """Regression for #5412. On the new seed Wat has set nothing; then he closes it."""
        told = self.telnet(self.hobb, "intimidate Wat")
        self.assertRegex(
            told, r"You try to intimidate Wat\. Awaiting their response \(request #\d+\)\."
        )
        self.assertEqual(self.requests(), 1)

        self.telnet(self.wat, "consent category antagonism=friends")
        told = self.telnet(self.hobb, "intimidate Wat")

        self.assertIn(NOT_RECEPTIVE_WAT, told)
        self.assertEqual(self.requests(), 1)

    def test_a_stranger_cannot_frame_a_player_with_default_settings(self) -> None:
        """Regression for #5412. Framing reads All Antagonism, which defaults to friends."""
        told = self.telnet(self.hobb, "accuse Wat = he waters the wine")

        self.assertIn(SCANDAL_REFUSAL, told)
        self.assertFalse(Secret.objects.filter(subject_sheet=sheet_of(self.wat)).exists())

    def test_opening_hostile_does_not_open_framing(self) -> None:
        """Regression for #5412. Wat's Hostile setting covers Intimidate only."""
        self.telnet(self.wat, "consent category hostile=everyone")

        told = self.telnet(self.hobb, "accuse Wat = he waters the wine")

        self.assertIn(SCANDAL_REFUSAL, told)
        self.assertFalse(Secret.objects.filter(subject_sheet=sheet_of(self.wat)).exists())

    def test_a_stranger_cannot_declare_disfavor_on_a_player_with_default_settings(self) -> None:
        """Regression for #5412. Declared disfavor reads All Antagonism too."""
        guild = OrganizationFactory(name="The Silver Hand")
        OrganizationMembershipFactory(organization=guild, persona=persona_of(self.hobb), rank=1)
        OrganizationMembershipFactory(organization=guild, persona=persona_of(self.wat), rank=5)

        told = self.telnet(self.hobb, "org disfavor Wat in The Silver Hand=A debtor.")

        self.assertIn(DISFAVOR_REFUSAL, told)
        self.assertNotIn("You declare Wat disfavored", told)
        self.assertFalse(StandingDeclaration.objects.exists())

        # Once Wat opens antagonism the same declaration stands, so his settings refused it
        # and not Hobb's rank.
        self.telnet(self.wat, "consent category antagonism=everyone")
        told = self.telnet(self.hobb, "org disfavor Wat in The Silver Hand=A debtor.")

        self.assertIn("You declare Wat disfavored by The Silver Hand: A debtor.", told)
        self.assertEqual(StandingDeclaration.objects.count(), 1)

    def test_a_stranger_cannot_steal_from_a_player_with_default_settings(self) -> None:
        """Regression for #5412. The theft group stays friends-only by default."""
        purse = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Leather Purse"),
            game_object=ObjectDBFactory(db_key="Leather Purse", location=self.room),
            holder_character_sheet=sheet_of(self.wat),
        )

        told = self.telnet(self.hobb, "steal Leather Purse")

        self.assertIn(THEFT_REFUSAL, told)
        self.assertEqual(
            ItemInstance.objects.get(pk=purse.pk).holder_character_sheet_id, self.wat.pk
        )

        # Once Wat opens the theft group the same purse can be taken, so his settings refused
        # it and not the purse.
        self.telnet(self.wat, "consent category theft=everyone")
        told = self.telnet(self.hobb, "steal Leather Purse")

        self.assertNotIn(THEFT_REFUSAL, told)
        self.assertIn("You take Leather Purse.", told)
        self.assertEqual(
            ItemInstance.objects.get(pk=purse.pk).holder_character_sheet_id, self.hobb.pk
        )

    # -- behaviour 8: an NPC stays open, and an NPC sender's settings still bind ----------

    def test_a_social_action_aimed_at_a_story_npc_resolves_at_once(self) -> None:
        """Regression for #5412. Tam has no settings to read; Hobb's Intimidate is not held."""
        told = self.telnet(self.hobb, "intimidate Tam")

        self.assertIn("You try to intimidate Tam.", told)
        self.assertNotIn("not receptive", told)
        request = SceneActionRequest.objects.get()
        self.assertNotEqual(request.status, ActionRequestStatus.PENDING)
        self.assertLessEqual({"Flirt", "Seduce", "Intimidate"}, self.listed(self.hobb, self.tam))

    def test_a_story_npc_may_intimidate_a_player_who_closed_antagonism(self) -> None:
        """Regression for #5412. Intimidate is not refusable from an NPC, so the GM's NPC acts."""
        self.telnet(self.ysmay, "consent category antagonism=friends")

        told = self.telnet(self.tam, "intimidate Ysmay")

        self.assertIn("You try to intimidate Ysmay.", told)
        self.assertNotIn(NOT_RECEPTIVE_YSMAY, told)
        self.assertEqual(self.requests(), 1)

    def test_a_story_npcs_romance_is_refused_when_her_romantic_group_is_closed(self) -> None:
        """Regression for #5412. Romantic is the one group a player may refuse from an NPC."""
        self.telnet(self.ysmay, "consent category romantic=whitelist")

        told = self.telnet(self.tam, "flirt Ysmay")

        self.assertIn(NOT_RECEPTIVE_YSMAY, told)
        self.assertEqual(self.requests(), 0)

    # -- behaviour 10: a disguise changes nothing the sender can read ---------------------

    def _ysmay_in_a_mask(self) -> Persona:
        self.telnet(self.ysmay, "persona mask Owl Mask")
        return Persona.objects.get(character_sheet=sheet_of(self.ysmay), name="Owl Mask")

    def test_a_whitelisted_friend_is_a_stranger_to_a_disguised_target(self) -> None:
        """Regression for #5412. Hobb is on Ysmay's Romantic whitelist and she is masked."""
        self.telnet(self.ysmay, "consent category romantic=whitelist")
        self.telnet(self.ysmay, "consent whitelist add Hobb to romantic")
        mask = self._ysmay_in_a_mask()

        hobb_menu = {
            row["display_name"]
            for row in self.api(self.account_of(self.hobb))
            .get(f"/api/actions/characters/{self.hobb.pk}/personas/{mask.pk}/menu/")
            .json()["scene_actions"]
        }
        wat_menu = {
            row["display_name"]
            for row in self.api(self.account_of(self.wat))
            .get(f"/api/actions/characters/{self.wat.pk}/personas/{mask.pk}/menu/")
            .json()["scene_actions"]
        }
        hobb_post = self.post_request(self.hobb, mask, "flirt")
        wat_post = self.post_request(self.wat, mask, "flirt")

        self.assertNotIn("Flirt", hobb_menu)
        self.assertLessEqual({"Intimidate", "Persuade"} | GENERAL_ACTIONS, hobb_menu)
        self.assertEqual(hobb_menu, wat_menu)
        self.assertEqual(hobb_post.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(hobb_post.json(), wat_post.json())
        self.assertEqual(hobb_post.json(), {"detail": ["Owl Mask is not receptive."]})
        self.assertEqual(self.requests(), 0)

    def test_a_blacklisted_sender_is_not_stopped_by_the_list_through_a_disguise(self) -> None:
        """Regression for #5412. Everyone mode admits him; a disguise hides the blacklist row."""
        self.telnet(self.ysmay, "consent category romantic=everyone")
        self.telnet(self.ysmay, "consent blacklist add Hobb to romantic")
        mask = self._ysmay_in_a_mask()

        response = self.post_request(self.hobb, mask, "flirt")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.requests(), 1)

    def test_a_sender_who_has_seen_through_the_mask_meets_her_lists_again(self) -> None:
        """Regression for #5412. Once Hobb has seen through it, her whitelist admits him."""
        self.telnet(self.ysmay, "consent category romantic=whitelist")
        self.telnet(self.ysmay, "consent whitelist add Hobb to romantic")
        mask = self._ysmay_in_a_mask()
        record_persona_discovery(
            persona=mask, linked=persona_of(self.ysmay), discovered_by=sheet_of(self.hobb)
        )

        response = self.post_request(self.hobb, mask, "flirt")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    # -- behaviour 11: the face worn decides, never the persona id the client names -------

    def listed_for(self, viewer, persona: Persona) -> set[str]:
        """The scene action names ``viewer``'s menu lists for the persona id it names."""
        url = f"/api/actions/characters/{viewer.pk}/personas/{persona.pk}/menu/"
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return {row["display_name"] for row in response.json()["scene_actions"]}

    def _wears(self, character, face_name: str) -> Persona:
        """``character`` switches to a face it already owns, and the game confirms it."""
        told = self.telnet(character, f"persona {face_name}")
        self.assertIn(face_name, told)
        face = Persona.objects.get(character_sheet=sheet_of(character), name=face_name)
        sheet_of(character).refresh_from_db()
        self.assertEqual(sheet_of(character).active_persona_id, face.pk)
        return face

    def test_naming_her_own_face_while_she_wears_a_mask_reads_as_a_stranger(self) -> None:
        """Regression for #5412. The mask she wears decides, not the persona id Hobb names.

        Hobb is on Ysmay's Romantic whitelist and she wears a mask he has not seen through. A
        client can name her primary persona's id whatever she wears. If her lists answered
        that id, the answer would tell Hobb the mask is Ysmay, so on the menu, on the request
        endpoint and on a direct dispatch he reads exactly what Wat, a stranger, reads. Since
        #5403 a face she is not wearing reaches nobody: the menu lists nothing and every send
        is refused with the line a character out of sight gives.
        """
        self.telnet(self.ysmay, "consent category romantic=whitelist")
        self.telnet(self.ysmay, "consent whitelist add Hobb to romantic")
        self._ysmay_in_a_mask()
        own_face = persona_of(self.ysmay)

        hobb_menu = self.listed_for(self.hobb, own_face)
        wat_menu = self.listed_for(self.wat, own_face)
        hobb_post = self.post_request(self.hobb, own_face, "flirt")
        wat_post = self.post_request(self.wat, own_face, "flirt")
        hobb_dispatch = self.web(self.hobb, "flirt", target_persona_id=own_face.pk)
        wat_dispatch = self.web(self.wat, "flirt", target_persona_id=own_face.pk)

        self.assertEqual(hobb_menu, set())
        self.assertEqual(hobb_menu, wat_menu)
        self.assertEqual(hobb_post.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(hobb_post.json(), {"detail": CANNOT_SEE_THEM_MESSAGE})
        self.assertEqual(hobb_post.json(), wat_post.json())
        # The dispatch reads the id through the person input: the shared not-found line, quoting
        # what was sent.
        self.assertEqual(hobb_dispatch.detail.message, f"'{own_face.pk}' not found.")
        self.assertEqual(hobb_dispatch.detail.message, wat_dispatch.detail.message)
        self.assertEqual(self.requests(), 0)

    def test_naming_a_mask_she_is_not_wearing_does_not_get_past_her_blacklist(self) -> None:
        """Regression for #5412. Wat is blacklisted and names a mask Ysmay owns and is not in.

        Ysmay is barefaced, so nothing hides her from Wat and her blacklist binds him. Since
        #5403 the mask's id reaches nobody while she is not wearing it, Hobb as much as Wat,
        so it is no way round the list. Through the face she wears the list still binds Wat,
        and Hobb, whom she has not listed, is admitted, so that refusal comes from the list.
        """
        self.telnet(self.ysmay, "consent category romantic=everyone")
        self.telnet(self.ysmay, "consent blacklist add Wat to romantic")
        mask = self._ysmay_in_a_mask()
        self._wears(self.ysmay, "Ysmay")

        listed = self.listed_for(self.wat, mask)
        response = self.post_request(self.wat, mask, "flirt")
        dispatch = self.web(self.wat, "flirt", target_persona_id=mask.pk)

        self.assertEqual(listed, set())
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": CANNOT_SEE_THEM_MESSAGE})
        self.assertEqual(dispatch.detail.message, f"'{mask.pk}' not found.")
        self.assertEqual(self.listed_for(self.hobb, mask), set())
        self.assertEqual(self.post_request(self.hobb, mask, "flirt").json(), response.json())
        self.assertEqual(self.requests(), 0)

        own_face = persona_of(self.ysmay)
        listed = self.listed_for(self.wat, own_face)
        self.assertLessEqual({"Intimidate", "Persuade"} | GENERAL_ACTIONS, listed)
        self.assertNotIn("Flirt", listed)
        refused = self.post_request(self.wat, own_face, "flirt")
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(refused.json(), {"detail": [NOT_RECEPTIVE_YSMAY]})
        self.assertEqual(self.requests(), 0)
        self.assertIn("Flirt", self.listed_for(self.hobb, own_face))
        admitted = self.post_request(self.hobb, own_face, "flirt")
        self.assertEqual(admitted.status_code, status.HTTP_201_CREATED)

    def test_a_blacklisted_sender_in_a_mask_is_still_refused(self) -> None:
        """Regression for #5412. A disguise on the sender does not get him past her blacklist.

        Since #5403 (ADR-5403-E) a blacklist row refuses the player whatever face asks, so
        Wat under a mask Ysmay has not seen through is refused though Romantic is open to
        everyone. Hobb, whom she has not listed, is admitted under a mask of his own, so the
        refusal comes from the list and not from the mask.
        """
        self.telnet(self.ysmay, "consent category romantic=everyone")
        self.telnet(self.ysmay, "consent blacklist add Wat to romantic")
        self.assertEqual(self.telnet(self.wat, "flirt Ysmay").strip(), NOT_RECEPTIVE_YSMAY)
        self.telnet(self.wat, "persona mask Fox Mask")

        told = self.telnet(self.wat, "flirt Ysmay")

        self.assertEqual(told.strip(), NOT_RECEPTIVE_YSMAY)
        self.assertEqual(self.requests(), 0)
        self.telnet(self.hobb, "persona mask Hare Mask")
        self.assertRegex(
            self.telnet(self.hobb, "flirt Ysmay"),
            r"You try to flirt with Ysmay\. Awaiting their response \(request #\d+\)\.",
        )
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)
        self.assertEqual(request.initiator_persona.name, "Hare Mask")

    def test_a_whitelisted_sender_in_a_mask_is_refused_like_a_stranger(self) -> None:
        """Regression for #5412. Wat is on her whitelist, and under a mask the list is not read."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()
        self.telnet(self.wat, "persona mask Fox Mask")

        told = self.telnet(self.wat, "flirt Ysmay")
        stranger_told = self.telnet(self.hobb, "flirt Ysmay")

        self.assertEqual(told.strip(), NOT_RECEPTIVE_YSMAY)
        self.assertEqual(told, stranger_told)
        self.assertEqual(self.requests(), 0)
        # Barefaced again, her whitelist admits him: the mask was what refused him.
        self._wears(self.wat, "Wat")
        self.assertRegex(
            self.telnet(self.wat, "flirt Ysmay"),
            r"You try to flirt with Ysmay\. Awaiting their response \(request #\d+\)\.",
        )

    def test_a_friends_named_alter_ego_is_refused_like_a_stranger(self) -> None:
        """Regression for #5412. A named alter ego hides its owner as a mask does.

        Ysmay's Romantic group is friends-only and Hobb is her friend. If his alter ego's Flirt
        went through, Ysmay would learn that a friend of hers plays the Grey Pilgrim. So the
        alter ego reads what Wat, a stranger, reads, and Hobb's own face is admitted.
        """
        self.telnet(self.ysmay, "friend Hobb")
        self.telnet(self.ysmay, "consent category romantic=friends")
        self.telnet(self.hobb, "persona create Grey Pilgrim")
        self._wears(self.hobb, "Grey Pilgrim")

        told = self.telnet(self.hobb, "flirt Ysmay")
        stranger_told = self.telnet(self.wat, "flirt Ysmay")

        self.assertEqual(told.strip(), NOT_RECEPTIVE_YSMAY)
        self.assertEqual(told, stranger_told)
        self.assertEqual(self.requests(), 0)
        self._wears(self.hobb, "Hobb")
        self.assertRegex(
            self.telnet(self.hobb, "flirt Ysmay"),
            r"You try to flirt with Ysmay\. Awaiting their response \(request #\d+\)\.",
        )

    def test_a_whitelisted_friend_is_a_stranger_to_her_named_alter_ego(self) -> None:
        """Regression for #5412. Hobb is on her whitelist and she acts as a named alter ego.

        An alter ego's tie to its owner stays hidden. If her whitelist admitted Hobb at Lady
        Grey, he would learn that Lady Grey is Ysmay, so he reads what a stranger reads.
        """
        self.telnet(self.ysmay, "consent category romantic=whitelist")
        self.telnet(self.ysmay, "consent whitelist add Hobb to romantic")
        self.telnet(self.ysmay, "persona create Lady Grey")
        alter_ego = self._wears(self.ysmay, "Lady Grey")

        hobb_menu = self.listed_for(self.hobb, alter_ego)
        wat_menu = self.listed_for(self.wat, alter_ego)
        hobb_post = self.post_request(self.hobb, alter_ego, "flirt")
        wat_post = self.post_request(self.wat, alter_ego, "flirt")

        self.assertLessEqual({"Intimidate", "Persuade"} | GENERAL_ACTIONS, hobb_menu)
        self.assertNotIn("Flirt", hobb_menu)
        self.assertEqual(hobb_menu, wat_menu)
        self.assertEqual(hobb_post.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(hobb_post.json(), {"detail": ["Lady Grey is not receptive."]})
        self.assertEqual(hobb_post.json(), wat_post.json())
        self.assertEqual(self.requests(), 0)

    def test_an_action_with_no_group_is_closed_on_every_path_for_a_character_between_players(
        self,
    ) -> None:
        """Regression for #5412. Flirt has lost its consent group and Ysmay has no tenure.

        Her last player's tenure has ended while the character is still puppeted, so she is
        a player character with no settings to read. The request endpoint already refused a
        social action with no consent group at her. The menu and a direct dispatch read the
        same rule: the menu does not list it and the dispatch gives the same sentence.
        """
        flirt = ActionTemplate.objects.get(name="Flirt")
        flirt.consent_category = None
        flirt.save()
        entry = sheet_of(self.ysmay).roster_entry
        tenure = entry.current_tenure
        tenure.end_date = timezone.now()
        tenure.save()
        entry.invalidate_tenure_cache()

        listed = self.listed(self.hobb, self.ysmay)
        post = self.post_request(self.hobb, persona_of(self.ysmay), "flirt")
        dispatch = self.web(self.hobb, "flirt", target_persona_id=persona_of(self.ysmay).pk)

        self.assertLessEqual({"Seduce", "Intimidate"} | GENERAL_ACTIONS, listed)
        self.assertNotIn("Flirt", listed)
        self.assertEqual(post.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(post.json(), {"detail": [UNTAGGED_REFUSAL]})
        self.assertFalse(dispatch.detail.success)
        self.assertEqual(dispatch.detail.message, UNTAGGED_REFUSAL)
        self.assertEqual(self.requests(), 0)

    # -- the Boon asks: never on the menu, and a posted one meets her settings -------------

    def panel(self, viewer) -> set[str]:
        """The names of every action ``viewer``'s action panel lists."""
        url = f"/api/actions/characters/{viewer.pk}/available/?page_size=100"
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return {row["display_name"] for row in response.json()["results"]}

    def post_boon(self, sender, target_persona: Persona):
        """A Boon ask for a deed, as the action panel's form sends one."""
        return self.api(self.account_of(sender)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(sender).pk,
                "target_persona": target_persona.pk,
                "action_key": "boon",
                "boon": {"kind": "deed", "deed_text": "Speak for me before the magistrate."},
            },
            format="json",
        )

    def test_the_menu_lists_no_boon_ask_even_when_she_allows_everything(self) -> None:
        """Regression for #5412. The menu cannot send a Boon ask, so it lists none of the four.

        Ysmay opens antagonism and Romantic to everyone. Hobb's action panel offers the four
        Boon asks and his menu for her lists the other social actions, so the four are missing
        from the menu because the menu leaves them out and not because her settings do.
        """
        self.telnet(self.ysmay, "consent category antagonism=everyone")
        self.telnet(self.ysmay, "consent category romantic=everyone")

        listed = self.listed(self.hobb, self.ysmay)

        self.assertLessEqual(BOON_ASKS, self.panel(self.hobb))
        self.assertFalse(BOON_ASKS & listed)
        self.assertLessEqual({"Flirt", "Seduce", "Intimidate", "Persuade"}, listed)

    def test_a_posted_boon_ask_is_refused_once_she_closes_antagonism(self) -> None:
        """Regression for #5412. A Boon ask with a valid payload reads her settings too."""
        admitted = self.post_boon(self.hobb, persona_of(self.ysmay))
        self.assertEqual(admitted.status_code, status.HTTP_201_CREATED)

        self.telnet(self.ysmay, "consent category antagonism=whitelist")
        refused = self.post_boon(self.hobb, persona_of(self.ysmay))

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(refused.json(), {"detail": [NOT_RECEPTIVE_YSMAY]})
        self.assertEqual(self.requests(), 1)

    # -- a block and an IC mute read exactly as a consent setting does --------------------

    def _the_line_a_consent_setting_gives(self) -> str:
        """What Wat reads when Ysmay's Romantic blacklist refuses his Flirt."""
        self.telnet(self.ysmay, "consent blacklist add Wat to romantic")
        return self.telnet(self.wat, "flirt Ysmay")

    def test_a_block_reads_as_a_consent_setting_and_leaves_the_staff_flag(self) -> None:
        """Regression for #5412. Ysmay blocks Hobb; he reads the line a setting gives.

        His Flirt reached her before the block. After it he reads, byte for byte, what Wat
        reads from her blacklist, no request is written, and staff get the contact flag.
        """
        consent_told = self._the_line_a_consent_setting_gives()
        self.assertEqual(consent_told.strip(), NOT_RECEPTIVE_YSMAY)
        self.assertIn("Awaiting their response", self.telnet(self.hobb, "flirt Ysmay"))
        told = self.telnet(self.ysmay, "block Hobb=He will not take no for an answer.")
        self.assertIn("You have blocked Hobb (account).", told)

        block_told = self.telnet(self.hobb, "flirt Ysmay")
        listed = self.listed(self.hobb, self.ysmay)
        post = self.post_request(self.hobb, persona_of(self.ysmay), "perform")

        self.assertEqual(block_told, consent_told)
        self.assertFalse({"Flirt", "Intimidate", "Perform"} & listed)
        self.assertLessEqual({"Flirt", "Intimidate", "Perform"}, self.listed(self.hobb, self.wat))
        self.assertEqual(post.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(post.json(), {"detail": [NOT_RECEPTIVE_YSMAY]})
        self.assertEqual(self.requests(), 1)
        flag = BlockContactFlag.objects.get()
        self.assertEqual(flag.blocker_account, self.account_of(self.ysmay))
        self.assertEqual(flag.blocked_account, self.account_of(self.hobb))

    def test_an_ic_mute_reads_as_a_consent_setting_and_flags_nothing(self) -> None:
        """Regression for #5412. Ysmay mutes Hobb in character; he reads the same line."""
        consent_told = self._the_line_a_consent_setting_gives()
        self.assertIn("Awaiting their response", self.telnet(self.hobb, "flirt Ysmay"))
        told = self.telnet(self.ysmay, "mute Hobb=ic")
        self.assertIn("Muted Hobb (IC; account).", told)

        mute_told = self.telnet(self.hobb, "flirt Ysmay")
        listed = self.listed(self.hobb, self.ysmay)

        self.assertEqual(mute_told, consent_told)
        self.assertFalse({"Flirt", "Intimidate", "Perform"} & listed)
        self.assertLessEqual({"Flirt", "Intimidate", "Perform"}, self.listed(self.hobb, self.wat))
        self.assertEqual(self.requests(), 1)
        self.assertFalse(BlockContactFlag.objects.exists())

    # -- behaviour 12: an admitted sender still waits for the target ----------------------

    def test_an_admitted_sender_waits_for_the_target_who_then_answers(self) -> None:
        """Regression for #5412. Wat is on Ysmay's whitelist: his Seduce waits for her accept."""
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        told = self.telnet(self.wat, "seduce Ysmay")
        self.assertIn("Awaiting their response", told)
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)

        told = self.telnet(self.ysmay, "accept")

        self.assertIn("You accept the action against you.", told)
        request.refresh_from_db()
        self.assertNotEqual(request.status, ActionRequestStatus.PENDING)

    # -- behaviour 13: a direct dispatch refuses with the same sentence -------------------

    def test_a_direct_dispatch_of_a_closed_social_action_is_refused_with_the_one_line(
        self,
    ) -> None:
        """Regression for #5412. ``Action.run()`` reads the same settings as the request path.

        Hobb sends Seduce at Ysmay through the web's registry dispatch, which creates no
        request. Her Romantic group is closed to him, so the action's own prerequisite refuses
        with the sentence a typed `seduce Ysmay` reads, and then it opens for Wat.
        """
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()

        refused = self.web(self.hobb, "seduce", target_persona_id=persona_of(self.ysmay).pk)

        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, NOT_RECEPTIVE_YSMAY)
        self.assertEqual(self.requests(), 0)
        refused_for_the_whole_group = self.web(
            self.hobb, "flirt", target_persona_id=persona_of(self.ysmay).pk
        )
        self.assertEqual(refused_for_the_whole_group.detail.message, NOT_RECEPTIVE_YSMAY)
        # Wat is on her whitelist, so the same dispatch is not refused for him.
        admitted = self.web(self.wat, "seduce", target_persona_id=persona_of(self.ysmay).pk)
        # A direct dispatch says nothing in words: it rolls the action's check at once.
        self.assertIsNone(admitted.detail.message)
        self.assertIsNotNone(admitted.detail.data["resolution"].main_result)

    # -- the duel Challenge item reads like every social action ---------------------------

    def challenge_item(self, viewer, target) -> dict | None:
        """The Challenge row in ``viewer``'s menu for ``target``, or None when it has none."""
        rows = [row for row in self.menu(viewer, target)["items"] if row["key"] == "challenge"]
        return rows[0] if rows else None

    def test_the_master_switch_and_a_block_remove_the_challenge_item(self) -> None:
        """Regression for #5412. Challenge is absent for both causes and present for a stranger.

        Wat has changed nothing, so Hobb's menu for him holds an available Challenge. After
        Ysmay turns the master switch off, Hobb's menu for her has no Challenge row at all,
        not a disabled one. Wat then blocks Hobb and the same absence follows.
        """
        self.assertEqual(self.challenge_item(self.hobb, self.ysmay)["available"], True)
        self.assertEqual(self.challenge_item(self.hobb, self.wat)["available"], True)

        self.telnet(self.ysmay, "consent off")
        self.telnet(self.wat, "block Hobb=He will not take no for an answer.")

        self.assertIsNone(self.challenge_item(self.hobb, self.ysmay))
        self.assertIsNone(self.challenge_item(self.hobb, self.wat))
        # The master switch closes what others do to Ysmay, not what she does to others.
        self.assertEqual(self.challenge_item(self.ysmay, self.hobb)["available"], True)

    def _ysmays_persona_as_hobb_reads_it(self) -> tuple[dict, dict]:
        """Her row in the scene detail and in the persona list, as Hobb's web client reads them."""
        hobb = self.account_of(self.hobb)
        detail = self.api(hobb).get(f"/api/scenes/{self.scene.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.content)
        listed = self.api(hobb).get(f"/api/personas/?scene={self.scene.pk}")
        self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.content)
        in_detail = [row for row in detail.data["personas"] if row["name"] == "Ysmay"]
        in_list = [row for row in listed.data["results"] if row["name"] == "Ysmay"]
        self.assertEqual(len(in_detail), 1, detail.data["personas"])
        self.assertEqual(len(in_list), 1, listed.data["results"])
        return dict(in_detail[0]), dict(in_list[0])

    def test_the_scene_payload_does_not_tell_hobb_whether_ysmays_master_switch_is_off(
        self,
    ) -> None:
        """Regression for #5412. Ysmay's persona reads the same to Hobb with her switch on or off.

        A sender must not be able to tell the causes of a closed action apart, so the persona
        rows in the scene detail and in the persona list carry nothing of her master switch.
        """
        self.telnet(self.ysmay, "pose warms her hands.")
        on_detail, on_list = self._ysmays_persona_as_hobb_reads_it()

        self.telnet(self.ysmay, "consent off")
        off_detail, off_list = self._ysmays_persona_as_hobb_reads_it()

        self.assertEqual(off_detail, on_detail)
        self.assertEqual(off_list, on_list)
        self.assertNotIn("allow_social_actions", off_detail)
        self.assertNotIn("allow_social_actions", off_list)

    def test_a_typed_challenge_reads_one_sentence_for_the_master_switch_and_a_block(self) -> None:
        """Regression for #5412. Both causes read "<name> is not receptive.", byte for byte."""
        self.telnet(self.ysmay, "consent off")
        self.telnet(self.wat, "block Hobb=He will not take no for an answer.")

        switch_told = self.telnet(self.hobb, "duel challenge Ysmay")
        block_told = self.telnet(self.hobb, "duel challenge Wat")
        switch_web = self.web(self.hobb, "challenge", target_persona_id=persona_of(self.ysmay).pk)
        block_web = self.web(self.hobb, "challenge", target_persona_id=persona_of(self.wat).pk)

        self.assertEqual(switch_told.strip(), NOT_RECEPTIVE_YSMAY)
        self.assertEqual(block_told.strip(), NOT_RECEPTIVE_WAT)
        self.assertEqual(switch_web.detail.message, NOT_RECEPTIVE_YSMAY)
        self.assertEqual(block_web.detail.message, NOT_RECEPTIVE_WAT)
        self.assertEqual(DuelChallenge.objects.count(), 0)

    def test_a_refused_challenge_names_the_mask_the_sender_was_shown(self) -> None:
        """Regression for #5412. Ysmay wears a mask; the web dispatch names the mask.

        Hobb reads the name the room shows him for her, the mask's description and never her
        real name, whether the master switch or a block closed the challenge. The client sends
        the face the room shows; her own face's id reaches nobody while she is masked (#5403).
        """
        mask = self._ysmay_in_a_mask()
        self.telnet(self.ysmay, "consent off")
        switch = self.web(self.hobb, "challenge", target_persona_id=mask.pk)
        self.telnet(self.ysmay, "consent on")
        self.telnet(self.ysmay, "block Hobb=He will not take no for an answer.")
        block = self.web(self.hobb, "challenge", target_persona_id=mask.pk)

        self.assertEqual(switch.detail.message, "a person wearing an Owl Mask is not receptive.")
        self.assertEqual(block.detail.message, switch.detail.message)
        self.assertNotIn("Ysmay", switch.detail.message)

    # -- the menu reads her settings once per group, not once per action -------------------

    def _extra_romantic_actions(self, count: int, tag: str) -> None:
        """``count`` more social templates in the Romantic group, each a menu row."""
        romantic = ActionTemplate.objects.get(name="Flirt").consent_category
        for index in range(count):
            ActionTemplateFactory(
                name=f"Courtly Gesture {tag}{index}",
                category=ActionCategory.SOCIAL,
                consent_category=romantic,
            )

    def _menu_queries(self) -> int:
        """The queries Hobb's menu request for Ysmay runs."""
        with CaptureQueriesContext(connection) as captured:
            self.menu(self.hobb, self.ysmay)
        return len(captured)

    def test_the_menu_costs_the_same_queries_for_two_actions_in_a_group_as_for_eight(
        self,
    ) -> None:
        """Regression for #5412. Her settings are read once per group, not once per action.

        Ysmay closes Romantic to everyone but a whitelist. Hobb's menu request for her is
        measured with two extra Romantic actions in play and again with six more, which
        makes eight extras in all. An extra action that cost its own read of her settings
        would add queries.
        """
        self.ysmay_closes_romantic_to_a_whitelist_holding_wat()
        self.menu(self.hobb, self.ysmay)  # warm the caches a first request fills
        self._extra_romantic_actions(2, "a")
        small = self._menu_queries()
        self._extra_romantic_actions(6, "b")
        large = self._menu_queries()

        self.assertEqual(small, large)
