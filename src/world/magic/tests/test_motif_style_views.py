"""Tests for MotifStyleViewSet — HTTP contract for list/bind/unbind (#2030).

Exercises the endpoints the way the web frontend hits them:
  • GET  /api/magic/motif-styles/        → the actor's style bindings
  • POST /api/magic/motif-styles/bind/   → bind a style to a claimed resonance
  • POST /api/magic/motif-styles/unbind/ → remove a binding
  • a character the account does not play → 404
  • bad style_id / bad resonance_id → 400 with detail
  • bind to an unclaimed resonance → 400 with the service ``user_message``
  • ?character_sheet= scopes to that (owned, non-selected) character
  • ?character_sheet= naming an unowned character → 404, never the selected character

Mirrors ``world/magic/tests/test_signature_viewset.py`` — real Actions run
against real service-layer state (nothing mocked).
"""

from __future__ import annotations

from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.items.factories import StyleFactory
from world.magic.factories import CharacterResonanceFactory, ResonanceFactory
from world.magic.models import MotifResonanceStyle
from world.magic.views_motif_style import MotifStyleViewSet
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry


def _actor_user(character, *, available_characters=None):
    """Return a real account with ``character`` durably selected."""
    from world.roster.models import RosterTenure

    tenure = (
        RosterTenure.objects.filter(roster_entry__character_sheet__character=character)
        .select_related("player_data__account", "roster_entry")
        .first()
    )
    if tenure is None:
        account = AccountFactory()
        entry = RosterEntryFactory(character_sheet=character.sheet_data)
        tenure = RosterTenureFactory(player_data__account=account, roster_entry=entry)
    account = tenure.player_data.account
    character.db_account = account
    character.save(update_fields=["db_account"])
    set_selected_entry(tenure.player_data, tenure.roster_entry)
    owned = available_characters if available_characters is not None else [character]
    for other in owned:
        # A character the account plays is a real tenure: the acting-persona mixin reads
        # the account's roster entries, not a stubbed list.
        if not RosterTenure.objects.filter(
            player_data=tenure.player_data, roster_entry__character_sheet__character=other
        ).exists():
            other_entry = RosterEntryFactory(character_sheet=other.sheet_data)
            RosterTenureFactory(player_data=tenure.player_data, roster_entry=other_entry)
    account.get_available_characters = lambda: owned
    return account


def _no_puppet_user(*, available_characters=None):
    """Return a real account with no selected character."""
    account = AccountFactory()
    owned = available_characters or []
    account.get_available_characters = lambda: owned
    return account


class MotifStyleViewSetTestBase(TestCase):
    """Common setup: one character with a claimed resonance and a Style catalog row."""

    def setUp(self) -> None:
        from evennia.utils.idmapper.models import flush_cache

        flush_cache()
        self.factory = APIRequestFactory()

        self.character = CharacterFactory()
        self.sheet = CharacterSheetFactory(character=self.character)
        self.resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.resonance)
        self.style = StyleFactory(name="Seductive")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_list(self, puppet, *, character_id=None):
        named = self.character.pk if character_id is None else character_id
        request = self.factory.get("/api/magic/motif-styles/", {"character_sheet": named})
        force_authenticate(request, user=puppet)
        view = MotifStyleViewSet.as_view({"get": "list"})
        return view(request)

    def _post_bind(self, puppet, payload, *, character_id=None):
        named = self.character.pk if character_id is None else character_id
        request = self.factory.post(
            f"/api/magic/motif-styles/bind/?character_sheet={named}", payload, format="json"
        )
        force_authenticate(request, user=puppet)
        view = MotifStyleViewSet.as_view({"post": "bind"})
        return view(request)

    def _post_unbind(self, puppet, payload, *, character_id=None):
        named = self.character.pk if character_id is None else character_id
        request = self.factory.post(
            f"/api/magic/motif-styles/unbind/?character_sheet={named}", payload, format="json"
        )
        force_authenticate(request, user=puppet)
        view = MotifStyleViewSet.as_view({"post": "unbind"})
        return view(request)


# ===========================================================================
# list
# ===========================================================================


class MotifStyleListEndpointTests(MotifStyleViewSetTestBase):
    def test_list_unplayed_character_returns_404(self) -> None:
        resp = self._get_list(_no_puppet_user())

        self.assertEqual(resp.status_code, 404)

    def test_list_returns_bindings_with_exact_contract_keys(self) -> None:
        self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
        )

        resp = self._get_list(_actor_user(self.character))

        self.assertEqual(resp.status_code, 200)
        bindings = resp.data["bindings"]
        self.assertEqual(len(bindings), 1)
        row = bindings[0]
        self.assertEqual(
            set(row.keys()),
            {"style_id", "style_name", "audacity", "resonance_id", "resonance_name"},
        )
        self.assertEqual(row["style_id"], self.style.pk)
        self.assertEqual(row["style_name"], self.style.name)
        self.assertEqual(row["resonance_id"], self.resonance.pk)
        self.assertEqual(row["resonance_name"], self.resonance.name)


# ===========================================================================
# bind
# ===========================================================================


class MotifStyleBindEndpointTests(MotifStyleViewSetTestBase):
    def test_bind_unplayed_character_returns_404(self) -> None:
        resp = self._post_bind(
            _no_puppet_user(),
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
        )

        self.assertEqual(resp.status_code, 404)

    def test_bind_creates_row(self) -> None:
        resp = self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
        )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["style_id"], self.style.pk)
        self.assertEqual(resp.data["resonance_id"], self.resonance.pk)
        self.assertTrue(
            MotifResonanceStyle.objects.filter(
                motif_resonance__motif__character=self.sheet,
                style=self.style,
                motif_resonance__resonance=self.resonance,
            ).exists()
        )

    def test_bind_bad_style_id_returns_400_with_detail(self) -> None:
        resp = self._post_bind(
            _actor_user(self.character),
            {"style_id": 999_999, "resonance_id": self.resonance.pk},
        )

        self.assertEqual(resp.status_code, 400)
        self.assertIn("detail", resp.data)

    def test_bind_bad_resonance_id_returns_400_with_detail(self) -> None:
        resp = self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": 999_999},
        )

        self.assertEqual(resp.status_code, 400)
        self.assertIn("detail", resp.data)

    def test_bind_unclaimed_resonance_returns_400_with_service_message(self) -> None:
        unclaimed = ResonanceFactory()

        resp = self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": unclaimed.pk},
        )

        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["detail"], "You have not claimed that resonance.")


# ===========================================================================
# unbind
# ===========================================================================


class MotifStyleUnbindEndpointTests(MotifStyleViewSetTestBase):
    def setUp(self) -> None:
        super().setUp()
        self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
        )

    def test_unbind_unplayed_character_returns_404(self) -> None:
        resp = self._post_unbind(_no_puppet_user(), {"style_id": self.style.pk})

        self.assertEqual(resp.status_code, 404)

    def test_unbind_removes_row(self) -> None:
        resp = self._post_unbind(_actor_user(self.character), {"style_id": self.style.pk})

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["style_id"], self.style.pk)
        self.assertFalse(
            MotifResonanceStyle.objects.filter(
                motif_resonance__motif__character=self.sheet, style=self.style
            ).exists()
        )

    def test_unbind_unknown_style_id_returns_400(self) -> None:
        other_style = StyleFactory(name="Stoic")

        resp = self._post_unbind(_actor_user(self.character), {"style_id": other_style.pk})

        self.assertEqual(resp.status_code, 400)


# ===========================================================================
# ?character_sheet= scoping (#2030 review fix)
# ===========================================================================


class MotifStyleCharacterQueryScopingTests(MotifStyleViewSetTestBase):
    """A puppeted account viewing/mutating a *different*, owned character's sheet
    must act on THAT character's bindings, not the selected one's — and a query
    naming a character the account doesn't own must be rejected outright
    rather than silently falling back to the puppet.
    """

    def setUp(self) -> None:
        super().setUp()
        # A second, non-puppeted character owned by the same account, with its
        # own claimed resonance and an existing binding — distinct from the
        # puppet's own binding created in some tests.
        self.alt_character = CharacterFactory()
        self.alt_sheet = CharacterSheetFactory(character=self.alt_character)
        self.alt_resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=self.alt_sheet, resonance=self.alt_resonance)

        # A wholly unrelated account's character — never owned by our caller.
        self.unowned_character = CharacterFactory()

    def test_list_scopes_to_named_character_not_selected(self) -> None:
        # Bind a style on the PUPPET (self.character) — should NOT show up when
        # scoped to the alt via the query.
        self._post_bind(
            _actor_user(self.character),
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
        )
        # Bind a different style on the alt character directly via the query.
        alt_style = StyleFactory(name="Stoic")
        user = _actor_user(
            self.character, available_characters=[self.character, self.alt_character]
        )
        self._post_bind(
            user,
            {"style_id": alt_style.pk, "resonance_id": self.alt_resonance.pk},
            character_id=self.alt_character.pk,
        )

        resp = self._get_list(user, character_id=self.alt_character.pk)

        self.assertEqual(resp.status_code, 200)
        bindings = resp.data["bindings"]
        self.assertEqual(len(bindings), 1)
        self.assertEqual(bindings[0]["style_id"], alt_style.pk)
        self.assertEqual(bindings[0]["resonance_id"], self.alt_resonance.pk)

    def test_bind_writes_to_named_character_not_selected(self) -> None:
        user = _actor_user(
            self.character, available_characters=[self.character, self.alt_character]
        )

        resp = self._post_bind(
            user,
            {"style_id": self.style.pk, "resonance_id": self.alt_resonance.pk},
            character_id=self.alt_character.pk,
        )

        self.assertEqual(resp.status_code, 200)
        self.assertTrue(
            MotifResonanceStyle.objects.filter(
                motif_resonance__motif__character=self.alt_sheet, style=self.style
            ).exists()
        )
        self.assertFalse(
            MotifResonanceStyle.objects.filter(
                motif_resonance__motif__character=self.sheet, style=self.style
            ).exists()
        )

    def test_unbind_writes_to_named_character_not_selected(self) -> None:
        user = _actor_user(
            self.character, available_characters=[self.character, self.alt_character]
        )
        self._post_bind(
            user,
            {"style_id": self.style.pk, "resonance_id": self.alt_resonance.pk},
            character_id=self.alt_character.pk,
        )

        resp = self._post_unbind(
            user, {"style_id": self.style.pk}, character_id=self.alt_character.pk
        )

        self.assertEqual(resp.status_code, 200)
        self.assertFalse(
            MotifResonanceStyle.objects.filter(
                motif_resonance__motif__character=self.alt_sheet, style=self.style
            ).exists()
        )

    def test_list_naming_unowned_character_returns_404_not_selected_fallback(self) -> None:
        user = _actor_user(self.character, available_characters=[self.character])

        resp = self._get_list(user, character_id=self.unowned_character.pk)

        self.assertEqual(resp.status_code, 404)

    def test_bind_naming_unowned_character_returns_404(self) -> None:
        user = _actor_user(self.character, available_characters=[self.character])

        resp = self._post_bind(
            user,
            {"style_id": self.style.pk, "resonance_id": self.resonance.pk},
            character_id=self.unowned_character.pk,
        )

        self.assertEqual(resp.status_code, 404)
        self.assertFalse(MotifResonanceStyle.objects.filter(style=self.style).exists())

    def test_unbind_naming_unowned_character_returns_404(self) -> None:
        user = _actor_user(self.character, available_characters=[self.character])

        resp = self._post_unbind(
            user, {"style_id": self.style.pk}, character_id=self.unowned_character.pk
        )

        self.assertEqual(resp.status_code, 404)
