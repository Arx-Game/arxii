"""Journeys for #5771: a list read a moment ago shows what was written since.

The game keeps one shared copy of each row for the life of the process, and a list read
once used to stay on that copy: every later page answered with the first list until the
server restarted. Each case here reads a page, writes a row through the game's own code or
the admin site, and reads the page again in the same process.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase, untouched_fields
from integration_tests.test_gatherings_coffers_and_wares_journeys import give_coppers, wearable
from world.areas.factories import AreaFactory
from world.areas.services import get_room_profile
from world.buildings.factories import BuildingFactory
from world.buildings.models import PolishCategory, ProjectTemplate
from world.buildings.polish_services import apply_project_completion, apply_room_polish_delta
from world.ceremonies.factories import CeremonyFactory
from world.ceremonies.services import record_speech
from world.character_creation.factories import OriginTemplateFactory
from world.combat.models import CombatRoundAction
from world.combat.services.rounds.resolution import resolve_round
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.inspection import (
    condition_template_prefetches,
    inspect_condition_template,
)
from world.conditions.models import ConditionInstance, ConditionStageOnEntry, ConditionTemplate
from world.covenants.factories import CovenantFactory
from world.estates.factories import WillFactory
from world.events.factories import EventFactory
from world.events.services import set_room_description_overlay
from world.gm.factories import GMProfileFactory
from world.gm.services import set_looking_for_table
from world.items.factories import (
    ItemInstanceFactory,
    ItemSubstanceFactory,
    ItemTemplateFactory,
    OutfitFactory,
    OutfitSlotFactory,
)
from world.items.market.models import MarketSquare, MarketStall, WareListing
from world.items.market.services import list_ware
from world.items.models import ItemInstance
from world.justice.factories import AreaLawFactory, CrimeKindFactory
from world.justice.services import accrue_heat
from world.locations.constants import LocationParentType
from world.locations.factories import LocationTenancyFactory
from world.magic.factories import (
    RitualSessionFactory,
    RitualSessionParticipantFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.services.technique_effects import invalidate_technique_payload_caches
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    CharacterModifierFactory,
    PropertyFactory,
)
from world.mechanics.models import ChallengeInstance, ChallengeTemplateProperty
from world.mechanics.services import get_available_actions
from world.mechanics.types import CapabilitySource
from world.missions.constants import NodeLocationMode
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteCandidateFactory,
    MissionOptionRouteFactory,
    MissionOptionRouteRewardFactory,
)
from world.missions.models import (
    MissionOption,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionOptionRouteReward,
    MissionTemplate,
)
from world.missions.services.run import staff_assign_mission
from world.relationships.constants import LabelAwareness
from world.relationships.factories import RelationshipConditionFactory, RelationshipTypeFactory
from world.relationships.models import RelationshipLabel
from world.relationships.services import (
    add_relationship_condition,
    clear_very_attracted,
    get_or_create_side,
    relationship_gated_contributions,
)
from world.roster.factories import RosterTenureFactory
from world.scenes.models import Persona
from world.scenes.rail_services import _serialize_stakes
from world.seeds.social_relationships import VERY_ATTRACTED_CONDITION_NAME
from world.societies.factories import (
    LegendEntryFactory,
    LegendHonorFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)
from world.societies.houses.constants import CrisisOrigin, CrisisResolution, TitleTier
from world.societies.houses.crisis_services import (
    open_crisis,
    resolve_crisis,
)
from world.societies.houses.factories import HoldingKindFactory, HouseTemplateFactory
from world.societies.houses.models import (
    Domain,
    DomainCrisisType,
    DomainCrisisTypeOption,
    FealtyEdge,
    HouseCharterOption,
    HouseCharterQuestion,
    HouseFeature,
    Title,
)
from world.societies.houses.services import add_holding, release_fealty, swear_fealty
from world.societies.models import Organization, OrganizationRank, OrgAppeal, Vacancy
from world.stories.constants import StakeResolutionColumn, StakeRewardSink
from world.stories.factories import (
    StakeOutcomeFactory,
    StakeResolutionFactory,
    StakeRewardLineFactory,
    StoryFactory,
)
from world.stories.serializers import stakes_summary_for_beat
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.travel.factories import TravelHubFactory, TravelMethodFactory, TravelRouteFactory
from world.travel.models import VoyageInvite
from world.travel.services import (
    abandon_voyage,
    depart_voyage,
    invite_to_voyage,
    respond_to_voyage_invite,
    start_voyage,
)
from world.worship.factories import WorshippedBeingFactory

if TYPE_CHECKING:
    from rest_framework.test import APIClient

REGRESSION = "regression"


class FreshListCase(AdminJourneyCase):
    """Reads a page twice around a write, with staff signed in to both the API and the admin."""

    keys: dict[str, int]

    def setUp(self) -> None:
        super().setUp()
        self.staff = self.api(AccountFactory(is_staff=True, is_superuser=True))

    def read(self, url: str, client: APIClient | None = None) -> Any:
        """The page at ``url``: its rows when it is a list."""
        response = (client or self.staff).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        page = response.json()
        return page["results"] if isinstance(page, dict) and "results" in page else page

    def questions(self, url: str, client: APIClient | None = None) -> int:
        """How many times reading ``url`` asks the database."""
        with CaptureQueriesContext(connection) as asked:
            self.read(url, client)
        return len(asked)

    def assertShows(self, name: str, shown: object, expected: object) -> None:  # noqa: N802
        """The list called ``name`` shows what is expected. A stale one is reported by name and
        the case goes on, so one run says it for every list a page carries."""
        with self.subTest(list=name):
            self.assertEqual(shown, expected)

    def save_admin(self, url: str, **changes: object) -> None:
        """Post an admin form as staff would, with ``changes`` typed into it."""
        data = self.change_post(url) | {name: str(value) for name, value in changes.items()}
        response = self.client.post(url, data)
        if response.status_code != 302:
            shown = response.context
            errors = response.content[:500]
            if shown and "adminform" in shown:
                forms = [shown["adminform"].form]
                for inline in shown["inline_admin_formsets"]:
                    forms += [inline.formset, *inline.formset.forms]
                errors = [form.errors for form in forms if form.errors]
            self.fail(f"The admin refused the form: {errors}")

    def add_inline(self, url: str, prefix: str, **fields: object) -> None:
        """Press "Add another" on an inline table of an admin page, fill the row in, save."""
        page = self.client.get(url)
        (formset,) = [
            inline.formset
            for inline in page.context["inline_admin_formsets"]
            if inline.formset.prefix == prefix
        ]
        row = formset.total_form_count()
        blank = untouched_fields(formset.empty_form)
        self.save_admin(
            url,
            **(
                {name.replace("__prefix__", str(row)): value for name, value in blank.items()}
                | {f"{prefix}-{row}-{name}": value for name, value in fields.items()}
                | {f"{prefix}-TOTAL_FORMS": row + 1}
            ),
        )

    @staticmethod
    def admin_page(model: str, pk: int | None = None) -> str:
        if pk is None:
            return reverse(f"admin:arxii_{model}_add")
        return reverse(f"admin:arxii_{model}_change", args=[pk])


@tag(REGRESSION)
class TheMarketPageStaysFresh(FreshListCase):
    """Corwen keeps a bench in Lantern Square and Linnet browses the Market page."""

    URL = "/api/items/market-squares/"

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("Lantern Square")
        profile = get_room_profile(room)
        profile.area = AreaFactory(level=20)
        profile.save()
        corwen = cls.make_player("Corwen", room=room)
        linnet = cls.make_player("Linnet", room=room)
        square = MarketSquare.objects.create(name="Lantern Square", area=profile.area)
        bench = MarketStall.objects.create(
            square=square, name="Corwen's Bench", owner_persona=corwen.sheet_data.primary_persona
        )
        cookshop = MarketStall.objects.create(square=square, name="The Cookshop")
        coat = wearable(corwen, "Plain Coat")
        coat.crafter_character_sheet = corwen.sheet_data
        coat.save(update_fields=["crafter_character_sheet"])
        give_coppers(linnet, 100)
        cls.keys = {
            "corwen": corwen.pk,
            "linnet": linnet.pk,
            "square": square.pk,
            "bench": bench.pk,
            "cookshop": cookshop.pk,
            "coat": coat.pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.corwen = ObjectDB.objects.get(pk=self.keys["corwen"])
        self.linnet = self.api(self.account_of(ObjectDB.objects.get(pk=self.keys["linnet"])))

    def stalls(self) -> dict[str, tuple[list[str], list[str]]]:
        """What Linnet's Market page shows: each stall's stock and its unfinished wares."""
        (square,) = self.read(self.URL, self.linnet)
        return {
            stall["name"]: (
                [row["template_name"] for row in stall["stock_listings"]],
                [row["item_name"] for row in stall["ware_listings"]],
            )
            for stall in square["stalls"]
        }

    def list_the_coat(self) -> None:
        result = self.web(
            self.corwen,
            "market_list_ware",
            stall_id=self.keys["bench"],
            item_instance_id=self.keys["coat"],
            price=40,
        )
        self.assertTrue(result.detail.success, result.detail.message)

    def test_a_coat_listed_after_the_page_was_read_is_shown_and_leaves_when_sold(self) -> None:
        """Regression for #5771. A piece listed after anybody had read the page never showed."""
        self.assertEqual(self.stalls()["Corwen's Bench"], ([], []))
        self.list_the_coat()
        self.assertEqual(self.stalls()["Corwen's Bench"], ([], ["Plain Coat"]))

        listing = WareListing.objects.get(item_instance_id=self.keys["coat"])
        buyer = ObjectDB.objects.get(pk=self.keys["linnet"])
        result = self.web(buyer, "market_buy_ware", listing_id=listing.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.stalls()["Corwen's Bench"], ([], []))

    def test_stock_that_staff_add_price_and_remove_is_shown_as_it_is(self) -> None:
        """Regression for #5771. Stock and stalls added in the admin showed after a restart."""
        self.assertEqual(self.stalls()["The Cookshop"], ([], []))
        pie = ItemTemplateFactory(name="Hot Pie")
        page = self.admin_page("marketstall", self.keys["cookshop"])
        self.add_inline(page, "stock_listings", template=pie.pk, price=30, is_active="on")
        self.assertShows("stock", self.stalls()["The Cookshop"], (["Hot Pie"], []))

        self.save_admin(page, **{"stock_listings-0-DELETE": "on"})
        self.assertEqual(self.stalls()["The Cookshop"], ([], []))

        self.add_inline(
            self.admin_page("marketsquare", self.keys["square"]),
            "stalls",
            name="The Ironmonger",
            stall_kind="square",
            cut_percent=0,
        )
        self.assertShows("stalls", "The Ironmonger" in self.stalls(), True)

    def test_a_new_stall_comes_with_its_people(self) -> None:
        """Regression for #5771. A stall added in the admin was missing, and with it the name
        of its owner, what its shopkeeper keeps back and who sells there."""
        corwen = face(self.corwen)
        maude = face(self.make_player("Maude", room=self.corwen.location))
        self.assertNotIn("The Ironmonger", self.stalls())
        page = self.admin_page("marketsquare", self.keys["square"])
        for name, person in (
            ("The Tannery", {"owner_persona": corwen.pk}),
            ("The Ironmonger", {"shopkeeper_persona": maude.pk}),
        ):
            self.add_inline(page, "stalls", name=name, stall_kind="square", cut_percent=0, **person)
        ironmonger = MarketStall.objects.get(name="The Ironmonger")
        for name, regard in (("Iron Nails", None), ("Rare Blade", 500)):
            ironmonger.stock_listings.create(
                template=ItemTemplateFactory(name=name), price=5, min_regard=regard
            )
        coat = ItemInstance.objects.get(pk=self.keys["coat"])
        tannery = MarketStall.objects.get(name="The Tannery")
        list_ware(seller=corwen, stall=tannery, item_instance=coat, price=40)

        (square,) = self.read(self.URL, self.linnet)
        shown = {row["name"]: row for row in square["stalls"]}
        owned, kept = (shown.get(stall.name, {}) for stall in (tannery, ironmonger))
        self.assertShows("owner of the stall", owned.get("owner_name"), "Corwen")
        sellers = [row["seller_name"] for row in owned.get("ware_listings", [])]
        self.assertShows("seller of the piece", sellers, ["Corwen"])
        # Maude has no regard for Linnet, so the blade kept for her friends is not offered.
        stock = [row["template_name"] for row in kept.get("stock_listings", [])]
        self.assertShows("what the shopkeeper offers", stock, ["Iron Nails"])

    def test_the_telnet_market_lists_what_the_page_lists(self) -> None:
        """Regression for #5771. The page's old list of stalls was read by telnet too."""
        self.stalls()
        MarketStall.objects.create(
            square_id=self.keys["square"], name="The Ironmonger"
        ).stock_listings.create(template=ItemTemplateFactory(name="Iron Nails"), price=5)
        self.list_the_coat()
        told = self.telnet(self.corwen, "market")
        for shown in ("The Ironmonger", "Iron Nails", "Plain Coat"):
            self.assertIn(shown, told)
        self.assertEqual(self.stalls()["The Ironmonger"], (["Iron Nails"], []))

    def test_a_listing_that_is_rolled_back_is_not_shown(self) -> None:
        """Regression for #5771. A list read inside a write that fails must not be kept."""
        from django.db import transaction

        self.assertEqual(self.stalls()["Corwen's Bench"], ([], []))
        with transaction.atomic():
            bench = MarketStall.objects.get(pk=self.keys["bench"])
            coat = ItemInstance.objects.get(pk=self.keys["coat"])
            list_ware(seller=bench.owner_persona, stall=bench, item_instance=coat, price=40)
            self.assertEqual(self.stalls()["Corwen's Bench"], ([], ["Plain Coat"]))
            transaction.set_rollback(True)
        self.assertEqual(self.stalls()["Corwen's Bench"], ([], []))

    def test_a_second_look_asks_the_database_no_more(self) -> None:
        """Regression for #5771. Fresh lists must not cost the page new questions: a second
        look asks for the visitor and the squares, and never for a stall or a listing."""
        self.list_the_coat()
        self.questions(self.URL, self.linnet)
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(self.stalls()["Corwen's Bench"], ([], ["Plain Coat"]))
        tables = " ".join(query["sql"] for query in asked)
        for table in ("marketstall", "stocklisting", "warelisting", "iteminstance"):
            self.assertNotIn(f'FROM "arxii_{table}"', tables)


@tag(REGRESSION)
class TheOrganizationPageStaysFresh(FreshListCase):
    """House Varnholt: Ysmay is of the house and reads its page; staff and play change it."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.roster.factories import FamilyFactory

        super().setUpTestData()
        ysmay = cls.make_player("Ysmay", room=cls.make_room("The Hall"))
        house = OrganizationFactory(name="House Varnholt", family=FamilyFactory(name="Varnholt"))
        OrganizationMembershipFactory(
            organization=house, persona=ysmay.sheet_data.primary_persona, rank=1
        )
        domain = Domain.objects.create(area=AreaFactory(), name="Varnmoor", owner_org=house)
        crisis_type = DomainCrisisType.objects.create(name="Protests")
        DomainCrisisTypeOption.objects.create(crisis_type=crisis_type, kind="pay", cost_coppers=9)
        cls.keys = {
            "ysmay": ysmay.pk,
            "house": house.pk,
            "domain": domain.pk,
            "crisis_type": crisis_type.pk,
            "crown": OrganizationFactory(name="The Crown").pk,
            "bannerman": OrganizationFactory(name="House Pell").pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = f"/api/societies/organizations/{self.keys['house']}/"
        self.ysmay = self.api(self.account_of(ObjectDB.objects.get(pk=self.keys["ysmay"])))

    def page(self) -> dict[str, Any]:
        return self.read(self.url, self.ysmay)

    def house(self, key: str) -> Any:
        return self.page()["house"][key]

    def org(self, key: str) -> Organization:
        return Organization.objects.get(pk=self.keys[key])

    def ysmay_face(self) -> Persona:
        return face(ObjectDB.objects.get(pk=self.keys["ysmay"]))

    def test_a_crisis_choice_not_saved_yet_does_not_break_the_page(self) -> None:
        """Regression for #5771. A page that joined the choice put the stored blank over one
        already made in memory, and failed until a restart."""
        crisis_type = DomainCrisisType.objects.get(pk=self.keys["crisis_type"])
        crisis = open_crisis(
            org=self.org("house"), origin=CrisisOrigin.STAFF, crisis_type=crisis_type
        )
        crisis.chosen_option = crisis_type.options.get()
        self.assertEqual([card["chosen_kind"] for card in self.house("open_crises")], ["pay"])

    def test_a_rank_and_an_opening_added_by_staff_are_shown(self) -> None:
        """Regression for #5771. A new rank or opening was missing until a restart."""
        ranks = [row["name"] for row in self.page()["ranks"]]
        self.assertNotIn("Marshal", ranks)
        self.assertEqual(self.house("vacancies"), [])
        admin_page = self.admin_page("organization", self.keys["house"])
        self.add_inline(admin_page, "ranks", name="Marshal", tier=6)
        shown = [row["name"] for row in self.page()["ranks"]]
        self.assertShows("ranks", shown, [*ranks, "Marshal"])

        self.add_inline(admin_page, "vacancies", name="Third daughter", is_active="on")
        shown = [row["name"] for row in self.house("vacancies")]
        self.assertShows("vacancies", shown, ["Third daughter"])

        marshal = OrganizationRank.objects.get(name="Marshal")
        self.client.post(
            reverse("admin:arxii_organizationrank_delete", args=[marshal.pk]), {"post": "yes"}
        )
        self.assertEqual([row["name"] for row in self.page()["ranks"]], ranks)
        # Taken by a new character: the last place goes, and the opening with it.
        Vacancy.objects.filter(name="Third daughter").delete()
        self.assertEqual(self.house("vacancies"), [])

    def test_a_title_and_lands_that_change_hands_are_shown(self) -> None:
        """Regression for #5771. A new title, domain or holding was missing until a restart."""
        from world.realms.models import Realm
        from world.roster.factories import KinspersonFactory

        self.assertEqual(self.house("titles"), [])
        self.assertEqual([row["name"] for row in self.house("domains")], ["Varnmoor"])
        self.save_admin(
            self.admin_page("title"),
            name="Baron of Varnmoor",
            tier=TitleTier.BARONY,
            realm=Realm.objects.create(name="Arx").pk,
            house=self.keys["house"],
            holder=KinspersonFactory(name="Aldith").pk,
        )
        shown = [row["name"] for row in self.house("titles")]
        self.assertShows("titles", shown, ["Baron of Varnmoor"])
        named = ["Aldith" in row["holder_name"] for row in self.house("titles")]
        self.assertShows("holder of the title", named, [True])

        add_holding(
            domain=Domain.objects.get(pk=self.keys["domain"]),
            kind=HoldingKindFactory(name="Mill"),
            name="The Old Mill",
            unsited=True,
        )
        shown = self.house("domains")[0]["holding_names"]
        self.assertShows("holdings", shown, ["The Old Mill"])

        # Another house takes both; the page of the first one loses them.
        title = Title.objects.get()
        title.house = self.org("bannerman")
        title.save()
        self.save_admin(
            self.admin_page("domain", self.keys["domain"]), owner_org=self.keys["bannerman"]
        )
        self.assertShows("titles that left", self.house("titles"), [])
        self.assertShows("domains that left", self.house("domains"), [])

    def test_a_crisis_shows_when_it_opens_and_goes_when_it_ends(self) -> None:
        """Regression for #5771. A crisis card was missing, or a settled one stayed."""
        self.assertEqual(self.house("open_crises"), [])
        crisis_type = DomainCrisisType.objects.get(pk=self.keys["crisis_type"])
        on_land = open_crisis(
            Domain.objects.get(pk=self.keys["domain"]),
            origin=CrisisOrigin.STAFF,
            crisis_type=crisis_type,
        )
        on_house = open_crisis(
            org=self.org("house"), origin=CrisisOrigin.STAFF, crisis_type=crisis_type
        )
        cards = self.house("open_crises")
        shown = {card["id"] for card in cards}
        self.assertShows("crises on the land", on_land.pk in shown, True)
        self.assertShows("crises on the house", on_house.pk in shown, True)
        self.assertShows("ways out", [len(card["options"]) for card in cards], [1, 1])
        for crisis in (on_land, on_house):
            crisis.chosen_option = crisis_type.options.get()
            crisis.save()
        shown = [card["chosen_kind"] for card in self.house("open_crises")]
        self.assertShows("the way out that was chosen", shown, ["pay", "pay"])

        self.add_inline(
            self.admin_page("domaincrisistype", self.keys["crisis_type"]),
            "options",
            kind="wait",
            cost_coppers=0,
            self_resolve_pct=10,
            worsen_pct=10,
        )
        shown = [len(card["options"]) for card in self.house("open_crises")]
        self.assertShows("ways out after one was added", shown, [2, 2])

        resolve_crisis(on_land, resolution=CrisisResolution.PAID)
        self.assertEqual([card["id"] for card in self.house("open_crises")], [on_house.pk])

    def test_an_oath_shows_while_it_holds(self) -> None:
        """Regression for #5771. A released liege stayed on the page until a restart."""
        self.assertEqual((self.house("liege_name"), self.house("vassal_names")), ("", []))
        house = self.org("house")
        swear_fealty(vassal=house, liege=self.org("crown"))
        FealtyEdge.objects.create(vassal=self.org("bannerman"), liege_id=house.pk)
        self.assertShows("liege", self.house("liege_name"), "The Crown")
        self.assertShows("vassals", self.house("vassal_names"), ["House Pell"])
        for edge in FealtyEdge.objects.all():
            release_fealty(edge)
        self.assertShows("liege after release", self.house("liege_name"), "")
        self.assertShows("vassals after release", self.house("vassal_names"), [])

    def test_facets_features_and_remembrances_edited_on_the_almanach_are_shown(self) -> None:
        """Regression for #5771. The Almanach replaces these three lists in bulk writes, which
        call no ``save()``, and the page went on showing the old ones."""
        shown = (self.house("facets"), self.house("features"), self.house("observances"))
        self.assertEqual(shown, ([], [], []))
        question = HouseCharterQuestion.objects.create(
            name="House Quiddity", prompt="What is your house proud of?", max_picks=1
        )
        pride = HouseCharterOption.objects.create(
            definition=question, name="Pride", being=WorshippedBeingFactory(name="The Heron")
        )
        ledger = HouseFeature.objects.create(name="Black Ledger", slug="black-ledger")
        staff = self.make_player("Warden", room=self.make_room("The Office"))
        account = self.account_of(staff)
        account.is_staff = account.is_superuser = True
        account.save()
        result = self.web(
            staff,
            "almanach_edit_house",
            org_id=self.keys["house"],
            facet_option_ids=[pride.pk],
            feature_ids=[ledger.pk],
            observances=[{"ic_month": 3, "ic_day": 4, "name": "The Long Night", "lore": ""}],
        )
        self.assertTrue(result.detail.success, result.detail.message)
        kept_under = {"question of a facet": "facets", "being of a facet": "facets"}
        for name, key, expected in (
            ("facets", "option", ["Pride"]),
            ("question of a facet", "definition", ["House Quiddity"]),
            ("being of a facet", "being_name", ["The Heron"]),
            ("features", "name", ["Black Ledger"]),
            ("observances", "name", ["The Long Night"]),
        ):
            self.assertShows(
                name, [row[key] for row in self.house(kept_under.get(name, name))], expected
            )

    def test_a_second_look_asks_the_database_no_more(self) -> None:
        """Regression for #5771. A second look at the page asks for the visitor and the
        organization, and for none of the lists on it."""
        self.page()
        with CaptureQueriesContext(connection) as asked:
            self.page()
        tables = " ".join(query["sql"] for query in asked)
        for table in (
            "organizationrank",
            "title",
            "domain",
            "domainholding",
            "domaincrisis",
            "organizationfacet",
            "organizationfeature",
            "fealtyedge",
            "vacancy",
            "organizationobservance",
        ):
            self.assertNotIn(f'FROM "arxii_{table}"', tables)


@tag(REGRESSION)
class TheOtherPagesStayFresh(FreshListCase):
    """Ysmay, Hobb and staff each read one more page, before and after something happens."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        lantern = cls.make_room("The Lantern")
        cls.keys = {
            "lantern": lantern.pk,
            "ysmay": cls.make_player("Ysmay", room=lantern).pk,
            "hobb": cls.make_player("Hobb", room=lantern).pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.lantern, self.ysmay, self.hobb = (
            ObjectDB.objects.get(pk=self.keys[name]) for name in ("lantern", "ysmay", "hobb")
        )

    def post(self, client: APIClient, url: str, **body: object) -> Any:
        response = client.post(url, body, format="json")
        self.assertIn(response.status_code, (200, 201), response.content)
        return response.json()

    # -- what a player reads ----------------------------------------------------

    def test_who_signed_onto_an_appeal(self) -> None:
        """Regression for #5771. A sign-on typed on telnet was missing from the web page."""
        guild = OrganizationFactory(name="The Lantern Guild")
        OrganizationMembershipFactory(organization=guild, persona=face(self.ysmay), rank=1)
        self.telnet(self.hobb, "appeal The Lantern Guild title=Aid needed body=Send help.")
        appeal = OrgAppeal.objects.get()
        reader = self.api(self.account_of(self.hobb))

        def signed() -> list[str]:
            (row,) = self.read("/api/societies/appeals/", reader)
            return [line["note"] for line in row["signons"]]

        self.assertEqual(signed(), [])
        self.telnet(self.ysmay, f"appeal signon {appeal.pk} note=I vouch for this.")
        self.assertEqual(signed(), ["I vouch for this."])

    def test_the_honors_of_a_deed(self) -> None:
        """Regression for #5771. A new honor was missing from the deed's page."""
        deed = LegendEntryFactory(persona=face(self.hobb))
        url = f"/api/societies/deeds/{deed.pk}/"
        self.assertEqual(self.read(url)["honors"], [])
        honor = LegendHonorFactory(deed=deed, honorer=face(self.ysmay))
        shown = [(row["honorer"]["name"], row["journal"]["id"]) for row in self.read(url)["honors"]]
        self.assertEqual(shown, [("Ysmay", honor.journal_entry_id)])

    def test_the_honorees_and_speeches_of_a_ceremony(self) -> None:
        """Regression for #5771. A speech never reached the room's ceremony card."""
        ceremony = CeremonyFactory(location=get_room_profile(self.lantern))
        url = f"/api/ceremonies/ceremonies/{ceremony.pk}/"

        def card() -> tuple[list[str], list[str]]:
            row = self.read(url)
            return (
                [line["honoree_name"] for line in row["honorees"]],
                [line["speaker_name"] for line in row["speeches"]],
            )

        self.assertEqual(card(), ([], []))
        record_speech(ceremony=ceremony, speaker_persona=face(self.ysmay))
        self.assertShows("speeches", card()[1], ["Ysmay"])
        self.add_inline(
            self.admin_page("ceremony", ceremony.pk),
            "honorees",
            honoree_sheet=self.hobb.sheet_data.pk,
            honoree_persona=face(self.hobb).pk,
            honoree_face_name="Hobb",
        )
        self.assertShows("honorees", card()[0], ["Hobb"])

    def test_who_is_aboard_a_voyage(self) -> None:
        """Regression for #5771. A companion who joined was not aboard, and when the leader
        gave the voyage up everybody still was."""
        here = TravelHubFactory(room_profile=get_room_profile(self.lantern))
        there = TravelHubFactory()
        TravelRouteFactory(origin_hub=here, destination_hub=there)
        voyage = start_voyage(face(self.ysmay), there, TravelMethodFactory())
        reader = self.api(self.account_of(self.ysmay))

        def aboard() -> list[tuple[str, bool]]:
            (row,) = self.read("/api/travel/voyages/", reader)
            return sorted(
                (line["persona_name"], line["left_at"] is None) for line in row["participants"]
            )

        self.assertEqual(aboard(), [("Ysmay", True)])
        invite = invite_to_voyage(voyage, face(self.ysmay), face(self.hobb))
        respond_to_voyage_invite(invite, VoyageInvite.Response.ACCEPTED)
        depart_voyage(voyage, face(self.ysmay))
        self.assertShows("joined", aboard(), [("Hobb", True), ("Ysmay", True)])
        abandon_voyage(voyage, face(self.ysmay))
        self.assertShows("left", aboard(), [("Hobb", False), ("Ysmay", False)])

    def test_the_lines_and_executors_of_a_will(self) -> None:
        """Regression for #5771. A line added to a will never showed on the will."""
        will = WillFactory(character_sheet=self.ysmay.sheet_data)
        writer = self.api(self.account_of(self.ysmay))
        url = f"/api/estates/wills/{will.pk}/"
        self.assertEqual((self.read(url, writer)["bequests"]), [])
        hobb = face(self.hobb).pk
        line = self.post(
            writer,
            "/api/estates/bequests/",
            will=will.pk,
            kind="residuary",
            recipient_persona=hobb,
        )
        self.post(writer, "/api/estates/executors/", will=will.pk, persona=hobb)
        page = self.read(url, writer)
        shown = [row["recipient_persona"] for row in page["bequests"]]
        self.assertShows("bequests", shown, [hobb])
        self.assertShows("executors", [row["persona_name"] for row in page["executors"]], ["Hobb"])
        self.assertEqual(writer.delete(f"/api/estates/bequests/{line['id']}/").status_code, 204)
        self.assertEqual(self.read(url, writer)["bequests"], [])

    def test_what_somebody_is_hunted_for(self) -> None:
        """Regression for #5771. A second crime was missing from the wanted list."""
        area = AreaFactory()
        crime = CrimeKindFactory()
        AreaLawFactory(area=area, crime_kind=crime)
        wanted = self.api(self.account_of(self.ysmay))
        url = f"/api/justice/heat/?character_sheet={self.ysmay.sheet_data.pk}"
        society = SocietyFactory()
        with patch(
            "world.justice.services.enforcing_society_for", autospec=True, return_value=society
        ):
            for deeds in (["Arson"], ["Arson", "Theft"]):
                deed = LegendEntryFactory(persona=face(self.ysmay), title=deeds[-1])
                accrue_heat(
                    persona=face(self.ysmay), area=area, crime_kind=crime, scale=1, deed=deed
                )
                (row,) = self.read(url, wanted)
                self.assertEqual(row["alleged_deeds"], deeds)

    def test_what_a_worked_piece_carries(self) -> None:
        """Regression for #5771. A piece looked at before it was worked with Primum showed
        no substance afterwards."""
        ring = wearable(self.ysmay, "Plain Ring")
        url = f"/api/items/inventory/{ring.pk}/"
        self.assertEqual(self.read(url)["carries"], [])
        row = ItemSubstanceFactory(item_instance=ring)
        self.assertEqual(self.read(url)["carries"], [row.substance.name])

    def test_every_page_that_shows_a_piece_shows_what_it_carries(self) -> None:
        """Regression for #5771. Each page that shows a piece kept the substances of its first
        reading. Every page has a ring of its own, which no other page reads before it."""
        sheet = self.ysmay.sheet_data
        wardrobe = ItemInstanceFactory(template=ItemTemplateFactory(name="Oak Wardrobe"))

        def in_an_outfit(ring: ItemInstance) -> Any:
            outfit = OutfitFactory(character_sheet=sheet, wardrobe=wardrobe)
            return OutfitSlotFactory(
                outfit=outfit, item_instance=ring, body_region="torso", equipment_layer="base"
            )

        rings = {
            page: wearable(self.ysmay, f"Ring {number}")
            for number, page in enumerate(
                (
                    "one piece",
                    "a piece somebody looks at",
                    "one outfit",
                    "the slots of an outfit",
                    "one slot of an outfit",
                    "all outfits",
                    "the inventory",
                )
            )
        }
        items = "/api/items"
        slots = {page: in_an_outfit(ring) for page, ring in rings.items() if "outfit" in page}
        # The two lists read every ring they hold, so they come last.
        pages = {
            "one piece": f"{items}/inventory/{rings['one piece'].pk}/",
            "a piece somebody looks at": (
                f"{items}/visible-item-detail/{rings['a piece somebody looks at'].pk}/"
            ),
            "one outfit": f"{items}/outfits/{slots['one outfit'].outfit_id}/",
            "the slots of an outfit": (
                f"{items}/outfit-slots/?outfit={slots['the slots of an outfit'].outfit_id}"
            ),
            "one slot of an outfit": f"{items}/outfit-slots/{slots['one slot of an outfit'].pk}/",
            "all outfits": f"{items}/outfits/?character_sheet={sheet.pk}",
            "the inventory": f"{items}/inventory/?character={self.ysmay.pk}",
        }

        def carried(shown: Any, ring: ItemInstance) -> list[str] | None:
            """What the page says the ring carries, wherever on the page the ring stands."""
            if isinstance(shown, dict):
                if "carries" in shown and shown["id"] == ring.pk:
                    return shown["carries"]
                shown = list(shown.values())
            if isinstance(shown, list):
                found = (carried(part, ring) for part in shown)
                return next((answer for answer in found if answer is not None), None)
            return None

        for page, url in pages.items():
            ring = rings[page]
            self.assertEqual(carried(self.read(url), ring), [], page)
            row = ItemSubstanceFactory(item_instance=ring)
            self.assertShows(page, carried(self.read(url), ring), [row.substance.name])

    def test_every_page_that_shows_a_tie_shows_its_labels(self) -> None:
        """Regression for #5771. The page of one tie, the list of ties and the character sheet
        each kept the labels of their first reading. So did the other side of a tie, which says
        whether a label is mutual. Every page is read by a player of its own."""
        friend = RelationshipTypeFactory(name="Friend")
        ties = "/api/relationships/relationships/"

        def declare(who: ObjectDB, toward: ObjectDB) -> None:
            self.post(
                self.api(self.account_of(who)),
                f"{ties}declare/",
                target_persona_id=face(toward).pk,
                type_id=friend.pk,
                awareness=LabelAwareness.PUBLIC,
            )

        def pair(name: str) -> tuple[ObjectDB, ObjectDB, int]:
            """Two players of their own, and the first one's side of the tie between them."""
            one, other = (
                self.make_player(f"{who} of {name}", room=self.lantern) for who in ("Edda", "Finn")
            )
            get_or_create_side(source=face(other), target=face(one))
            return one, other, get_or_create_side(source=face(one), target=face(other)).pk

        def labels(who: ObjectDB, url: str) -> list[tuple[str, bool]]:
            shown = self.read(url, self.api(self.account_of(who)))
            if isinstance(shown, dict) and "ties" in shown:
                shown = shown["ties"]
            (tie,) = shown if isinstance(shown, list) else [shown]
            return [(label["type_name"], label["is_mutual"]) for label in tie["labels"]]

        for page in ("one tie", "all ties", "the character sheet"):
            one, other, side = pair(page)
            url = {
                "one tie": f"{ties}{side}/",
                "all ties": ties,
                "the character sheet": f"/api/character-sheets/{one.sheet_data.pk}/",
            }[page]
            self.assertEqual(labels(one, url), [])
            declare(one, other)
            self.assertShows(page, labels(one, url), [("Friend", False)])

        one, other, side = pair("both sides")
        declare(one, other)
        url = f"{ties}{side}/"
        self.assertEqual(labels(one, url), [("Friend", False)])
        declare(other, one)
        self.assertShows("the other side of a tie", labels(one, url), [("Friend", True)])

    def test_the_labels_of_a_tie(self) -> None:
        """Regression for #5771. A label declared after the page was read never showed, and
        one that was changed still showed the old name alone."""
        friend, rival = (RelationshipTypeFactory(name=name) for name in ("Friend", "Rival"))
        reader = self.api(self.account_of(self.ysmay))
        url = "/api/relationships/relationships/"
        target = face(self.hobb).pk

        def labels() -> list[tuple[str, bool]]:
            (tie,) = self.read(url, reader)
            return [(label["type_name"], label["ended_at"] is None) for label in tie["labels"]]

        get_or_create_side(source=face(self.ysmay), target=face(self.hobb))
        self.assertEqual(labels(), [])
        self.post(reader, f"{url}declare/", target_persona_id=target, type_id=friend.pk)
        self.assertEqual(labels(), [("Friend", True)])
        label = RelationshipLabel.objects.get()
        self.post(reader, f"{url}shift/", label_id=label.pk, new_type_id=rival.pk)
        self.assertEqual(labels(), [("Friend", False), ("Rival", True)])

    def test_a_passing_attraction_counts_while_it_lasts(self) -> None:
        """Regression for #5771. A flirt after the first social roll gave no bonus, and one
        that had ended went on giving it."""
        allure = CharacterModifierFactory(character=self.hobb.sheet_data, value=10)
        smitten = RelationshipConditionFactory(name=VERY_ATTRACTED_CONDITION_NAME)
        smitten.gates_modifiers.add(allure.target)
        get_or_create_side(source=face(self.ysmay), target=face(self.hobb))

        def bonus() -> int:
            return sum(
                line.value
                for line in relationship_gated_contributions(
                    perceiver=self.ysmay.sheet_data, perceived=self.hobb.sheet_data
                )
            )

        self.assertEqual(bonus(), 0)
        add_relationship_condition(
            source=face(self.ysmay),
            target=face(self.hobb),
            condition=smitten,
            duration=timedelta(days=1),
        )
        self.assertEqual(bonus(), 10)
        clear_very_attracted([self.hobb.sheet_data])
        self.assertEqual(bonus(), 0)

    def test_the_polish_of_a_house_and_of_a_home(self) -> None:
        """Regression for #5771. The first polish in a new category never showed."""
        owner = face(self.ysmay)
        house = BuildingFactory(owner_persona=owner)
        home = get_room_profile(self.lantern)
        LocationTenancyFactory(
            parent_type=LocationParentType.ROOM, area=None, room_profile=home, tenant_persona=owner
        )
        url = f"/api/personas/{owner.pk}/renown/"
        reader = self.api(self.account_of(self.ysmay))

        def polish() -> tuple[list[tuple[str, int]], ...]:
            page = self.read(url, reader)
            return tuple(
                [
                    (row["category_name"], row["value"])
                    for place in page[places]
                    for row in place["polish_by_category"]
                ]
                for places in ("owned_dwellings", "tenanted_rooms")
            )

        self.assertEqual(polish(), ([], []))
        opulence = PolishCategory.objects.create(name="Opulence")
        walls = ProjectTemplate.objects.create(name="Gilded Walls")
        walls.polish_increment_rows.create(category=opulence, value=80)
        apply_project_completion(house, walls)
        apply_room_polish_delta(home, opulence, 5)
        house_polish, home_polish = polish()
        self.assertShows("polish of the house", house_polish, [("Opulence", 80)])
        self.assertShows("polish of the home", home_polish, [("Opulence", 5)])

    def test_the_stories_of_a_covenant(self) -> None:
        """Regression for #5771. A story given to a covenant never showed on its page."""
        covenant = CovenantFactory()
        story = StoryFactory()
        url = f"/api/covenants/covenants/{covenant.pk}/"
        self.assertEqual(self.read(url)["storylines"], [])
        story.covenant = covenant
        story.save()
        self.assertEqual(self.read(url)["storylines"], [story.pk])
        story.covenant = None
        story.save()
        self.assertEqual(self.read(url)["storylines"], [])

    def test_the_overlay_of_an_event(self) -> None:
        """Regression for #5771. A room overlay staff removed stayed on the event's page."""
        event = EventFactory()
        url = f"/api/events/{event.pk}/"
        self.assertIsNone(self.read(url)["modification"])
        set_room_description_overlay(event, "Garlands hang from the beams.")
        self.assertIn("Garlands", str(self.read(url)["modification"]))
        when = {
            f"{field}_{part}": value
            for field in ("scheduled_real_time", "scheduled_ic_time")
            for part, value in enumerate(("2027-01-05", "20:00:00"))
        }
        self.save_admin(
            self.admin_page("event", event.pk), **when, **{"modification-0-DELETE": "on"}
        )
        self.assertIsNone(self.read(url)["modification"])

    def test_who_was_invited_to_a_ritual(self) -> None:
        """Regression for #5771. Telnet's list kept the people of its first reading."""
        session = RitualSessionFactory(initiator=self.ysmay.sheet_data)
        RitualSessionParticipantFactory(session=session, character_sheet=self.ysmay.sheet_data)

        def told() -> str:
            result = self.web(self.ysmay, "list_ritual_sessions")
            return result.detail.message

        self.assertNotIn("Hobb", told())
        RitualSessionParticipantFactory(session=session, character_sheet=self.hobb.sheet_data)
        self.assertIn("Hobb", told())

    def test_where_a_mission_goes_on_after_staff_move_it(self) -> None:
        """The rooms of a mission's step, and of a choice, are many-to-many lists that #5771
        kept as they are: an edit of the list drops it by itself. The rooms here belong to one
        step or choice each; a room that two of them share is #5789."""
        ford, mill, weir = (self.make_room(f"The {name}") for name in ("Ford", "Mill", "Weir"))
        step = MissionNodeFactory(is_entry=True, location_mode=NodeLocationMode.ROOMS)
        step.locations.set([get_room_profile(self.lantern)])
        choice = MissionOptionFactory(node=step)
        staff_assign_mission(step.template, self.ysmay)
        reader = self.api(self.account_of(self.ysmay))

        def where() -> list[str]:
            (story,) = self.read("/api/missions/journal/", reader)
            return story["compass_rooms"]

        self.assertEqual(where(), ["The Lantern"])
        for rooms, expected in (([ford, weir], ["The Ford", "The Weir"]), ([weir], ["The Weir"])):
            # The Studio writes the rooms of a step.
            response = self.staff.patch(
                f"/api/missions/nodes/{step.pk}/",
                {"locations": [get_room_profile(room).pk for room in rooms]},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.assertCountEqual(where(), expected)
        for room, expected in ((mill, ["The Mill"]), (ford, ["The Ford"])):
            # A choice with rooms of its own goes by those, and they are set in the admin.
            self.save_admin(
                self.admin_page("missionoption", choice.pk), locations=get_room_profile(room).pk
            )
            self.assertEqual(where(), expected)

    # -- what a new player reads ------------------------------------------------

    def test_the_answers_a_new_family_may_pick(self) -> None:
        """Regression for #5771. An answer staff added was missing from character creation."""
        question = HouseCharterQuestion.objects.create(
            name="House Quiddity", prompt="What is your house proud of?", max_picks=1
        )
        recipe = HouseTemplateFactory()
        recipe.charter_questions.add(question)
        upbringing = OriginTemplateFactory(family_templates=[recipe])

        def answers() -> list[str]:
            rows = self.read("/api/character-creation/origin-templates/")
            (row,) = [row for row in rows if row["id"] == upbringing.pk]
            (asked,) = row["family_templates"][0]["charter_questions"]
            return [option["name"] for option in asked["options"]]

        self.assertEqual(answers(), [])
        self.add_inline(
            self.admin_page("housecharterquestion", question.pk),
            "options",
            name="Pride",
            is_active="on",
        )
        self.assertEqual(answers(), ["Pride"])
        # The page still opens after staff delete the question itself.
        self.client.post(
            reverse("admin:arxii_housecharterquestion_delete", args=[question.pk]), {"post": "yes"}
        )
        self.assertFalse(HouseCharterQuestion.objects.exists())
        self.read("/api/character-creation/origin-templates/")

    # -- what a GM and staff read -----------------------------------------------

    def test_who_plays_a_character_that_changed_hands(self) -> None:
        """Regression for #5771. The browse of players without a table kept a character's
        first player for the whole game: every later read of who plays it was wrong."""
        gm = AccountFactory()
        GMProfileFactory(account=gm)
        entry = self.ysmay.sheet_data.roster_entry
        first = entry.current_tenure
        set_looking_for_table(first.player_data, looking=True)
        self.assertEqual(len(self.read("/api/gm/looking-for-table/", self.api(gm))), 1)

        first.end_date = timezone.now()
        first.save()
        second = RosterTenureFactory(roster_entry=entry, end_date=None, player_number=2)
        self.assertEqual(entry.current_tenure, second)
        set_looking_for_table(second.player_data, looking=True)
        (row,) = self.read("/api/gm/looking-for-table/", self.api(gm))
        self.assertEqual(row["player_display"], second.player_data.display_name)

    def test_the_rewards_and_the_outcome_of_a_stake(self) -> None:
        """Regression for #5771. A reward line or a branch a GM authored never showed."""
        won = StakeResolutionFactory(column=StakeResolutionColumn.WIN)
        stake, beat = won.stake, won.stake.beat
        url = f"/api/stake-resolutions/{won.pk}/"
        stake_url = f"/api/stakes/{stake.pk}/"
        self.assertEqual(self.read(url)["reward_lines"], [])
        self.assertEqual(self.read(stake_url)["outcomes"], [])
        self.assertIsNone(_serialize_stakes(beat)[0]["outcome"])
        self.assertEqual(stakes_summary_for_beat(beat)["stakes"][0]["reward_kinds"], [])
        line = self.post(
            self.staff,
            "/api/stake-reward-lines/",
            resolution=won.pk,
            sink=StakeRewardSink.MONEY,
            amount=100,
        )
        StakeOutcomeFactory(stake=stake)
        shown = [row["id"] for row in self.read(url)["reward_lines"]]
        self.assertShows("reward lines", shown, [line["id"]])
        self.assertShows("outcomes", len(self.read(stake_url)["outcomes"]), 1)
        (on_the_rail,) = _serialize_stakes(beat)
        self.assertShows("outcome on the GM's scene rail", bool(on_the_rail["outcome"]), True)
        shown = len(stakes_summary_for_beat(beat)["stakes"][0]["reward_kinds"])
        self.assertShows("reward lines in the players' summary", shown, 1)
        won.delete()
        StakeRewardLineFactory(
            resolution=StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
        )
        shown = len(stakes_summary_for_beat(beat)["stakes"][0]["reward_kinds"])
        self.assertShows("branches", shown, 1)

    def test_a_copy_of_a_mission_has_what_was_written_since_the_last_copy(self) -> None:
        """Regression for #5771. Copying a mission a second time left out every choice,
        route and reward written after the first copy, and play paid the old rewards."""
        node = MissionNodeFactory(is_entry=True)
        option = MissionOptionFactory(node=node)
        route = MissionOptionRouteFactory(option=option, is_random_set=True)
        drawn = MissionOptionRouteCandidateFactory(route=route)
        url = f"/api/missions/templates/{node.template_id}/copy/"

        def copied() -> dict[str, int]:
            copy = MissionTemplate.objects.get(pk=self.post(self.staff, url)["id"])
            routes = MissionOptionRoute.objects.filter(option__node__template=copy)
            candidates = MissionOptionRouteCandidate.objects.filter(route__in=routes)
            rewards = MissionOptionRouteReward.objects
            return {
                "options": MissionOption.objects.filter(node__template=copy).count(),
                "routes": routes.count(),
                "candidates": candidates.count(),
                "rewards of a route": rewards.filter(route__in=routes).count(),
                "rewards of a candidate": rewards.filter(candidate__in=candidates).count(),
            }

        first = copied()
        self.assertEqual(list(first.values()), [1, 1, 1, 0, 0])
        # The first copy read the choice, its route and what the route draws from. Each of
        # them gets one more row now.
        MissionOptionFactory(node=node)
        MissionOptionRouteFactory(option=option, outcome_tier=CheckOutcomeFactory(name="Rare"))
        MissionOptionRouteCandidateFactory(route=route)
        paid = MissionOptionRouteRewardFactory(route=route)
        MissionOptionRouteRewardFactory(route=None, candidate=drawn)
        for name, count in copied().items():
            self.assertShows(name, count, first[name] + 1)
        self.assertShows("what play pays", list(route.reward_templates.all()), [paid])

    def test_what_a_stage_lays_on_entry(self) -> None:
        """Regression for #5771. The mechanics summary staff read missed a condition they had
        since given a stage."""
        stage = ConditionStageFactory()
        rows = ConditionTemplate.objects.prefetch_related(*condition_template_prefetches())

        def laid() -> list[str]:
            (template,) = rows.filter(pk=stage.condition_id)
            values = inspect_condition_template(template).as_text()
            return [name for name in ("Bleeding",) if name in values or "stage entry" in values]

        self.assertEqual(laid(), [])
        ConditionStageOnEntry.objects.create(
            stage=stage, condition=ConditionTemplateFactory(name="Bleeding")
        )
        self.assertEqual(laid(), ["Bleeding"])

    # -- what the rules read ----------------------------------------------------

    def test_a_challenge_with_a_new_property_offers_a_new_approach(self) -> None:
        """Regression for #5771. A property added to a challenge opened no approach."""
        ensure_level_ladder()
        fire = CapabilityTypeFactory(name="fire_control")
        dry = PropertyFactory(name="dry")
        burn = ApplicationFactory(name="Burn", capability=fire, target_property=dry)
        door = ChallengeTemplateFactory(name="Wooden Door", severity_level=0)
        ChallengeApproachFactory(challenge_template=door, application=burn, display_name="Burn it")
        ChallengeInstance.objects.create(
            template=door, location=self.lantern, target_object=self.lantern, is_revealed=True
        )
        source = CapabilitySource(
            capability_name=fire.name,
            capability_id=fire.pk,
            value=10,
            source_type=CapabilitySourceType.TECHNIQUE,
            source_name="Flame Lance",
            source_id=1,
        )

        def offered() -> list[str]:
            found = get_available_actions(self.ysmay, self.lantern, capability_sources=[source])
            return [action.display_name for action in found]

        self.assertEqual(offered(), [])
        ChallengeTemplateProperty.objects.create(challenge_template=door, property=dry, value=1)
        self.assertEqual(offered(), ["Burn it"])

    def test_a_passive_lays_the_condition_it_was_given_since_the_last_round(self) -> None:
        """Regression for #5771. A passive a round had read kept its old conditions in every
        later fight."""
        from world.combat.test_helpers import make_fight

        for category in ("physical", "social", "mental"):
            guard = TechniqueFactory(action_category=category, intensity=4)
            laid = []
            for _fight in range(2):
                fight = make_fight()
                CombatRoundAction.objects.create(
                    participant=fight.participant,
                    round_number=fight.encounter.round_number,
                    **{f"{category}_passive": guard},
                )
                resolve_round(fight.encounter)
                laid.append(ConditionInstance.objects.filter(target=fight.sheet.character).count())
                TechniqueAppliedConditionFactory(
                    technique=guard, target_kind="self", base_severity=2, minimum_success_level=1
                )
                invalidate_technique_payload_caches(guard)
            self.assertShows(f"conditions of a {category} passive", laid, [0, 1])


def face(character: ObjectDB) -> Persona:
    """The face the character shows, which is their own."""
    return character.sheet_data.primary_persona
