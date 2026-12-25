"""Service-layer tests for boards: permissions, soft-delete, block/mute exclusion (#3286)."""

from django.test import TestCase, tag
from django.utils import timezone

from world.boards.factories import BoardPostFactory, LocationBoardFactory
from world.boards.models import BoardPost
from world.boards.services import (
    exclude_blocked_and_muted_board_authors,
)


class BlockMuteExclusionTests(TestCase):
    def test_anonymous_viewer_gets_unfiltered_queryset(self) -> None:
        from django.contrib.auth.models import AnonymousUser

        board = LocationBoardFactory()
        BoardPostFactory(board=board)
        queryset = BoardPost.objects.filter(board=board)
        result = exclude_blocked_and_muted_board_authors(queryset, viewer_account=AnonymousUser())
        self.assertEqual(result.count(), queryset.count())

    def test_blocked_author_excluded_from_read(self) -> None:
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )
        from world.scenes.models import Block

        viewer_player = PlayerDataFactory()
        viewer_entry = RosterEntryFactory()
        RosterTenureFactory(player_data=viewer_player, roster_entry=viewer_entry)

        author_entry = RosterEntryFactory()
        author_player = PlayerDataFactory()
        RosterTenureFactory(player_data=author_player, roster_entry=author_entry)
        author_persona = author_entry.character_sheet.primary_persona

        board = LocationBoardFactory()
        post = BoardPostFactory(board=board, author_persona=author_persona)

        Block.objects.create(owner=viewer_player, blocked_player=author_player, account_level=True)

        queryset = BoardPost.objects.filter(pk=post.pk)
        result = exclude_blocked_and_muted_board_authors(
            queryset, viewer_account=viewer_player.account
        )
        self.assertFalse(result.exists())

    @tag("regression")
    def test_blocking_a_former_player_leaves_the_current_players_posts(self) -> None:
        """Regression for #5585. A block on a character's former player also hid the posts
        of the player who has the character now."""
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )
        from world.scenes.models import Block

        viewer_player = PlayerDataFactory()
        RosterTenureFactory(player_data=viewer_player)
        entry = RosterEntryFactory()
        former_player = PlayerDataFactory()
        RosterTenureFactory(player_data=former_player, roster_entry=entry, end_date=timezone.now())
        RosterTenureFactory(roster_entry=entry)
        post = BoardPostFactory(
            board=LocationBoardFactory(), author_persona=entry.character_sheet.primary_persona
        )
        Block.objects.create(owner=viewer_player, blocked_player=former_player, account_level=True)

        result = exclude_blocked_and_muted_board_authors(
            BoardPost.objects.filter(pk=post.pk), viewer_account=viewer_player.account
        )
        self.assertTrue(result.exists())
