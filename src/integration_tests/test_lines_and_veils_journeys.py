"""Journeys for a player's lines and veils (#1771, #5697).

The rules, from ``world/boundaries``: a player writes their own boundaries and treasured
things. A hard line must name a theme from the shared list and can never be shared (ADR-0033).
An advisory may be in the player's own words and may be shared with a scene, where it is read
without a name. The tests that nobody else can reach a player's rows stay in
``world/boundaries/tests``.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.boundaries.constants import BoundaryKind, TreasuredSubjectKind
from world.boundaries.factories import make_default_content_themes
from world.boundaries.models import PlayerBoundary
from world.roster.models import RosterTenure
from world.scenes.factories import SceneFactory

THEMES = "/api/boundaries/content-themes/"
MINE = "/api/boundaries/player-boundaries/"
TREASURED = "/api/boundaries/treasured-subjects/"
PRIVATE = PlayerBoundary.VisibilityMode.PRIVATE
PUBLIC = PlayerBoundary.VisibilityMode.PUBLIC


class DrawingLinesAndVeils(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        make_default_content_themes()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.hers = self.api(self.account_of(self.ysmay))
        self.his = self.api(self.account_of(self.hobb))

    @staticmethod
    def tenure_of(character) -> RosterTenure:
        return RosterTenure.objects.get(roster_entry__character_sheet=character.sheet_data)

    def theme(self, key: str) -> int:
        rows = self.hers.get(THEMES).json()["results"]
        return next(row["id"] for row in rows if row["key"] == key)

    def boundary(self, response) -> PlayerBoundary:
        return PlayerBoundary.objects.get(pk=response.json()["id"])

    def write(self, **fields):
        return self.hers.post(MINE, fields, format="json")

    def test_a_hard_line_names_a_theme_and_is_never_shared(self) -> None:
        offered = [row["key"] for row in self.hers.get(THEMES).json()["results"]]
        self.assertIn("torture", offered)
        torture = self.theme("torture")
        no_theme = self.write(kind=BoundaryKind.HARD_LINE, detail="Never.")
        self.assertEqual(no_theme.status_code, 400)
        self.assertEqual(no_theme.json(), {"theme": ["A hard line must name a content theme."]})
        shared = self.write(kind=BoundaryKind.HARD_LINE, theme=torture, visibility_mode=PUBLIC)
        self.assertEqual(shared.status_code, 400)
        self.assertEqual(
            shared.json(),
            {"visibility_mode": ["Hard lines are always private and cannot be shared."]},
        )
        self.assertEqual(self.hers.get(MINE).json()["results"], [])

        drawn = self.write(kind=BoundaryKind.HARD_LINE, theme=torture, detail="Never.")

        self.assertEqual(drawn.status_code, 201, drawn.content)
        self.assertEqual(drawn.json()["visibility_mode"], PRIVATE)
        written = self.boundary(drawn)
        self.assertEqual(
            (written.owner, written.theme_id), (self.account_of(self.ysmay).player_data, torture)
        )
        line = f"{MINE}{drawn.json()['id']}/"
        # Nor can it be opened up afterwards.
        opened = self.hers.patch(line, {"visibility_mode": PUBLIC}, format="json")
        self.assertEqual(opened.status_code, 400)
        self.assertEqual(self.hers.get(line).json()["visibility_mode"], PRIVATE)

    def test_an_advisory_is_written_corrected_shared_and_withdrawn(self) -> None:
        note = self.write(
            kind=BoundaryKind.ADVISORY, detail="Implied, not graphic.", visibility_mode=PUBLIC
        )
        self.assertEqual(note.status_code, 201, note.content)
        url = f"{MINE}{note.json()['id']}/"
        corrected = self.hers.patch(url, {"detail": "Implied only."}, format="json")
        self.assertEqual(corrected.status_code, 200, corrected.content)
        self.assertEqual(self.boundary(note).detail, "Implied only.")
        locket = self.hers.post(
            TREASURED,
            {
                "owner": self.tenure_of(self.ysmay).pk,
                "subject_kind": TreasuredSubjectKind.CUSTOM,
                "subject_label": "Her grandmother's locket",
                "detail": "It means everything.",
                "visibility_mode": PUBLIC,
            },
            format="json",
        )
        self.assertEqual(locket.status_code, 201, locket.content)
        self.assertEqual(
            [row["owner"] for row in self.hers.get(TREASURED).json()["results"]],
            [self.tenure_of(self.ysmay).pk],
        )

        scene = SceneFactory(participants=[self.account_of(self.ysmay)])
        page = (
            f"/api/boundaries/scenes/{scene.pk}/lines-and-veils/"
            f"?tenure={self.tenure_of(self.hobb).pk}"
        )
        read = self.his.get(page)
        self.assertEqual(
            read.json(),
            {
                "advisories": [{"theme_name": "", "detail": "Implied only."}],
                "treasured_subjects": [
                    {
                        "subject_kind": TreasuredSubjectKind.CUSTOM,
                        "subject_label": "Her grandmother's locket",
                        "detail": "It means everything.",
                    }
                ],
            },
        )

        self.assertEqual(self.hers.delete(url).status_code, 204)
        self.assertFalse(PlayerBoundary.objects.filter(pk=note.json()["id"]).exists())
        self.assertEqual(self.hers.get(MINE).json()["results"], [])
        self.assertEqual(self.his.get(page).json()["advisories"], [])

    def test_the_list_of_themes_is_staffs_to_write(self) -> None:
        refused = self.hers.post(THEMES, {"key": "mine", "name": "Mine"}, format="json")
        self.assertEqual(refused.status_code, 405)
        self.assertNotIn("mine", [row["key"] for row in self.hers.get(THEMES).json()["results"]])
