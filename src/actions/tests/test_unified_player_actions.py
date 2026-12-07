"""Integration tests for the unified player actions endpoint.

Verifies:
1. Endpoint shape — GET /api/actions/characters/<id>/available/ returns 200
   with a paginated ``results`` list. Each entry exposes ``target_spec``
   and ``enhancements`` fields (either may be empty per their semantics:
   target_spec is None for SELF actions; enhancements may be an empty list).
2. Old endpoint deleted — GET /api/action-requests/available/ returns 404.
3. Query budget — with a non-trivial setup (3 techniques + 5 enhancements),
   the endpoint stays within the documented relaxed budget.
"""

from __future__ import annotations

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from actions.factories import ActionTemplateFactory
from actions.models import ActionEnhancement
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueFactory,
)
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.seeds.modifier_values import seed_anima_cost_multipliers


def _make_social_template(name: str) -> object:
    """Build a category=social ActionTemplate (surfaced via _scene_actions)."""
    return ActionTemplateFactory(
        name=name,
        category="social",
        consequence_pool=None,
    )


class UnifiedPlayerActionsEndpointShapeTests(TestCase):
    """The unified endpoint exposes target_spec and enhancements on each entry."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner_account = AccountFactory()
        cls.owner_player_data = PlayerDataFactory(account=cls.owner_account)

        cls.roster_entry = RosterEntryFactory()
        cls.sheet = cls.roster_entry.character_sheet
        cls.character = cls.sheet.character
        cls.tenure = RosterTenureFactory(
            player_data=cls.owner_player_data,
            roster_entry=cls.roster_entry,
            start_date=timezone.now(),
            end_date=None,
        )

        cls.room = ObjectDBFactory(db_key="UnifiedActionsShapeRoom")

        # Seed a social template with a matching enhancement so an action surfaces.
        _make_social_template("Intimidate")
        cls.technique = TechniqueFactory(name="Wave of Dread", damage_profile=False)
        CharacterTechniqueFactory(character=cls.sheet, technique=cls.technique)
        ActionEnhancement.objects.create(
            base_action_key="intimidate",
            variant_name="Dread Intimidate",
            source_type="technique",
            technique=cls.technique,
        )
        CharacterAnimaFactory(character=cls.character.sheet_data, current=8, maximum=8)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner_account)
        self.character.db_location = self.room
        self.character.save()

    def _url(self) -> str:
        return f"/api/actions/characters/{self.character.pk}/available/"

    def test_endpoint_returns_200_with_actions_list(self) -> None:
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)
        self.assertGreater(
            len(response.data["results"]),
            0,
            "Expected at least one action in the paginated results.",
        )

    def test_each_action_exposes_target_spec_and_enhancements_fields(self) -> None:
        """Every serialized action has target_spec and enhancements keys."""
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for action in response.data["results"]:
            self.assertIn("target_spec", action)
            self.assertIn("enhancements", action)

    def test_old_endpoint_returns_404(self) -> None:
        """The legacy /api/action-requests/available/ endpoint was removed."""
        response = self.client.get("/api/action-requests/available/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class UnifiedPlayerActionsQueryBudgetTests(TestCase):
    """The endpoint stays within the documented relaxed query budget."""

    # 3 techniques + 5 enhancements + anima + 2 templates → at the
    # endpoint level the budget includes auth/permission lookups beyond
    # the service-layer-only budget of 12 documented for
    # get_player_actions (test_get_player_actions_enhancements.py).
    #
    # The listing gives each social action a check card (#5373). The cards read nothing per
    # card: the character's active conditions, the worn items' modifiers on every card's check
    # type, the taper rules and the value table are each read once for the listing. On this
    # test database the taper and value tables are empty, and an empty table is read again on
    # every call, so those reads show here: 28 reads before cards, plus 3 for the value table,
    # 1 for the item modifiers and 1 for the taper rules, with 2 spare. Tighten only with a
    # documented justification.
    QUERY_BUDGET = 35

    @classmethod
    def setUpTestData(cls) -> None:
        # Production has the anima cost table; once it has a row the reads are cached.
        seed_anima_cost_multipliers()
        cls.owner_account = AccountFactory()
        cls.owner_player_data = PlayerDataFactory(account=cls.owner_account)

        cls.roster_entry = RosterEntryFactory()
        cls.sheet = cls.roster_entry.character_sheet
        cls.character = cls.sheet.character
        cls.tenure = RosterTenureFactory(
            player_data=cls.owner_player_data,
            roster_entry=cls.roster_entry,
            start_date=timezone.now(),
            end_date=None,
        )

        cls.room = ObjectDBFactory(db_key="UnifiedActionsBudgetRoom")

        # Three social templates (the action_keys that the enhancements link to).
        for action_key in ("intimidate", "persuade", "flirt"):
            _make_social_template(action_key.title())

        # Three techniques the character knows.
        cls.techniques = []
        for i in range(3):
            tech = TechniqueFactory(name=f"Tech {i}", damage_profile=False)
            CharacterTechniqueFactory(character=cls.sheet, technique=tech)
            cls.techniques.append(tech)

        # Five enhancements distributed across the techniques + action_keys.
        enhancement_specs = [
            ("intimidate", cls.techniques[0]),
            ("intimidate", cls.techniques[1]),
            ("persuade", cls.techniques[0]),
            ("persuade", cls.techniques[2]),
            ("flirt", cls.techniques[2]),
        ]
        for idx, (action_key, tech) in enumerate(enhancement_specs):
            ActionEnhancement.objects.create(
                base_action_key=action_key,
                variant_name=f"Enh {idx}",
                source_type="technique",
                technique=tech,
            )

        CharacterAnimaFactory(character=cls.character.sheet_data, current=10, maximum=10)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner_account)
        self.character.db_location = self.room
        self.character.save()

    def _url(self) -> str:
        return f"/api/actions/characters/{self.character.pk}/available/"

    def _listing_query_count(self) -> int:
        """Queries one listing request issues, after an untracked request warms the caches."""
        self.client.get(self._url())
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(self._url())
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return len(ctx.captured_queries)

    def test_query_count_does_not_grow_with_social_actions(self) -> None:
        """Fifteen social templates cost the same reads as six.

        The three templates of the setup are named for registry actions, which take their target
        picker from the registry. The others take it from the template, so three of them are
        listed before the first count.
        """
        for i in range(3):
            _make_social_template(f"Extra {i}")
        with_three = self._listing_query_count()
        for i in range(3, 12):
            _make_social_template(f"Extra {i}")
        self.assertEqual(self._listing_query_count(), with_three)

    def test_endpoint_query_count_within_budget(self) -> None:
        # Warm any module-level caches by issuing one untracked request first.
        self.client.get(self._url())

        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(self._url())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreater(len(response.data["results"]), 0)

        captured = len(ctx.captured_queries)
        self.assertLessEqual(
            captured,
            self.QUERY_BUDGET,
            f"GET available actions issued {captured} queries (budget={self.QUERY_BUDGET}): "
            f"{[q['sql'] for q in ctx.captured_queries]}",
        )
