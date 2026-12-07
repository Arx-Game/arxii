"""Module tests for reveries: the pool, the three sources and the settings row (#5381).

The rules these read from, in the owner's words:

    34. "A character holds up to 7. A new character holds none. A card may raise the limit."
    38. "A character earns at most 3 a week: one for the first roll tagged with a like that
        succeeds, one for the first roll tagged with a struggle that succeeds, and one for the
        first written progress on a goal."
    39. "A card may raise how many reveries one of those three sources gives in a week. The
        weekly total is the sum of the three sources and never a separate number."
    41. "While a character holds 7, an earning is not used up. It waits until the character
        holds fewer than 7."
"""

from unittest.mock import patch

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.game_clock.week_services import advance_game_week
from world.mechanics.constants import (
    REVERIE_CATEGORY_NAME,
    REVERIE_GOALS_PER_WEEK_TARGET_NAME,
    REVERIE_HELD_LIMIT_TARGET_NAME,
    REVERIE_LIKES_PER_WEEK_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.constants import EntryKind
from world.quirks.models import SINGLETON_PK, QuirkConfig, ReverieEarning, ReveriePool
from world.quirks.services import (
    earn_reverie,
    reverie_limit,
    reveries_held,
    reveries_per_week,
    spend_reverie,
)
from world.quirks.types import QuirkError
from world.stories.tests.played_by import play_as

URL = "/api/quirks/reveries/"
SOURCES = (EntryKind.LIKE, EntryKind.STRUGGLE, EntryKind.GOAL)


def hold(sheet, count: int) -> None:
    """Give ``sheet`` exactly ``count`` reveries, as a pool row and nothing else."""
    ReveriePool.objects.update_or_create(character=sheet, defaults={"held": count})


class ANewCharacter(TestCase):
    def test_it_holds_none_and_has_no_row(self) -> None:
        sheet = CharacterSheetFactory()

        assert reveries_held(sheet) == 0
        assert reverie_limit(sheet) == 7
        # Reading wrote nothing.
        assert not ReveriePool.objects.exists()

    def test_it_has_none_to_spend(self) -> None:
        sheet = CharacterSheetFactory()

        assert spend_reverie(sheet) is False
        assert reveries_held(sheet) == 0
        assert not ReveriePool.objects.exists()


class Earning(TestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()

    def test_each_source_pays_once_a_week(self) -> None:
        for source in SOURCES:
            assert earn_reverie(self.sheet, source) is True
            assert earn_reverie(self.sheet, source) is False

        assert reveries_held(self.sheet) == 3
        counts = dict(
            ReverieEarning.objects.filter(character=self.sheet).values_list("source", "count")
        )
        assert counts == {"like": 1, "struggle": 1, "goal": 1}

    def test_the_player_is_told_of_a_reverie_earned_and_of_nothing_else(self) -> None:
        with patch("world.magic.services.gain_fatigue.send_player_line") as send:
            with self.captureOnCommitCallbacks(execute=True):
                assert earn_reverie(self.sheet, EntryKind.GOAL) is True
            send.assert_called_once_with(self.sheet, "You gain a reverie. 1 of 7.", ooc_note="")

            with self.captureOnCommitCallbacks(execute=True):
                assert earn_reverie(self.sheet, EntryKind.GOAL) is False
            send.assert_called_once()

    def test_a_new_game_week_opens_every_source_again(self) -> None:
        assert earn_reverie(self.sheet, EntryKind.LIKE) is True
        advance_game_week()

        assert earn_reverie(self.sheet, EntryKind.LIKE) is True
        assert reveries_held(self.sheet) == 2

    def test_a_full_pool_writes_nothing_and_leaves_the_source_open(self) -> None:
        hold(self.sheet, 7)

        assert earn_reverie(self.sheet, EntryKind.STRUGGLE) is False
        assert reveries_held(self.sheet) == 7
        # Nothing was booked against the source, so it has not been used this week.
        assert not ReverieEarning.objects.exists()

        assert spend_reverie(self.sheet) is True
        assert earn_reverie(self.sheet, EntryKind.STRUGGLE) is True
        assert reveries_held(self.sheet) == 7
        assert earn_reverie(self.sheet, EntryKind.STRUGGLE) is False

    def test_one_characters_earning_is_not_anothers(self) -> None:
        other = CharacterSheetFactory()
        assert earn_reverie(self.sheet, EntryKind.GOAL) is True

        assert earn_reverie(other, EntryKind.GOAL) is True
        assert (reveries_held(self.sheet), reveries_held(other)) == (1, 1)

    def test_something_that_is_not_a_source_is_refused(self) -> None:
        with self.assertRaises(QuirkError):
            earn_reverie(self.sheet, "kudos")
        assert not ReveriePool.objects.exists()


class Spending(TestCase):
    def test_it_takes_one_and_stops_at_none(self) -> None:
        sheet = CharacterSheetFactory()
        hold(sheet, 2)

        assert spend_reverie(sheet) is True
        assert spend_reverie(sheet) is True
        assert spend_reverie(sheet) is False
        assert reveries_held(sheet) == 0


class Cards(TestCase):
    """A card moves one number for one character through that number's own lever."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()

    def test_a_card_raises_the_limit(self) -> None:
        grant_lever(self.sheet, REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME, 3)
        hold(self.sheet, 9)

        assert reverie_limit(self.sheet) == 10
        assert earn_reverie(self.sheet, EntryKind.LIKE) is True
        assert earn_reverie(self.sheet, EntryKind.GOAL) is False
        assert reveries_held(self.sheet) == 10

    def test_a_card_raises_one_source_and_no_other(self) -> None:
        grant_lever(self.sheet, REVERIE_CATEGORY_NAME, REVERIE_LIKES_PER_WEEK_TARGET_NAME, 1)

        assert reveries_per_week(self.sheet, EntryKind.LIKE) == 2
        assert reveries_per_week(self.sheet, EntryKind.STRUGGLE) == 1
        assert reveries_per_week(self.sheet, EntryKind.GOAL) == 1
        assert [earn_reverie(self.sheet, EntryKind.LIKE) for _ in range(3)] == [True, True, False]
        assert [earn_reverie(self.sheet, EntryKind.STRUGGLE) for _ in range(2)] == [True, False]
        assert reveries_held(self.sheet) == 3

    def test_a_card_can_close_a_source(self) -> None:
        grant_lever(self.sheet, REVERIE_CATEGORY_NAME, REVERIE_GOALS_PER_WEEK_TARGET_NAME, -5)

        assert reveries_per_week(self.sheet, EntryKind.GOAL) == 0
        assert earn_reverie(self.sheet, EntryKind.GOAL) is False
        assert not ReverieEarning.objects.exists()

    def test_a_limit_lowered_below_what_is_held_takes_nothing_away(self) -> None:
        hold(self.sheet, 5)
        grant_lever(self.sheet, REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME, -4)

        assert reverie_limit(self.sheet) == 3
        assert reveries_held(self.sheet) == 5
        assert earn_reverie(self.sheet, EntryKind.LIKE) is False


class TheSettingsRow(TestCase):
    def test_a_database_with_no_row_reads_the_defaults_and_saves_nothing(self) -> None:
        config = QuirkConfig.get_singleton()

        assert (
            config.reverie_held_limit,
            config.like_reveries_per_week,
            config.struggle_reveries_per_week,
            config.goal_reveries_per_week,
            config.crashout_fatigue,
            config.crashout_dismay,
            config.dismay_condition,
            config.goal_completion_xp,
            config.tagged_check_first_xp,
        ) == (7, 1, 1, 1, 10, 2, None, 10, 3)
        assert not QuirkConfig.objects.exists()

    def test_the_row_is_what_every_character_starts_from(self) -> None:
        QuirkConfig.objects.create(
            pk=SINGLETON_PK, reverie_held_limit=4, struggle_reveries_per_week=2
        )
        sheet = CharacterSheetFactory()

        assert reverie_limit(sheet) == 4
        assert reveries_per_week(sheet, EntryKind.STRUGGLE) == 2
        assert reveries_per_week(sheet, EntryKind.LIKE) == 1


class TheReveriesEndpoint(TestCase):
    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)
        self.headers = {"X-Character-ID": str(self.sheet.character.pk)}

    def test_it_reads_what_the_active_character_holds_and_may_hold(self) -> None:
        response = self.client.get(URL, headers=self.headers)
        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data == {"held": 0, "limit": 7}
        assert not ReveriePool.objects.exists()

        hold(self.sheet, 2)
        grant_lever(self.sheet, REVERIE_CATEGORY_NAME, REVERIE_HELD_LIMIT_TARGET_NAME, 3)

        response = self.client.get(URL, headers=self.headers)
        assert response.data == {"held": 2, "limit": 10}

    def test_another_players_character_is_not_read(self) -> None:
        other = CharacterSheetFactory()
        hold(other, 5)

        response = self.client.get(URL, headers={"X-Character-ID": str(other.character.pk)})

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_no_character_named_reads_nothing(self) -> None:
        assert self.client.get(URL).status_code == status.HTTP_404_NOT_FOUND

    def test_a_visitor_who_is_not_logged_in_is_refused(self) -> None:
        response = APIClient().get(URL, headers=self.headers)

        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
