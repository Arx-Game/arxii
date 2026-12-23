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
    def test_a_notice_is_pinned_read_corrected_and_taken_down(self) -> None:
        self.assertIn("carries no notices", self.telnet(self.ysmay, "board"))
        self.assertIn(
            "You pin 'Lost Cat' to Notice Board.",
            self.telnet(self.ysmay, "board post Lost Cat body=Answers to Whiskers."),
        )
        self.assertIn("1. Lost Cat (by Ysmay)", self.telnet(self.hobb, "board"))
        self.assertIn("Answers to Whiskers.", self.telnet(self.hobb, "board read 1"))
        notice = BoardPost.objects.get()
        # Anyone may read a room's board on the web, wherever they stand.
        boards = self.api(self.account_of(self.odo)).get(BOARDS).json()["results"]
        self.assertEqual([row["id"] for row in boards], [notice.board_id])
        self.assertEqual(self.titles(self.odo, notice.board), ["Lost Cat"])

        # Odo is not at any board, so he can neither read nor write here.
        self.assertIn(
            "There is no board here.", self.telnet(self.odo, "board post Sneaky body=No.")
        )
        away = self.web(
            self.odo, "post_to_board", board_id=notice.board_id, title="Sneaky", body="No."
        ).detail
        self.assertEqual(away.message, "You must be at the board to do that.")
        self.assertEqual(BoardPost.objects.count(), 1)

        # Hobb may not touch her notice.
        self.assertIn("You can't remove that post.", self.telnet(self.hobb, "board remove 1"))
        edit = {"post_id": notice.pk, "title": "Found Cat", "body": "She came home."}
        refused = self.web(self.hobb, "edit_board_post", **edit).detail
        self.assertEqual(refused.message, "You can only edit your own notices.")

        # From the lane she may correct it, but not take it down.
        self.ysmay.location = self.lane
        self.ysmay.save()
        corrected = self.web(self.ysmay, "edit_board_post", **edit).detail
        self.assertEqual(corrected.message, "You revise 'Found Cat'.")
        far = self.web(self.ysmay, "remove_board_post", post_id=notice.pk).detail
        self.assertEqual(far.message, "You must be at the board to do that.")
        self.assertIn("1. Found Cat (by Ysmay)", self.telnet(self.hobb, "board"))
        notice.refresh_from_db()
        self.assertIsNotNone(notice.edited_at)

        self.ysmay.location = self.square
        self.ysmay.save()
        self.assertIn("You take down 'Found Cat'.", self.telnet(self.ysmay, "board remove 1"))
        self.assertIn("carries no notices", self.telnet(self.hobb, "board"))
        self.assertEqual(self.titles(self.odo, notice.board), [])
        # It is kept, with who took it down, and cannot be taken down twice.
        notice.refresh_from_db()
        self.assertEqual(notice.removed_by_persona, self.ysmay.sheet_data.primary_persona)
        twice = self.web(self.ysmay, "remove_board_post", post_id=notice.pk).detail
        self.assertEqual(twice.message, "That post has already been removed.")

    def test_staff_take_a_notice_down_from_anywhere(self) -> None:
        self.telnet(self.ysmay, "board post Lost Cat body=Answers to Whiskers.")
        account = self.account_of(self.odo)
        account.is_staff = True
        account.save(update_fields=["is_staff"])

        done = self.web(self.odo, "remove_board_post", post_id=BoardPost.objects.get().pk).detail

        self.assertTrue(done.success, done.message)
        self.assertIn("carries no notices", self.telnet(self.hobb, "board"))

    def test_the_board_shows_its_newest_and_keeps_the_rest(self) -> None:
        for title in ("First", "Second", "Third"):
            self.telnet(self.ysmay, f"board post {title} body=A notice.")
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
        self.assertEqual(get_or_create_org_board(self.wardens), self.board)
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

    def test_ranks_post_and_moderate_and_outsiders_do_neither(self) -> None:
        self.assertTrue(self.post(self.ysmay, "Muster").success)
        self.assertTrue(self.post(self.ysmay, "Second Muster").success)
        for unable in (self.hobb, self.odo):
            refused = self.post(unable, "Intrusion")
            self.assertEqual(refused.message, "You don't have posting rights on this board.")
        self.assertEqual(sorted(self.titles(self.hobb, self.board)), ["Muster", "Second Muster"])
        self.assertEqual(self.titles(self.odo, self.board), [])

        muster, second = BoardPost.objects.order_by("pk")
        self.assertTrue(self.post_removed(self.hobb, muster).success)  # a moderator
        self.assertTrue(self.post_removed(self.ysmay, second).success)  # its author
        self.assertEqual(self.titles(self.hobb, self.board), [])

    def test_a_member_who_does_not_moderate_leaves_other_notices_alone(self) -> None:
        self.rank_of(self.odo, 3, post=True, moderate=False)
        self.post(self.ysmay, "Muster")

        refused = self.post_removed(self.odo, BoardPost.objects.get())

        self.assertEqual(refused.message, "You can't remove that post.")
        self.assertEqual(self.titles(self.odo, self.board), ["Muster"])

    def post_removed(self, who, notice: BoardPost):
        return self.web(who, "remove_board_post", post_id=notice.pk).detail
