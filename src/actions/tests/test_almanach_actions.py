"""Tests for the staff Almanach de Catenys actions (#3983).

One ``.run()`` success test per action (staff, plain-int kwargs — the REST
dispatch shape), plus one non-staff rejection test shared across the family
(``StaffOnlyPrerequisite`` gates every key identically, so one refusal proves
the gate for the whole module).
"""

from __future__ import annotations

from django.test import TestCase
from evennia.objects.models import ObjectDB

from actions.definitions.almanach import (
    AlmanachAddHoldingAction,
    AlmanachAssignHolderAction,
    AlmanachBatchUnclaimedAction,
    AlmanachCharterFiefAction,
    AlmanachCloseRegionalEventAction,
    AlmanachDeleteRungAction,
    AlmanachDescribeDemesneAction,
    AlmanachEditHouseAction,
    AlmanachEditKinAction,
    AlmanachLayOutAction,
    AlmanachMoveRungAction,
    AlmanachNameRungAction,
    AlmanachOpenRegionalEventAction,
    AlmanachPlanEstateAction,
    AlmanachPlantRungAction,
    AlmanachPublishAction,
    AlmanachRecordClaimAction,
    AlmanachRemoveHoldingAction,
    AlmanachRenameHoldingAction,
    AlmanachSetCapacityAction,
    AlmanachSetPledgedLiegeAction,
    AlmanachSetStationAction,
    AlmanachSiteHoldingAction,
    AlmanachSwearAction,
    AlmanachUncharterFiefAction,
    AlmanachVacateHolderAction,
    AlmanachWithdrawClaimAction,
)
from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from world.areas.factories import AreaFactory
from world.character_creation.factories import RealmFactory
from world.character_sheets.factories import GenderFactory
from world.roster.constants import MembershipBasis
from world.roster.factories import FamilyFactory, KinspersonFactory, UnionKindFactory
from world.societies.factories import OrganizationFactory
from world.societies.houses.almanach import plant_rung
from world.societies.houses.constants import HoldingSiteKind, HouseState, TitleTier
from world.societies.houses.factories import HoldingKindFactory
from world.societies.houses.models import Domain, FealtyEdge, Title


def _staff_actor(db_key: str) -> ObjectDB:
    """A Character whose account is staff."""
    char = CharacterFactory(db_key=db_key)
    account = AccountFactory(username=f"acct_{db_key}", is_staff=True)
    char.db_account = account
    char.save()
    return char


def _player_actor(db_key: str) -> ObjectDB:
    """A Character whose account is NOT staff."""
    char = CharacterFactory(db_key=db_key)
    account = AccountFactory(username=f"acct_{db_key}", is_staff=False)
    char.db_account = account
    char.save()
    return char


class AlmanachActionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = _staff_actor("AlmanachStaff")
        cls.player = _player_actor("AlmanachPlayer")
        cls.realm = RealmFactory(name="Inferna")
        cls.family = FamilyFactory(name="House Piropa")
        cls.crown = OrganizationFactory(name="Piropa", family=cls.family)
        cls.kingdom = plant_rung(
            realm=cls.realm, tier=TitleTier.KINGDOM, name="Inferna", held_by=cls.crown
        )
        # world.seeds.kinship.MARRIAGE_KIND_NAME ("Marriage") — absent on a
        # fresh test DB, so seed it here rather than depend on prod seeding.
        UnionKindFactory()

    def test_player_is_refused(self) -> None:
        result = AlmanachPlantRungAction().run(
            self.player,
            realm_id=self.realm.pk,
            tier="duchy",
            name="Fervor",
            parent_title_id=self.kingdom.pk,
        )
        assert not result.success

    def test_staff_sets_and_clears_a_seats_capacity(self) -> None:
        # A capital and a border fort sit on the same ground (#5069 slice 2): staff name
        # the figure on the barony page; blank hands it back to the terrain.
        seat = Domain.objects.get(pk=self.kingdom.seat_domain_id)
        assert (
            not AlmanachSetCapacityAction()
            .run(self.player, domain_id=seat.pk, capacity=300000)
            .success
        )

        result = AlmanachSetCapacityAction().run(self.staff, domain_id=seat.pk, capacity=300000)

        assert result.success, result.message
        seat.refresh_from_db()
        assert seat.population_capacity == 300000
        assert seat.capacity_override == 300000
        result = AlmanachSetCapacityAction().run(self.staff, domain_id=seat.pk, capacity=None)
        assert result.success, result.message
        seat.refresh_from_db()
        assert seat.capacity_override is None
        assert seat.population_capacity == 0, "no terrain under a test seat"
        assert not AlmanachSetCapacityAction().run(self.staff, domain_id=0, capacity=5).success

    def test_staff_opens_and_closes_a_regional_event(self) -> None:
        # A blight over the crown's land (#5080): one row, severity and a GM note, closed
        # by its id; a player is refused, and so is a bad severity or a closed event.
        from world.societies.houses.almanach import rung_area_for_title
        from world.societies.houses.models import RegionalEvent, RegionalEventKind

        blight = RegionalEventKind.objects.create(name="Blight", capacity_cut_pct=50)
        area = rung_area_for_title(self.kingdom)
        refused = AlmanachOpenRegionalEventAction().run(
            self.player, kind_id=blight.pk, area_id=area.pk
        )
        assert not refused.success

        result = AlmanachOpenRegionalEventAction().run(
            self.staff, kind_id=blight.pk, area_id=area.pk, severity_pct=60, note="The fields."
        )
        assert result.success, result.message
        event = RegionalEvent.objects.get(pk=result.data["event_id"])
        assert event.severity_pct == 60
        assert event.note == "The fields."
        assert event.opened_by_id == self.staff.db_account_id
        assert event.is_active
        for bad in ({"kind_id": 0, "area_id": area.pk}, {"kind_id": blight.pk, "area_id": 0}):
            assert not AlmanachOpenRegionalEventAction().run(self.staff, **bad).success
        assert (
            not AlmanachOpenRegionalEventAction()
            .run(self.staff, kind_id=blight.pk, area_id=area.pk, severity_pct=0)
            .success
        )
        assert (
            not AlmanachOpenRegionalEventAction()
            .run(self.staff, kind_id=blight.pk, area_id=area.pk, severity_pct="lots")
            .success
        )

        assert not AlmanachCloseRegionalEventAction().run(self.player, event_id=event.pk).success
        result = AlmanachCloseRegionalEventAction().run(self.staff, event_id=event.pk)
        assert result.success, result.message
        event.refresh_from_db()
        assert event.ended_at is not None
        assert not AlmanachCloseRegionalEventAction().run(self.staff, event_id=event.pk).success
        assert not AlmanachCloseRegionalEventAction().run(self.staff, event_id=0).success

    def test_staff_plants_names_batches_edits_and_publishes(self) -> None:
        result = AlmanachPlantRungAction().run(
            self.staff,
            realm_id=self.realm.pk,
            tier="duchy",
            name="",
            parent_title_id=self.kingdom.pk,
        )
        assert result.success, result.message
        duchy = Title.objects.get(pk=result.data["title_id"])

        result = AlmanachNameRungAction().run(self.staff, title_id=duchy.pk, name="Fervor")
        assert result.success, result.message

        result = AlmanachBatchUnclaimedAction().run(
            self.staff, parent_title_id=duchy.pk, tier="county", count=2, baronies_per_county=1
        )
        assert result.success, result.message
        assert len(result.data["title_ids"]) == 2

        result = AlmanachEditHouseAction().run(
            self.staff, org_id=self.crown.pk, words="PLACEHOLDER", house_state=HouseState.STANDING
        )
        assert result.success, result.message
        assert result.data["org_id"] == self.crown.pk

        result = AlmanachPublishAction().run(self.staff, org_id=self.crown.pk, publish=True)
        assert result.success, result.message
        self.crown.refresh_from_db()
        assert self.crown.published_at is not None

    def test_staff_lay_inferna_and_the_ladder_matches_the_plate(self) -> None:
        """#3983 spec Testing (1): lay Piropa's own holdings through the
        actions, then read the ladder and check it against plate S-I —
        Vampa demesne 4 / vassals 1, the County of Inferna demesne 3, the
        seat barony marked, and the house document's own four baronies."""
        from world.societies.houses.almanach_reads import document_for_house, ladder_for_realm

        chain = {t.tier: t for t in Title.objects.filter(seat_domain=self.kingdom.seat_domain)}
        for tier, rung_name in (
            (TitleTier.DUCHY, "Vampa"),
            (TitleTier.COUNTY, "County of Inferna"),
            (TitleTier.BARONY, "Perdition"),
        ):
            result = AlmanachNameRungAction().run(
                self.staff, title_id=chain[tier].pk, name=rung_name
            )
            assert result.success, result.message

        # Two more baronies the crown keeps personally inside its own county.
        for barony_name in ("Bochorno", "Lumbre"):
            result = AlmanachPlantRungAction().run(
                self.staff,
                realm_id=self.realm.pk,
                tier="barony",
                name=barony_name,
                parent_title_id=chain[TitleTier.COUNTY].pk,
                held_by_org_id=self.crown.pk,
            )
            assert result.success, result.message

        # A county granted away, with one crown barony still inside it.
        solano = OrganizationFactory(name="Solano")
        result = AlmanachPlantRungAction().run(
            self.staff,
            realm_id=self.realm.pk,
            tier="county",
            name="Ardor",
            parent_title_id=chain[TitleTier.DUCHY].pk,
            held_by_org_id=solano.pk,
        )
        assert result.success, result.message
        ardor_id = result.data["title_id"]
        result = AlmanachPlantRungAction().run(
            self.staff,
            realm_id=self.realm.pk,
            tier="barony",
            name="Seawatch",
            parent_title_id=ardor_id,
            held_by_org_id=self.crown.pk,
        )
        assert result.success, result.message

        result = AlmanachPublishAction().run(self.staff, org_id=self.crown.pk, publish=True)
        assert result.success, result.message

        rows = {r.name: r for r in ladder_for_realm(self.realm).rows if r.name}
        vampa = rows["Vampa"]
        assert vampa.demesne == 4, "Perdition, Bochorno, Lumbre and Seawatch"
        assert vampa.vassals == 1, "Solano, once"
        assert rows["County of Inferna"].demesne == 3, "Seawatch lies under Ardor, not here"
        assert rows["Perdition"].is_seat_of == "Piropa"
        assert rows["Seawatch"].house_name == "Piropa", "held inside a vassal's county"
        assert rows["Ardor"].sworn_to == "Piropa (crown)"

        doc = document_for_house(self.crown, viewer=None, staff=True)
        assert {row["name"] for row in doc.realm["demesne"]} == {
            "Perdition",
            "Bochorno",
            "Lumbre",
            "Seawatch",
        }
        assert doc.lands["seat"] == "Perdition"

    def test_assign_holder_seats_an_existing_house_on_a_vacant_rung(self) -> None:
        rung = plant_rung(
            realm=self.realm, tier=TitleTier.DUCHY, name="Fervor", parent_title=self.kingdom
        )
        assert rung.house_id is None
        house = OrganizationFactory(name="Katta", family=FamilyFactory(name="Katta"))

        result = AlmanachAssignHolderAction().run(self.staff, title_id=rung.pk, org_id=house.pk)

        assert result.success, result.message
        rung.refresh_from_db()
        assert rung.house_id == house.pk
        assert not rung.is_claimable

    def test_assign_holder_hands_a_held_rung_to_another_house(self) -> None:
        first = OrganizationFactory(name="Vampa", family=FamilyFactory(name="Vampa"))
        second = OrganizationFactory(name="Katta", family=FamilyFactory(name="Katta"))
        rung = plant_rung(
            realm=self.realm,
            tier=TitleTier.DUCHY,
            name="Fervor",
            parent_title=self.kingdom,
            held_by=first,
        )

        result = AlmanachAssignHolderAction().run(self.staff, title_id=rung.pk, org_id=second.pk)

        assert result.success, result.message
        rung.refresh_from_db()
        assert rung.house_id == second.pk

    def test_assign_holder_refuses_an_unknown_title_or_house(self) -> None:
        house = OrganizationFactory(name="Katta", family=FamilyFactory(name="Katta"))
        no_title = AlmanachAssignHolderAction().run(self.staff, title_id=0, org_id=house.pk)
        assert not no_title.success
        no_house = AlmanachAssignHolderAction().run(self.staff, title_id=self.kingdom.pk, org_id=0)
        assert not no_house.success

    def test_assign_holder_refuses_a_title_inside_a_higher_titles_chain(self) -> None:
        house = OrganizationFactory(name="Katta", family=FamilyFactory(name="Katta"))
        inner = Title.objects.filter(seat_domain=self.kingdom.seat_domain).exclude(
            pk=self.kingdom.pk
        )
        member = inner.first()
        assert member is not None
        result = AlmanachAssignHolderAction().run(self.staff, title_id=member.pk, org_id=house.pk)
        assert not result.success

    def test_player_is_refused_assign_holder(self) -> None:
        house = OrganizationFactory(name="Katta", family=FamilyFactory(name="Katta"))
        result = AlmanachAssignHolderAction().run(
            self.player, title_id=self.kingdom.pk, org_id=house.pk
        )
        assert not result.success

    def _add_holding(self, **kind_kwargs):
        kind = HoldingKindFactory(**kind_kwargs)
        result = AlmanachAddHoldingAction().run(
            self.staff,
            domain_id=self.kingdom.seat_domain_id,
            holding_kind_id=kind.pk,
            name="Quarry",
            unsited=True,
        )
        assert result.success, result.message
        return result

    def test_rename_holding(self) -> None:
        from world.societies.houses.models import DomainHolding

        self._add_holding()
        holding = DomainHolding.objects.get(name="Quarry")

        blank = AlmanachRenameHoldingAction().run(self.staff, holding_id=holding.pk, name="  ")
        assert not blank.success
        result = AlmanachRenameHoldingAction().run(
            self.staff, holding_id=holding.pk, name="North Quarry"
        )

        assert result.success, result.message
        holding.refresh_from_db()
        assert holding.name == "North Quarry"
        assert not AlmanachRenameHoldingAction().run(self.staff, holding_id=0, name="x").success

    def test_remove_holding_deletes_it_and_its_income_stream(self) -> None:
        from world.currency.models import OrgIncomeStream
        from world.societies.houses.models import DomainHolding

        self._add_holding()
        holding = DomainHolding.objects.get(name="Quarry")
        stream_pk = holding.income_stream_id
        assert stream_pk is not None

        result = AlmanachRemoveHoldingAction().run(self.staff, holding_id=holding.pk)

        assert result.success, result.message
        assert not DomainHolding.objects.filter(pk=holding.pk).exists()
        assert not OrgIncomeStream.objects.filter(pk=stream_pk).exists()

    def test_remove_holding_refuses_while_income_is_uncollected(self) -> None:
        from world.societies.houses.models import DomainHolding

        self._add_holding()
        holding = DomainHolding.objects.get(name="Quarry")
        stream = holding.income_stream
        stream.uncollected_pool = 500
        stream.save(update_fields=["uncollected_pool"])

        result = AlmanachRemoveHoldingAction().run(self.staff, holding_id=holding.pk)

        assert not result.success
        assert DomainHolding.objects.filter(pk=holding.pk).exists()

    def test_site_holding_refuses_a_land_holding_with_no_ground_named(self) -> None:
        from world.societies.houses.models import DomainHolding

        self._add_holding(site_kind=HoldingSiteKind.LAND)
        holding = DomainHolding.objects.get(name="Quarry")

        result = AlmanachSiteHoldingAction().run(self.staff, holding_id=holding.pk)

        assert not result.success
        missing = AlmanachSiteHoldingAction().run(self.staff, holding_id=holding.pk, room_id=0)
        assert not missing.success

    def test_site_holding_places_a_land_holding_on_an_outdoor_room_under_the_domain(self) -> None:
        from world.societies.houses.models import DomainHolding

        self._add_holding(site_kind=HoldingSiteKind.LAND, units_required=1)
        holding = DomainHolding.objects.get(name="Quarry")
        room = RoomProfileFactory(area=self.kingdom.seat_domain.area, is_outdoor=True)

        result = AlmanachSiteHoldingAction().run(self.staff, holding_id=holding.pk, room_id=room.pk)

        assert result.success, result.message
        holding.refresh_from_db()
        assert holding.room_profile_id == room.pk

    def test_player_is_refused_the_holding_actions(self) -> None:
        for action in (
            AlmanachSiteHoldingAction(),
            AlmanachRenameHoldingAction(),
            AlmanachRemoveHoldingAction(),
        ):
            assert not action.run(self.player, holding_id=1).success

    def _duchy_held_by(self, name: str):
        house = OrganizationFactory(name=name, family=FamilyFactory(name=name))
        duchy = plant_rung(
            realm=self.realm,
            tier=TitleTier.DUCHY,
            name=f"Duchy of {name}",
            parent_title=self.kingdom,
            held_by=house,
        )
        return house, duchy

    def _vacant(self, tier, name, parent):
        return plant_rung(realm=self.realm, tier=tier, name=name, parent_title=parent)

    def test_delete_rung_removes_its_chain_titles_domains_and_areas(self) -> None:
        from world.areas.models import Area

        duchy = self._vacant(TitleTier.DUCHY, "Fervor", self.kingdom)
        chain_pks = list(
            Title.objects.filter(seat_domain=duchy.seat_domain).values_list("pk", flat=True)
        )
        areas_before = Area.objects.count()

        result = AlmanachDeleteRungAction().run(self.staff, title_id=duchy.pk)

        assert result.success, result.message
        assert not Title.objects.filter(pk__in=chain_pks).exists()
        assert Area.objects.count() < areas_before

    def test_delete_rung_refuses_held_parented_and_inner_rungs(self) -> None:
        _, held = self._duchy_held_by("Katta")
        assert not AlmanachDeleteRungAction().run(self.staff, title_id=held.pk).success

        parent = self._vacant(TitleTier.DUCHY, "Fervor", self.kingdom)
        self._vacant(TitleTier.COUNTY, "County of Fervor", parent)
        refused = AlmanachDeleteRungAction().run(self.staff, title_id=parent.pk)
        assert not refused.success
        assert Title.objects.filter(pk=parent.pk).exists()

        inner = Title.objects.filter(seat_domain=parent.seat_domain).exclude(pk=parent.pk).first()
        assert inner is not None
        assert not AlmanachDeleteRungAction().run(self.staff, title_id=inner.pk).success
        assert not AlmanachDeleteRungAction().run(self.staff, title_id=0).success

    def test_move_rung_reparents_the_rung_and_everything_beneath_it(self) -> None:
        from world.areas.services import area_subtree_pks
        from world.societies.houses.almanach import rung_area_for_title

        left = self._vacant(TitleTier.DUCHY, "Left", self.kingdom)
        right = self._vacant(TitleTier.DUCHY, "Right", self.kingdom)
        county = self._vacant(TitleTier.COUNTY, "County of Left", left)

        result = AlmanachMoveRungAction().run(
            self.staff, title_id=county.pk, parent_title_id=right.pk
        )

        assert result.success, result.message
        county_area = rung_area_for_title(county)
        assert county_area.parent_id == rung_area_for_title(right).pk
        assert county_area.pk in area_subtree_pks(rung_area_for_title(right))
        assert county_area.pk not in area_subtree_pks(rung_area_for_title(left))

    def test_move_rung_refuses_itself_its_own_subtree_wrong_tier_and_held_rungs(self) -> None:
        left = self._vacant(TitleTier.DUCHY, "Left", self.kingdom)
        county = self._vacant(TitleTier.COUNTY, "County of Left", left)
        right = self._vacant(TitleTier.DUCHY, "Right", self.kingdom)

        beneath = AlmanachMoveRungAction().run(
            self.staff, title_id=left.pk, parent_title_id=county.pk
        )
        assert not beneath.success
        wrong_tier = AlmanachMoveRungAction().run(
            self.staff, title_id=right.pk, parent_title_id=county.pk
        )
        assert not wrong_tier.success
        missing = AlmanachMoveRungAction().run(self.staff, title_id=county.pk, parent_title_id=0)
        assert not missing.success

        owner = OrganizationFactory(name="Vampa", family=FamilyFactory(name="Vampa"))
        held_county = plant_rung(
            realm=self.realm,
            tier=TitleTier.COUNTY,
            name="County of Vampa",
            parent_title=left,
            held_by=owner,
        )
        held_move = AlmanachMoveRungAction().run(
            self.staff, title_id=held_county.pk, parent_title_id=right.pk
        )
        assert not held_move.success

    def test_player_is_refused_delete_and_move_rung(self) -> None:
        assert not AlmanachDeleteRungAction().run(self.player, title_id=1).success
        assert not AlmanachMoveRungAction().run(self.player, title_id=1, parent_title_id=2).success

    def test_staff_charter_fiefs_record_claims_set_station_and_pledge_a_liege(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.societies.houses.constants import TitleStation
        from world.societies.houses.models import CharteredFief, FealtyEdge, TitleClaim

        old_crown = self._vacant(TitleTier.KINGDOM, "Old Inferna", None)
        fervor = self._vacant(TitleTier.DUCHY, "Fervor", self.kingdom)
        result = AlmanachSetStationAction().run(
            self.staff, title_id=old_crown.pk, station=TitleStation.TITULAR
        )
        assert result.success, result.message
        old_crown.refresh_from_db()
        assert old_crown.station == TitleStation.TITULAR
        assert (
            not AlmanachSetStationAction()
            .run(self.staff, title_id=old_crown.pk, station="dormant")
            .success
        )

        result = AlmanachCharterFiefAction().run(
            self.staff, title_id=old_crown.pk, fief_title_id=fervor.pk, basis="Before the conquest"
        )
        assert result.success, result.message
        assert CharteredFief.objects.filter(title=old_crown, fief=fervor).exists()
        assert (
            not AlmanachCharterFiefAction()
            .run(self.staff, title_id=fervor.pk, fief_title_id=old_crown.pk)
            .success
        )
        result = AlmanachUncharterFiefAction().run(
            self.staff, title_id=old_crown.pk, fief_title_id=fervor.pk
        )
        assert result.success, result.message
        assert not CharteredFief.objects.filter(title=old_crown).exists()

        sharlotte = CharacterSheetFactory()
        result = AlmanachRecordClaimAction().run(
            self.staff, title_id=old_crown.pk, sheet_id=sharlotte.pk, basis="The exiled queen"
        )
        assert result.success, result.message
        claim = TitleClaim.objects.get(pk=result.data["claim_id"])
        assert claim.claimant_id == sharlotte.pk
        assert not AlmanachRecordClaimAction().run(self.staff, title_id=old_crown.pk).success
        result = AlmanachWithdrawClaimAction().run(self.staff, claim_id=claim.pk)
        assert result.success, result.message
        assert not TitleClaim.objects.filter(pk=claim.pk).exists()

        result = AlmanachSetPledgedLiegeAction().run(
            self.staff, title_id=fervor.pk, liege_title_id=self.kingdom.pk
        )
        assert result.success, result.message
        fervor.refresh_from_db()
        assert fervor.pledged_liege_id == self.kingdom.pk
        assert (
            not AlmanachSetPledgedLiegeAction()
            .run(self.staff, title_id=fervor.pk, liege_title_id=fervor.pk)
            .success
        )
        result = AlmanachSetPledgedLiegeAction().run(
            self.staff, title_id=fervor.pk, liege_title_id=None
        )
        assert result.success, result.message
        fervor.refresh_from_db()
        assert fervor.pledged_liege_id is None
        assert not FealtyEdge.objects.filter(vassal__name="nobody").exists()

    def test_force_move_reparents_a_held_duchy(self) -> None:
        from world.societies.houses.almanach import assign_holder, rung_area_for_title
        from world.societies.houses.models import FealtyEdge

        other_crown_house = OrganizationFactory(name="Cinderus")
        cinderus = plant_rung(
            realm=self.realm, tier=TitleTier.KINGDOM, name="Cinderus", held_by=other_crown_house
        )
        duchy = self._vacant(TitleTier.DUCHY, "Ash", self.kingdom)
        dukes = OrganizationFactory(name="House Ash")
        assign_holder(duchy, dukes)
        refused = AlmanachMoveRungAction().run(
            self.staff, title_id=duchy.pk, parent_title_id=cinderus.pk
        )
        assert not refused.success
        result = AlmanachMoveRungAction().run(
            self.staff, title_id=duchy.pk, parent_title_id=cinderus.pk, force=True
        )
        assert result.success, result.message
        assert rung_area_for_title(duchy).parent_id == rung_area_for_title(cinderus).pk
        assert FealtyEdge.objects.get(vassal=dukes).liege_id == other_crown_house.pk

    def test_player_is_refused_the_charter_and_claim_verbs(self) -> None:
        for action, kwargs in (
            (AlmanachCharterFiefAction(), {"title_id": self.kingdom.pk, "fief_title_id": 0}),
            (AlmanachUncharterFiefAction(), {"title_id": self.kingdom.pk, "fief_title_id": 0}),
            (AlmanachRecordClaimAction(), {"title_id": self.kingdom.pk, "house_id": self.crown.pk}),
            (AlmanachWithdrawClaimAction(), {"claim_id": 0}),
            (AlmanachSetStationAction(), {"title_id": self.kingdom.pk, "station": "titular"}),
            (
                AlmanachSetPledgedLiegeAction(),
                {"title_id": self.kingdom.pk, "liege_title_id": None},
            ),
        ):
            assert not action.run(self.player, **kwargs).success

    def test_vacate_holder_returns_the_chain_to_unheld_and_claimable(self) -> None:
        _, duchy = self._duchy_held_by("Katta")

        result = AlmanachVacateHolderAction().run(self.staff, title_id=duchy.pk)

        assert result.success, result.message
        chain = Title.objects.filter(seat_domain=duchy.seat_domain)
        assert chain.exists()
        assert all(t.house_id is None and t.is_claimable for t in chain)
        assert not Domain.objects.filter(
            area__in=[t.seat_domain.area for t in chain], owner_org__isnull=False
        ).exists()

    def test_vacate_holder_swears_a_vassal_again_to_the_next_liege_up(self) -> None:
        katta, duchy = self._duchy_held_by("Katta")
        vassal = OrganizationFactory(name="Vampa", family=FamilyFactory(name="Vampa"))
        plant_rung(
            realm=self.realm,
            tier=TitleTier.COUNTY,
            name="County of Vampa",
            parent_title=duchy,
            held_by=vassal,
        )
        assert FealtyEdge.objects.get(vassal=vassal).liege_id == katta.pk

        result = AlmanachVacateHolderAction().run(self.staff, title_id=duchy.pk)

        assert result.success, result.message
        assert FealtyEdge.objects.get(vassal=vassal).liege_id == self.crown.pk

    def test_vacate_holder_frees_a_vassal_when_no_liege_is_left(self) -> None:
        _, duchy = self._duchy_held_by("Katta")
        assert FealtyEdge.objects.filter(vassal__name="Katta").exists()

        result = AlmanachVacateHolderAction().run(self.staff, title_id=self.kingdom.pk)

        assert result.success, result.message
        assert not FealtyEdge.objects.filter(vassal__name="Katta").exists()
        duchy.refresh_from_db()
        assert duchy.house_id is not None  # the duchy itself stays held

    def test_vacate_holder_refuses_a_vacant_rung_an_inner_member_and_a_stranger(self) -> None:
        _, duchy = self._duchy_held_by("Katta")
        vacant = plant_rung(
            realm=self.realm, tier=TitleTier.DUCHY, name="Fervor", parent_title=self.kingdom
        )
        assert not AlmanachVacateHolderAction().run(self.staff, title_id=vacant.pk).success
        inner = Title.objects.filter(seat_domain=duchy.seat_domain).exclude(pk=duchy.pk).first()
        assert inner is not None
        assert not AlmanachVacateHolderAction().run(self.staff, title_id=inner.pk).success
        assert not AlmanachVacateHolderAction().run(self.staff, title_id=0).success

    def test_player_is_refused_vacate_holder(self) -> None:
        result = AlmanachVacateHolderAction().run(self.player, title_id=self.kingdom.pk)
        assert not result.success

    def test_plant_rung_refuses_parent_title_with_no_seat_domain(self) -> None:
        orphan = Title.objects.create(name="Orphan", tier=TitleTier.BARONY, realm=self.realm)
        result = AlmanachPlantRungAction().run(
            self.staff,
            realm_id=self.realm.pk,
            tier="barony",
            name="Cinderhold",
            parent_title_id=orphan.pk,
        )
        assert not result.success
        assert result.message

    def test_edit_house_replaces_aspects_features_and_succession_law(self) -> None:
        from world.societies.houses.constants import SuccessionDerivation
        from world.societies.houses.models import (
            HouseCharterOption,
            HouseCharterQuestion,
            HouseFeature,
            OrganizationFacet,
            OrganizationFeature,
            SuccessionLaw,
        )

        definition = HouseCharterQuestion.objects.create(name="Quiddity", prompt="Pick one.")
        option_a = HouseCharterOption.objects.create(definition=definition, name="Ember-Touched")
        option_b = HouseCharterOption.objects.create(definition=definition, name="Ashbound")
        feature = HouseFeature.objects.create(
            name="Black Ledger", slug="black-ledger", description="Keeps a debt ledger."
        )
        law = SuccessionLaw.objects.create(
            name="Test Succession", derivation=SuccessionDerivation.PRIMOGENITURE_WEDLOCK
        )

        result = AlmanachEditHouseAction().run(
            self.staff,
            org_id=self.crown.pk,
            facet_option_ids=[option_a.pk],
            feature_ids=[feature.pk],
            default_succession_law_id=law.pk,
        )
        assert result.success, result.message
        self.crown.refresh_from_db()
        assert self.crown.default_succession_law_id == law.pk
        assert list(
            OrganizationFacet.objects.filter(organization=self.crown).values_list(
                "option_id", flat=True
            )
        ) == [option_a.pk]
        assert list(
            OrganizationFeature.objects.filter(organization=self.crown).values_list(
                "feature_id", flat=True
            )
        ) == [feature.pk]

        # Replace with the other option; the first row is gone, the second present.
        result = AlmanachEditHouseAction().run(
            self.staff, org_id=self.crown.pk, facet_option_ids=[option_b.pk]
        )
        assert result.success, result.message
        assert list(
            OrganizationFacet.objects.filter(organization=self.crown).values_list(
                "option_id", flat=True
            )
        ) == [option_b.pk]
        # feature_ids wasn't passed on this call — the earlier feature survives untouched.
        assert list(
            OrganizationFeature.objects.filter(organization=self.crown).values_list(
                "feature_id", flat=True
            )
        ) == [feature.pk]

    def test_edit_house_sets_and_clears_the_patron_from_the_gods_offered(self) -> None:
        """#5110: staff give a house a patron by ``patron_being_id``, one of the active
        public gods of its realm's patron question; a god the question does not offer
        is refused, ``None`` clears it, and an absent kwarg leaves it alone."""
        from world.codex.factories import CodexEntryFactory
        from world.societies.houses.factories import HouseTemplateFactory
        from world.societies.houses.models import HouseCharterQuestion
        from world.worship.factories import WorshippedBeingFactory, WorshipTraditionFactory

        liturgy = WorshipTraditionFactory(name="Church Liturgy")
        veil = WorshippedBeingFactory(
            name="Veil",
            tradition=liturgy,
            codex_entry=CodexEntryFactory(name="Veil", is_public=True),
        )
        occult = WorshippedBeingFactory(
            name="The Fleshreaper",
            codex_entry=CodexEntryFactory(name="The Fleshreaper", is_public=True),
        )
        patron = HouseCharterQuestion.objects.create(
            name="Umbral Patron Deity", prompt="Whom?", sets_patron=True, patron_tradition=liturgy
        )
        HouseTemplateFactory(realm=self.crown.society.realm).charter_questions.add(patron)

        refused = AlmanachEditHouseAction().run(
            self.staff, org_id=self.crown.pk, patron_being_id=occult.pk
        )
        assert not refused.success
        self.crown.refresh_from_db()
        assert self.crown.patron_id is None

        result = AlmanachEditHouseAction().run(
            self.staff, org_id=self.crown.pk, patron_being_id=veil.pk
        )
        assert result.success, result.message
        self.crown.refresh_from_db()
        assert self.crown.patron_id == veil.pk

        # a words-only edit leaves the patron where it was
        result = AlmanachEditHouseAction().run(self.staff, org_id=self.crown.pk, words="Kept.")
        assert result.success, result.message
        self.crown.refresh_from_db()
        assert self.crown.patron_id == veil.pk

        result = AlmanachEditHouseAction().run(
            self.staff, org_id=self.crown.pk, patron_being_id=None
        )
        assert result.success, result.message
        self.crown.refresh_from_db()
        assert self.crown.patron_id is None

    def test_edit_house_replaces_observances_and_refuses_bad_rows(self) -> None:
        """#4206: ``observances`` replaces the house's days wholesale through the
        claim gate's own validator; an absent kwarg leaves them alone."""
        from world.societies.houses.models import OrganizationObservance

        result = AlmanachEditHouseAction().run(
            self.staff,
            org_id=self.crown.pk,
            observances=[
                {"ic_month": 10, "ic_day": 18, "name": "Founding Night", "lore": "The first fire."},
                {"ic_month": 1, "ic_day": 2, "name": "The Vigil"},
            ],
        )
        assert result.success, result.message
        rows = list(OrganizationObservance.objects.filter(organization=self.crown))
        assert [(r.ic_month, r.ic_day, r.name, r.display_order) for r in rows] == [
            (1, 2, "The Vigil", 1),
            (10, 18, "Founding Night", 0),
        ]
        assert rows[1].lore == "The first fire."

        # A words-only edit leaves the days untouched.
        result = AlmanachEditHouseAction().run(self.staff, org_id=self.crown.pk, words="Kept.")
        assert result.success, result.message
        assert OrganizationObservance.objects.filter(organization=self.crown).count() == 2

        # Off the calendar, unnamed, or written twice: refused, nothing written.
        for bad, message in (
            ([{"ic_month": 13, "ic_day": 1, "name": "Nowhen"}], "month"),
            ([{"ic_month": 1, "ic_day": 0, "name": "Nowhen"}], "day"),
            ([{"ic_month": 1, "ic_day": 1, "name": "  "}], "Name"),
            (
                [
                    {"ic_month": 1, "ic_day": 1, "name": "Twice"},
                    {"ic_month": 1, "ic_day": 1, "name": "twice"},
                ],
                "already",
            ),
            ([{"ic_month": "ten", "ic_day": 1, "name": "Nowhen"}], "month"),
        ):
            result = AlmanachEditHouseAction().run(
                self.staff, org_id=self.crown.pk, observances=bad
            )
            assert not result.success, bad
            assert message in result.message, result.message
        assert OrganizationObservance.objects.filter(organization=self.crown).count() == 2

        # An empty list clears them.
        result = AlmanachEditHouseAction().run(self.staff, org_id=self.crown.pk, observances=[])
        assert result.success, result.message
        assert not OrganizationObservance.objects.filter(organization=self.crown).exists()

    def test_swear(self) -> None:
        vassal = OrganizationFactory(name="House Vassal")
        result = AlmanachSwearAction().run(
            self.staff, vassal_org_id=vassal.pk, liege_org_id=self.crown.pk
        )
        assert result.success, result.message
        assert result.data == {"vassal_org_id": vassal.pk, "liege_org_id": self.crown.pk}

    def test_describe_demesne(self) -> None:
        result = AlmanachDescribeDemesneAction().run(
            self.staff,
            domain_id=self.kingdom.seat_domain_id,
            description="A blasted crag ringed in cinderfall.",
            hall_name="The Ember Hall",
            land_shape_names=[],
        )
        assert result.success, result.message
        assert result.data == {"domain_id": self.kingdom.seat_domain_id}

    def test_add_holding(self) -> None:
        kind = HoldingKindFactory()
        result = AlmanachAddHoldingAction().run(
            self.staff, domain_id=self.kingdom.seat_domain_id, holding_kind_id=kind.pk, name=""
        )
        assert result.success, result.message
        assert result.data["domain_id"] == self.kingdom.seat_domain_id

    def test_plan_estate(self) -> None:
        city = AreaFactory()
        result = AlmanachPlanEstateAction().run(
            self.staff,
            org_id=self.crown.pk,
            city_area_id=city.pk,
            name="Ember House",
            description="A cinder-stone townhouse.",
        )
        assert result.success, result.message
        assert result.data["org_id"] == self.crown.pk
        assert "area_id" in result.data

    def test_edit_kin_child(self) -> None:
        parent = KinspersonFactory(family=self.family, name="Consort Alden")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Heir Casella",
            relation="child",
            parent_kinsperson_id=parent.pk,
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message
        assert result.data["org_id"] == self.crown.pk
        heir_id = result.data["kinsperson_id"]

        from world.roster.models import Kinsperson

        heir = Kinsperson.objects.get(pk=heir_id)
        assert heir.family_id == self.family.pk

    def test_edit_kin_child_is_a_born_member_when_no_birth_rule_enrolls_them(self) -> None:
        """#5114: the fallback used to stamp the child ``LEGITIMIZED``, which
        wears the house's taken-in particle. ``self.crown``'s realm has no
        recognition rule, so nothing but the fallback writes this membership."""
        from world.roster.constants import MembershipBasis
        from world.roster.models import FamilyMembership

        parent = KinspersonFactory(family=self.family, name="Consort Alden")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Heir Casella",
            relation="child",
            parent_kinsperson_id=parent.pk,
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message

        rows = FamilyMembership.objects.filter(kinsperson_id=result.data["kinsperson_id"])
        assert [(row.family_id, row.basis, row.is_primary) for row in rows] == [
            (self.family.pk, MembershipBasis.BORN, True)
        ]

    def test_edit_kin_child_born_into_the_house_itself_adds_no_second_membership(self) -> None:
        """#5114: picking the house being added to as the birth house wrote a
        second, non-primary ``BORN`` row in the same family."""
        from world.roster.models import FamilyMembership

        parent = KinspersonFactory(family=self.family, name="Consort Alden")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Heir Casella",
            relation="child",
            parent_kinsperson_id=parent.pk,
            born_into_family_id=self.family.pk,
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message
        assert (
            FamilyMembership.objects.filter(kinsperson_id=result.data["kinsperson_id"]).count() == 1
        )

    def test_edit_kin_child_second_edit_does_not_remint_relation_effects(self) -> None:
        """#3983 review fix 1: an update (``kinsperson_id`` given) touches only
        plain fields — it must never re-run the create-time relation wiring."""
        parent = KinspersonFactory(family=self.family, name="Consort Alden")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Heir Casella",
            relation="child",
            parent_kinsperson_id=parent.pk,
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message
        heir_id = result.data["kinsperson_id"]

        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            kinsperson_id=heir_id,
            name="Heir Casella the Younger",
            is_deceased=False,
            believed_deceased=False,
        )
        assert result.success, result.message

        from world.roster.models import FamilyMembership, Kinsperson, ParentageEdge

        heir = Kinsperson.objects.get(pk=heir_id)
        assert heir.name == "Heir Casella the Younger"
        assert ParentageEdge.objects.filter(child_id=heir_id).count() == 1
        assert FamilyMembership.objects.filter(kinsperson_id=heir_id).count() == 1

    def test_edit_kin_spouse_second_edit_does_not_remint_union(self) -> None:
        """#3983 review fix 1: same guarantee for the ``spouse`` relation."""
        spouse = KinspersonFactory(family=self.family, name="Consort Beatrys")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Duke Aldric",
            relation="spouse",
            spouse_kinsperson_id=spouse.pk,
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message
        duke_id = result.data["kinsperson_id"]

        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            kinsperson_id=duke_id,
            name="Duke Aldric Renamed",
            is_deceased=False,
            believed_deceased=False,
        )
        assert result.success, result.message

        from world.roster.models import Union

        assert Union.objects.filter(members__pk=duke_id).count() == 1

    def test_edit_kin_update_refuses_relation_kwargs(self) -> None:
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Elder Fen",
            relation="head",
            is_deceased=False,
            believed_deceased=False,
            is_household=False,
        )
        assert result.success, result.message
        kin_id = result.data["kinsperson_id"]

        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            kinsperson_id=kin_id,
            name="Elder Fen Renamed",
            relation="head",
            is_deceased=False,
            believed_deceased=False,
        )
        assert not result.success
        assert result.message

    def test_edit_kin_household_ward(self) -> None:
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Ward Tomas",
            relation="ward",
            is_deceased=False,
            believed_deceased=False,
            is_household=True,
        )
        assert result.success, result.message
        assert "vacancy_id" in result.data

        from world.societies.models import Vacancy

        vacancy = Vacancy.objects.get(pk=result.data["vacancy_id"])
        # The ward's own row, titled by the ward (#3983 review I2): Vacancy is
        # unique on (organization, name), so a shared "Ward" title made the
        # second ward take the first's place.
        assert vacancy.name == "Ward: Ward Tomas"
        assert vacancy.holder_kinsperson_id == result.data["kinsperson_id"]

    def test_edit_kin_position_posts_an_open_slot_with_nobody_in_it(self) -> None:
        """#3983 ruling I2: "Master-at-arms · position · open" — a titled
        post, not an NPC named after the job."""
        result = AlmanachEditKinAction().run(
            self.staff, org_id=self.crown.pk, name="Master-at-arms", relation="position"
        )
        assert result.success, result.message
        assert "kinsperson_id" not in result.data

        from world.roster.models import Kinsperson
        from world.societies.models import Vacancy

        vacancy = Vacancy.objects.get(pk=result.data["vacancy_id"])
        assert vacancy.name == "Master-at-arms"
        assert vacancy.holder_kinsperson_id is None
        assert vacancy.is_open
        assert not Kinsperson.objects.filter(name="Master-at-arms").exists()

    def test_edit_kin_position_needs_a_title(self) -> None:
        result = AlmanachEditKinAction().run(
            self.staff, org_id=self.crown.pk, name="  ", relation="position"
        )
        assert not result.success
        assert result.message == "Name the position."

    def test_edit_kin_unnamed_ward_says_ward(self) -> None:
        """#3983 review N3: the refusal names the row it means — a position's
        own refusal (above) says "position", a ward's says "ward"."""
        result = AlmanachEditKinAction().run(
            self.staff, org_id=self.crown.pk, name="", relation="ward", is_household=True
        )
        assert not result.success
        assert result.message == "Name the ward."

    def test_edit_kin_mother_is_anchored_to_a_relative(self) -> None:
        """#3983 review I3: every relation is written relative to somebody.
        Without the anchor the node had no edge and no membership, so the
        tree never listed it and nothing could reach it again."""
        from world.roster.models import FamilyMembership, Kinsperson, ParentageEdge

        heir = KinspersonFactory(family=self.family, name="Heir Casella")
        refused = AlmanachEditKinAction().run(
            self.staff, org_id=self.crown.pk, name="Dowager Fiamma", relation="mother"
        )
        assert not refused.success

        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Dowager Fiamma",
            relation="mother",
            relative_kinsperson_id=heir.pk,
        )
        assert result.success, result.message
        mother = Kinsperson.objects.get(pk=result.data["kinsperson_id"])
        assert ParentageEdge.objects.filter(child=heir, parent=mother).exists()
        membership = FamilyMembership.objects.get(kinsperson=mother, family=self.family)
        assert membership.basis == MembershipBasis.BORN

    def test_edit_kin_sibling_shares_the_relatives_parents(self) -> None:
        from world.roster.models import Kinsperson, ParentageEdge
        from world.roster.services.kinship import record_parentage

        parent = KinspersonFactory(family=self.family, name="Dowager Fiamma")
        heir = KinspersonFactory(family=self.family, name="Heir Casella")
        record_parentage(child=heir, parent=parent)

        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Second Son",
            relation="sibling",
            relative_kinsperson_id=heir.pk,
        )
        assert result.success, result.message
        sibling = Kinsperson.objects.get(pk=result.data["kinsperson_id"])
        assert ParentageEdge.objects.filter(child=sibling, parent=parent).exists()

    def test_edit_kin_sibling_of_a_parentless_relative_is_refused(self) -> None:
        orphan = KinspersonFactory(family=self.family, name="Orphan")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Second Son",
            relation="sibling",
            relative_kinsperson_id=orphan.pk,
        )
        assert not result.success

    def test_edit_kin_grandparent_needs_a_parent_to_hang_from(self) -> None:
        from world.roster.models import Kinsperson, ParentageEdge
        from world.roster.services.kinship import record_parentage

        childless = KinspersonFactory(family=self.family, name="Childless")
        refused = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Old Nonna",
            relation="grandparent",
            relative_kinsperson_id=childless.pk,
        )
        assert not refused.success

        parent = KinspersonFactory(family=self.family, name="Dowager Fiamma")
        heir = KinspersonFactory(family=self.family, name="Heir Casella")
        record_parentage(child=heir, parent=parent)
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            name="Old Nonna",
            relation="grandparent",
            relative_kinsperson_id=parent.pk,
        )
        assert result.success, result.message
        nonna = Kinsperson.objects.get(pk=result.data["kinsperson_id"])
        assert ParentageEdge.objects.filter(child=parent, parent=nonna).exists()

    def test_plant_rung_at_the_realm_root(self) -> None:
        """#3983 I9: a realm with no ladder at all has to start somewhere —
        a rung with no parent is planted at the realm root."""
        result = AlmanachPlantRungAction().run(
            self.staff, realm_id=self.realm.pk, tier="kingdom", name="Cinderus"
        )
        assert result.success, result.message
        planted = Title.objects.get(pk=result.data["title_id"])
        assert planted.tier == TitleTier.KINGDOM
        assert planted.seat_domain.area.parent.parent.parent.parent is None

    def test_plant_rung_refuses_a_tier_that_does_not_nest(self) -> None:
        """#3983 review M7: a county under a barony is an Atlas-level
        violation; it used to escape as a bare ValidationError."""
        barony = plant_rung(
            realm=self.realm, tier=TitleTier.BARONY, name="Cinderhold", parent_title=self.kingdom
        )
        result = AlmanachPlantRungAction().run(
            self.staff,
            realm_id=self.realm.pk,
            tier="county",
            name="Impossible",
            parent_title_id=barony.pk,
        )
        assert not result.success
        assert result.message

    def test_edit_kin_update_only_age_leaves_other_fields_untouched(self) -> None:
        """#3983 Task 10 fold-in: a plain field changes ONLY when its kwarg
        was actually passed — an update sending only ``age`` must not blank
        the name, clear the gender, or reset ``is_deceased``."""
        gender = GenderFactory()
        kin = KinspersonFactory(
            family=self.family, name="Elder Fen", gender=gender, is_deceased=True
        )
        result = AlmanachEditKinAction().run(
            self.staff, org_id=self.crown.pk, kinsperson_id=kin.pk, age=42
        )
        assert result.success, result.message

        kin.refresh_from_db()
        assert kin.age == 42
        assert kin.name == "Elder Fen"
        assert kin.gender_id == gender.pk
        assert kin.is_deceased is True

    def test_edit_kin_update_believed_deceased_false_clears_it(self) -> None:
        """#3983 Task 10 fold-in: an explicit ``believed_deceased=False`` is
        honored (not just a truthy value) since the update path checks for
        the kwarg's presence, not its truthiness."""
        kin = KinspersonFactory(family=self.family, name="Elder Fen", believed_deceased=True)
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            kinsperson_id=kin.pk,
            believed_deceased=False,
        )
        assert result.success, result.message

        kin.refresh_from_db()
        assert kin.believed_deceased is False

    def test_edit_kin_update_refuses_foreign_kinsperson(self) -> None:
        """#3983 Task 10 fold-in: a kinsperson whose ``family_id`` isn't this
        house's own family is refused, never silently edited."""
        other_family = FamilyFactory(name="House Outsider")
        stranger = KinspersonFactory(family=other_family, name="Stranger")
        result = AlmanachEditKinAction().run(
            self.staff,
            org_id=self.crown.pk,
            kinsperson_id=stranger.pk,
            age=10,
        )
        assert not result.success
        assert result.message


class AlmanachLayOutActionTests(TestCase):
    """The staff lay-out verb (#4983 slice 2, #4986): preview writes nothing, commit plants."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.areas.tests.test_worldmap import tiny_map
        from world.areas.worldmap.models import TerrainPip
        from world.areas.worldmap.services import (
            create_region_map,
            import_region_map_file,
            set_footprint,
        )
        from world.character_creation.factories import RealmFactory
        from world.npc_services.models import NameCulture, NameCultureEntry, NamePart
        from world.societies.houses.almanach import plant_rung, rung_area_for_title
        from world.societies.houses.constants import TitleTier

        cls.staff = _staff_actor("LayoutStaff")
        cls.player = _player_actor("LayoutPlayer")
        cls.realm = RealmFactory(name="Layout Realm")
        culture = NameCulture.objects.create(name="Layout culture", realm=cls.realm)
        for value in ("Ashford", "Brackwater", "Coldharbour", "Dunmere", "Eastwold", "Fennick"):
            NameCultureEntry.objects.create(culture=culture, part=NamePart.PLACE, value=value)
        region = create_region_map(name="Layoutland", anchor_x=0, anchor_y=0, width_cells=2)
        import_region_map_file(region=region, file_name="t.map", data=tiny_map().encode())
        cls.kingdom = plant_rung(realm=cls.realm, tier=TitleTier.KINGDOM, name="Layout Crown")
        outline = sorted(
            (x, y)
            for x, y in TerrainPip.objects.filter(region=region).values_list("x", "y")
            if x < 10
        )
        set_footprint(area=rung_area_for_title(cls.kingdom), add=outline)

    def test_preview_reports_and_writes_nothing(self) -> None:
        from world.societies.houses.models import Title

        before = Title.objects.count()
        result = AlmanachLayOutAction().run(
            self.staff,
            realm_id=self.realm.pk,
            layout="kingdom Layout Crown | duchies 2",
            commit=False,
        )
        assert result.success, result.message
        assert result.data["wrote"] is False
        assert len(result.data["kingdoms"][0]["duchies"]) == 2
        assert Title.objects.count() == before
        assert "Previewed" in result.message

    def test_commit_plants_and_a_bad_line_is_a_refusal(self) -> None:
        from world.societies.houses.constants import TitleTier
        from world.societies.houses.models import Title

        result = AlmanachLayOutAction().run(
            self.staff,
            realm_id=self.realm.pk,
            layout="kingdom Layout Crown | duchies 2",
            commit=True,
        )
        assert result.success, result.message
        assert Title.objects.filter(realm=self.realm, tier=TitleTier.DUCHY).count() == 2
        assert "Laid out" in result.message
        refused = AlmanachLayOutAction().run(
            self.staff, realm_id=self.realm.pk, layout="kingdom Nowhere | mystery", commit=True
        )
        assert not refused.success
        assert refused.message.startswith("line 1:")
        player = AlmanachLayOutAction().run(
            self.player, realm_id=self.realm.pk, layout="kingdom Layout Crown", commit=False
        )
        assert not player.success
