"""Tests for the alternate-self web surface (#1111 slice 4).

Mirrors the active-persona view tests (``world.scenes.tests.test_active_persona``).
All mutators dispatch through ``dispatch_player_action`` to the shared REGISTRY
actions, so these tests prove the HTTP thin layer is wired correctly.
"""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import seed_doubling_ladder
from world.conditions.capability_content import AT_WILL_SHIFTING
from world.conditions.factories import CapabilityTypeFactory
from world.forms.factories import (
    ActiveAlternateSelfFactory,
    AlternateSelfFactory,
    BuildFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
)
from world.forms.models import ActiveAlternateSelf, FormType
from world.forms.views import AlternateSelfViewSet, CharacterFormViewSet
from world.mechanics.factories import ModifierCategoryFactory, ModifierSourceFactory
from world.mechanics.models import CharacterModifier, ModifierTarget
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.stories.tests.played_by import play_as


def _sheet():
    character = CharacterFactory()
    sheet = CharacterSheetFactory(character=character)
    return character, sheet


def _selected_account(sheet):
    """Return an account with ``sheet`` as its durable selected character."""
    account = AccountFactory()
    entry = RosterEntryFactory(character_sheet=sheet)
    tenure = RosterTenureFactory(player_data__account=account, roster_entry=entry)
    set_selected_entry(tenure.player_data, entry)
    return account, tenure


def _grant_at_will_shifting(sheet):
    capability = CapabilityTypeFactory(name=AT_WILL_SHIFTING, innate_level_tenths=0)
    category = ModifierCategoryFactory(name="capability")
    target = ModifierTarget.objects.create(
        name=f"capability_{capability.pk}",
        category=category,
        target_capability=capability,
    )
    source = ModifierSourceFactory()
    CharacterModifier.objects.create(
        character=sheet,
        target=target,
        source=source,
        value=1,
    )


class CharacterFormListEndpointTests(TestCase):
    @tag("regression")
    def test_list_shows_selected_characters_forms_while_logged_out(self):
        """Regression for #5288. The list shows the forms of the character the account has
        selected with nobody logged in as her, and not those of another character the same
        account plays."""
        _, selected_sheet = _sheet()
        _, other_sheet = _sheet()
        account = AccountFactory()
        play_as(account, other_sheet)
        play_as(account, selected_sheet, select=True)
        self.assertIsNone(selected_sheet.character.db_account)
        mine = CharacterFormFactory(character=selected_sheet, name="Mine")
        CharacterFormFactory(character=other_sheet, name="Other")
        request = APIRequestFactory().get("/api/forms/character-forms/")
        force_authenticate(request, user=account)

        resp = CharacterFormViewSet.as_view({"get": "list"})(request)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual([row["id"] for row in resp.data], [mine.pk])


class AlternateSelfListEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.character, cls.sheet = _sheet()
        cls.account, cls.tenure = _selected_account(cls.sheet)
        cls.true_form = CharacterFormFactory(
            character=cls.sheet, name="True", form_type=FormType.TRUE
        )
        CharacterFormStateFactory(character=cls.character.sheet_data, active_form=cls.true_form)
        cls.alt = AlternateSelfFactory(character=cls.sheet, display_name="the Beast")
        ActiveAlternateSelfFactory(character=cls.sheet, alternate_self=cls.alt)

    def setUp(self):
        set_selected_entry(self.tenure.player_data, self.tenure.roster_entry)
        self.factory = APIRequestFactory()
        self.view = AlternateSelfViewSet.as_view({"get": "list"})

    def _get(self, *, puppet, character_sheet_id):
        request = self.factory.get(
            "/api/forms/alternate-selves/",
            {"character_sheet": character_sheet_id},
        )
        set_selected_entry(
            self.tenure.player_data, self.tenure.roster_entry if puppet is not None else None
        )
        force_authenticate(request, user=self.account)
        return self.view(request)

    def test_list_includes_owned_alternate_self_marked_active(self):
        resp = self._get(puppet=self.character, character_sheet_id=self.sheet.pk)
        self.assertEqual(resp.status_code, 200)
        results = resp.data["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], self.alt.pk)
        self.assertEqual(results[0]["display_name"], self.alt.display_name)
        self.assertIs(results[0]["is_active"], True)


class ShiftFormEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_doubling_ladder()
        cls.character, cls.sheet = _sheet()
        cls.account, cls.tenure = _selected_account(cls.sheet)
        cls.true_form = CharacterFormFactory(
            character=cls.sheet, name="True", form_type=FormType.TRUE
        )
        CharacterFormStateFactory(character=cls.character.sheet_data, active_form=cls.true_form)
        cls.alt = AlternateSelfFactory(character=cls.sheet, display_name="the Beast")
        _grant_at_will_shifting(cls.sheet)

    def setUp(self):
        set_selected_entry(self.tenure.player_data, self.tenure.roster_entry)
        self.factory = APIRequestFactory()
        self.view = AlternateSelfViewSet.as_view({"post": "shift"})

    def _post(self, *, puppet, alternate_self_id):
        request = self.factory.post(
            "/api/forms/alternate-selves/shift/",
            {"alternate_self_id": alternate_self_id},
            format="json",
        )
        set_selected_entry(
            self.tenure.player_data, self.tenure.roster_entry if puppet is not None else None
        )
        force_authenticate(request, user=self.account)
        return self.view(request)

    def test_shift_dispatches_and_sets_active(self):
        resp = self._post(puppet=self.character, alternate_self_id=self.alt.pk)
        self.assertEqual(resp.status_code, 200)
        self.sheet.refresh_from_db()
        self.assertEqual(
            resp.data["active_alternate_self_id"],
            self.sheet.active_alternate_self.pk,
        )
        self.sheet.active_alternate_self.refresh_from_db()
        self.assertEqual(self.sheet.active_alternate_self.alternate_self, self.alt)

    def test_foreign_alternate_self_rejected_400(self):
        _, other_sheet = _sheet()
        foreign = AlternateSelfFactory(character=other_sheet)
        resp = self._post(puppet=self.character, alternate_self_id=foreign.pk)
        self.assertEqual(resp.status_code, 400)
        active, _ = ActiveAlternateSelf.objects.get_or_create(character=self.sheet)
        self.assertIsNone(active.alternate_self)

    def test_no_played_character_400(self):
        resp = self._post(puppet=None, alternate_self_id=self.alt.pk)
        self.assertEqual(resp.status_code, 400)


class RevertFormEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        seed_doubling_ladder()
        cls.character, cls.sheet = _sheet()
        cls.account, cls.tenure = _selected_account(cls.sheet)
        cls.true_form = CharacterFormFactory(
            character=cls.sheet, name="True", form_type=FormType.TRUE
        )
        CharacterFormStateFactory(character=cls.character.sheet_data, active_form=cls.true_form)
        cls.alt_form = CharacterFormFactory(character=cls.sheet)
        cls.alt = AlternateSelfFactory(
            character=cls.sheet,
            form=cls.alt_form,
            display_name="the Beast",
        )
        _grant_at_will_shifting(cls.sheet)

    def setUp(self):
        set_selected_entry(self.tenure.player_data, self.tenure.roster_entry)
        self.factory = APIRequestFactory()
        self.view = AlternateSelfViewSet.as_view({"post": "revert"})

    def _post(self, *, puppet):
        request = self.factory.post("/api/forms/alternate-selves/revert/", format="json")
        set_selected_entry(
            self.tenure.player_data, self.tenure.roster_entry if puppet is not None else None
        )
        force_authenticate(request, user=self.account)
        return self.view(request)

    def _assume(self):
        from actions.definitions.forms import ShiftFormAction

        ShiftFormAction().run(self.character, alternate_self_id=self.alt.pk)

    def test_revert_dispatches_and_clears_active(self):
        self._assume()
        resp = self._post(puppet=self.character)
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.data["active_alternate_self_id"])
        active = ActiveAlternateSelf.objects.get(character=self.sheet)
        self.assertIsNone(active.alternate_self)

    def test_no_played_character_400(self):
        resp = self._post(puppet=None)
        self.assertEqual(resp.status_code, 400)


@tag("regression")
class StaffBuildListTests(TestCase):
    """Regression for #5448: the staff sheet editor reads its build picker from
    ``/api/forms/builds/?all=true``, and a sheet may hold any build."""

    @classmethod
    def setUpTestData(cls):
        cls.average_pk = BuildFactory(name="b5448_average", is_cg_selectable=True).pk
        cls.hulking_pk = BuildFactory(name="b5448_hulking", is_cg_selectable=False).pk

    def _listed(self, account, url):
        client = APIClient()
        client.force_authenticate(user=account)
        return {row["id"] for row in client.get(url).json()}

    def test_staff_asking_for_every_build_get_the_unselectable_ones(self):
        listed = self._listed(AccountFactory(is_staff=True), "/api/forms/builds/?all=true")
        self.assertIn(self.average_pk, listed)
        self.assertIn(self.hulking_pk, listed)

    def test_character_creation_lists_only_selectable_builds_for_staff_and_players(self):
        for account in (AccountFactory(is_staff=True), AccountFactory()):
            listed = self._listed(account, "/api/forms/builds/")
            self.assertIn(self.average_pk, listed)
            self.assertNotIn(self.hulking_pk, listed)

    def test_a_player_asking_for_every_build_gets_only_selectable_ones(self):
        listed = self._listed(AccountFactory(), "/api/forms/builds/?all=true")
        self.assertNotIn(self.hulking_pk, listed)
