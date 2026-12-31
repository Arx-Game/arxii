"""Journeys: joining an established family takes a seat staff opened (#5130, ADR-5130).

Kathryn's player claims House Katta. The house is offered because it has a seat to
take; its seat reads as the head's child; the family alone leaves the Lineage stage
incomplete; picking the seat completes it; finalize binds the character to that seat
with the parents staff wrote, and the names the player typed for parents earlier add
nobody. Once the seat is taken the house has none left and is no longer offered.

The houses overview (#6163) reads the same seats as a number: House Thornwick, with one
named seat and a pool of two, has three characters available, and two for a second
account once a first one's application picks the named seat. The player's ladder sends
each land's own texts, and a text staff left as a placeholder is sent as no text.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.constants import Parentage, Stage
from world.character_creation.factories import OriginTemplateFactory
from world.character_creation.models import CharacterDraft
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.roster.constants import NOBLE_KIND_NAME, RelationshipType
from world.roster.factories import FamilyFactory, FamilyKindFactory, KinSlotPoolFactory
from world.roster.models import Kinsperson, ParentageEdge
from world.roster.services import kinship
from world.societies.factories import OrganizationFactory
from world.societies.houses.almanach import batch_unclaimed, plant_rung, rung_area_for_title
from world.societies.houses.constants import TitleTier
from world.societies.houses.factories import HouseTemplateFactory
from world.societies.houses.models import Domain, Title

CHOOSE_A_PLACE = "Choose your place in the family"


class JoiningAnEstablishedFamily(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory()
        self._setup_finalization_base(self, prefix="Seat", height_min=700, height_max=800)
        self.template = OriginTemplateFactory(
            beginning=self.beginnings,
            allows_claim_family=True,
            allows_name_family=False,
            allows_no_family=False,
            parentage=Parentage.KNOWN,
        )
        # House Katta: Alarysa holds its title, and her daughter's seat is open.
        self.katta = FamilyFactory(name="Katta", origin_realm=self.realm)
        house = OrganizationFactory(name="House Katta", family=self.katta)
        self.alarysa = kinship.create_person(name="Alarysa", family=self.katta)
        self.galleron = kinship.create_person(name="Galleron", family=self.katta)
        Title.objects.create(
            name="County of Katta",
            tier=TitleTier.COUNTY,
            realm=self.realm,
            house=house,
            holder=self.alarysa,
        )
        self.seat = kinship.create_person(name="Kathryn", family=self.katta)
        self.seat.is_appable = True
        self.seat.name_locked = True
        self.seat.save(update_fields=["is_appable", "name_locked"])
        for parent in (self.alarysa, self.galleron):
            kinship.record_parentage(child=self.seat, parent=parent)
        # A family nobody can be seated in.
        self.closed = FamilyFactory(name="Valeweep", origin_realm=self.realm)
        kinship.create_person(name="Ysmae", family=self.closed)
        self.client = self.api(self.account)

    def _draft(self):
        draft = self._create_base_draft(
            first_name="Kathryn", line_parent_name="Martha", other_parent_name="Bob"
        )
        draft.selected_origin_template = self.template
        draft.draft_data.pop("tarot_card_name", None)
        draft.save()
        return draft

    def _patch(self, draft, body: dict):
        response = self.client.patch(
            f"/api/character-creation/drafts/{draft.pk}/", body, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @staticmethod
    def _lineage_errors(body: dict) -> list[str]:
        return body["stage_errors"].get(str(int(Stage.LINEAGE)), [])

    def _offered(self) -> dict[str, bool]:
        rows = self.client.get("/api/roster/families/").json()
        return {row["name"]: row["has_open_seat"] for row in rows}

    def test_a_place_in_a_pool_of_seats_completes_the_stage_too(self) -> None:
        draft = self._draft()
        pool = KinSlotPoolFactory(family=self.katta)
        body = self._patch(draft, {"family_id": self.katta.pk})
        self.assertIn(CHOOSE_A_PLACE, self._lineage_errors(body))
        body = self._patch(draft, {"claimed_kin_pool_id": pool.pk})
        self.assertEqual(self._lineage_errors(body), [])

    def test_the_family_is_joined_through_its_open_seat(self) -> None:
        draft = self._draft()

        # Only the house with a seat to take is offered.
        offered = self._offered()
        self.assertTrue(offered["Katta"])
        self.assertFalse(offered["Valeweep"])

        # The seat says what it is to the head of the house.
        seats = self.client.get(f"/api/roster/families/{self.katta.pk}/slots/").json()
        self.assertEqual(seats["head_name"], "Alarysa")
        self.assertEqual(
            [(row["name"], row["name_locked"], row["head_relation"]) for row in seats["slots"]],
            [("Kathryn", True, RelationshipType.CHILD)],
        )

        # The family alone is not a place in it.
        body = self._patch(draft, {"family_id": self.katta.pk})
        self.assertIn(CHOOSE_A_PLACE, self._lineage_errors(body))
        body = self._patch(draft, {"claimed_kin_slot_id": self.seat.pk})
        self.assertEqual(body["claimed_kin_slot"], self.seat.pk)
        self.assertEqual(self._lineage_errors(body), [])

        # Finalize seats the character: the node is the seat, the parents are the
        # ones staff wrote, and the names typed for parents earlier add nobody.
        draft.refresh_from_db()
        character = finalize_character(draft, add_to_roster=True)
        node = Kinsperson.objects.get(sheet=character.sheet_data)
        self.assertEqual(node.pk, self.seat.pk)
        parents = {edge.parent.name for edge in ParentageEdge.objects.filter(child=node)}
        self.assertEqual(parents, {"Alarysa", "Galleron"})
        self.assertFalse(Kinsperson.objects.filter(name__in=["Martha", "Bob"]).exists())

        # The seat is taken: the house has none left and is no longer offered.
        seats = self.client.get(f"/api/roster/families/{self.katta.pk}/slots/").json()
        self.assertEqual(seats["slots"], [])
        self.assertFalse(self._offered()["Katta"])

    def test_staff_adding_to_the_roster_need_a_seat_too(self) -> None:
        """Staff add-to-roster passes the same completeness gate: no seat, no character."""
        staff = AccountFactory(is_staff=True)
        self.account = staff
        draft = self._draft()
        staff_api = self.api(staff)
        url = f"/api/character-creation/drafts/{draft.pk}/"
        staff_api.patch(url, {"family_id": self.katta.pk}, format="json")

        refused = staff_api.post(f"{url}add-to-roster/", {}, format="json")
        # The endpoint's answer to any incomplete draft; the page shows the stage's
        # own error ("Choose your place in the family") and gates the button on it.
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], "Character creation failed.")
        self.assertFalse(Kinsperson.objects.filter(sheet__isnull=False).exists())

        staff_api.patch(url, {"claimed_kin_slot_id": self.seat.pk}, format="json")
        added = staff_api.post(f"{url}add-to-roster/", {}, format="json")
        self.assertEqual(added.status_code, 200, added.content)
        self.seat.refresh_from_db()
        self.assertEqual(self.seat.sheet_id, added.json()["character_id"])

    def test_a_seat_of_another_family_is_no_seat_here(self) -> None:
        draft = self._draft()
        other = FamilyFactory(name="Ashcombe", origin_realm=self.realm)
        elsewhere = kinship.create_person(name="Bram", family=other)
        elsewhere.is_appable = True
        elsewhere.save(update_fields=["is_appable"])

        self._patch(draft, {"family_id": self.katta.pk})
        body = self._patch(draft, {"claimed_kin_slot_id": elsewhere.pk})
        self.assertIn(
            "That place belongs to a family you are not joining", self._lineage_errors(body)
        )
        # Changing family lets go of the seat picked in the old one.
        self._patch(draft, {"claimed_kin_slot_id": self.seat.pk})
        body = self._patch(draft, {"family_id": other.pk})
        self.assertIsNone(body["claimed_kin_slot"])
        self.assertIn(CHOOSE_A_PLACE, self._lineage_errors(body))


class _Builder(FinalizationTestMixin):
    """Holds the creation content ``FinalizationTestMixin`` builds, off the test class."""


class PickingAFamilyFromTheHousesOverview(JourneyCase):
    """House Thornwick's count and the ladder's land texts, as two accounts read them.

    The class keeps primary keys only and the last line of ``setUpTestData`` flushes
    the idmapper, so every accessor reads its row afresh (``docs/testing/README.md``).
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        FinalizationTestMixin._flush_common_caches()
        base = _Builder()
        base._setup_finalization_base(base, prefix="Overview", height_min=700, height_max=800)
        template = OriginTemplateFactory(
            beginning=base.beginnings,
            allows_claim_family=True,
            allows_name_family=False,
            allows_no_family=False,
            parentage=Parentage.KNOWN,
        )
        thornwick = FamilyFactory(
            name="Thornwick", origin_realm=base.realm, description="Keepers of the fens."
        )
        OrganizationFactory(
            name="House Thornwick",
            family=thornwick,
            description="The Thornwicks drained the fens and never let anyone forget it.",
        )
        seat = kinship.create_person(name="Wenna", family=thornwick)
        seat.is_appable = True
        seat.save(update_fields=["is_appable"])
        KinSlotPoolFactory(family=thornwick, count_remaining=2)
        # A house whose text staff have not written yet.
        draft_house = FamilyFactory(name="Mossgrave", origin_realm=base.realm)
        OrganizationFactory(
            name="House Mossgrave", family=draft_house, description="PLACEHOLDER: house text."
        )
        cls.family_pk = thornwick.pk
        cls.seat_pk = seat.pk
        cls.realm_pk = base.realm.pk
        cls.account_pks = {
            "ada": AccountFactory(username="overview_ada").pk,
            "bo": AccountFactory(username="overview_bo").pk,
            "staff": AccountFactory(username="overview_staff", is_staff=True).pk,
        }
        cls.draft_pks = {}
        for who in ("ada", "bo"):
            base.account = AccountDB.objects.get(pk=cls.account_pks[who])
            draft = base._create_base_draft(first_name=who.title())
            draft.selected_origin_template = template
            draft.family = thornwick
            draft.draft_data.pop("tarot_card_name", None)
            draft.save()
            cls.draft_pks[who] = draft.pk
        cls.draft_pk = cls.draft_pks["ada"]
        HouseTemplateFactory(realm=base.realm, kind=FamilyKindFactory(name=NOBLE_KIND_NAME))
        # Two free counties: one written, one left as a placeholder.
        cls.land_pks = {}
        for name, line, text in (
            ("Fenmarch", "Reed beds and black water.", "The fens run to the sea here."),
            ("Greyholt", "PLACEHOLDER: county line", "placeholder - county text"),
        ):
            county = plant_rung(realm=base.realm, tier=TitleTier.COUNTY, name=name)
            area = rung_area_for_title(county)
            area.description = line
            area.save(update_fields=["description"])
            domain = Domain.objects.get(pk=area.pk)
            domain.description = text
            domain.save(update_fields=["description"])
            cls.land_pks[name] = county.pk
        # Fenmarch has one barony nobody has named.
        fenmarch = Title.objects.get(pk=cls.land_pks["Fenmarch"])
        (barony,) = batch_unclaimed(parent_title=fenmarch, tier=TitleTier.BARONY, count=1)
        cls.barony_pk = barony.pk
        flush_cache()

    def read(self, who: str, url: str) -> Any:
        account = AccountDB.objects.get(pk=self.account_pks[who])
        response = self.api(account).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def family_row(self, who: str, name: str) -> dict[str, Any]:
        rows = self.read(who, "/api/roster/families/")
        return next(row for row in rows if row["name"] == name)

    def ladder_row(self, who: str, title_pk: int) -> dict[str, Any]:
        body = self.read(who, f"/api/almanach/realms/{self.realm_pk}/ladder/?for=founder")
        return next(row for row in body["rows"] if row["title_id"] == title_pk)

    def test_a_house_counts_its_named_seat_and_its_pool(self) -> None:
        row = self.family_row("bo", "Thornwick")
        self.assertEqual(row["available_characters"], 3)
        self.assertTrue(row["has_open_seat"])
        self.assertEqual(row["description"], "Keepers of the fens.")
        self.assertEqual(
            row["house_description"],
            "The Thornwicks drained the fens and never let anyone forget it.",
        )
        self.assertEqual(self.family_row("bo", "Mossgrave")["house_description"], "")

    def test_a_seat_another_application_picked_leaves_the_count(self) -> None:
        ada = AccountDB.objects.get(pk=self.account_pks["ada"])
        response = self.api(ada).patch(
            f"/api/character-creation/drafts/{self.draft_pk}/",
            {"claimed_kin_slot_id": self.seat_pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.family_row("bo", "Thornwick")["available_characters"], 2)
        # Ada's own pick is still hers to read.
        self.assertEqual(self.family_row("ada", "Thornwick")["available_characters"], 3)

    def test_the_ladder_sends_a_lands_texts_and_no_placeholder(self) -> None:
        written = self.ladder_row("bo", self.land_pks["Fenmarch"])
        self.assertEqual(written["land_line"], "Reed beds and black water.")
        self.assertEqual(written["land_text"], "The fens run to the sea here.")
        self.assertIsNone(written["family_id"])
        unwritten = self.ladder_row("bo", self.land_pks["Greyholt"])
        self.assertEqual(unwritten["land_line"], "")
        self.assertEqual(unwritten["land_text"], "")

    def customize(self, who: str, title_pk: int) -> Any:
        """``who`` presses Customize on a land: the one save the overview sends."""
        account = AccountDB.objects.get(pk=self.account_pks[who])
        response = self.api(account).patch(
            f"/api/character-creation/drafts/{self.draft_pks[who]}/",
            {"family_id": None, "claimed_title_id": title_pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def lands_on_ladder(self, who: str) -> set[int]:
        body = self.read(who, f"/api/almanach/realms/{self.realm_pk}/ladder/?for=founder")
        return {row["title_id"] for row in body["rows"]}

    def test_customize_holds_a_free_county_for_the_application(self) -> None:
        county = self.land_pks["Fenmarch"]
        saved = self.customize("ada", county)
        self.assertEqual(saved["claimed_title"], county)
        self.assertIsNone(saved["family"])
        # A fresh read of the application still holds it, and nobody else is offered it.
        reread = self.read("ada", "/api/character-creation/drafts/")[0]
        self.assertEqual(reread["claimed_title"], county)
        self.assertIn(county, self.lands_on_ladder("ada"))
        self.assertNotIn(county, self.lands_on_ladder("bo"))

    def test_customize_on_a_countys_barony_holds_that_barony(self) -> None:
        saved = self.customize("ada", self.barony_pk)
        self.assertEqual(saved["claimed_title"], self.barony_pk)
        row = self.ladder_row("ada", self.barony_pk)
        self.assertEqual(row["parent_title_id"], self.land_pks["Fenmarch"])
        self.assertEqual(row["tier"], TitleTier.BARONY)
        self.assertNotIn(self.barony_pk, self.lands_on_ladder("bo"))

    def test_a_land_taken_during_a_week_away_is_gone_from_the_first_players_ladder(self) -> None:
        """The page opens at the overview when the picked land is not on the ladder it reads."""
        county = self.land_pks["Greyholt"]
        self.customize("ada", county)
        draft = CharacterDraft.objects.get(pk=self.draft_pks["ada"])
        draft.last_active_on = timezone.localdate() - timedelta(days=8)
        draft.save(update_fields=["last_active_on"])

        self.customize("bo", county)
        self.assertNotIn(county, self.lands_on_ladder("ada"))
        self.assertIn(county, self.lands_on_ladder("bo"))

    def test_staff_write_the_paragraph_and_a_player_reads_it(self) -> None:
        words = "Noble houses may leave family members undefined for a new character."
        url = "/api/character-creation/copy/family_overview_intro/"
        staff = AccountDB.objects.get(pk=self.account_pks["staff"])
        before = self.read("bo", "/api/character-creation/explanations/")
        self.assertFalse(before.get("family_overview_intro"))

        saved = self.api(staff).put(url, {"text": words}, format="json")
        self.assertEqual(saved.status_code, 200, saved.content)
        after = self.read("bo", "/api/character-creation/explanations/")
        self.assertEqual(after["family_overview_intro"], words)
        # A player cannot write it.
        bo = AccountDB.objects.get(pk=self.account_pks["bo"])
        refused = self.api(bo).put(url, {"text": "Mine."}, format="json")
        self.assertEqual(refused.status_code, 403)
