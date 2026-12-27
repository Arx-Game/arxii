"""A refused request answers in words a player can read."""

from django.test import tag

from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory


@tag("regression")
class APlainRefusalJourney(JourneyCase):
    """The pages print what the server answers, so the answer is a sentence."""

    def setUp(self) -> None:
        super().setUp()
        self.wren = self.make_player("Wren", room=self.make_room())
        self.client_ = self.api_as(self.wren)

    def test_a_missing_field_is_named_in_words(self) -> None:
        """Regression for "reporter_persona: This field is required."."""
        refused = self.client_.post("/api/player-submissions/bug-reports/", {}, format="json")

        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["reporter_persona"], ["Reporter persona is missing."])
        self.assertEqual(refused.data["description"], ["Description is missing."])

    def test_a_row_that_is_gone_is_not_named_by_its_number(self) -> None:
        """Regression for 'Invalid pk "999999" - object does not exist.'."""
        for sent, told in (
            (999999, "That organization was not found."),
            ("zz", "Organization was not understood."),
        ):
            with self.subTest(sent=sent):
                refused = self.client_.post(
                    "/api/societies/appeals/", {"organization": sent}, format="json"
                )

                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.data["organization"], [told])

    def test_a_tie_refused_for_a_missing_field_says_which(self) -> None:
        """Regression for a tie refused with only "This field is required."."""
        refused = self.client_.post("/api/relationships/relationships/advance/", {}, format="json")

        self.assertEqual(refused.status_code, 400)
        self.assertRegex(refused.data["message"], r"^[A-Z][a-z ]+ is missing\.$")

    def test_hand_written_refusals_name_no_field(self) -> None:
        """Regression for "character_sheet is required." and its kind."""
        for path, payload, told in (
            ("/api/progression/claim-kudos/", {}, "Pick what to claim and how much."),
            (
                "/api/progression/claim-kudos/",
                {"claim_category_id": 1, "amount": "all"},
                "The amount must be a whole number.",
            ),
            ("/api/roster/looking-for-table/", {}, "Say whether you are looking for a table."),
            ("/api/roster/invites/claim/", {}, "That invite link is incomplete."),
        ):
            with self.subTest(path=path, payload=payload):
                refused = self.client_.post(path, payload, format="json")

                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.data["detail"], told)

        unnamed = self.client_.get("/api/progression/path-intent/")
        self.assertEqual(unnamed.status_code, 400)
        self.assertEqual(unnamed.data["detail"], "Pick a character first.")

    def test_a_bad_enemy_pick_is_told_in_words(self) -> None:
        """Regression for "enemy: degree is not one of the four."."""
        draft = CharacterDraftFactory(account=self.account_of(self.wren))

        refused = self.client_.patch(
            f"/api/character-creation/drafts/{draft.pk}/",
            {"draft_data": {"enemy": {"kind": "person", "degree": "zz"}}},
            format="json",
        )

        self.assertEqual(refused.status_code, 400)
        self.assertIn("Pick how serious the quarrel is.", str(refused.data))
