"""Tests for journal service functions."""

from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.journals.constants import (
    JournalKind,
    ResponseType,
)
from world.journals.factories import JournalEntryFactory
from world.journals.models import JournalEntry
from world.journals.services import (
    create_journal_entry,
    create_journal_response,
    visible_entries_q,
)
from world.journals.types import JournalError
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)
from world.scenes.factories import PersonaFactory
from world.scenes.models import Block, Mute


def _play_sheet(sheet, account) -> None:
    """Make ``account`` the player of ``sheet`` through a live tenure, with no puppet (#4132)."""
    entry = sheet.roster_entry_or_none or RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(
        roster_entry=entry, player_data=PlayerDataFactory(account=account), end_date=None
    )


@patch("world.journals.services.increment_stat")
@patch("world.journals.services.award_xp")
class CreateJournalEntryTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from world.game_clock.week_services import get_current_game_week

        cls.current_week = get_current_game_week()
        cls.account = AccountFactory()
        cls.author = CharacterSheetFactory()
        _play_sheet(cls.author, cls.account)

    def test_create_journal_entry_updates_introductions_cache(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        """A non-ENTRY kind is appended into an already-warm ``introductions`` cache
        directly, with no re-query (#3816: PrunedCachedProperty write-site mutation)."""
        _ = self.author.introductions  # warm the cache
        entry = create_journal_entry(
            author=self.author,
            title="First Journal",
            body="Body",
            is_public=True,
            kind=JournalKind.FIRST_JOURNAL,
        )
        with self.assertNumQueries(0):
            introductions = self.author.introductions
        self.assertEqual(introductions, [entry])

    def test_create_journal_entry_does_not_warm_a_cold_introductions_cache(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        """No cache warmed yet: the write site must not read (and thus load) it."""
        entry = create_journal_entry(
            author=self.author,
            title="First Journal",
            body="Body",
            is_public=True,
            kind=JournalKind.FIRST_JOURNAL,
        )
        self.assertNotIn("introductions", self.author.__dict__)
        self.assertEqual(self.author.introductions, [entry])


@patch("world.journals.services.increment_stat")
@patch("world.journals.services.award_xp")
class JournalResponseBlockMuteTest(TestCase):
    """#2996 Decision 2 — account block/mute at the journal-reaction seam.

    Block is the documented exception to write-then-filter here: a rejection at
    ``create_journal_response`` can't leak because "this entry isn't available to respond to"
    already has many innocent causes (private, deleted, moderation, ...). Mute is the ordinary
    write-then-filter shape — the response persists; the view layer excludes it from the
    entry author's own read (covered separately in ``test_views.py``).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        author_tenure = RosterTenureFactory(player_data=PlayerDataFactory())
        cls.author = author_tenure.roster_entry.character_sheet
        cls.author_player = author_tenure.player_data
        responder_tenure = RosterTenureFactory(player_data=PlayerDataFactory())
        cls.responder = responder_tenure.roster_entry.character_sheet
        cls.responder_player = responder_tenure.player_data

    def _make_public_entry(self) -> JournalEntry:
        return JournalEntry.objects.create(
            author=self.author,
            title="Public Entry",
            body="Body",
            is_public=True,
        )

    def test_block_rejects_with_neutral_message_and_writes_nothing(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        Block.objects.create(
            owner=self.author_player,
            blocked_player=self.responder_player,
            account_level=True,
        )
        parent = self._make_public_entry()

        with self.assertRaises(JournalError) as ctx:
            create_journal_response(
                author=self.responder,
                parent=parent,
                response_type=ResponseType.PRAISE,
                title="Well done!",
                body="Body",
            )

        self.assertEqual(ctx.exception.user_message, JournalError.UNAVAILABLE)
        self.assertNotIn("block", ctx.exception.user_message.lower())
        self.assertFalse(JournalEntry.objects.filter(title="Well done!").exists())

    def test_block_is_symmetric(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        """The block owner doesn't matter -- either direction rejects the response."""
        Block.objects.create(
            owner=self.responder_player,
            blocked_player=self.author_player,
            account_level=True,
        )
        parent = self._make_public_entry()

        with self.assertRaises(JournalError):
            create_journal_response(
                author=self.responder,
                parent=parent,
                response_type=ResponseType.PRAISE,
                title="Well done!",
                body="Body",
            )

    def test_no_block_allows_response(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        parent = self._make_public_entry()
        response = create_journal_response(
            author=self.responder,
            parent=parent,
            response_type=ResponseType.PRAISE,
            title="Well done!",
            body="Body",
        )
        self.assertTrue(JournalEntry.objects.filter(pk=response.pk).exists())

    def test_mute_does_not_block_the_write(
        self,
        mock_award,  # noqa: ARG002
        mock_stat,  # noqa: ARG002
    ) -> None:
        """Mute is a read-side filter only -- the write always persists normally (#2996)."""
        Mute.objects.create(
            owner=self.author_player,
            muted_persona=PersonaFactory(),
            muted_player=self.responder_player,
            account_level=True,
        )
        parent = self._make_public_entry()
        response = create_journal_response(
            author=self.responder,
            parent=parent,
            response_type=ResponseType.PRAISE,
            title="Well done!",
            body="Body",
        )
        self.assertTrue(JournalEntry.objects.filter(pk=response.pk).exists())


class VisibleEntriesQTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.writer = CharacterSheetFactory()
        cls.reader = CharacterSheetFactory()
        cls.white = JournalEntryFactory(author=cls.writer, is_public=True)
        cls.black = JournalEntryFactory(author=cls.writer, is_public=False)
        cls.revealed = JournalEntryFactory(
            author=cls.writer, is_public=False, revealed_at=timezone.now()
        )

    def _ids(self, viewer, is_staff=False):
        q = visible_entries_q(viewer_sheet=viewer, is_staff=is_staff)
        return set(JournalEntry.objects.filter(q).values_list("id", flat=True))

    def test_stranger_sees_white_and_revealed(self) -> None:
        self.assertEqual(self._ids(self.reader), {self.white.id, self.revealed.id})

    def test_author_sees_own_black(self) -> None:
        self.assertEqual(self._ids(self.writer), {self.white.id, self.black.id, self.revealed.id})

    def test_staff_sees_everything(self) -> None:
        self.assertEqual(
            self._ids(self.reader, is_staff=True),
            {self.white.id, self.black.id, self.revealed.id},
        )

    def test_no_character_sees_white_and_revealed(self) -> None:
        self.assertEqual(self._ids(None), {self.white.id, self.revealed.id})
