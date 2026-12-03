"""API tests for GET/PATCH /api/roster/visibility-settings/ (#1484, #1463 follow-up).

The web control for quiet/hidden mode (``appear_offline``). Scoped to the requesting player's
active character; the write reuses ``set_appear_offline``.
"""

from django.test import TestCase, tag
from rest_framework.test import APIRequestFactory, force_authenticate

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import TenureDisplaySettingsFactory
from world.roster.models import TenureDisplaySettings
from world.roster.views.settings_views import VisibilitySettingsView
from world.stories.tests.played_by import play_as

URL = "/api/roster/visibility-settings/"


class VisibilitySettingsViewTests(TestCase):
    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        self.entry = play_as(self.account, self.sheet, select=True)
        self.tenure = self.entry.current_tenure
        self.factory = APIRequestFactory()

    def _request(self, method, *, account=None, data=None):
        request = getattr(self.factory, method)(URL, data or {}, format="json")
        force_authenticate(request, user=account or self.account)
        return VisibilitySettingsView.as_view()(request)

    def test_get_defaults_to_visible_when_no_settings_row(self):
        resp = self._request("get")
        assert resp.status_code == 200
        assert resp.data["appear_offline"] is False

    def test_get_reflects_stored_value(self):
        TenureDisplaySettingsFactory(tenure=self.tenure, appear_offline=True)
        resp = self._request("get")
        assert resp.status_code == 200
        assert resp.data["appear_offline"] is True

    def test_patch_enables_hidden_mode(self):
        resp = self._request("patch", data={"appear_offline": True})
        assert resp.status_code == 200
        assert resp.data["appear_offline"] is True
        assert TenureDisplaySettings.objects.get(tenure=self.tenure).appear_offline is True

    def test_patch_disables_hidden_mode(self):
        TenureDisplaySettingsFactory(tenure=self.tenure, appear_offline=True)
        resp = self._request("patch", data={"appear_offline": False})
        assert resp.status_code == 200
        assert resp.data["appear_offline"] is False
        assert TenureDisplaySettings.objects.get(tenure=self.tenure).appear_offline is False

    def test_patch_requires_the_field(self):
        resp = self._request("patch", data={})
        assert resp.status_code == 400

    def test_no_played_character_is_400(self):
        resp = self._request("get", account=AccountFactory())
        assert resp.status_code == 400

    @tag("regression")
    def test_hidden_mode_is_set_on_the_selected_character_of_two(self):
        """Regression for #5288. Nobody puppets either character, and the account plays two.

        The endpoint read ``user.puppet``, a list under multisession mode, so it refused
        every real player; it also has to act on the selected character, not the other.
        """
        other = play_as(self.account, CharacterSheetFactory())
        resp = self._request("patch", data={"appear_offline": True})
        assert resp.status_code == 200
        assert TenureDisplaySettings.objects.get(tenure=self.tenure).appear_offline is True
        assert not TenureDisplaySettings.objects.filter(tenure=other.current_tenure).exists()
