"""Tests for player submission ViewSets."""

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    RoomProfileFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.player_submissions.constants import SubmissionStatus
from world.player_submissions.factories import (
    BugReportFactory,
    PlayerFeedbackFactory,
    PlayerReportFactory,
    SystemErrorReportFactory,
)
from world.player_submissions.models import PlayerReport
from world.roster.factories import RosterTenureFactory


def _create_played_persona(account, key: str = "TestChar"):
    """Build a valid account -> tenure -> character -> persona chain.

    Returns the (character, persona) pair so tests can post valid
    submissions and assert on the resulting rows.
    """
    character = CharacterFactory(db_key=key)
    identity = CharacterSheetFactory(character=character)
    persona = identity.primary_persona
    RosterTenureFactory(
        roster_entry__character_sheet__character=character,
        player_data__account=account,
    )
    return character, persona


class PlayerFeedbackListTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff_account = AccountFactory(username="staffuser", is_staff=True)
        cls.regular_account = AccountFactory(username="regular")
        PlayerFeedbackFactory.create_batch(3)

    def test_non_staff_cannot_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular_account)
        response = client.get("/api/player-submissions/feedback/")
        self.assertEqual(response.status_code, 403)


class PlayerReportPermissionTest(TestCase):
    """Safety-critical: verify non-staff cannot access player reports."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="permstaff", is_staff=True)
        cls.regular = AccountFactory(username="permregular")
        cls.report = PlayerReportFactory()

    def test_unauthenticated_cannot_list(self) -> None:
        client = APIClient()
        response = client.get("/api/player-submissions/player-reports/")
        self.assertIn(response.status_code, (401, 403))

    def test_regular_user_cannot_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get("/api/player-submissions/player-reports/")
        self.assertEqual(response.status_code, 403)

    def test_regular_user_cannot_retrieve(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get(
            f"/api/player-submissions/player-reports/{self.report.pk}/",
        )
        self.assertEqual(response.status_code, 403)

    def test_regular_user_cannot_update(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.patch(
            f"/api/player-submissions/player-reports/{self.report.pk}/",
            {"status": "reviewed"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)


class BugReportPermissionTest(TestCase):
    """Verify non-staff cannot list/retrieve bug reports."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="bugstaff", is_staff=True)
        cls.regular = AccountFactory(username="bugregular")
        cls.bug = BugReportFactory()

    def test_unauthenticated_cannot_list(self) -> None:
        client = APIClient()
        response = client.get("/api/player-submissions/bug-reports/")
        self.assertIn(response.status_code, (401, 403))

    def test_regular_user_cannot_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get("/api/player-submissions/bug-reports/")
        self.assertEqual(response.status_code, 403)

    def test_regular_user_cannot_retrieve(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get(
            f"/api/player-submissions/bug-reports/{self.bug.pk}/",
        )
        self.assertEqual(response.status_code, 403)


class SystemErrorReportViewSetTest(TestCase):
    """Staff triage of auto-captured errors: list, inspect, status-update; no create."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="errstaff", is_staff=True)
        cls.regular = AccountFactory(username="errregular")
        cls.report = SystemErrorReportFactory(occurrence_count=3)

    def test_regular_user_cannot_list(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.get("/api/player-submissions/system-errors/")
        self.assertEqual(response.status_code, 403)

    def test_unauthenticated_cannot_list(self) -> None:
        client = APIClient()
        response = client.get("/api/player-submissions/system-errors/")
        self.assertIn(response.status_code, (401, 403))

    def test_regular_user_cannot_update(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.patch(
            f"/api/player-submissions/system-errors/{self.report.pk}/",
            {"status": SubmissionStatus.REVIEWED},
            format="json",
        )
        self.assertEqual(response.status_code, 403)


class HiddenPresenceReportTest(TestCase):
    """#3288 — report the room's unseen presence without ever learning who it is."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.conditions.factories import (
            ConditionCategoryFactory,
            ConditionInstanceFactory,
            ConditionTemplateFactory,
        )

        cls.room = RoomProfileFactory().objectdb
        cls.account = AccountFactory(username="hp-reporter")
        cls.character, cls.reporter_persona = _create_played_persona(cls.account, "HPReporter")
        cls.character.location = cls.room
        cls.character.save()

        cls.hidden_account = AccountFactory(username="hp-hidden")
        cls.hidden_character, cls.hidden_persona = _create_played_persona(
            cls.hidden_account, "HPHidden"
        )
        cls.hidden_character.location = cls.room
        cls.hidden_character.save()

        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        template = ConditionTemplateFactory(name="Concealed", category=category)
        ConditionInstanceFactory(
            target=cls.hidden_character,
            condition=template,
            source_description="sneaking",
        )

    def _post(self, client: APIClient):
        return client.post(
            "/api/player-submissions/player-reports/hidden-presence/",
            {
                "reporter_persona": self.reporter_persona.pk,
                "behavior_description": "lurking to make people uncomfortable",
            },
            format="json",
        )

    def test_files_report_against_resolved_hidden_occupant(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.account)
        response = self._post(client)
        self.assertEqual(response.status_code, 201)
        report = PlayerReport.objects.get()
        self.assertEqual(report.reported_persona, self.hidden_persona)
        self.assertEqual(report.reported_account, self.hidden_account)
        self.assertEqual(report.reporter_account, self.account)

    def test_response_carries_no_identity(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.account)
        response = self._post(client)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json().keys()), {"filed"})

    def test_no_hidden_presence_rejects(self) -> None:
        from world.conditions.models import ConditionInstance

        ConditionInstance.objects.all().delete()
        client = APIClient()
        client.force_authenticate(user=self.account)
        response = self._post(client)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PlayerReport.objects.count(), 0)

    def test_unauthenticated_rejected(self) -> None:
        response = self._post(APIClient())
        self.assertIn(response.status_code, (401, 403))
