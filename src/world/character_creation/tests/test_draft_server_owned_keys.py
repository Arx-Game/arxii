"""A draft PATCH cannot write what the server keeps in ``draft_data`` (#5034)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.validators import get_attributes_errors
from world.distinctions.factories import DistinctionFactory
from world.distinctions.types import build_distinction_entry
from world.skills.factories import SkillFactory, SkillPointBudgetFactory


class DraftServerOwnedKeysTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory(username="server_owned_keys")
        cls.held = DistinctionFactory(name="Held Card", cost_per_rank=10, max_rank=3)
        cls.unearned = DistinctionFactory(name="Unearned Card", cost_per_rank=40, max_rank=1)

    def setUp(self):
        self.held_entry = build_distinction_entry(self.held, 1)
        # No ``offer_ids``: the older shape ``reconcile_offer_picks`` leaves as stored.
        self.held_entry.pop("offer_ids", None)
        self.draft = CharacterDraftFactory(
            account=self.account, draft_data={"distinctions": [self.held_entry]}
        )
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _patch(self, draft_data):
        response = self.client.patch(self.url, {"draft_data": draft_data}, format="json")
        self.draft.refresh_from_db()
        return response

    @tag("regression")
    def test_a_patch_cannot_write_the_distinctions(self):
        """Regression for #5034. The points total reads each entry's own cost, so a card
        written by the client could be free, or pay the player. The cards are changed
        through the distinctions endpoints, which check the offer and set the price."""
        before = self.draft.calculate_cg_points_remaining()
        forged = {
            "distinction_id": self.unearned.pk,
            "distinction_name": self.unearned.name,
            "rank": 9,
            "cost": -500,
        }
        response = self._patch({"distinctions": [forged], "first_name": "Vex"})
        # Not refused: the Appearance page sends the whole ``draft_data`` back on a save.
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.draft.draft_data["distinctions"], [self.held_entry])
        self.assertEqual(self.draft.calculate_cg_points_remaining(), before)
        self.assertEqual(self.draft.draft_data["first_name"], "Vex")

    @tag("regression")
    def test_a_patch_cannot_write_bonus_statistics(self):
        """Regression for #5034. Approval adds ``stats_post_cg_bonuses`` to the finished
        character's statistics outside the budget, so only the server may set it."""
        response = self._patch({"stats_post_cg_bonuses": {"strength": 900}})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("stats_post_cg_bonuses", self.draft.draft_data)

    @tag("regression")
    def test_a_patch_cannot_write_the_loaded_life_stamp(self):
        """Regression for #5034. ``load-default-life`` writes the stamp when it loads."""
        response = self._patch({"life_loaded_for": 12345})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn("life_loaded_for", self.draft.draft_data)

    @tag("regression")
    def test_a_skill_below_zero_buys_no_points(self):
        """Regression for #5034. The budget sums the values, so a value under zero paid
        for skills past the budget."""
        SkillPointBudgetFactory()
        skills = [SkillFactory() for _ in range(6)]
        over_budget = {str(skill.pk): 30 for skill in skills}
        response = self._patch({"skills": {**over_budget, "99999999": -500}})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(
            [error for error in get_attributes_errors(self.draft) if "Skill value" in error],
            get_attributes_errors(self.draft),
        )
