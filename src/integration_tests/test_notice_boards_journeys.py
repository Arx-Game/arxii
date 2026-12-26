"""Journeys for notice boards (#3286, #5697).

The rules, from ``world/boards/services.py``: anyone standing at a room's board may pin a
notice, and must be there to take their own down, but may correct it from anywhere. Nobody
takes down a stranger's notice except staff. An organization's board is written by ranks that
may post, and its moderators may take down anyone's notice. A notice that is taken down is
kept. A board shows its newest notices up to its limit and keeps the rest.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.boards.models import Board, BoardPost
from world.boards.services import get_or_create_org_board
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory

POSTS = "/api/boards/posts/"
BOARDS = "/api/boards/boards/"


class _Square(JourneyCase):
    """Ysmay and Hobb stand at the board in the square; Odo is in the lane."""

    def setUp(self) -> None:
        super().setUp()
        self.square = self.make_room("The Square")
        self.lane = self.make_room("The Lane")
        RoomProfileFactory(objectdb=self.lane)
        RoomFeatureInstanceFactory(
            room_profile=RoomProfileFactory(objectdb=self.square),
            feature_kind=RoomFeatureKindFactory(
                service_strategy=RoomFeatureServiceStrategy.NOTICE_BOARD
            ),
        )
        self.ysmay = self.make_player("Ysmay", room=self.square)
        self.hobb = self.make_player("Hobb", room=self.square)
        self.odo = self.make_player("Odo", room=self.lane)

    def titles(self, who, board: Board) -> list[str]:
        response = self.api(self.account_of(who)).get(POSTS, {"board": board.pk})
        self.assertEqual(response.status_code, 200, response.content)
        return [row["title"] for row in response.json()["results"]]


class TheBoardInTheSquare(_Square):
    def pin(self, title: str = "Lost Cat") -> BoardPost:
        """Ysmay pins a notice to the board in the square."""
        self.telnet(self.ysmay, f"board post {title} body=Answers to Whiskers.")
        return BoardPost.objects.get(title=title)

    def walk(self, who, room) -> None:
        who.location = room
        who.save()

    def test_a_notice_is_pinned_and_anyone_may_read_it(self) -> None:
        self.assertIn("carries no notices", self.telnet(self.ysmay, "board"))
        self.assertIn(
            "You pin 'Lost Cat' to Notice Board.",
            self.telnet(self.ysmay, "board post Lost Cat body=Answers to Whiskers."),
        )
        self.assertIn("1. Lost Cat (by Ysmay)", self.telnet(self.hobb, "board"))
        self.assertIn("Answers to Whiskers.", self.telnet(self.hobb, "board read 1"))

        # Anyone may read a room's board on the web, wherever they stand.
        board = Board.objects.get()
        rows = self.api(self.account_of(self.odo)).get(BOARDS).json()["results"]
        self.assertEqual([row["id"] for row in rows], [board.pk])
        self.assertEqual(self.titles(self.odo, board), ["Lost Cat"])

    def test_only_someone_at_the_board_may_pin_a_notice(self) -> None:
        board = self.pin().board
        self.assertIn(
            "There is no board here.", self.telnet(self.odo, "board post Sneaky body=No.")
        )

        away = self.web(
            self.odo, "post_to_board", board_id=board.pk, title="Sneaky", body="No."
        ).detail

        self.assertEqual(
            (away.success, away.message), (False, "You must be at the board to do that.")
        )
        self.assertEqual(self.titles(self.odo, board), ["Lost Cat"])

    def test_nobody_else_may_change_or_take_down_a_notice(self) -> None:
        notice = self.pin()

        self.assertIn("You can't remove that post.", self.telnet(self.hobb, "board remove 1"))
        refused = self.web(
            self.hobb, "edit_board_post", post_id=notice.pk, title="Found Cat", body="Home."
        ).detail

        self.assertEqual(
            (refused.success, refused.message), (False, "You can only edit your own notices.")
        )
        self.assertIn("1. Lost Cat (by Ysmay)", self.telnet(self.hobb, "board"))

    def test_an_author_corrects_from_afar_but_takes_down_at_the_board(self) -> None:
        notice = self.pin()
        self.assertIsNone(notice.edited_at)
        self.walk(self.ysmay, self.lane)

        corrected = self.web(
            self.ysmay, "edit_board_post", post_id=notice.pk, title="Found Cat", body="Home."
        ).detail
        self.assertEqual(corrected.message, "You revise 'Found Cat'.")
        self.assertIn("1. Found Cat (by Ysmay)", self.telnet(self.hobb, "board"))
        notice.refresh_from_db()
        self.assertIsNotNone(notice.edited_at)

        far = self.web(self.ysmay, "remove_board_post", post_id=notice.pk).detail
        self.assertEqual(
            (far.success, far.message), (False, "You must be at the board to do that.")
        )
        self.assertEqual(self.titles(self.hobb, notice.board), ["Found Cat"])

        self.walk(self.ysmay, self.square)
        self.assertIn("You take down 'Found Cat'.", self.telnet(self.ysmay, "board remove 1"))
        self.assertEqual(self.titles(self.hobb, notice.board), [])
        notice.refresh_from_db()
        self.assertEqual(notice.removed_by_persona, self.ysmay.sheet_data.primary_persona)

    def test_a_notice_taken_down_is_hidden_but_kept(self) -> None:
        notice = self.pin()
        self.pin("Fresh Eels")

        down = self.web(self.ysmay, "remove_board_post", post_id=notice.pk).detail
        self.assertEqual((down.success, down.message), (True, "You take down 'Lost Cat'."))

        shown = self.telnet(self.hobb, "board")
        self.assertIn("1. Fresh Eels (by Ysmay)", shown)
        self.assertNotIn("Lost Cat", shown)
        self.assertEqual(self.titles(self.hobb, notice.board), ["Fresh Eels"])
        self.assertTrue(BoardPost.objects.filter(pk=notice.pk).exists())
        twice = self.web(self.ysmay, "remove_board_post", post_id=notice.pk).detail
        self.assertEqual(
            (twice.success, twice.message), (False, "That post has already been removed.")
        )

    def test_staff_take_a_notice_down_from_anywhere(self) -> None:
        notice = self.pin()
        account = self.account_of(self.odo)
        account.is_staff = True
        account.save(update_fields=["is_staff"])

        done = self.web(self.odo, "remove_board_post", post_id=notice.pk).detail

        self.assertEqual((done.success, done.message), (True, "You take down 'Lost Cat'."))
        self.assertIn("carries no notices", self.telnet(self.hobb, "board"))

    def test_the_board_shows_its_newest_and_keeps_the_rest(self) -> None:
        for title in ("First", "Second", "Third"):
            self.pin(title)
        # Each time she pinned one she found the same board.
        self.assertEqual(Board.objects.count(), 1)
        now = timezone.now()
        for age, title in enumerate(("Third", "Second", "First")):
            notice = BoardPost.objects.get(title=title)
            notice.created_at = now - timedelta(minutes=age)
            notice.save(update_fields=["created_at"])
        board = Board.objects.get()
        board.max_active_posts = 2
        board.save(update_fields=["max_active_posts"])

        told = self.telnet(self.hobb, "board")

        self.assertIn("1. Third", told)
        self.assertIn("2. Second", told)
        self.assertNotIn("First", told)
        self.assertEqual(self.titles(self.hobb, board), ["Third", "Second"])
        self.assertEqual(BoardPost.objects.filter(board=board).count(), 3)


class TheWardensBoard(_Square):
    """Ysmay's rank may post, Hobb's may moderate, and Odo is no member."""

    def setUp(self) -> None:
        super().setUp()
        self.wardens = OrganizationFactory(name="Lantern Wardens")
        self.board = get_or_create_org_board(self.wardens)
        self.rank_of(self.ysmay, 2, post=True, moderate=False)
        self.rank_of(self.hobb, 1, post=False, moderate=True)

    def rank_of(self, who, tier: int, *, post: bool, moderate: bool) -> None:
        rank = OrganizationMembershipFactory(
            organization=self.wardens, persona=who.sheet_data.primary_persona, rank=tier
        ).rank
        rank.can_post_to_board = post
        rank.can_moderate_board = moderate
        rank.save(update_fields=["can_post_to_board", "can_moderate_board"])

    def post(self, who, title: str):
        return self.web(
            who, "post_to_board", board_id=self.board.pk, title=title, body="At dusk."
        ).detail

    def test_the_order_has_one_board(self) -> None:
        self.assertEqual(get_or_create_org_board(self.wardens), self.board)
        self.assertEqual(Board.objects.filter(organization=self.wardens).count(), 1)

    def test_only_a_rank_that_may_post_writes_on_it(self) -> None:
        # She needs no room for it: an order's board stands nowhere.
        self.assertTrue(self.post(self.ysmay, "Muster").success)
        for unable in (self.hobb, self.odo):
            refused = self.post(unable, "Intrusion")
            self.assertEqual(
                (refused.success, refused.message),
                (False, "You don't have posting rights on this board."),
            )
        self.assertEqual(self.titles(self.hobb, self.board), ["Muster"])
        self.assertEqual(self.titles(self.odo, self.board), [])

    def test_a_moderator_or_the_author_takes_a_notice_down(self) -> None:
        self.post(self.ysmay, "Muster")
        self.post(self.ysmay, "Second Muster")
        muster, second = BoardPost.objects.order_by("pk")

        by_moderator = self.post_removed(self.hobb, muster)
        self.assertEqual(by_moderator.message, "You take down 'Muster'.")
        self.assertEqual(self.titles(self.hobb, self.board), ["Second Muster"])

        by_author = self.post_removed(self.ysmay, second)
        self.assertEqual(by_author.message, "You take down 'Second Muster'.")
        self.assertEqual(self.titles(self.hobb, self.board), [])

    def test_a_member_who_does_not_moderate_leaves_other_notices_alone(self) -> None:
        self.rank_of(self.odo, 3, post=True, moderate=False)
        self.post(self.ysmay, "Muster")

        refused = self.post_removed(self.odo, BoardPost.objects.get())

        self.assertEqual(refused.message, "You can't remove that post.")
        self.assertEqual(self.titles(self.odo, self.board), ["Muster"])

    def post_removed(self, who, notice: BoardPost):
        return self.web(who, "remove_board_post", post_id=notice.pk).detail
