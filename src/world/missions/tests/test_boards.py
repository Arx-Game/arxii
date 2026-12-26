"""Board postings service — preview-only eligibility filter (#2044).

Reuses the same ``template_visible_to`` gate as trigger dispatch but
WITHOUT the grant / cooldown / announce side effects. The preview list
is what examine renders; ``take_from_board`` re-runs eligibility before
granting (never trusts the stale preview).
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, tag
from django.utils import timezone

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.missions.constants import GiverKind, MissionVisibility
from world.missions.factories import (
    MissionGiverFactory,
    MissionNodeFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionGiverCooldown, MissionInstance
from world.missions.services.boards import (
    MAX_BOARD_POSTINGS,
    BoardPosting,
    BoardTakeError,
    postings_for_giver,
    take_from_board,
)


def _template_with_entry(name: str) -> object:
    """Create a template with an entry node (required for staff_assign_mission)."""
    template = MissionTemplateFactory(name=name)
    MissionNodeFactory(template=template, key="entry", is_entry=True)
    return template


class PostingsForGiverTests(TestCase):
    """``postings_for_giver`` returns eligible templates without granting."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory().character
        cls.board_obj = ObjectDBFactory()  # plain Object typeclass
        cls.template_open = _template_with_entry("board-mission-open")

    def test_returns_eligible_templates(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        postings = postings_for_giver(giver, self.character)
        self.assertEqual(len(postings), 1)
        self.assertEqual(postings[0].template_id, self.template_open.pk)
        self.assertEqual(postings[0].name, self.template_open.name)

    def test_excludes_restricted_templates_for_non_staff(self) -> None:
        restricted = _template_with_entry("board-mission-restricted")
        restricted.visibility = MissionVisibility.RESTRICTED
        restricted.save(update_fields=["visibility"])
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open, restricted)
        postings = postings_for_giver(giver, self.character)
        template_ids = {p.template_id for p in postings}
        self.assertIn(self.template_open.pk, template_ids)
        self.assertNotIn(restricted.pk, template_ids)

    def test_no_grant_side_effects(self) -> None:
        """Preview must NOT create a mission instance or write a cooldown."""
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        postings_for_giver(giver, self.character)
        self.assertFalse(
            MissionInstance.objects.filter(participants__character_id=self.character.pk).exists()
        )
        self.assertFalse(
            MissionGiverCooldown.objects.filter(
                giver=giver, character_id=self.character.pk
            ).exists()
        )

    def test_capped_at_max(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        for _ in range(MAX_BOARD_POSTINGS + 5):
            t = _template_with_entry(f"capped-{_}")
            giver.templates.add(t)
        postings = postings_for_giver(giver, self.character)
        self.assertEqual(len(postings), MAX_BOARD_POSTINGS)

    def test_returns_board_posting_dataclass(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        postings = postings_for_giver(giver, self.character)
        self.assertIsInstance(postings[0], BoardPosting)
        self.assertEqual(postings[0].giver_name, giver.name)

    def test_empty_pool_returns_empty_list(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        postings = postings_for_giver(giver, self.character)
        self.assertEqual(postings, [])


class TakeFromBoardTests(TestCase):
    """``take_from_board`` re-runs eligibility, then grants."""

    @classmethod
    def setUpTestData(cls) -> None:
        square = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        character = CharacterFactory(location=square)
        cls.character = CharacterSheetFactory(character=character).character
        cls.board_obj = ObjectDBFactory(location=square)  # plain Object typeclass
        cls.template_open = _template_with_entry("board-take-open")

    def test_grants_eligible_template(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        instance = take_from_board(giver, self.character, self.template_open.pk)
        self.assertIsNotNone(instance)
        self.assertEqual(instance.template, self.template_open)

    def test_rejects_restricted_template(self) -> None:
        restricted = _template_with_entry("board-take-restricted")
        restricted.visibility = MissionVisibility.RESTRICTED
        restricted.save(update_fields=["visibility"])
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(restricted)
        with self.assertRaises(BoardTakeError):
            take_from_board(giver, self.character, restricted.pk)

    def test_rejects_template_not_on_board(self) -> None:
        other_template = _template_with_entry("board-take-other")
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        with self.assertRaises(BoardTakeError):
            take_from_board(giver, self.character, other_template.pk)

    def test_writes_cooldown(self) -> None:
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        take_from_board(giver, self.character, self.template_open.pk)
        self.assertTrue(
            MissionGiverCooldown.objects.filter(
                giver=giver, character_id=self.character.pk
            ).exists()
        )

    def test_rejects_inactive_giver(self) -> None:
        giver = MissionGiverFactory(
            giver_kind=GiverKind.BOARD, target=self.board_obj, is_active=False
        )
        giver.templates.add(self.template_open)
        with self.assertRaises(BoardTakeError):
            take_from_board(giver, self.character, self.template_open.pk)

    def test_rejects_non_board_giver_kind(self) -> None:
        room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        giver = MissionGiverFactory(giver_kind=GiverKind.ROOM_TRIGGER, target=room)
        giver.templates.add(self.template_open)
        with self.assertRaises(BoardTakeError):
            take_from_board(giver, self.character, self.template_open.pk)

    def test_take_from_board_sets_accepted_as_persona(self) -> None:
        """Review fix (#1035): ``take_from_board`` threads the presenting
        persona (already resolved for the visibility gate) into
        ``accepted_as_persona`` — previously dropped, leaving
        ``has_completed_mission`` unable to find board-granted runs."""
        sheet = CharacterSheetFactory(character=self.character)
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        instance = take_from_board(giver, self.character, self.template_open.pk)
        self.assertEqual(instance.accepted_as_persona_id, sheet.primary_persona.pk)


class BoardWaitTests(SimpleTestCase):
    """The wait a refusal names is never shorter than the wait that is left."""

    @tag("regression")
    def test_the_time_left_is_rounded_up(self) -> None:
        """Regression for #5034. A player who came back at the time given was refused again."""
        now = timezone.now()
        waits = {
            timedelta(seconds=1): "1 minute",
            timedelta(hours=12): "12 hours",
            timedelta(hours=11, minutes=59, seconds=1): "12 hours",
            timedelta(hours=11, minutes=58, seconds=1): "11 hours, 59 minutes",
            timedelta(days=1): "1 day",
            timedelta(days=1, hours=2, minutes=1): "1 day, 3 hours",
            timedelta(days=6, hours=23, minutes=1): "1 week",
            timedelta(days=9, minutes=1): "1 week, 3 days",
            timedelta(days=43, hours=1): "44 days",
        }
        with patch("world.missions.services.boards.timezone.now", return_value=now):
            for left, named in waits.items():
                with self.subTest(left=left):
                    line = BoardTakeError.waiting(now + left).user_message
                    self.assertTrue(line.endswith(f"Come back in {named}."), line)


class BoardExamineTests(TestCase):
    """BOARD givers render postings on examine, never auto-grant."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.character = CharacterSheetFactory().character
        cls.room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
        cls.board_obj = ObjectDBFactory(location=cls.room)  # plain Object typeclass
        cls.template_open = _template_with_entry("board-examine-open")

    def test_examine_does_not_auto_grant_for_board(self) -> None:
        from world.missions.services.trigger_dispatch import maybe_dispatch_on_examine

        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        maybe_dispatch_on_examine(self.character, self.board_obj)
        self.assertFalse(
            MissionInstance.objects.filter(participants__character_id=self.character.pk).exists()
        )

    def test_examine_renders_postings_section(self) -> None:
        # Moved from ``typeclasses.mixins`` (#3084) — see
        # ``actions.definitions.examine_extras``.
        from actions.definitions.examine_extras import _maybe_render_board_postings

        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)
        section = _maybe_render_board_postings(self.board_obj, self.character)
        self.assertIsNotNone(section)
        self.assertIn(self.template_open.name, section)

    def test_examine_no_section_for_non_board(self) -> None:
        from actions.definitions.examine_extras import _maybe_render_board_postings

        section = _maybe_render_board_postings(self.board_obj, self.character)
        self.assertIsNone(section)

    def test_examine_no_section_when_no_eligible_postings(self) -> None:
        from actions.definitions.examine_extras import _maybe_render_board_postings

        # A board with no templates — no postings to render
        MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        section = _maybe_render_board_postings(self.board_obj, self.character)
        self.assertIsNone(section)

    def test_look_at_board_renders_postings_section(self) -> None:
        """New coverage (#3084): the postings section reaches real play via the
        live ``LookAction`` seam, not just the unreachable typeclass path."""
        from actions.definitions.perception import LookAction

        self.character.move_to(self.room, quiet=True)
        giver = MissionGiverFactory(giver_kind=GiverKind.BOARD, target=self.board_obj)
        giver.templates.add(self.template_open)

        result = LookAction().run(self.character, target=self.board_obj)

        self.assertTrue(result.success)
        self.assertIn(self.template_open.name, result.message)
