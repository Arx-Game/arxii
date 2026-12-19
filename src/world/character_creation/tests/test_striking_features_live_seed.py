"""The striking features live-server seed (#5283) writes what
`frontend/e2e/striking-features.spec.ts` reads.

The real-test CI job runs ``seed_striking_features_spec`` against a throwaway Postgres
database and a browser reads the result; this runs the seed on the SQLite tier and asks
the same endpoints the page asks, so a broken seed shows up before that job does.
"""

from __future__ import annotations

from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from integration_tests.live_seeds import (
    STRIKING_SPEC_EYE_WORDS,
    seed_striking_features_spec,
)
from world.character_creation.constants import Stage
from world.character_creation.models import CharacterDraft

OWNER = "e2e_striking_account"
VIEWER = "e2e_striking_viewer"


class StrikingFeaturesLiveSeedTests(APITestCase):
    def test_seed_is_idempotent_and_the_pages_read_what_the_spec_expects(self) -> None:
        owner = AccountFactory(username=OWNER)
        viewer = AccountFactory(username=VIEWER)

        first = seed_striking_features_spec(username=OWNER, viewer_username=VIEWER)
        second = seed_striking_features_spec(username=OWNER, viewer_username=VIEWER)
        self.assertEqual(first, second)

        draft = CharacterDraft.objects.get(pk=first.draft_id)
        self.assertEqual(draft.current_stage, Stage.APPEARANCE)

        self.client.force_authenticate(user=owner)
        body = self.client.get(f"/api/character-creation/drafts/{first.draft_id}/").json()
        self.assertEqual(body["striking_features"], [])
        self.assertEqual(
            [quality["label"] for quality in body["striking_qualities"]],
            ["Alluring", "Menacing", "Majestic"],
        )
        options = self.client.get(
            f"/api/character-creation/form-options/{draft.selected_species_id}/",
            {"draft": first.draft_id},
        ).json()
        by_name = {row["trait"]["display_name"]: row for row in options["traits"]}
        self.assertEqual(
            [option["display_name"] for option in by_name["Hair color"]["options"]],
            ["Black", "Auburn"],
        )
        # No parent and no striking feature adds a colour the species does not list.
        self.assertNotIn(
            first.blue_option_id,
            [option["id"] for option in by_name["Hair color"]["options"]],
        )
        self.assertEqual(options["inherited"], [])

        # The finished character as its owner reads it.
        sheet = self.client.get(f"/api/character-sheets/{first.veteran_sheet_id}/").json()
        traits = {row["trait"]: row["value"] for row in sheet["appearance"]["form_traits"]}
        self.assertEqual(traits["Eye color"], f"Grey ({STRIKING_SPEC_EYE_WORDS})")
        self.assertEqual(traits["Hair color"], "Black")
        self.assertEqual(
            sheet["appearance"]["striking_features"],
            [
                {"feature": "Burn scar (face)", "qualities": ["Menacing"]},
                {"feature": "Eye color", "qualities": ["Alluring", "Menacing"]},
                {"feature": "Rope scar (left arm)", "qualities": ["Menacing"]},
            ],
        )
        bonuses = {
            row["target"]: (row["total"], sorted(source["label"] for source in row["sources"]))
            for group in sheet["bonuses"]
            for row in group["rows"]
        }
        self.assertEqual(bonuses["allure"], (2, ["Eye color"]))
        # The burn scar is under the mask, so it gives nothing: the eyes and the rope scar.
        self.assertEqual(bonuses["menace"], (4, ["Eye color", "Rope scar"]))

        # A stranger's Physical page lists no marking, covered or bare: scars and tattoos
        # are seen in the room (ADR-5403-F; "No, only in room", 2026-12-08).
        self.client.force_authenticate(user=viewer)
        seen = self.client.get(f"/api/character-sheets/{first.veteran_sheet_id}/")
        self.assertEqual(seen.status_code, 200, seen.content)
        seen_traits = {
            row["trait"]: row["value"] for row in seen.json()["appearance"]["form_traits"]
        }
        self.assertEqual(seen_traits["Eye color"], f"Grey ({STRIKING_SPEC_EYE_WORDS})")
        self.assertEqual(
            [row["feature"] for row in seen.json()["appearance"]["striking_features"]],
            ["Eye color"],
        )
