"""Journeys: staff reword a card from the character creation page (#5654).

Positive Reinforcement gives +1 on the lever the code calls ``tagged_development`` /
``like``. On 2026-12-22 the owner read its line on production's personality page as "+1
development from a successful check about a like" and had nowhere to change the words.
The card editor saves four texts through the API: the card's name and description, and
for each effect the words on its line and its hover text.

Odile is a player building a character; the warden is staff. Odile reads the card through
the personality page's offers and through the Review stage's sheet (the Bonuses band), the
two places a card's words reach a player.

The expected words are the ones the owner read and the ones each test types, never a
value read back from the code under test.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import tag
from rest_framework import status

from integration_tests.harness import JourneyCase
from world.character_creation.constants import OfferArrival, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import Distinction, DistinctionTextVersion
from world.mechanics.constants import (
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget, ModifierTargetTextVersion
from world.traits.factories import StatTraitFactory

CARD_WORDS = "/api/distinctions/card-words/"
TARGET_WORDS = "/api/mechanics/target-words/"

#: What the owner read on production's card on 2026-12-22, after the "+1".
WORDS_IN_CODE = "development from a successful check about a like"
FIRST_WORDS = "development when a check about a like succeeds"
SECOND_WORDS = "development for winning at something you like"

HOVER = "Development points paid to the skill a successful check about a like used."
NEW_HOVER = "Extra development for the skill you rolled, when the roll was about a like."

CARD_NAME = "Positive Reinforcement"
CARD_TEXT = "You learn fastest from what you enjoy."
NEW_CARD_NAME = "Praise Junkie"
NEW_CARD_TEXT = "Nothing teaches you like being told you did well."


class CardWordsCase(FinalizationTestMixin, JourneyCase):
    """A player with a draft on the personality page, a staff account, and one card."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.room = self.make_room("The Mirror Gallery")
        self.player = self.make_player("Odile", room=self.room)
        self.account = self.account_of(self.player)
        self._setup_finalization_base(self, prefix="CardWords", height_min=700, height_max=800)
        self.staff = get_user_model().objects.create_user(
            username="warden", password="pw", is_staff=True, is_superuser=True
        )
        self.like_target = ModifierTargetFactory(
            name=TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
            category=ModifierCategoryFactory(name=TAGGED_DEVELOPMENT_CATEGORY_NAME),
            description=HOVER,
        )
        self.card = DistinctionFactory(
            name=CARD_NAME, description=CARD_TEXT, cost_per_rank=5, max_rank=1
        )
        DistinctionEffectFactory(distinction=self.card, target=self.like_target, value_per_rank=1)
        self.offer = DistinctionOfferFactory(
            distinction=self.card,
            chapter=OfferChapter.PERSONALITY,
            arrives_as=OfferArrival.CHOICE,
            sort_order=1,
        )
        self.draft = self._create_base_draft(first_name="Odile")
        self.card_url = f"{CARD_WORDS}{self.card.pk}/"
        self.target_url = f"{TARGET_WORDS}{self.like_target.pk}/"

    # What Odile reads.

    def page(self) -> dict:
        """The personality page's offers, as Odile's browser loads them."""
        response = self.api(self.account).get(
            f"/api/character-creation/drafts/{self.draft.pk}/offers/?chapter=personality"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def card_on_the_page(self) -> dict:
        (line,) = self.page()["offers"]
        return line

    def words_on_the_card(self) -> str:
        """The words of the card's one effect, after its number."""
        (effect,) = self.card_on_the_page()["effects"]
        return effect["label"]

    def hover_on_the_card(self) -> str:
        (term,) = self.page()["terms"]
        return term["definition"]

    def words_on_the_sheet(self) -> str:
        """The same bonus on the Review stage's sheet, once Odile holds the card."""
        self.draft.refresh_from_db()
        self.draft.draft_data["distinctions"] = [
            {"distinction_id": self.card.pk, "rank": 1, "cost": 5}
        ]
        self.draft.save()
        response = self.api(self.account).get(
            f"/api/character-creation/drafts/{self.draft.pk}/review/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        rows = [row for group in response.json()["bonuses"] for row in group["rows"]]
        (row,) = [row for row in rows if row["target"] == TAGGED_DEVELOPMENT_LIKE_TARGET_NAME]
        return row["label"]

    # What the warden does.

    def save_target(self, player_words: str, description: str = HOVER) -> None:
        response = self.api(self.staff).put(
            self.target_url,
            {"player_words": player_words, "description": description},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def save_card(self, name: str, description: str) -> None:
        response = self.api(self.staff).put(
            self.card_url, {"name": name, "description": description}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def kept(self, url: str, field: str) -> list[dict]:
        """The earlier versions of one text, newest first."""
        response = self.api(self.staff).get(f"{url}versions/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return [version for version in response.json() if version["field"] == field]

    def restore(self, url: str, version: dict) -> None:
        response = self.api(self.staff).post(
            f"{url}restore/", {"version": version["id"]}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)


class TheWordsOnAnEffectLine(CardWordsCase):
    def test_the_editor_opens_on_the_words_the_card_shows_now(self) -> None:
        self.assertEqual(self.words_on_the_card(), WORDS_IN_CODE)

        response = self.api(self.staff).get(self.card_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        body = response.json()
        self.assertEqual((body["name"], body["description"]), (CARD_NAME, CARD_TEXT))
        (effect,) = body["effects"]
        self.assertEqual(effect["id"], self.like_target.pk)
        self.assertEqual(
            (effect["player_words"], effect["default_words"]),
            ("", WORDS_IN_CODE),
        )
        self.assertEqual(
            (effect["hover_owner"], effect["hover_text"], effect["description"]),
            ("target", HOVER, HOVER),
        )

    def test_new_words_show_on_the_card_and_on_the_sheet(self) -> None:
        self.save_target(FIRST_WORDS)

        self.assertEqual(self.words_on_the_card(), FIRST_WORDS)
        self.assertEqual(self.words_on_the_sheet(), FIRST_WORDS)
        # The box was blank before, so there was no text of staff's to keep.
        self.assertEqual(self.kept(self.target_url, "player_words"), [])

    def test_replaced_words_are_kept_and_can_be_put_back(self) -> None:
        self.save_target(FIRST_WORDS)
        self.save_target(SECOND_WORDS)
        self.assertEqual(self.words_on_the_card(), SECOND_WORDS)

        (version,) = self.kept(self.target_url, "player_words")
        self.assertEqual((version["text"], version["saved_by"]), (FIRST_WORDS, "warden"))

        self.restore(self.target_url, version)
        self.assertEqual(self.words_on_the_card(), FIRST_WORDS)
        # Putting the first words back replaced the second, so those are kept in turn.
        self.assertEqual(
            [kept["text"] for kept in self.kept(self.target_url, "player_words")],
            [SECOND_WORDS, FIRST_WORDS],
        )

    def test_words_saved_with_no_hover_text_leave_the_hover_text(self) -> None:
        response = self.api(self.staff).put(
            self.target_url, {"player_words": FIRST_WORDS}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        self.assertEqual(self.words_on_the_card(), FIRST_WORDS)
        self.assertEqual(self.hover_on_the_card(), HOVER)
        self.assertEqual(self.kept(self.target_url, "description"), [])

    def test_an_emptied_box_reads_as_the_words_in_code_again(self) -> None:
        self.save_target(FIRST_WORDS)
        self.save_target("")

        self.assertEqual(self.words_on_the_card(), WORDS_IN_CODE)
        self.assertEqual(self.words_on_the_sheet(), WORDS_IN_CODE)
        self.assertEqual(
            [kept["text"] for kept in self.kept(self.target_url, "player_words")], [FIRST_WORDS]
        )

    def test_a_new_hover_text_shows_on_the_card_and_the_old_one_is_kept(self) -> None:
        self.assertEqual(self.hover_on_the_card(), HOVER)

        self.save_target("", NEW_HOVER)

        self.assertEqual(self.hover_on_the_card(), NEW_HOVER)
        (version,) = self.kept(self.target_url, "description")
        self.assertEqual((version["text"], version["saved_by"]), (HOVER, "warden"))
        self.restore(self.target_url, version)
        self.assertEqual(self.hover_on_the_card(), HOVER)

    def test_a_save_changes_words_only(self) -> None:
        """The body names a setting as well. The words are saved; the setting is not."""
        response = self.api(self.staff).put(
            self.target_url,
            {
                "player_words": FIRST_WORDS,
                "description": HOVER,
                "name": "renamed_by_the_page",
                "is_active": False,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        target = ModifierTarget.objects.get(pk=self.like_target.pk)
        self.assertEqual(
            (target.name, target.is_active, target.player_words),
            (TAGGED_DEVELOPMENT_LIKE_TARGET_NAME, True, FIRST_WORDS),
        )

    def test_an_effect_on_a_statistic_names_the_trait_that_owns_its_hover_text(self) -> None:
        """A statistic's hover text is the statistic's own description (ruled 2026-10-19),
        so the editor is told whose it is, and the target's own description is not it."""
        grit = StatTraitFactory(name="cw_grit", description="Raw physical power.")
        target = ModifierTargetFactory(
            name="cw_grit",
            category=ModifierCategoryFactory(name="stat"),
            target_trait=grit,
            description="",
        )
        DistinctionEffectFactory(distinction=self.card, target=target, value_per_rank=10)

        body = self.api(self.staff).get(self.card_url).json()

        by_name = {effect["name"]: effect for effect in body["effects"]}
        self.assertEqual(
            [effect["name"] for effect in body["effects"]],
            [TAGGED_DEVELOPMENT_LIKE_TARGET_NAME, "cw_grit"],
        )
        stat = by_name["cw_grit"]
        self.assertEqual(
            (stat["hover_owner"], stat["hover_owner_name"], stat["hover_text"]),
            ("trait", "cw_grit", "Raw physical power."),
        )
        self.assertEqual((stat["default_words"], stat["description"]), ("cw grit", ""))


class TheCardsNameAndDescription(CardWordsCase):
    def takes_the_card(self) -> None:
        """Odile picks the card on the personality page."""
        response = self.api(self.account).put(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/sync/",
            {"distinctions": [{"id": self.card.pk, "rank": 1, "offer_id": self.offer.pk}]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def name_among_her_picks(self) -> str:
        """The card's name in the list of picks the Review stage prints."""
        response = self.api(self.account).get(
            f"/api/distinctions/drafts/{self.draft.pk}/distinctions/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        (pick,) = response.json()
        return pick["distinction_name"]

    def name_in_her_points(self) -> str:
        """The card's name on its line of the creation points she has spent."""
        response = self.api(self.account).get(
            f"/api/character-creation/drafts/{self.draft.pk}/cg-points/"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        (line,) = [
            line for line in response.json()["breakdown"] if line["category"] == "distinction"
        ]
        return line["item"]

    @tag("regression")
    def test_a_card_she_already_holds_reads_its_new_name(self) -> None:
        """Regression for #5654. A pick stores a copy of the card's name in the draft.

        The list of picks and the points line printed that copy, so a card renamed after
        she took it kept its old name on her Review stage.
        """
        self.takes_the_card()
        self.assertEqual((self.name_among_her_picks(), self.name_in_her_points()), (CARD_NAME,) * 2)

        self.save_card(NEW_CARD_NAME, CARD_TEXT)

        self.assertEqual(
            (self.name_among_her_picks(), self.name_in_her_points()),
            (NEW_CARD_NAME, NEW_CARD_NAME),
        )

    def test_a_new_name_and_description_show_on_the_card(self) -> None:
        self.save_card(NEW_CARD_NAME, NEW_CARD_TEXT)

        card = self.card_on_the_page()
        self.assertEqual(
            (card["name"], card["distinction_name"], card["distinction_description"]),
            (NEW_CARD_NAME, NEW_CARD_NAME, NEW_CARD_TEXT),
        )

    def test_the_replaced_name_and_description_are_kept_and_can_be_put_back(self) -> None:
        self.save_card(NEW_CARD_NAME, NEW_CARD_TEXT)

        (name,) = self.kept(self.card_url, "name")
        (description,) = self.kept(self.card_url, "description")
        self.assertEqual((name["text"], name["saved_by"]), (CARD_NAME, "warden"))
        self.assertEqual(description["text"], CARD_TEXT)

        self.restore(self.card_url, name)
        card = self.card_on_the_page()
        # The name is back; the description was not asked for and stays as rewritten.
        self.assertEqual(
            (card["name"], card["distinction_description"]), (CARD_NAME, NEW_CARD_TEXT)
        )

    def test_a_card_cannot_be_saved_with_no_name(self) -> None:
        response = self.api(self.staff).put(
            self.card_url, {"name": "   ", "description": NEW_CARD_TEXT}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        card = self.card_on_the_page()
        self.assertEqual((card["name"], card["distinction_description"]), (CARD_NAME, CARD_TEXT))

    def test_a_save_changes_words_only(self) -> None:
        """The body names the slug and the price as well. Neither is changed."""
        slug = Distinction.objects.get(pk=self.card.pk).slug
        response = self.api(self.staff).put(
            self.card_url,
            {
                "name": NEW_CARD_NAME,
                "description": NEW_CARD_TEXT,
                "slug": "renamed-by-the-page",
                "cost_per_rank": 0,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        card = Distinction.objects.get(pk=self.card.pk)
        self.assertEqual((card.slug, card.cost_per_rank, card.name), (slug, 5, NEW_CARD_NAME))

    def test_a_rename_by_any_other_writer_keeps_the_old_name_too(self) -> None:
        """The admin page, the Distinction Builder and a shell save the row itself. The old
        name is kept there as well, with no account beside it."""
        card = Distinction.objects.get(pk=self.card.pk)
        card.name = NEW_CARD_NAME
        card.save()

        (version,) = self.kept(self.card_url, "name")
        self.assertEqual((version["text"], version["saved_by"]), (CARD_NAME, ""))


def editor_routes() -> list[tuple[str, str]]:
    """Every (method, url) of the card editor's two route sets, found by walking the routers.

    A route added to either viewset later appears here by itself, so a way to save that
    forgets the staff gate fails ``OnlyStaffTouchTheEditor`` without anyone listing it.
    """
    from world.distinctions.urls import router as distinctions_router
    from world.mechanics.urls import router as mechanics_router

    found: list[tuple[str, str]] = []
    for router, wanted, base in (
        (distinctions_router, "card-words", CARD_WORDS),
        (mechanics_router, "target-words", TARGET_WORDS),
    ):
        for prefix, viewset, basename in router.registry:
            if prefix != wanted:
                continue
            for route in router.get_routes(viewset):
                detail = "{lookup}" in route.url
                action = route.name.format(basename=basename).removeprefix(f"{basename}-")
                tail = "" if action in {"detail", "list"} else f"{action}/"
                url = f"{base}{{pk}}/{tail}" if detail else f"{base}{tail}"
                found.extend(
                    (method, url) for method in router.get_method_map(viewset, route.mapping)
                )
    return found


class OnlyStaffTouchTheEditor(CardWordsCase):
    """Owner ruling 2026-11-29: editing from the web stays staff-only, and nothing deletes."""

    REFUSED = frozenset({status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN})
    BODY = {
        "name": "Defaced",
        "description": "Defaced.",
        "player_words": "defaced",
        "version": 1,
    }

    def setUp(self) -> None:
        super().setUp()
        # One kept version of each row, so a restore route has something to put back.
        self.save_target(FIRST_WORDS)
        self.save_target(SECOND_WORDS)
        self.save_card(NEW_CARD_NAME, NEW_CARD_TEXT)

    def url_for(self, url: str) -> str:
        pk = self.card.pk if url.startswith(CARD_WORDS) else self.like_target.pk
        return url.format(pk=pk)

    def snapshot(self) -> tuple[object, ...]:
        return (
            list(Distinction.objects.order_by("pk").values_list("pk", "name", "description")),
            list(
                ModifierTarget.objects.order_by("pk").values_list(
                    "pk", "name", "player_words", "description"
                )
            ),
            DistinctionTextVersion.objects.count(),
            ModifierTargetTextVersion.objects.count(),
        )

    def test_the_routers_have_routes_to_walk(self) -> None:
        self.assertLessEqual(
            {
                ("get", f"{CARD_WORDS}{{pk}}/"),
                ("put", f"{CARD_WORDS}{{pk}}/"),
                ("get", f"{CARD_WORDS}{{pk}}/versions/"),
                ("post", f"{CARD_WORDS}{{pk}}/restore/"),
                ("get", f"{TARGET_WORDS}{{pk}}/"),
                ("put", f"{TARGET_WORDS}{{pk}}/"),
                ("get", f"{TARGET_WORDS}{{pk}}/versions/"),
                ("post", f"{TARGET_WORDS}{{pk}}/restore/"),
            },
            set(editor_routes()),
        )

    def test_a_player_and_a_signed_out_visitor_can_read_and_save_nothing(self) -> None:
        before = self.snapshot()
        for who, account in (("player", self.account), ("signed out", None)):
            client = self.api(account)
            for method, url in editor_routes():
                with self.subTest(who=who, method=method, url=url):
                    response = getattr(client, method)(self.url_for(url), self.BODY, format="json")
                    self.assertIn(response.status_code, self.REFUSED, response.content)
        self.assertEqual(self.snapshot(), before)

    def test_no_route_accepts_a_delete_or_a_create_from_staff(self) -> None:
        before = self.snapshot()
        staff = self.api(self.staff)
        for url in sorted({url for _method, url in editor_routes()}):
            with self.subTest(url=url):
                response = staff.delete(self.url_for(url))
                self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        for base in (CARD_WORDS, TARGET_WORDS):
            with self.subTest(create=base):
                response = staff.post(base, self.BODY, format="json")
                self.assertIn(
                    response.status_code,
                    {status.HTTP_404_NOT_FOUND, status.HTTP_405_METHOD_NOT_ALLOWED},
                )
        self.assertEqual(self.snapshot(), before)

    def test_a_version_of_another_row_is_not_put_back(self) -> None:
        other = DistinctionFactory(name="Stormborn", description="Born in a storm.")
        self.api(self.staff).put(
            f"{CARD_WORDS}{other.pk}/",
            {"name": "Tempest-Touched", "description": "Born in a storm."},
            format="json",
        )
        (version,) = self.kept(f"{CARD_WORDS}{other.pk}/", "name")
        before = self.snapshot()

        response = self.api(self.staff).post(
            f"{self.card_url}restore/", {"version": version["id"]}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(self.snapshot(), before)
