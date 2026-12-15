"""Who reads a tagged check, and the player's own record of an entry (#5381 step 3).

The rules, in the owner's words and the confirmed calls:

    16. "A player has a record of each time an entry was used on a check, a place to write
        about it, and a status the player changes."
    27. "Staff and the characters an entry is shared with see the tag on the interaction.
        Nobody else sees it, even when the entry is public."
    42. "Three kinds of viewer see that a reverie was spent: the player who spent it, a GM
        running a scene in the room where it was spent, and staff ... Nobody else sees it."
    89. "A VERY_PRIVATE interaction is stored, so its record is kept, for the player alone
        (not staff)."
    95. A tag on an interaction with no roll "is sent with the pose".

Sharing an entry with chosen others is #4113 and is not built, so "the characters an entry
is shared with" is nobody yet. The property that no other player's payload carries a tag is
``integration_tests/fuzz/test_check_context_properties.py``.
"""

import uuid

from django.test import TestCase, tag
from rest_framework import status
from rest_framework.test import APIClient

from commands.exceptions import CommandError
from commands.quirks import RECORD_LIST_LIMIT, record_lines, write_record_note
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import make_check_result
from world.goals.factories import CharacterGoalFactory
from world.magic.services.pose_marks import PoseViewer
from world.quirks.check_context import (
    open_check_context,
    set_tagged_check_note,
    settle_check_context,
    tag_interaction,
)
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import ReveriePool, TaggedCheck
from world.quirks.readers import check_context_payload
from world.quirks.types import CheckContext
from world.scenes.constants import InteractionVisibility
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneFactory,
    SceneGMParticipationFactory,
)
from world.stories.tests.played_by import play_as

URL = "/api/quirks/tagged-checks/"


class RecordCase(TestCase):
    """Kathryn rolled about her goal and her like in a scene Wren runs; Hobb watched."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.persona = PersonaFactory(character_sheet=self.sheet)
        self.goal = CharacterGoalFactory(character=self.sheet, points=10, title="Win the seat")
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE, name="Fine wine")

        self.gm_account = AccountFactory()
        self.scene = SceneFactory()
        SceneGMParticipationFactory(scene=self.scene, account=self.gm_account)
        self.interaction = InteractionFactory(persona=self.persona, scene=self.scene)

        self.hobb_account = AccountFactory()
        self.hobb = CharacterSheetFactory()
        play_as(self.hobb_account, self.hobb)
        self.staff = AccountFactory(is_staff=True)

    def record(self, *, reverie: bool = False, interaction=None) -> TaggedCheck:
        if reverie:
            ReveriePool.objects.update_or_create(character=self.sheet, defaults={"held": 1})
        opened = open_check_context(
            self.sheet,
            CheckContext(goal=self.goal, quirk=self.like, spend_reverie=reverie),
            check_type=None,
        )
        return settle_check_context(
            opened, make_check_result(1), interaction=interaction or self.interaction
        )

    def viewer(self, account, *sheets, staff: bool = False) -> PoseViewer:
        return PoseViewer(
            account=account, sheet_ids=frozenset(s.pk for s in sheets), is_staff=staff
        )

    def as_player(self) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=self.account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.sheet.character.pk))
        return client


class WhoReadsTheContext(RecordCase):
    def test_a_row_with_no_record_has_no_payload_for_anyone(self) -> None:
        assert (
            check_context_payload(self.interaction, self.viewer(self.account, self.sheet)) is None
        )

    def test_the_player_reads_the_tags_and_the_reverie(self) -> None:
        record = self.record(reverie=True)

        payload = check_context_payload(self.interaction, self.viewer(self.account, self.sheet))

        assert payload == {
            "tagged_check_id": record.pk,
            "tags": [
                {"entry_kind": "goal", "id": self.goal.pk, "name": "Win the seat"},
                {"entry_kind": "like", "id": self.like.pk, "name": "Fine wine"},
            ],
            "reverie_spent": True,
        }

    def test_staff_read_the_tags_and_the_reverie_and_cannot_annotate(self) -> None:
        self.record(reverie=True)

        payload = check_context_payload(self.interaction, self.viewer(self.staff, staff=True))

        assert [tag["name"] for tag in payload["tags"]] == ["Win the seat", "Fine wine"]
        assert payload["reverie_spent"] is True
        assert payload["tagged_check_id"] is None

    def test_the_scenes_gm_reads_only_that_a_reverie_was_spent(self) -> None:
        self.record(reverie=True)

        payload = check_context_payload(self.interaction, self.viewer(self.gm_account))

        assert payload == {"tagged_check_id": None, "tags": [], "reverie_spent": True}

    def test_the_scenes_gm_reads_nothing_of_a_tag_with_no_reverie(self) -> None:
        self.record()

        assert check_context_payload(self.interaction, self.viewer(self.gm_account)) is None

    def test_another_player_reads_nothing(self) -> None:
        self.record(reverie=True)

        assert (
            check_context_payload(self.interaction, self.viewer(self.hobb_account, self.hobb))
            is None
        )

    @tag("regression")
    def test_a_player_reads_only_the_active_characters_tags(self) -> None:
        """Regression for #5381. In one character's tab the player does not read the tags
        of another character the same account plays."""
        record = self.record(reverie=True)
        other_sheet = CharacterSheetFactory()
        play_as(self.account, other_sheet)
        sheet_ids = frozenset({self.sheet.pk, other_sheet.pk})

        in_other_tab = PoseViewer(
            account=self.account, sheet_ids=sheet_ids, is_staff=False, sheet=other_sheet
        )
        in_own_tab = PoseViewer(
            account=self.account, sheet_ids=sheet_ids, is_staff=False, sheet=self.sheet
        )

        assert check_context_payload(self.interaction, in_other_tab) is None
        payload = check_context_payload(self.interaction, in_own_tab)
        assert payload["tagged_check_id"] == record.pk
        assert [tag["name"] for tag in payload["tags"]] == ["Win the seat", "Fine wine"]

    def test_the_room_wide_frame_carries_nothing(self) -> None:
        self.record(reverie=True)

        assert check_context_payload(self.interaction, None) is None

    def test_a_very_private_interaction_is_the_players_alone(self) -> None:
        self.record(reverie=True)
        self.interaction.visibility = InteractionVisibility.VERY_PRIVATE
        self.interaction.save()

        assert check_context_payload(self.interaction, self.viewer(self.staff, staff=True)) is None
        assert check_context_payload(self.interaction, self.viewer(self.gm_account)) is None
        mine = check_context_payload(self.interaction, self.viewer(self.account, self.sheet))
        assert len(mine["tags"]) == 2
        assert mine["reverie_spent"] is True


class TheRecordOfAnEntry(RecordCase):
    def test_the_player_lists_the_uses_of_one_entry(self) -> None:
        rolled = self.record()
        posed = tag_interaction(
            self.sheet,
            CheckContext(quirk=self.like),
            InteractionFactory(persona=self.persona, scene=self.scene),
        )

        of_the_like = self.as_player().get(URL, {"quirk": self.like.pk})
        of_the_goal = self.as_player().get(URL, {"goal": self.goal.pk})

        assert of_the_like.status_code == status.HTTP_200_OK
        assert {row["id"] for row in of_the_like.data["results"]} == {rolled.pk, posed.pk}
        assert [row["id"] for row in of_the_goal.data["results"]] == [rolled.pk]

    def test_a_use_names_the_scene_the_result_and_the_bonus(self) -> None:
        record = self.record()

        row = self.as_player().get(f"{URL}{record.pk}/").data

        assert row["goal"] == self.goal.pk
        assert row["goal_title"] == "Win the seat"
        assert row["quirk_name"] == "Fine wine"
        assert row["quirk_kind"] == "like"
        assert row["scene_id"] == self.scene.pk
        assert row["scene_name"] == self.scene.name
        assert row["interaction"] == self.interaction.pk
        assert row["success_level"] == 1
        assert row["goal_bonus"] == 10
        assert row["reverie_spent"] is False
        assert row["note"] == ""

    def test_a_tag_with_no_roll_is_listed_with_no_result(self) -> None:
        posed = tag_interaction(self.sheet, CheckContext(quirk=self.like), self.interaction)

        row = self.as_player().get(f"{URL}{posed.pk}/").data

        assert row["outcome_name"] is None
        assert row["success_level"] is None
        assert row["check_name"] is None

    def test_a_use_names_the_check_the_record_itself_holds(self) -> None:
        """A cast and a mission step store no roll, so the record's own check names it."""
        record = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            interaction=self.interaction,
            check_type=CheckTypeFactory(name="Intimidation"),
        )

        row = self.as_player().get(f"{URL}{record.pk}/").data

        assert record.consequence_outcome is None
        assert row["check_name"] == "Intimidation"

    def test_a_use_with_no_check_of_its_own_names_the_stored_rolls_check(self) -> None:
        stored = ConsequenceOutcome.objects.create(
            character=self.sheet,
            check_type=CheckTypeFactory(name="Persuasion"),
            action_interaction=self.interaction,
            action_interaction_timestamp=self.interaction.timestamp,
        )
        record = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            interaction=self.interaction,
            consequence_outcome=stored,
        )

        row = self.as_player().get(f"{URL}{record.pk}/").data

        assert record.check_type is None
        assert row["check_name"] == "Persuasion"

    def test_the_player_writes_and_rewrites_the_note(self) -> None:
        record = self.record()
        client = self.as_player()

        first = client.patch(f"{URL}{record.pk}/", {"note": "She did not flinch."}, format="json")
        second = client.patch(f"{URL}{record.pk}/", {"note": ""}, format="json")

        assert first.status_code == status.HTTP_200_OK
        assert first.data["note"] == "She did not flinch."
        assert second.data["note"] == ""

    def test_another_player_reads_and_writes_nothing(self) -> None:
        record = self.record()
        client = APIClient()
        client.force_authenticate(user=self.hobb_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.hobb.character.pk))

        assert client.get(URL).data["results"] == []
        assert client.get(f"{URL}{record.pk}/").status_code == status.HTTP_404_NOT_FOUND
        refused = client.patch(f"{URL}{record.pk}/", {"note": "Mine now."}, format="json")
        assert refused.status_code == status.HTTP_404_NOT_FOUND
        record.refresh_from_db()
        assert record.note == ""

    def test_naming_another_players_character_opens_nothing(self) -> None:
        self.record()
        client = APIClient()
        client.force_authenticate(user=self.hobb_account)
        client.credentials(HTTP_X_CHARACTER_ID=str(self.sheet.character.pk))

        assert client.get(URL, {"character": self.sheet.pk}).data["results"] == []

    def test_staff_read_a_characters_record_and_cannot_write_the_note(self) -> None:
        record = self.record()
        client = APIClient()
        client.force_authenticate(user=self.staff)

        listed = client.get(URL, {"character": self.sheet.pk})
        refused = client.patch(f"{URL}{record.pk}/", {"note": "Staff ink."}, format="json")

        assert [row["id"] for row in listed.data["results"]] == [record.pk]
        assert refused.status_code == status.HTTP_404_NOT_FOUND

    def test_staff_do_not_read_the_record_of_a_very_private_interaction(self) -> None:
        private = InteractionFactory(
            persona=self.persona, scene=self.scene, visibility=InteractionVisibility.VERY_PRIVATE
        )
        hidden = self.record(interaction=private)
        shown = tag_interaction(self.sheet, CheckContext(quirk=self.like), self.interaction)
        client = APIClient()
        client.force_authenticate(user=self.staff)

        listed = client.get(URL, {"character": self.sheet.pk})

        assert [row["id"] for row in listed.data["results"]] == [shown.pk]
        assert client.get(f"{URL}{hidden.pk}/").status_code == status.HTTP_404_NOT_FOUND
        # The player still reads it.
        assert self.as_player().get(f"{URL}{hidden.pk}/").status_code == status.HTTP_200_OK

    def test_staff_do_not_read_a_record_whose_pose_was_deleted(self) -> None:
        """The row can no longer say whether it was very private, so it is treated as if
        it was."""
        record = self.record()
        record.interaction = None
        record.save(update_fields=["interaction"])
        client = APIClient()
        client.force_authenticate(user=self.staff)

        assert client.get(URL, {"character": self.sheet.pk}).data["results"] == []
        assert self.as_player().get(f"{URL}{record.pk}/").status_code == status.HTTP_200_OK

    def test_a_signed_out_reader_is_refused(self) -> None:
        assert APIClient().get(URL).status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class TheRecordOnTelnet(RecordCase):
    """What ``quirk record`` / ``goal record`` print and what ``note`` writes (ruling 16).

    The commands are typed through the handler in
    ``integration_tests/test_tagged_check_journeys.py``; these call the two helpers both
    commands share and the action behind the note.
    """

    def test_the_record_lists_each_use_with_its_number_and_its_note(self) -> None:
        rolled = self.record(reverie=True)
        set_tagged_check_note(rolled, "She did not flinch.")
        posed = tag_interaction(
            self.sheet,
            CheckContext(quirk=self.like),
            InteractionFactory(persona=self.persona, scene=self.scene),
        )

        lines = record_lines(self.sheet)

        assert lines == [
            "|wRecord|n",
            f"  [{posed.pk}] Like: Fine wine - no roll",
            f"  [{rolled.pk}] Goal: Win the seat, Like: Fine wine - "
            f"{rolled.rolled_check.name}: {rolled.outcome.name} - Reverie",
            "      She did not flinch.",
        ]

    def test_the_record_of_one_entry_leaves_out_the_others(self) -> None:
        other = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE, name="Taking the bait")
        rolled = self.record()

        assert record_lines(self.sheet, quirk=other) == ["|wRecord|n", "  No uses recorded."]
        assert record_lines(self.sheet, goal=self.goal)[1].startswith(f"  [{rolled.pk}] ")
        assert record_lines(self.hobb) == ["|wRecord|n", "  No uses recorded."]

    def test_a_use_names_its_check_before_its_result(self) -> None:
        use = TaggedCheckFactory(
            character=self.sheet,
            quirk=self.like,
            check_type=CheckTypeFactory(name="Intimidation"),
        )

        assert record_lines(self.sheet)[1] == (
            f"  [{use.pk}] Like: Fine wine - Intimidation: {use.outcome.name}"
        )

    def test_a_long_record_lists_the_newest_and_counts_the_rest(self) -> None:
        for _ in range(RECORD_LIST_LIMIT + 3):
            TaggedCheckFactory(character=self.sheet, quirk=self.like)

        lines = record_lines(self.sheet)

        assert len(lines) == RECORD_LIST_LIMIT + 2
        assert lines[-1] == "  3 earlier not shown."

    def test_the_note_is_written_replaced_and_cleared(self) -> None:
        record = self.record()
        character = self.sheet.character

        written = write_record_note(character, f"{record.pk}= She did not flinch. ")
        record.refresh_from_db()
        assert (written, record.note) == ("Note written.", "She did not flinch.")

        cleared = write_record_note(character, f"{record.pk}=")
        record.refresh_from_db()
        assert (cleared, record.note) == ("Note cleared.", "")

    def test_another_players_record_is_not_found_and_keeps_its_note(self) -> None:
        record = self.record()
        set_tagged_check_note(record, "Hers.")

        told = write_record_note(self.hobb.character, f"{record.pk}=Mine now.")

        record.refresh_from_db()
        assert (told, record.note) == (f"'{record.pk}' not found.", "Hers.")

    def test_a_line_that_names_no_record_reads_the_usage(self) -> None:
        for line in ("", "She did not flinch.", "seven=words", "=words"):
            with self.assertRaisesMessage(CommandError, "Usage: note <record number>=<text>"):
                write_record_note(self.sheet.character, line)


class ATagOnAPose(RecordCase):
    """A pose with no roll carries its tag on the submit (call 95)."""

    def submit(self, client: APIClient, **fields):
        return client.post(
            "/api/interactions/submit-pose/",
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": self.persona.pk,
                "content": "She pours for the table.",
                **fields,
            },
            format="json",
        )

    def test_the_pose_is_recorded_with_its_tag_and_the_writer_reads_it_back(self) -> None:
        response = self.submit(
            self.as_player(), tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        record = TaggedCheck.objects.get()
        assert record.interaction_id == response.data["id"]
        assert (record.goal, record.quirk) == (self.goal, self.like)
        assert record.outcome is None
        assert response.data["check_context"]["tagged_check_id"] == record.pk
        assert [tag["name"] for tag in response.data["check_context"]["tags"]] == [
            "Win the seat",
            "Fine wine",
        ]

    def test_a_pose_with_no_tag_records_nothing(self) -> None:
        response = self.submit(self.as_player())

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["check_context"] is None
        assert not TaggedCheck.objects.exists()

    def test_another_characters_entry_refuses_the_pose_and_posts_nothing(self) -> None:
        theirs = QuirkFactory(character=self.hobb)

        response = self.submit(self.as_player(), tag_quirk_id=theirs.pk)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "No such like or struggle found."
        assert not self.persona.interactions_written.exclude(pk=self.interaction.pk).exists()
