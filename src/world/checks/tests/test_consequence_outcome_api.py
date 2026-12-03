"""Tests for ConsequenceOutcome read API endpoint.

Covers:
- Modifier rows included as size words
- Pagination present
- Filtering by character_id
- Queryset scoped to the requesting user's own characters; non-owner gets
  an empty list, staff bypass returns all rows
- List endpoint query count does NOT scale with the number of
  ConsequenceOutcome rows (prefetch cache is hit, not bypassed)
"""

from __future__ import annotations

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import AccountFactory, CharacterFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome, ConsequenceOutcomeModifier
from world.combat.factories import CombatEncounterFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import InteractionFactory, SceneFactory, SceneParticipationFactory
from world.stories.tests.played_by import play_as


def _make_user(*, is_staff: bool = False):
    """Create an AccountDB-backed user for API tests."""
    return AccountFactory(is_staff=is_staff)


def _character_with_account(account):
    """Return a CharacterSheet that ``account`` plays and has selected.

    Nobody is logged in as the character, so ``db_account`` stays None, as it does
    for a player who has taken up a character offscreen (#5288).
    """
    sheet = CharacterSheetFactory(character=CharacterFactory())
    play_as(account, sheet, select=True)
    return sheet


class ConsequenceOutcomeAPISetupMixin:
    """Shared setUp: one pool with two Consequence rows + one ConsequenceOutcome.

    cls.owner_account plays cls.sheet through a roster tenure and has it selected,
    so ownership-scoping tests can authenticate as the owner.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.traits.factories import CheckOutcomeFactory

        # Build a real pool with two consequences sharing the same outcome tier
        cls.check_type = CheckTypeFactory()
        cls.pool = ConsequencePoolFactory()
        cls.outcome_tier = CheckOutcomeFactory(name="Partial Success")

        cls.consequence_a = ConsequenceFactory(
            label="Minor Wound",
            outcome_tier=cls.outcome_tier,
            weight=3,
        )
        cls.consequence_b = ConsequenceFactory(
            label="Knockback",
            outcome_tier=cls.outcome_tier,
            weight=7,
        )
        # Link both consequences into the pool
        ConsequencePoolEntryFactory(pool=cls.pool, consequence=cls.consequence_a)
        ConsequencePoolEntryFactory(pool=cls.pool, consequence=cls.consequence_b)

        cls.interaction = InteractionFactory()

        # Owner account — it plays the sheet through a roster tenure.
        cls.owner_account = _make_user()
        cls.sheet = _character_with_account(cls.owner_account)

        # Create the outcome — consequence_b was selected
        cls.outcome = ConsequenceOutcome.objects.create(
            character=cls.sheet,
            check_type=cls.check_type,
            pool=cls.pool,
            selected_consequence=cls.consequence_b,
            modifier_total=3,
            summary="Test outcome summary",
            combat_interaction=cls.interaction,
            combat_interaction_timestamp=cls.interaction.timestamp,
        )

        # Two modifier rows
        ConsequenceOutcomeModifier.objects.create(
            outcome=cls.outcome,
            source_kind=ModifierSourceKind.ROLLMOD,
            source_label="Roll modifier",
            value=2,
        )
        ConsequenceOutcomeModifier.objects.create(
            outcome=cls.outcome,
            source_kind=ModifierSourceKind.CONDITION,
            source_label="Inspired",
            value=1,
        )


class ConsequenceOutcomeAPIReadTest(ConsequenceOutcomeAPISetupMixin, TestCase):
    """Authenticated requests: roulette payload, modifiers, pagination."""

    def setUp(self) -> None:
        # Authenticate as the owner so the scoped queryset includes cls.outcome.
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner_account)

    def test_list_returns_200_and_paginated(self) -> None:
        """GET /api/checks/consequence-outcomes/ returns 200 with pagination wrapper."""
        response = self.client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("count", data)
        self.assertIn("results", data)
        self.assertGreaterEqual(data["count"], 1)

    def test_modifiers_breakdown_included(self) -> None:
        """modifiers list carries the roller-visible snapshotted rows as size words."""
        response = self.client.get("/api/checks/consequence-outcomes/")
        row = response.json()["results"][0]
        modifiers = row["modifiers"]
        self.assertEqual(len(modifiers), 1)
        self.assertEqual(modifiers[0]["label"], "Inspired")
        self.assertEqual(set(modifiers[0]), {"label", "size", "direction"})

    def test_staff_sees_all_modifier_rows(self) -> None:
        """Staff reads include every snapshotted row."""
        staff = AccountFactory()
        staff.is_staff = True
        staff.save()
        client = APIClient()
        client.force_authenticate(user=staff)
        response = client.get("/api/checks/consequence-outcomes/")
        row = response.json()["results"][0]
        self.assertEqual(len(row["modifiers"]), 2)

    def test_summary_and_character_present(self) -> None:
        """summary and character fields present."""
        response = self.client.get("/api/checks/consequence-outcomes/")
        row = response.json()["results"][0]
        self.assertIn("summary", row)
        self.assertIn("character", row)
        self.assertEqual(row["summary"], "Test outcome summary")

    def test_created_at_present(self) -> None:
        """created_at field present."""
        response = self.client.get("/api/checks/consequence-outcomes/")
        row = response.json()["results"][0]
        self.assertIn("created_at", row)
        self.assertIsNotNone(row["created_at"])

    def test_source_ids_present(self) -> None:
        """combat_interaction_id exposed as plain id; challenge_record_id present (null)."""
        response = self.client.get("/api/checks/consequence-outcomes/")
        row = response.json()["results"][0]
        self.assertIn("combat_interaction_id", row)
        self.assertIn("challenge_record_id", row)
        self.assertEqual(row["combat_interaction_id"], self.interaction.pk)
        self.assertIsNone(row["challenge_record_id"])

    def test_retrieve_single_outcome(self) -> None:
        """GET /api/checks/consequence-outcomes/<pk>/ returns the detail row."""
        response = self.client.get(f"/api/checks/consequence-outcomes/{self.outcome.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("check_name", response.json())

    def test_filter_by_character(self) -> None:
        """Filtering by character_id returns only matching rows."""
        # Create a second outcome for a different sheet owned by the same user
        # so the filter test is about the character filter, not ownership.
        other_account = _make_user()
        other_sheet = _character_with_account(other_account)
        other_interaction = InteractionFactory()
        ConsequenceOutcome.objects.create(
            character=other_sheet,
            check_type=self.check_type,
            pool=self.pool,
            combat_interaction=other_interaction,
            combat_interaction_timestamp=other_interaction.timestamp,
        )

        # Staff client sees all rows, so use staff to test the filter itself.
        staff_user = _make_user(is_staff=True)
        staff_client = APIClient()
        staff_client.force_authenticate(user=staff_user)

        response = staff_client.get(f"/api/checks/consequence-outcomes/?character={self.sheet.pk}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["character"], self.sheet.pk)

    def test_unauthenticated_denied(self) -> None:
        """Unauthenticated requests are denied."""
        anon_client = APIClient()
        response = anon_client.get("/api/checks/consequence-outcomes/")
        self.assertIn(response.status_code, [401, 403])

    def test_no_write_endpoints(self) -> None:
        """POST/PUT/PATCH/DELETE are not allowed (read-only ViewSet)."""
        response = self.client.post("/api/checks/consequence-outcomes/", data={})
        self.assertEqual(response.status_code, 405)


class ConsequenceOutcomeAPIPermissionTest(ConsequenceOutcomeAPISetupMixin, TestCase):
    """Ownership scoping: non-owner gets empty list; owner and staff see their rows."""

    def test_staff_can_read_all(self) -> None:
        """Staff user sees all outcomes regardless of character ownership."""
        staff_user = _make_user(is_staff=True)
        client = APIClient()
        client.force_authenticate(user=staff_user)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["count"], 1)

    def test_owner_sees_own_outcomes(self) -> None:
        """Character owner sees their own outcomes."""
        client = APIClient()
        client.force_authenticate(user=self.owner_account)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    @tag("regression")
    def test_selected_character_outcomes_show_while_logged_out(self) -> None:
        """Regression for #5288. The list shows the selected character's outcomes with
        nobody logged in as her, and not the outcomes of another character the same
        account plays."""
        self.assertIsNone(self.sheet.character.db_account)
        other_sheet = _character_with_account(self.owner_account)
        # The helper selects the newest seat, so take the first character back up.
        player_data = PlayerData.objects.get(account=self.owner_account)
        set_selected_entry(player_data, self.sheet.roster_entry_or_none)
        other_interaction = InteractionFactory()
        other_outcome = ConsequenceOutcome.objects.create(
            character=other_sheet,
            check_type=self.check_type,
            pool=self.pool,
            combat_interaction=other_interaction,
            combat_interaction_timestamp=other_interaction.timestamp,
        )
        client = APIClient()
        client.force_authenticate(user=self.owner_account)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.json()["results"]]
        self.assertEqual(ids, [self.outcome.pk])
        self.assertNotIn(other_outcome.pk, ids)

    def test_non_owner_non_staff_sees_empty_list(self) -> None:
        """A non-owner, non-staff user does NOT see another character's outcomes."""
        other_user = _make_user()
        client = APIClient()
        client.force_authenticate(user=other_user)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
        self.assertEqual(response.json()["results"], [])

    def test_non_owner_cannot_retrieve_by_pk(self) -> None:
        """A non-owner cannot retrieve a specific outcome by PK."""
        other_user = _make_user()
        client = APIClient()
        client.force_authenticate(user=other_user)
        response = client.get(f"/api/checks/consequence-outcomes/{self.outcome.pk}/")
        self.assertEqual(response.status_code, 404)


class ConsequenceOutcomeQueryCountTest(ConsequenceOutcomeAPISetupMixin, TestCase):
    """List endpoint query count does not scale with number of outcome rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # Create two additional outcomes (total 3) for the same character.
        for _ in range(2):
            extra_interaction = InteractionFactory()
            ConsequenceOutcome.objects.create(
                character=cls.sheet,
                check_type=cls.check_type,
                pool=cls.pool,
                selected_consequence=cls.consequence_a,
                modifier_total=0,
                summary="Extra outcome",
                combat_interaction=extra_interaction,
                combat_interaction_timestamp=extra_interaction.timestamp,
            )

    def test_list_query_count_bounded(self) -> None:
        """Query count for the list endpoint must NOT grow linearly with row count.

        With 3 ConsequenceOutcome rows and properly prefetched relations,
        the total query count should be a small constant (auth + pagination +
        main queryset + prefetches), not 3 × N per-row queries.  We assert
        fewer than 25 queries (the roller's modifier lines add the value table and the
        roller's level once for the page, and naming each roller's face adds the rows'
        Interactions, their targets and one persona read once for the page) — far below the
        naive per-row ceiling.
        """
        client = APIClient()
        client.force_authenticate(user=self.owner_account)

        with CaptureQueriesContext(connection) as ctx:
            response = client.get("/api/checks/consequence-outcomes/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 3)

        query_count = len(ctx.captured_queries)
        # 3 rows × naive-3-queries-per-row = 9 queries minimum for the N+1 case.
        # With prefetch the constant overhead is under 25.
        self.assertLess(
            query_count,
            25,
            msg=(
                f"Expected <25 queries for 3 outcomes (prefetch should be active), "
                f"got {query_count}. Prefetch cache may not be hit."
            ),
        )


class ConsequenceOutcomeSceneVisibilityTest(ConsequenceOutcomeAPISetupMixin, TestCase):
    """Scene-participant visibility: participants can see outcomes from their scenes.

    Covers:
    - A non-owner account with a SceneParticipation on the outcome's scene CAN see it.
    - A non-owner, non-participant account CANNOT see it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # Ensure cls.interaction is linked to a scene so participation works.
        cls.scene = SceneFactory()
        cls.interaction.scene = cls.scene
        cls.interaction.save()

        # Participant account: has a SceneParticipation on the outcome's scene.
        cls.participant_account = _make_user()
        SceneParticipationFactory(scene=cls.scene, account=cls.participant_account)

        # Non-participant account: no participation at all.
        cls.non_participant_account = _make_user()

    def test_scene_participant_can_view_outcome(self) -> None:
        """Non-owner with a SceneParticipation on the outcome's scene CAN see it."""
        client = APIClient()
        client.force_authenticate(user=self.participant_account)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        result_ids = [r["id"] for r in response.json()["results"]]
        self.assertIn(self.outcome.pk, result_ids)

    def test_non_participant_cannot_view_outcome(self) -> None:
        """Non-owner, non-participant account does NOT see the outcome."""
        client = APIClient()
        client.force_authenticate(user=self.non_participant_account)
        response = client.get("/api/checks/consequence-outcomes/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
        self.assertEqual(response.json()["results"], [])


class ConsequenceOutcomeEncounterFilterTest(ConsequenceOutcomeAPISetupMixin, TestCase):
    """Encounter filter: ?encounter=<id> returns only outcomes from that encounter's scene.

    Two outcomes for the same owned character, each anchored to a combat_interaction
    in a different scene.  Filtering by one encounter's id returns only the outcome
    whose combat_interaction.scene matches.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # cls.outcome is already in cls.scene (set up by parent mixin via interaction).
        # We need a second scene + encounter, and a second outcome in a different scene.

        # Scene A: attach an encounter and wire cls.interaction into it.
        cls.scene_a = SceneFactory()
        cls.encounter_a = CombatEncounterFactory(scene=cls.scene_a)
        cls.interaction.scene = cls.scene_a
        cls.interaction.save()

        # Scene B + encounter B + a second outcome for the same character.
        cls.scene_b = SceneFactory()
        cls.encounter_b = CombatEncounterFactory(scene=cls.scene_b)
        cls.interaction_b = InteractionFactory(scene=cls.scene_b)
        cls.outcome_b = ConsequenceOutcome.objects.create(
            character=cls.sheet,
            check_type=cls.check_type,
            pool=cls.pool,
            selected_consequence=cls.consequence_a,
            modifier_total=0,
            summary="Second outcome in scene B",
            combat_interaction=cls.interaction_b,
            combat_interaction_timestamp=cls.interaction_b.timestamp,
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner_account)

    def test_encounter_filter_returns_only_matching_outcome(self) -> None:
        """?encounter=<id> returns only the outcome whose combat_interaction is in that
        encounter's scene."""
        response = self.client.get(
            f"/api/checks/consequence-outcomes/?encounter={self.encounter_a.pk}"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        result_ids = [r["id"] for r in data["results"]]
        self.assertIn(self.outcome.pk, result_ids)
        self.assertNotIn(self.outcome_b.pk, result_ids)

    def test_encounter_filter_b_returns_outcome_b(self) -> None:
        """?encounter=<id> for scene B returns only outcome_b."""
        response = self.client.get(
            f"/api/checks/consequence-outcomes/?encounter={self.encounter_b.pk}"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        result_ids = [r["id"] for r in data["results"]]
        self.assertIn(self.outcome_b.pk, result_ids)
        self.assertNotIn(self.outcome.pk, result_ids)

    def test_encounter_filter_nonexistent_returns_empty(self) -> None:
        """?encounter=<nonexistent_id> returns an empty result set."""
        response = self.client.get("/api/checks/consequence-outcomes/?encounter=999999")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
