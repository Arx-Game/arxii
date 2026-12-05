"""A character creation draft's likes, hang-ups and visibility keys (#5381).

The draft's save runs the checks play runs. The finalize half is proved by
``world.character_creation.tests.test_waiting_sheet_parity``, which approves a draft
holding quirks and rumors and compares the two sheets.
"""

from django.test import TestCase
from rest_framework import serializers

from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.serializers import CharacterDraftSerializer
from world.character_creation.services import draft_goal_rows, draft_quirk_rows
from world.secrets.constants import EntryVisibility, PublicReach, SecretLevel
from world.secrets.entry_visibility import PRIVATE_CHOICE, VisibilityChoice


class DraftQuirks(TestCase):
    def setUp(self) -> None:
        self.draft = CharacterDraftFactory()

    def _save(self, data: dict) -> dict:
        return CharacterDraftSerializer(instance=self.draft).validate_draft_data(data)

    def test_a_draft_stores_quirks_and_goals_with_the_four_visibility_keys(self) -> None:
        saved = self._save(
            {
                "quirks": [
                    {"kind": "like", "name": "  Being admired ", "description": " A room. "},
                    {
                        "kind": "hang_up",
                        "name": "Taking the bait",
                        "visibility": "public",
                        "public_reach": "rumor",
                    },
                ],
                "goals": [
                    {
                        "title": "Keep the door",
                        "points": 5,
                        "visibility": "private",
                        "is_shareable": True,
                    }
                ],
            }
        )
        self.assertEqual(
            saved["quirks"],
            [
                {
                    "kind": "like",
                    "name": "Being admired",
                    "description": "A room.",
                    "visibility": "private",
                    "is_shareable": False,
                    "public_reach": "",
                    "secret_level": None,
                },
                {
                    "kind": "hang_up",
                    "name": "Taking the bait",
                    "description": "",
                    "visibility": "public",
                    "is_shareable": False,
                    "public_reach": "rumor",
                    "secret_level": SecretLevel.UNCOMMON_KNOWLEDGE,
                },
            ],
        )
        (goal,) = saved["goals"]
        self.assertEqual(
            (goal["visibility"], goal["is_shareable"], goal["public_reach"], goal["secret_level"]),
            ("private", True, "", None),
        )

        # Finalize reads the same rows back.
        self.draft.draft_data = saved
        like, hang_up = draft_quirk_rows(self.draft)
        self.assertEqual(
            (like.kind, like.name, like.visibility), ("like", "Being admired", PRIVATE_CHOICE)
        )
        self.assertEqual(
            hang_up.visibility,
            VisibilityChoice(
                visibility=EntryVisibility.PUBLIC,
                public_reach=PublicReach.RUMOR,
                secret_level=SecretLevel.UNCOMMON_KNOWLEDGE,
            ),
        )
        (goal_row,) = draft_goal_rows(self.draft)
        self.assertEqual(goal_row.visibility, VisibilityChoice(is_shareable=True))

    def test_what_a_draft_refuses(self) -> None:
        refused = [
            {"quirks": "none"},
            {"quirks": ["Flattery"]},
            {"quirks": [{"kind": "struggle", "name": "Flattery"}]},
            {"quirks": [{"kind": "like", "name": "  "}]},
            {"quirks": [{"kind": "like", "name": "x" * 201}]},
            {"quirks": [{"kind": "like", "name": "Flattery", "description": 3}]},
            {"quirks": [{"kind": "like", "name": "Flattery", "visibility": "public"}]},
            {
                "goals": [
                    {
                        "title": "Keep the door",
                        "points": 5,
                        "visibility": "public",
                        "public_reach": "rumor",
                        "secret_level": 9,
                    }
                ]
            },
        ]
        for data in refused:
            with self.subTest(data=data), self.assertRaises(serializers.ValidationError):
                self._save(data)

    def test_a_row_that_is_not_a_quirk_is_skipped_at_finalize(self) -> None:
        self.draft.draft_data = {
            "quirks": [
                "Flattery",
                {"kind": "struggle", "name": "Flattery"},
                {"kind": "like", "name": "Kept", "visibility": "everyone"},
            ]
        }
        (kept,) = draft_quirk_rows(self.draft)
        # A visibility that no longer passes the rule is written private.
        self.assertEqual((kept.name, kept.visibility), ("Kept", PRIVATE_CHOICE))
