"""Journeys for #5771: a list read a moment ago shows what was written since.

The game keeps one shared copy of each row for the life of the process, and Django keeps a
prefetched list on that copy. ``core.prefetched_lists`` drops the list when a row in it is
written. The first class has one case for each kind of write, on the stalls of a market
square. The others read a page a player opens, change it as the game or staff would, and
read it again.
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import pickle
from typing import Any
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.db.models import prefetch_related_objects
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from core import prefetched_lists
from core.identity_map import CacheGuard
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import wearable
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.areas.positioning.factories import PositionFactory
from world.areas.services import get_room_profile
from world.covenants.factories import CharacterCovenantRoleFactory, MentorBondFactory
from world.covenants.mentorship import dissolve_mentor_bond
from world.covenants.models import CharacterCovenantRole, MentorBond
from world.gm.factories import GMProfileFactory
from world.gm.services import set_looking_for_table
from world.items.market.models import MarketSquare, MarketStall, WareListing
from world.roster.factories import FamilyFactory, RosterTenureFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import FealtyEdge
from world.societies.houses.services import release_fealty, swear_fealty
from world.societies.models import Organization, OrganizationRank
from world.tarot.factories import TarotCardFactory
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import BeingTarotCard

REGRESSION = "regression"


class TwiceReadCase(JourneyCase):
    """Reads one thing, writes, and reads it again in the same process."""

    keys: dict[str, int]

    def questions(self, read: Callable[[], object]) -> list[str]:
        """What ``read`` asks the database."""
        with CaptureQueriesContext(connection) as asked:
            read()
        return [query["sql"] for query in asked]

    def page(self, url: str, client: Any) -> Any:
        response = client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        page = response.json()
        return page["results"] if isinstance(page, dict) and "results" in page else page


@tag(REGRESSION)
class EachKindOfWriteReachesTheList(TwiceReadCase):
    """Lantern Square has two stalls and Rope Square has none."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = MarketSquare.objects.create(name="Lantern Square", area=AreaFactory())
        rope = MarketSquare.objects.create(name="Rope Square", area=AreaFactory())
        for name in ("The Cookshop", "The Tannery"):
            MarketStall.objects.create(square=lantern, name=name)
        cls.keys = {"lantern": lantern.pk, "rope": rope.pk}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.lantern = MarketSquare.objects.get(pk=self.keys["lantern"])
        self.rope = MarketSquare.objects.get(pk=self.keys["rope"])
        self.assertEqual(self.stalls(), (["The Cookshop", "The Tannery"], []))
        self.cookshop = MarketStall.objects.get(name="The Cookshop")

    def stalls(self) -> tuple[list[str], list[str]]:
        """The stalls of both squares, the way a page loads them."""
        prefetch_related_objects([self.lantern, self.rope], "stalls")
        lantern, rope = (
            sorted(stall.name for stall in square.stalls.all())
            for square in (self.lantern, self.rope)
        )
        return lantern, rope

    def test_a_row_that_is_added(self) -> None:
        """Regression for #5771. By its square's number, so the square itself is not told."""
        MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")
        self.assertEqual(self.stalls()[1], ["The Ironmonger"])
        MarketStall.objects.bulk_create([MarketStall(square_id=self.rope.pk, name="The Potter")])
        self.assertEqual(self.stalls()[1], ["The Ironmonger", "The Potter"])

    def test_a_row_that_is_edited_or_moves_to_another_parent(self) -> None:
        """Regression for #5771. The square it left loses it and the other one gains it."""
        before = self.lantern.stalls.all()
        self.cookshop.save(update_fields=["name"])
        self.stalls()
        self.assertIsNot(self.lantern.stalls.all(), before)

        self.cookshop.square = self.rope
        self.cookshop.save()
        self.assertEqual(self.stalls(), (["The Tannery"], ["The Cookshop"]))

        self.cookshop.square = self.lantern
        MarketStall.objects.bulk_update_with_reason([self.cookshop], ["square"], reason="test")
        self.assertEqual(self.stalls(), (["The Cookshop", "The Tannery"], []))

    def test_a_row_that_is_deleted_alone_by_a_query_or_with_its_parent(self) -> None:
        """Regression for #5771. A cascade calls no row's own ``delete()``."""
        self.cookshop.delete()
        self.assertEqual(self.stalls()[0], ["The Tannery"])
        MarketStall.objects.filter(name="The Tannery").delete()
        self.assertEqual(self.stalls()[0], [])

        def squares(area: Area) -> list[str]:
            prefetch_related_objects([area], "market_squares")
            return [square.name for square in area.market_squares.all()]

        area = self.lantern.area
        self.assertEqual(squares(area), ["Lantern Square"])
        MarketSquare.objects.filter(pk=self.lantern.pk).delete()
        self.assertEqual(squares(area), [])

    def test_a_write_that_is_rolled_back(self) -> None:
        """Regression for #5771. What a page read inside the failed write must not stay, and
        the same holds for a savepoint inside a write that goes through."""
        with transaction.atomic():
            MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")
            self.cookshop.delete()
            self.assertEqual(self.stalls(), (["The Tannery"], ["The Ironmonger"]))
            transaction.set_rollback(True)
        self.assertEqual(self.stalls(), (["The Cookshop", "The Tannery"], []))

        with transaction.atomic():
            MarketStall.objects.create(square_id=self.rope.pk, name="The Potter")
            with transaction.atomic():
                MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")
                self.assertEqual(self.stalls()[1], ["The Ironmonger", "The Potter"])
                transaction.set_rollback(True)
            self.assertEqual(self.stalls()[1], ["The Potter"])

    def test_the_other_side_of_a_one_to_one(self) -> None:
        """Regression for #5771. Django remembers "none" too, and a row that moved or went."""
        crown, first, second = (OrganizationFactory() for _ in range(3))

        def lieges() -> list[str | None]:
            prefetch_related_objects([first, second], "fealty")
            return [
                house.fealty.liege.name if hasattr(house, "fealty") else None
                for house in (first, second)
            ]

        self.assertEqual(lieges(), [None, None])
        with transaction.atomic():
            FealtyEdge.objects.create(vassal_id=first.pk, liege=crown)
            self.assertEqual(lieges(), [crown.name, None])
            transaction.set_rollback(True)
        self.assertEqual(lieges(), [None, None])
        edge = FealtyEdge.objects.create(vassal_id=first.pk, liege=crown)
        self.assertEqual(lieges(), [crown.name, None])
        edge.vassal = second
        edge.save()
        self.assertEqual(lieges(), [None, crown.name])
        edge.delete()
        self.assertEqual(edge.vassal, second)  # Django puts the deleted row back on its house
        self.assertEqual(lieges(), [None, None])
        FealtyEdge.objects.create(vassal=first, liege=crown)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FealtyEdge.objects.create(vassal=first, liege=second)
        self.assertEqual(lieges(), [crown.name, None])

    def test_the_other_side_of_a_one_to_one_written_in_the_middle_of_a_read(self) -> None:
        """Regression for #5771. "None" read before the write is not kept, and a copy of the
        house that the identity map let go loses a deleted oath too."""
        crown, house = OrganizationFactory(), OrganizationFactory()

        def write_after(execute: Any, sql: str, *args: Any) -> Any:
            answer = execute(sql, *args)
            if "fealtyedge" in sql and sql.startswith("SELECT") and not written:
                written.append(FealtyEdge.objects.create(vassal_id=house.pk, liege=crown))
            return answer

        written: list[FealtyEdge] = []
        with connection.execute_wrapper(write_after):
            prefetch_related_objects([house], "fealty")
        self.assertEqual(house.fealty, written[0])
        with transaction.atomic():
            written[0].delete()
            # A dropped value is not brought back by a copy.
            self.assertFalse(hasattr(copy.deepcopy(house), "fealty"))
            transaction.set_rollback(True)
        flush_cache()
        written = [FealtyEdge.objects.get(vassal=house)]
        self.assertEqual(house.fealty, written[0])
        flush_cache()
        FealtyEdge.objects.filter(pk=written[0].pk).delete()
        self.assertFalse(hasattr(house, "fealty"))

    def test_a_row_of_a_join_table(self) -> None:
        """Regression for #5771. A link written by itself reaches the many-to-many lists."""
        being, card = WorshippedBeingFactory(), TarotCardFactory()

        def linked() -> tuple[list[Any], list[Any]]:
            prefetch_related_objects([being], "tarot_cards", "card_links")
            return list(being.tarot_cards.all()), [link.card for link in being.card_links.all()]

        self.assertEqual(linked(), ([], []))
        link = BeingTarotCard.objects.create(being=being, card=card)
        self.assertEqual(linked(), ([card], [card]))
        link.delete()
        self.assertEqual(linked(), ([], []))

    def test_a_write_in_the_middle_of_a_read(self) -> None:
        """Regression for #5771. Rows asked for before a write are not kept after it, and what
        another connection read before the commit goes when the write commits."""
        MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")

        def write_after(execute: Any, sql: str, *args: Any) -> Any:
            answer = execute(sql, *args)
            if "marketstall" in sql and sql.startswith("SELECT") and not written:
                written.append(MarketStall.objects.create(square_id=self.rope.pk, name="Late"))
            return answer

        written: list[MarketStall] = []
        with connection.execute_wrapper(write_after):
            prefetch_related_objects([self.rope], "stalls")
        self.assertEqual(self.stalls()[1], ["Late", "The Ironmonger"])

        with self.captureOnCommitCallbacks(execute=True), transaction.atomic():
            MarketStall.objects.create(square_id=self.rope.pk, name="The Potter")
            old = self.rope.stalls.exclude(name="The Potter")
            list(old)
            self.rope._prefetched_objects_cache = {"stalls": old}
            self.assertNotIn("The Potter", self.stalls()[1])
        self.assertIn("The Potter", self.stalls()[1])

    def test_a_write_between_the_two_looks_of_one_walk(self) -> None:
        """Regression for #5771. Django looks at a kept list once to see that it is there and
        once more to go on to the next level. The walk goes on, and the next reader reads anew."""
        notice_rollback = prefetched_lists._notice_rollback

        def write_first(kept: Any) -> None:
            # Django looks at Rope Square after its first look at Lantern Square.
            if kept == ((MarketSquare, self.rope.pk), "stalls") and not written:
                written.append(MarketStall.objects.create(square=self.lantern, name="Late"))
                self.cookshop.delete()
            notice_rollback(kept)

        written: list[MarketStall] = []
        with mock.patch.object(prefetched_lists, "_notice_rollback", write_first):
            prefetch_related_objects([self.lantern, self.rope], "stalls__ware_listings")
        self.assertEqual(len(written), 1)
        self.assertEqual(self.stalls(), (["Late", "The Tannery"], []))

    def test_a_list_taken_away_between_the_two_looks_of_one_walk(self) -> None:
        """Regression for #5771. Another request empties the kept list: it reads the square again,
        puts a stall on it, or saves it through a serializer. The walk goes on all the same."""
        notice_rollback = prefetched_lists._notice_rollback

        def walk_while(take_away: Callable[[], object]) -> None:
            def take_first(kept: Any) -> None:
                if kept == ((MarketSquare, self.rope.pk), "stalls") and not taken:
                    taken.append(kept)
                    take_away()
                notice_rollback(kept)

            taken: list[Any] = []
            with mock.patch.object(prefetched_lists, "_notice_rollback", take_first):
                prefetch_related_objects([self.lantern, self.rope], "stalls__ware_listings")
            self.assertEqual(len(taken), 1)

        for name, take_away in {
            "read again": self.lantern.refresh_from_db,
            "a stall is put on it": lambda: self.lantern.stalls.add(self.cookshop),
            "saved by a serializer": lambda: setattr(self.lantern, "_prefetched_objects_cache", {}),
        }.items():
            with self.subTest(name):
                self.stalls()
                walk_while(take_away)
                self.assertTrue(self.questions(self.stalls), "the next reader reads anew")

    def test_an_older_read_that_ends_after_a_newer_one(self) -> None:
        """Regression for #5771. Django writes the rows of a read into the list already kept, so
        an old read that came last left its rows there, and every later reader got them."""
        MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")

        def newer_first(execute: Any, sql: str, *args: Any) -> Any:
            answer = execute(sql, *args)
            if "marketstall" in sql and sql.startswith("SELECT") and not newer:
                newer.append(MarketStall.objects.create(square_id=self.rope.pk, name="Late"))
                # The newer read is another request's, which has its own notes.
                with mock.patch.object(prefetched_lists, "_ASKED", prefetched_lists._Asked()):
                    newer[:] = self.stalls()[1]
            return answer

        newer: list[Any] = []
        with connection.execute_wrapper(newer_first):
            prefetch_related_objects([self.rope], "stalls")
        self.assertEqual(newer, ["Late", "The Ironmonger"])
        self.assertEqual(self.stalls()[1], ["Late", "The Ironmonger"])

    def test_every_copy_of_the_parent(self) -> None:
        """Regression for #5771. A copy held across a flush of the identity map reads again,
        and one that was copied or pickled starts with no list."""
        flush_cache()
        current = MarketSquare.objects.get(pk=self.rope.pk)
        self.assertIsNot(current, self.rope)
        copies = [self.rope, current, copy.deepcopy(self.rope), pickle.loads(pickle.dumps(current))]  # noqa: S301
        prefetch_related_objects(copies, "stalls")
        MarketStall.objects.create(square_id=self.rope.pk, name="The Ironmonger")
        for square in copies:
            self.assertEqual([stall.name for stall in square.stalls.all()], ["The Ironmonger"])

    def test_a_form_that_is_refused(self) -> None:
        """Regression for #5771. A form puts the new square on the shared stall before it is
        checked. A page read then must not keep the stall there once the form is refused."""
        guard = CacheGuard()
        guard.keep(self.cookshop)
        self.cookshop.square = self.rope
        MarketStall.objects.get(name="The Tannery").save()
        prefetch_related_objects([self.lantern, self.rope], "stalls")
        guard.restore()
        self.assertEqual(self.stalls(), (["The Cookshop", "The Tannery"], []))

        crown, house = OrganizationFactory(), OrganizationFactory()
        self.assertFalse(hasattr(house, "fealty"))
        guard = CacheGuard()
        guard.keep(house)
        FealtyEdge.objects.create(vassal_id=house.pk, liege=crown)
        guard.restore()
        self.assertEqual(house.fealty.liege, crown)

    def test_a_room_as_the_parent(self) -> None:
        """Regression for #5771. A room is Evennia's own model, and its lists follow too."""
        room = self.make_room("The Hall")

        def positions() -> list[str]:
            prefetch_related_objects([room], "positions")
            return [position.name for position in room.positions.all()]

        self.assertEqual(positions(), [])
        PositionFactory(room=room, name="dais")
        self.assertEqual(positions(), ["dais"])

    def test_a_second_look_asks_the_database_nothing(self) -> None:
        """Regression for #5771. Only a write to one of its own rows costs a list a new read."""
        MarketSquare.objects.create(name="Salt Square", area=AreaFactory())
        self.lantern.save()
        self.assertEqual(self.questions(self.stalls), [])


@tag(REGRESSION)
class ThePagesShowWhatWasWrittenSince(TwiceReadCase):
    """Corwen keeps a bench on the market, and Ysmay belongs to House Varnholt."""

    MARKET = "/api/items/market-squares/"

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("Lantern Square")
        profile = get_room_profile(room)
        profile.area = AreaFactory(level=20)
        profile.save()
        corwen, ysmay = (cls.make_player(name, room=room) for name in ("Corwen", "Ysmay"))
        square = MarketSquare.objects.create(name="Lantern Square", area=profile.area)
        bench = MarketStall.objects.create(
            square=square, name="The Bench", owner_persona=corwen.sheet_data.primary_persona
        )
        coat = wearable(corwen, "Plain Coat")
        coat.crafter_character_sheet = corwen.sheet_data
        coat.save(update_fields=["crafter_character_sheet"])
        house = OrganizationFactory(name="House Varnholt", family=FamilyFactory(name="Varnholt"))
        OrganizationMembershipFactory(
            organization=house, persona=ysmay.sheet_data.primary_persona, rank=1
        )
        cls.keys = {
            "corwen": corwen.pk,
            "ysmay": ysmay.pk,
            "bench": bench.pk,
            "coat": coat.pk,
            "house": house.pk,
            "crown": OrganizationFactory(name="The Crown").pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.corwen, self.ysmay = (
            ObjectDB.objects.get(pk=self.keys[name]) for name in ("corwen", "ysmay")
        )
        self.reader = self.api(self.account_of(self.ysmay))
        self.sheet_url = f"/api/character-sheets/{self.ysmay.sheet_data.pk}/"

    def wares(self) -> dict[str, list[str]]:
        (square,) = self.page(self.MARKET, self.reader)
        return {
            stall["name"]: [row["item_name"] for row in stall["ware_listings"]]
            for stall in square["stalls"]
        }

    def test_the_market_shows_a_new_ware_and_a_new_stall(self) -> None:
        """Regression for #5771. A coat put up for sale showed after the next restart."""
        self.assertEqual(self.wares(), {"The Bench": []})
        result = self.web(
            self.corwen,
            "market_list_ware",
            stall_id=self.keys["bench"],
            item_instance_id=self.keys["coat"],
            price=40,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.wares(), {"The Bench": ["Plain Coat"]})
        MarketStall.objects.create(square=MarketSquare.objects.get(), name="The Cookshop")
        WareListing.objects.all().delete()
        self.assertEqual(self.wares(), {"The Bench": [], "The Cookshop": []})
        for asked in self.questions(self.wares):
            self.assertNotRegex(asked, 'FROM "arxii_(marketstall|warelisting|stocklisting)"')

    def test_an_organization_shows_its_ranks_and_its_oath(self) -> None:
        """Regression for #5771. A released liege stayed on the page until a restart."""
        url = f"/api/societies/organizations/{self.keys['house']}/"

        def shown() -> tuple[bool, str]:
            page = self.page(url, self.reader)
            return "Marshal" in [row["name"] for row in page["ranks"]], page["house"]["liege_name"]

        house = Organization.objects.get(pk=self.keys["house"])
        self.assertEqual(shown(), (False, ""))
        rank = OrganizationRank.objects.create(organization=house, name="Marshal", tier=6)
        swear_fealty(vassal=house, liege=Organization.objects.get(pk=self.keys["crown"]))
        self.assertEqual(shown(), (True, "The Crown"))
        for asked in self.questions(shown):
            self.assertNotRegex(asked, 'FROM "arxii_(organizationrank|fealtyedge)"')
        rank.delete()
        release_fealty(FealtyEdge.objects.get())
        self.assertEqual(shown(), (False, ""))

    def test_a_sheet_leaves_out_ended_vows_and_bonds(self) -> None:
        """Regression for #5771. When another request saved such a row while the sheet was
        read, an ended vow and an ended bond were shown as current ones."""
        sheet, other = self.ysmay.sheet_data, self.corwen.sheet_data
        for name, ended in (("The Vigil", None), ("The Old Watch", timezone.now())):
            covenant = CharacterCovenantRoleFactory(
                character_sheet=sheet, covenant__name=name, left_at=ended
            ).covenant
            for mentor, sidekick in ((other, sheet), (sheet, other)):
                MentorBondFactory(
                    covenant=covenant,
                    mentor_sheet=mentor,
                    sidekick_sheet=sidekick,
                    dissolved_at=ended,
                )

        def write_after(execute: Any, sql: str, *args: Any) -> Any:
            answer = execute(sql, *args)
            read.update(part for part in lists if part in sql)
            if read == lists and not written:
                written.append(True)
                for model in (CharacterCovenantRole, MentorBond):
                    for row in model.objects.all():
                        row.save()
            return answer

        lists = {
            'FROM "arxii_charactercovenantrole"',
            '"arxii_mentorbond"."mentor_sheet_id" IN',
            '"arxii_mentorbond"."sidekick_sheet_id" IN',
        }
        read: set[str] = set()
        written: list[bool] = []
        with connection.execute_wrapper(write_after):
            page = self.page(self.sheet_url, self.reader)
        self.assertTrue(written)
        self.assertEqual([row["covenant"] for row in page["covenants"]], ["The Vigil"])
        self.assertEqual(
            [(row["role"], row["covenant"]) for row in page["mentors"]],
            [("Mentor", "The Vigil"), ("Student", "The Vigil")],
        )

    def test_a_bond_that_the_game_ends_leaves_the_sheet(self) -> None:
        """Regression for #5771. The sheet that was read before the bond ended kept it."""
        bond = MentorBondFactory(
            mentor_sheet=self.corwen.sheet_data, sidekick_sheet=self.ysmay.sheet_data
        )

        def mentors() -> list[str]:
            return [row["role"] for row in self.page(self.sheet_url, self.reader)["mentors"]]

        self.assertEqual(mentors(), ["Mentor"])
        dissolve_mentor_bond(bond)
        self.assertEqual(mentors(), [])

    def test_the_gm_browse_names_who_plays_a_character_now(self) -> None:
        """Regression for #5771. After a GM opened it once, a character that changed hands had
        no current player for the rest of the process."""
        gm = AccountFactory()
        GMProfileFactory(account=gm)
        browse, url = self.api(gm), "/api/gm/looking-for-table/"
        entry = self.ysmay.sheet_data.roster_entry
        first = entry.current_tenure
        set_looking_for_table(first.player_data, looking=True)
        self.assertEqual(len(self.page(url, browse)), 1)

        first.end_date = timezone.now()
        first.save()
        second = RosterTenureFactory(roster_entry=entry, end_date=None, player_number=2)
        self.assertEqual(entry.current_tenure, second)
        set_looking_for_table(second.player_data, looking=True)
        (row,) = self.page(url, browse)
        self.assertEqual(row["player_display"], second.player_data.display_name)
