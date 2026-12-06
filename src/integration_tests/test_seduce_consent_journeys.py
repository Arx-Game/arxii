"""Journeys for Seduce and a player's consent settings (#5412).

Seduce sat in no consent group, so a target's Romantic setting, whitelist and blacklist were
skipped for it. Seduce now joins the Romantic group beside Flirt, and a contested social
template with no group is refused against a player character whoever acts. Each journey
seeds the consent groups and the social templates the way the game does, then types what the
player types: the consent line, the action line and the answer.
"""

from __future__ import annotations

from django.test import tag
from rest_framework import status

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from actions.models import ActionTemplate
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.consent.models import SocialConsentBlacklist
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import ensure_social_action_templates

NOT_YET_LINE = "That action can't be used on a player character yet."


def persona_of(character):
    return character.sheet_data.primary_persona


@tag("regression")
class SeduceFollowsHerConsentSettings(JourneyCase):
    """Hobb acts on Ysmay in a shared scene, with the game's own seeded groups and templates."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.scene = SceneFactory(room=self.room)
        for player in (self.ysmay, self.hobb):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        # Flirt and Seduce both roll the Seduction check.
        CheckTypeFactory(name="Seduction")
        ensure_social_action_templates()
        seed_social_consent_categories()

    def _listed_for(self, viewer, target) -> set[str]:
        """The names of the scene actions ``viewer``'s persona menu for ``target`` lists."""
        response = self.api(self.account_of(viewer)).get(
            f"/api/actions/characters/{viewer.pk}/personas/{persona_of(target).pk}/menu/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return {row["display_name"] for row in response.json()["scene_actions"]}

    def _clear_seduces_group(self) -> None:
        """Seduce as production held it before #5412: a template in no consent group."""
        seduce = ActionTemplate.objects.get(name="Seduce")
        seduce.consent_category = None
        seduce.save()

    def test_seduce_sits_in_the_romantic_group_beside_flirt(self) -> None:
        """Regression for #5412. The seed puts Seduce in the group Flirt is in."""
        flirt = ActionTemplate.objects.get(name="Flirt")
        seduce = ActionTemplate.objects.get(name="Seduce")

        self.assertEqual(flirt.consent_category.key, "romantic")
        self.assertEqual(seduce.consent_category, flirt.consent_category)

    def test_denying_a_seduce_with_the_blacklist_choice_remembers_him(self) -> None:
        """Regression for #5412. Deny and blacklist on a Seduce writes the Romantic row."""
        told = self.telnet(self.hobb, "seduce Ysmay")
        self.assertIn("You move to seduce Ysmay.", told)

        told = self.telnet(self.ysmay, "deny/blacklist")
        self.assertIn("You deny the action against you.", told)

        row = SocialConsentBlacklist.objects.get()
        self.assertEqual(row.category.key, "romantic")
        self.assertEqual(row.owner_tenure, self.ysmay.sheet_data.roster_entry.current_tenure)
        self.assertEqual(row.blocked_tenure, self.hobb.sheet_data.roster_entry.current_tenure)
        told = self.telnet(self.ysmay, "consent blacklist list romantic")
        self.assertIn("Hobb", told)

    def test_a_seduce_with_no_group_is_refused_against_a_player_character(self) -> None:
        """Regression for #5412. A social action with no group never reaches a player."""
        self._clear_seduces_group()

        told = self.telnet(self.hobb, "seduce Ysmay")
        self.assertIn(NOT_YET_LINE, told)
        self.assertEqual(SceneActionRequest.objects.count(), 0)

        response = self.api(self.account_of(self.hobb)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(self.hobb).pk,
                "target_persona": persona_of(self.ysmay).pk,
                "action_key": "seduce",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json()["detail"], [NOT_YET_LINE])
        self.assertEqual(SceneActionRequest.objects.count(), 0)

    def test_a_seduce_with_no_group_is_still_sent_at_an_npc(self) -> None:
        """Regression for #5412. The refusal covers a player character, not a played NPC."""
        self._clear_seduces_group()
        tam = self.make_player("Tam", room=self.room)
        tam.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))

        told = self.telnet(self.hobb, "seduce Tam")

        self.assertIn("You move to seduce Tam.", told)
        self.assertNotIn(NOT_YET_LINE, told)

    def test_a_template_with_no_group_is_absent_from_the_menu_for_a_player_character(
        self,
    ) -> None:
        """Regression for #5412. With no group Hobb's menu leaves out Ysmay's, not a played NPC's.

        The template has no registry action of its own, the shape the menu lists from the
        scene's actions. The request path refuses it against a player character (above), so the
        menu does not offer it.
        """
        ActionTemplateFactory(
            name="Wooing",
            category=ActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="Seduction"),
            consent_category=None,
        )
        tam = self.make_player("Tam", room=self.room)
        tam.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        SceneParticipationFactory(scene=self.scene, account=self.account_of(tam))

        self.assertNotIn("Wooing", self._listed_for(self.hobb, self.ysmay))
        self.assertIn("Wooing", self._listed_for(self.hobb, tam))

    def test_direct_dispatch_of_a_seduce_with_no_group_reads_the_request_path_sentence(
        self,
    ) -> None:
        """Regression for #5412. The web dispatch of an untagged Seduce says what the request says.

        A template with no group is refused against a player character on the request path
        (above) with the "yet" sentence. Direct dispatch through ``Action.run()`` asks the same
        decision, so it gives the same sentence and not "is not receptive".
        """
        self._clear_seduces_group()

        refused = self.web(self.hobb, "seduce", target_persona_id=persona_of(self.ysmay).pk)

        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, NOT_YET_LINE)
        self.assertEqual(SceneActionRequest.objects.count(), 0)
