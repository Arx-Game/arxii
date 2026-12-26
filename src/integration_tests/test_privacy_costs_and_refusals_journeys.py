"""Journeys for privacy settings, costs and refusals that mislead a player (#5839).

A new player bars somebody and finds that person again, claims a tie's next tier at the cost
staff set, asks for an organization's page as a stranger, thaws a frozen character early, and
crafts an item whose template has a minimum quality. Expected sentences and numbers come from
the issue, the model's help text and the tables the journey builds.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from rest_framework import status

from integration_tests.harness import JourneyCase
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.consent.models import SocialConsentCategory, SocialConsentPreference
from world.items.crafting.models import CraftingRecipe, CraftingSkillCap
from world.items.factories import install_full_lab_station, wire_enchanting_crafting
from world.items.models import ItemInstance, ItemTemplate, QualityTier
from world.journals.factories import JournalEntryFactory
from world.progression.models import ExperiencePointsData
from world.relationships.factories import RelationshipTierFactory
from world.relationships.services import get_growth_config, get_or_create_side
from world.roster.models.choices import CreationProvenance
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import ensure_social_action_templates
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.societies.factories import OrganizationFactory
from world.traits.models import CheckOutcome

SOCIAL_CHECK_NAMES = (
    "Seduction",
    "Intimidation",
    "Persuasion",
    "Deceive",
    "Performance",
    "Presence",
    "Con",
)


class ANewPlayerBarsSomebody(JourneyCase):
    """The server's side of the Privacy page before the player has saved any setting."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        scene = SceneFactory(room=room)
        for player in (self.ysmay, self.hobb):
            SceneParticipationFactory(scene=scene, account=self.account_of(player))
        for name in SOCIAL_CHECK_NAMES:
            CheckTypeFactory(name=name)
        ensure_social_action_templates()
        seed_social_consent_categories()
        self.tenure = self.ysmay.sheet_data.roster_entry.current_tenure

    def test_the_barred_person_is_listed_and_let_back_in_with_no_saved_settings(self) -> None:
        self.telnet(self.hobb, "intimidate Ysmay")
        client = self.api_as(self.ysmay)
        pending = client.get("/api/action-requests/").json()["results"]
        denied = client.post(
            f"/api/action-requests/{pending[0]['id']}/respond/",
            {"decision": "deny", "blacklist_actor": True},
            format="json",
        )
        self.assertEqual(denied.status_code, status.HTTP_200_OK, denied.content)

        saved = client.get(f"/api/consent/preferences/for-tenure/{self.tenure.pk}/").json()
        self.assertNotIn("id", saved)
        self.assertTrue(saved["allow_social_actions"])
        barred = client.get(f"/api/consent/blacklist/?owner_tenure={self.tenure.pk}").json()
        self.assertEqual(barred["count"], 1)
        self.assertIn("Hobb", barred["results"][0]["blocked_tenure_name"])

        removed = client.delete(f"/api/consent/blacklist/{barred['results'][0]['id']}/")

        self.assertEqual(removed.status_code, status.HTTP_204_NO_CONTENT, removed.content)
        self.assertFalse(SocialConsentPreference.objects.filter(tenure=self.tenure).exists())
        self.assertIn("You try to intimidate Ysmay.", self.telnet(self.hobb, "intimidate Ysmay"))

    def test_a_second_create_for_one_character_makes_no_second_row(self) -> None:
        client = self.api_as(self.ysmay)
        body = {"tenure": self.tenure.pk}
        first = client.post("/api/consent/preferences/", body, format="json")
        second = client.post("/api/consent/preferences/", body, format="json")

        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.content)
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST, second.content)
        self.assertEqual(SocialConsentPreference.objects.filter(tenure=self.tenure).count(), 1)

    @tag("regression")
    def test_a_category_that_has_a_setting_takes_another(self) -> None:
        """Regression for #5839. The Privacy page sends every choice to the same address."""
        client = self.api_as(self.ysmay)
        saved = client.post(
            "/api/consent/preferences/", {"tenure": self.tenure.pk}, format="json"
        ).json()
        romantic = SocialConsentCategory.objects.get(key="romantic")
        for mode, told in (("everyone", "everyone"), ("allowlist", "whitelist")):
            with self.subTest(mode=mode):
                chosen = client.post(
                    "/api/consent/category-rules/",
                    {"preference": saved["id"], "category": romantic.pk, "mode": mode},
                    format="json",
                )

                self.assertEqual(chosen.status_code, status.HTTP_201_CREATED, chosen.content)
                self.assertEqual(chosen.json()["mode"], mode)
                self.assertIn(f"Romantic: {told}", self.telnet(self.ysmay, "consent"))
        listed = client.get(f"/api/consent/category-rules/?preference={saved['id']}").json()
        self.assertEqual([row["mode"] for row in listed["results"]], ["allowlist"])


@tag("regression")
class ATiesNextTierCostsWhatStaffSet(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        sheet = self.ysmay.sheet_data
        hobb_face = self.hobb.sheet_data.primary_persona
        RelationshipTierFactory(tier_number=1, depth_threshold=10)
        RelationshipTierFactory(tier_number=2, depth_threshold=20)
        config = get_growth_config()
        config.xp_per_tier = 7
        config.save(update_fields=["xp_per_tier"])
        self.side = get_or_create_side(source=sheet.primary_persona, target=hobb_face)
        self.side.scene_depth, self.side.tier = 50, 1
        self.side.save(update_fields=["scene_depth", "tier"])
        self.entry = JournalEntryFactory(author=sheet, about_persona=hobb_face)
        self.xp = ExperiencePointsData.objects.create(
            account=self.account_of(self.ysmay), total_earned=100
        )

    def test_the_page_is_told_the_cost_that_is_then_charged(self) -> None:
        """Regression for #5839. Tier 2 at 7 XP per tier is 14 XP."""
        client = self.api_as(self.ysmay)
        url = f"/api/relationships/relationships/{self.side.pk}/"

        self.assertEqual(client.get(url).json().get("next_tier_cost"), 14)
        listed = client.get(f"/api/relationships/relationships/?source={self.side.source_id}")
        self.assertEqual([row["next_tier_cost"] for row in listed.json()["results"]], [14])

        claimed = client.post(
            "/api/relationships/relationships/advance/",
            {"relationship_id": self.side.pk, "journal_entry_id": self.entry.pk},
            format="json",
        )

        self.assertTrue(claimed.json()["success"], claimed.content)
        self.xp.refresh_from_db()
        self.assertEqual(self.xp.total_spent, 14)
        self.assertIsNone(client.get(url).json()["next_tier_cost"])


class AStrangerAsksForAnOrganizationsPage(JourneyCase):
    def test_unknown_covert_and_known_are_answered_the_same_way(self) -> None:
        ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        known = OrganizationFactory(name="The Gilded Hand")
        covert = OrganizationFactory(name="The Quiet Knife", is_covert=True)
        client = self.api_as(ysmay)

        answers = [
            client.get(f"/api/societies/organizations/{pk}/")
            for pk in (known.pk, covert.pk, covert.pk + 1000)
        ]

        self.assertEqual({each.status_code for each in answers}, {status.HTTP_404_NOT_FOUND})
        self.assertEqual(len({each.content for each in answers}), 1)


@tag("regression")
class ThawingBeforeTheWaitEnds(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        self.entry = self.ysmay.sheet_data.roster_entry
        self.entry.creation_provenance = CreationProvenance.PLAYER
        self.entry.save(update_fields=["creation_provenance"])
        self.client_ = self.api(self.account_of(self.ysmay))
        frozen = self.client_.post(f"/api/roster/entries/{self.entry.pk}/freeze/")
        self.assertEqual(frozen.status_code, status.HTTP_200_OK, frozen.content)

    def refusal(self, left: timedelta) -> str:
        sheet = CharacterSheet.objects.get(pk=self.entry.character_sheet_id)
        sheet.activity_state_until = timezone.now() + left
        sheet.save(update_fields=["activity_state_until"])
        response = self.client_.post(f"/api/roster/entries/{self.entry.pk}/thaw/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        return response.json()[0]

    def test_the_wait_is_rounded_up_to_whole_days(self) -> None:
        """Regression for #5839."""
        expected = {
            timedelta(minutes=5): "Cannot thaw for 1 more day.",
            timedelta(hours=23): "Cannot thaw for 1 more day.",
            timedelta(days=1, hours=1): "Cannot thaw for 2 more days.",
            timedelta(days=29, hours=23): "Cannot thaw for 30 more days.",
        }
        for left, sentence in expected.items():
            with self.subTest(left=left):
                self.assertEqual(self.refusal(left), sentence)


@tag("regression")
class CraftingAPieceWithAMinimumQuality(JourneyCase):
    """The Craftable Dagger may not be made below Fine; a new crafter's skill cap is Common."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Forge")
        install_full_lab_station(room.room_profile)
        wire_enchanting_crafting()
        self.mira = self.make_player("Mira", room=room)
        self.fine = QualityTier.objects.get(name="Fine")
        self.template = ItemTemplate.objects.get(name="Craftable Dagger")
        self.template.minimum_quality_tier = self.fine
        self.template.save(update_fields=["minimum_quality_tier"])

    def craft(self, outcome: str) -> str:
        with force_check_outcome(CheckOutcome.objects.get(name=outcome)):
            return self.telnet(self.mira, "craft create Craftable Dagger")

    def made(self) -> str:
        item = ItemInstance.objects.filter(template=self.template).order_by("-pk").first()
        return item.quality_tier.name

    def test_a_poor_roll_still_makes_the_minimum(self) -> None:
        """Regression for #5839."""
        for outcome in ("Enchanting Botch", "Enchanting Success"):
            with self.subTest(outcome=outcome):
                told = self.craft(outcome)

                self.assertIn("You craft Craftable Dagger (Fine quality).", told)
                self.assertEqual(self.made(), "Fine")

    def quote(self) -> dict:
        response = self.api_as(self.mira).get(
            f"/api/items/crafting/create/quote/?template={self.template.pk}"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def test_the_quote_names_a_minimum_above_the_skill_cap(self) -> None:
        """Regression for #5839."""
        quoted = self.quote()

        self.assertEqual(quoted["max_quality_tier"]["name"], "Common")
        self.assertEqual(quoted.get("minimum_quality_tier", {}).get("name"), "Fine")

        recipe = CraftingRecipe.objects.get(output_item_template=self.template)
        cap = CraftingSkillCap.objects.get(recipe=recipe, min_skill_value=0)
        cap.max_quality_tier = self.fine
        cap.save(update_fields=["max_quality_tier"])

        self.assertIsNone(self.quote()["minimum_quality_tier"])

    @tag("regression")
    def test_the_quote_counts_her_specialization(self) -> None:
        """Regression for a quote that left out the crafter's specialization and so named a
        lower best quality than her craft reaches."""
        recipe = CraftingRecipe.objects.get(output_item_template=self.template)
        recipe.specialization = SpecializationFactory(name="Blades")
        recipe.save(update_fields=["specialization"])
        CharacterSpecializationValueFactory(
            character=self.mira.sheet_data, specialization=recipe.specialization, value=50
        )

        self.assertEqual(self.quote()["max_quality_tier"]["name"], "Fine")

        self.template.minimum_quality_tier = None
        self.template.save(update_fields=["minimum_quality_tier"])
        far_past_her_skill = CheckOutcome.objects.get(name="Enchanting Success")
        far_past_her_skill.success_level = 9
        far_past_her_skill.save()
        self.craft("Enchanting Success")

        self.assertEqual(self.made(), "Fine", "the best she makes is what the quote named")
