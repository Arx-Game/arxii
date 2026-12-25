"""The admin's approve action when the player has no free slot (#3996)."""

from django.test import TestCase, override_settings

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import (
    PlayerDataFactory,
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import (
    ActivityRequirement,
    ApplicationStatus,
    RosterType,
)


def _held(player_data, *, requirement=ActivityRequirement.NONE, **sheet_kwargs):
    """A current tenure for ``player_data`` on an Active-shelf entry."""
    roster = RosterFactory(roster_type=RosterType.ACTIVE)
    sheet = CharacterSheetFactory(**sheet_kwargs)
    entry = RosterEntryFactory(
        character_sheet=sheet, roster=roster, activity_requirement=requirement
    )
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return entry


class SlotGateWrapperTests(TestCase):
    """The approval wrappers turn SlotsFullError into their own refusal (#3996)."""

    @classmethod
    def setUpTestData(cls):
        from world.roster.seeds import ensure_rosters

        ensure_rosters()
        cls.staff = AccountFactory(is_staff=True)
        PlayerDataFactory(account=cls.staff)
        cls.player = AccountFactory()
        cls.player_data = PlayerDataFactory(account=cls.player)

    def _full_application(self):
        from world.roster.models import Roster

        target = RosterEntryFactory(roster=Roster.objects.get(roster_type=RosterType.AVAILABLE))
        application = RosterApplicationFactory(
            player_data=self.player_data, character=target.character_sheet
        )
        _held(self.player_data)
        self.player_data.__dict__.pop("cached_tenures", None)
        return application

    @override_settings(CHARACTER_SLOTS_BASELINE=1)
    def test_admin_action_reports_the_refusal_and_continues(self):
        from unittest.mock import MagicMock

        from django.contrib.admin.sites import AdminSite
        from rest_framework.test import APIRequestFactory

        from world.roster.admin import RosterApplicationAdmin
        from world.roster.models import RosterApplication

        application = self._full_application()
        model_admin = RosterApplicationAdmin(RosterApplication, AdminSite())
        model_admin.message_user = MagicMock()
        request = APIRequestFactory().post("/")
        request.user = self.staff
        model_admin.approve_applications(
            request, RosterApplication.objects.filter(pk=application.pk)
        )
        messages = [str(call.args[1]) for call in model_admin.message_user.call_args_list]
        assert any("not approved" in m for m in messages), messages
        assert any("Approved 0 applications" in m for m in messages), messages
        application.refresh_from_db()
        assert application.status == ApplicationStatus.PENDING
