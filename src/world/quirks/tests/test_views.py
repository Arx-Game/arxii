"""The quirks endpoints, and the visibility fields on the goals endpoints (#5381).

Runs on the SQLite tier: the journeys that cover the same requests are PostgreSQL-only.
The character is named by the ``X-Character-ID`` header and checked against the
account's own roster tenures, with nothing patched.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.models import CharacterGoal
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.factories import QuirkFactory
from world.quirks.models import Quirk
from world.secrets.constants import SecretLevel
from world.secrets.models import Secret
from world.stories.tests.played_by import play_as

URL = "/api/quirks/my-quirks/"


class QuirkEndpoints(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.headers = {"X-Character-ID": str(self.sheet.character.pk)}

    def _post(self, **data: object):
        return self.client.post(URL, data, format="json", headers=self.headers)

    def _patch(self, quirk_id: int, **data: object):
        return self.client.patch(f"{URL}{quirk_id}/", data, format="json", headers=self.headers)

    def test_a_like_is_written_listed_changed_and_deleted(self) -> None:
        created = self._post(kind="like", name="Being admired", description="A room that turns.")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(
            {key: created.data[key] for key in ("kind", "name", "description", "status")},
            {
                "kind": "like",
                "name": "Being admired",
                "description": "A room that turns.",
                "status": "active",
            },
        )
        self.assertEqual(
            {
                key: created.data[key]
                for key in ("visibility", "is_shareable", "public_reach", "secret_level")
            },
            {
                "visibility": "private",
                "is_shareable": False,
                "public_reach": "",
                "secret_level": None,
            },
        )
        quirk_id = created.data["id"]

        listed = self.client.get(URL, headers=self.headers)
        self.assertEqual([row["id"] for row in listed.data["quirks"]], [quirk_id])

        changed = self._patch(quirk_id, name="Being adored", status="hidden")
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.data)
        self.assertEqual((changed.data["name"], changed.data["status"]), ("Being adored", "hidden"))
        # The description was not sent, so it is kept.
        self.assertEqual(changed.data["description"], "A room that turns.")

        # The player's own list still holds a hidden quirk, and can be narrowed.
        hidden = self.client.get(URL, {"status": "hidden"}, headers=self.headers)
        self.assertEqual(len(hidden.data["quirks"]), 1)
        active = self.client.get(URL, {"status": "active"}, headers=self.headers)
        self.assertEqual(active.data["quirks"], [])

        deleted = self.client.delete(f"{URL}{quirk_id}/", headers=self.headers)
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Quirk.objects.exists())

    def test_a_hang_up_is_made_a_rumor_at_a_level_and_then_private(self) -> None:
        created = self._post(
            kind="hang_up",
            name="Taking the bait",
            visibility="public",
            public_reach="rumor",
            secret_level=SecretLevel.WHISPERS,
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        self.assertEqual(
            (
                created.data["visibility"],
                created.data["public_reach"],
                created.data["secret_level"],
            ),
            ("public", "rumor", SecretLevel.WHISPERS),
        )
        quirk = Quirk.objects.get(pk=created.data["id"])
        self.assertEqual(Secret.objects.get(pk=quirk.rumor_secret_id).level, SecretLevel.WHISPERS)

        private = self._patch(quirk.pk, visibility="private", is_shareable=True)
        self.assertEqual(
            (
                private.data["visibility"],
                private.data["is_shareable"],
                private.data["public_reach"],
                private.data["secret_level"],
            ),
            ("private", True, "", None),
        )
        self.assertFalse(Secret.objects.filter(subject_sheet=self.sheet).exists())

    def test_what_the_endpoints_refuse(self) -> None:
        self.assertEqual(
            self._post(kind="struggle", name="Flattery").status_code, status.HTTP_400_BAD_REQUEST
        )
        self.assertEqual(self._post(kind="like").status_code, status.HTTP_400_BAD_REQUEST)
        refused = self._post(kind="like", name="Flattery", visibility="public")
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(refused.data["detail"], "A public entry is a rumor or well known.")
        self.assertFalse(Quirk.objects.exists())

    def test_another_characters_quirk_is_not_found(self) -> None:
        theirs = QuirkFactory(kind=QuirkKind.HANG_UP, name="Theirs")
        for response in (
            self._patch(theirs.pk, name="Mine now"),
            self.client.delete(f"{URL}{theirs.pk}/", headers=self.headers),
        ):
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(response.data["detail"], "No such like or hang-up found.")
        theirs.refresh_from_db()
        self.assertEqual((theirs.name, theirs.status), ("Theirs", QuirkStatus.ACTIVE))

    def test_a_character_the_account_does_not_play_is_refused(self) -> None:
        other = CharacterSheetFactory()
        QuirkFactory(character=other)
        headers = {"X-Character-ID": str(other.character.pk)}
        self.assertEqual(
            self.client.get(URL, headers=headers).status_code, status.HTTP_404_NOT_FOUND
        )
        response = self.client.post(
            URL, {"kind": "like", "name": "Planted"}, format="json", headers=headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(Quirk.objects.filter(character=other).count(), 1)
        self.assertEqual(
            APIClient().get(URL, headers=self.headers).status_code, status.HTTP_403_FORBIDDEN
        )


class GoalVisibilityOnTheGoalsEndpoints(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.headers = {"X-Character-ID": str(self.sheet.character.pk)}

    def _update(self, goals: list[dict]):
        return self.client.post(
            "/api/goals/my-goals/update/", {"goals": goals}, format="json", headers=self.headers
        )

    def test_a_goal_carries_who_can_see_it(self) -> None:
        first = self._update([{"title": "Keep the door", "points": 5}])
        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        (row,) = first.data["goals"]
        self.assertEqual(
            (row["visibility"], row["is_shareable"], row["public_reach"], row["secret_level"]),
            ("private", False, "", None),
        )

        rumor = self._update(
            [
                {
                    "id": row["id"],
                    "title": "Keep the door",
                    "points": 5,
                    "visibility": "public",
                    "public_reach": "rumor",
                }
            ]
        )
        (row,) = rumor.data["goals"]
        self.assertEqual(
            (row["visibility"], row["public_reach"], row["secret_level"]),
            ("public", "rumor", SecretLevel.UNCOMMON_KNOWLEDGE),
        )
        listed = self.client.get("/api/goals/my-goals/", headers=self.headers)
        self.assertEqual(listed.data["goals"][0]["secret_level"], SecretLevel.UNCOMMON_KNOWLEDGE)

        # A save that says nothing about visibility keeps the rumor.
        kept = self._update([{"id": row["id"], "title": "Keep the door", "points": 6}])
        self.assertEqual(kept.data["goals"][0]["public_reach"], "rumor")
        self.assertTrue(CharacterGoal.objects.get(pk=row["id"]).is_rumor)

        refused = self._update(
            [{"id": row["id"], "title": "Keep the door", "points": 6, "visibility": "public"}]
        )
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(refused.data["detail"], "A public entry is a rumor or well known.")
