"""Journeys for a new room feature after the old one is gone, and for the limits on a kind.

Ysmay owns the Workroom. Hobb pays. The warden is staff. A room keeps one feature row, and a
removed feature leaves that row behind. A dissolved Sanctum keeps it, since its threads and
payouts hang off it. Every other kind gives the room back.
"""

from __future__ import annotations

from pathlib import Path
import tempfile

from django.test import tag
from django.utils import timezone

from core_management.grid_export import export_grid_bundles
from core_management.grid_import import load_grid_bundles
from core_management.tests._grid_fixtures import build_sample_grid
from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.agriculture.models import CropType, FieldDetails
from world.buildings.factories import BuildingFactory, BuildingKindFactory
from world.currency.services import get_or_create_purse, transfer
from world.items.crafting.models import LabStationDetails
from world.items.crafting.station import _max_durability_for_level
from world.locations.constants import HolderType
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import ResonanceFactory
from world.magic.models.sanctum import SanctumDetails, SanctumOwnerMode
from world.projects.constants import ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.constants import (
    VAULT_MAX_ITEMS_PER_LEVEL,
    RoomFeatureInstallMechanism,
    RoomFeatureOwnerType,
    RoomFeatureServiceStrategy,
)
from world.room_features.factories import (
    RoomFeatureInstanceFactory,
    RoomFeatureKindFactory,
    RoomFeatureKindOwnerTypeFactory,
)
from world.room_features.models import (
    RoomFeatureInstance,
    RoomFeatureKind,
    VaultAccessEntry,
    VaultDetails,
)
from world.room_features.seeds import (
    ensure_brig_kind,
    ensure_captains_quarters_kind,
    ensure_lab_kind,
    ensure_siege_deck_kind,
    ensure_social_hub_kind,
    ensure_vault_kind,
)
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    OrganizationTypeFactory,
)
from world.societies.houses.factories import DomainHoldingFactory
from world.societies.houses.models import DomainHolding
from world.traits.factories import CheckOutcomeFactory
from world.worship.factories import WorshippedBeingFactory

OLD_SANCTUM = "This room still holds its old Sanctum. Nothing new can be built here."
BEGINS = "A project to raise the {} to level {} begins."


@tag("regression")
class ARoomTakesANewFeature(JourneyCase):
    """Regression for #5988. A removed feature no longer blocks the room for good."""

    def setUp(self) -> None:
        super().setUp()
        CheckOutcomeFactory(name="Success", success_level=1)
        self.room = self.make_room("The Workroom")
        RoomProfileFactory(objectdb=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.warden = self.make_player("Warden", room=self.room)
        self.warden.db_account.is_staff = True
        self.warden.db_account.save()
        LocationOwnershipFactory(
            on_room=True,
            room_profile=self.profile,
            holder_persona=self.ysmay.sheet_data.primary_persona,
        )
        self.lab = ensure_lab_kind()
        self.board = RoomFeatureKindFactory(
            name="Notice Board",
            service_strategy=RoomFeatureServiceStrategy.NOTICE_BOARD,
            install_mechanism=RoomFeatureInstallMechanism.PROJECT,
        )

    @property
    def profile(self) -> RoomProfile:
        return RoomProfile.objects.get(pk=self.room.pk)

    def staff(self, key: str, **kwargs: object) -> str:
        return self.web(self.warden, key, room_id=self.room.pk, **kwargs).detail.message

    def start(self, kind: RoomFeatureKind, level: int = 1) -> str:
        return self.web(
            self.ysmay,
            "start_room_feature_project",
            room_profile=self.profile,
            feature_kind=kind,
            target_level=level,
        ).detail.message

    def hobb_pays_and_the_work_ends(self) -> None:
        project = Project.objects.exclude(status=ProjectStatus.COMPLETED).order_by("-pk").first()
        coppers = project.threshold_target * 100
        transfer(
            amount=coppers,
            reason="a purse for the journey",
            to_purse=get_or_create_purse(self.hobb.sheet_data),
        )
        self.telnet(self.hobb, f"project/donate {project.pk}={coppers}")
        scan_active_projects()

    def standing(self) -> tuple[int, int] | None:
        row = RoomFeatureInstance.objects.filter(room_profile=self.profile).active().first()
        return None if row is None else (row.feature_kind_id, row.level)

    def old_feature_is_removed(self) -> None:
        self.assertEqual(
            self.staff("staff_install_room_feature", kind="Lab"), "Lab installed at level 1."
        )
        self.staff("staff_remove_room_feature")
        self.assertIsNone(self.standing())

    def test_the_same_kind_goes_back_in(self) -> None:
        self.old_feature_is_removed()

        self.assertIn(BEGINS.format("Lab", 1), self.telnet(self.ysmay, "lab install"))
        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (self.lab.pk, 1))
        station = LabStationDetails.objects.get(feature_instance_id=self.room.pk)
        self.assertEqual(station.durability, station.max_durability)

    def test_another_kind_takes_the_room(self) -> None:
        self.old_feature_is_removed()

        self.assertEqual(self.start(self.board), BEGINS.format("Notice Board", 1))
        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (self.board.pk, 1))
        self.assertFalse(LabStationDetails.objects.exists())

    def test_staff_can_put_another_kind_in(self) -> None:
        self.old_feature_is_removed()

        self.assertEqual(
            self.staff("staff_install_room_feature", kind="Notice Board"),
            "Notice Board installed at level 1.",
        )
        self.assertEqual(self.standing(), (self.board.pk, 1))

    def test_a_shrine_takes_a_room_whose_old_feature_is_gone(self) -> None:
        self.old_feature_is_removed()
        WorshippedBeingFactory(name="The Shepherd")

        self.assertEqual(
            self.web(self.ysmay, "shrine_found", being_name="The Shepherd").detail.message,
            "You found a shrine of The Shepherd here.",
        )
        self.assertFalse(LabStationDetails.objects.exists())

    def test_an_upgrade_already_being_paid_for_puts_the_removed_feature_back(self) -> None:
        self.assertEqual(
            self.staff("staff_install_room_feature", kind="Lab"), "Lab installed at level 1."
        )
        station = LabStationDetails.objects.get(feature_instance_id=self.room.pk)
        station.durability = 1
        station.save(update_fields=["durability"])
        self.assertEqual(self.start(self.lab, level=2), BEGINS.format("Lab", 2))
        self.staff("staff_remove_room_feature")

        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (self.lab.pk, 2))
        station = LabStationDetails.objects.get(feature_instance_id=self.room.pk)
        self.assertEqual(station.durability, station.max_durability)

    def test_a_lab_that_returns_at_its_higher_level_has_that_levels_station(self) -> None:
        """Two upgrades were open. The higher one ended before staff removed the Lab."""
        self.staff("staff_install_room_feature", kind="Lab")
        self.assertEqual(self.start(self.lab, level=2), BEGINS.format("Lab", 2))
        self.staff("staff_install_room_feature", kind="Lab", target_level=3)
        self.staff("staff_remove_room_feature")

        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (self.lab.pk, 3))
        station = LabStationDetails.objects.get(feature_instance_id=self.room.pk)
        self.assertEqual(station.durability, station.max_durability)
        self.assertEqual(station.max_durability, _max_durability_for_level(3))

    def test_a_vault_an_upgrade_brings_back_keeps_its_founder_and_its_access_list(self) -> None:
        kind = RoomFeatureKindFactory(
            name="Vault", service_strategy=RoomFeatureServiceStrategy.VAULT
        )
        vault = RoomFeatureInstanceFactory(room_profile=self.profile, feature_kind=kind)
        founder = self.hobb.sheet_data.primary_persona
        details = VaultDetails.objects.create(feature_instance=vault, founder_persona=founder)
        entry = VaultAccessEntry.objects.create(
            vault_details=details,
            holder_type=HolderType.PERSONA,
            holder_persona=self.warden.sheet_data.primary_persona,
            added_by=founder,
        )
        self.assertEqual(self.start(kind, level=2), BEGINS.format("Vault", 2))
        self.staff("staff_remove_room_feature")

        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (kind.pk, 2))
        details = VaultDetails.objects.get(feature_instance_id=self.room.pk)
        self.assertEqual(details.founder_persona, founder)
        self.assertEqual(details.max_items, 2 * VAULT_MAX_ITEMS_PER_LEVEL)
        self.assertTrue(VaultAccessEntry.objects.filter(pk=entry.pk).exists())

    def test_a_new_vault_begun_at_level_two_is_the_new_founders(self) -> None:
        kind = RoomFeatureKindFactory(
            name="Vault",
            service_strategy=RoomFeatureServiceStrategy.VAULT,
            install_mechanism=RoomFeatureInstallMechanism.PROJECT,
        )
        vault = RoomFeatureInstanceFactory(room_profile=self.profile, feature_kind=kind)
        VaultDetails.objects.create(
            feature_instance=vault, founder_persona=self.hobb.sheet_data.primary_persona
        )
        self.staff("staff_remove_room_feature")
        self.assertEqual(self.start(kind, level=2), BEGINS.format("Vault", 2))

        self.hobb_pays_and_the_work_ends()

        self.assertEqual(self.standing(), (kind.pk, 2))
        details = VaultDetails.objects.get(feature_instance_id=self.room.pk)
        self.assertEqual(details.founder_persona, self.ysmay.sheet_data.primary_persona)

    def test_a_removed_vault_or_field_loses_its_details_when_replaced(self) -> None:
        vault = RoomFeatureInstanceFactory(
            room_profile=self.profile,
            feature_kind=RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.VAULT),
            dissolved_at=timezone.now(),
        )
        details = VaultDetails.objects.create(
            feature_instance=vault, founder_persona=self.ysmay.sheet_data.primary_persona
        )
        VaultAccessEntry.objects.create(
            vault_details=details,
            holder_type=HolderType.PERSONA,
            holder_persona=self.hobb.sheet_data.primary_persona,
            added_by=self.ysmay.sheet_data.primary_persona,
        )
        self.staff("staff_install_room_feature", kind="Notice Board")
        self.assertEqual(self.standing(), (self.board.pk, 1))
        self.assertFalse(VaultDetails.objects.exists())
        self.assertFalse(VaultAccessEntry.objects.exists())

        RoomFeatureInstance.objects.get(room_profile=self.profile).delete()
        field = RoomFeatureInstanceFactory(
            room_profile=self.profile,
            feature_kind=RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.FIELD),
            dissolved_at=timezone.now(),
        )
        crop = CropType.objects.create(name="Barley", base_production=1)
        plot = FieldDetails.objects.create(
            feature_instance=field, crop_type=crop, uncollected_pool=40
        )
        holding = DomainHoldingFactory(field=plot)
        self.staff("staff_install_room_feature", kind="Notice Board")
        self.assertEqual(self.standing(), (self.board.pk, 1))
        self.assertFalse(FieldDetails.objects.exists())
        self.assertIsNone(DomainHolding.objects.get(pk=holding.pk).field_id)

    def test_every_kind_but_a_sanctum_gives_the_room_back(self) -> None:
        kept = []
        for strategy in RoomFeatureServiceStrategy:
            RoomFeatureInstance.objects.filter(room_profile=self.profile).delete()
            kind = RoomFeatureKind.objects.filter(service_strategy=strategy).first()
            RoomFeatureInstanceFactory(
                room_profile=self.profile,
                feature_kind=kind or RoomFeatureKindFactory(service_strategy=strategy),
                dissolved_at=timezone.now(),
            )
            self.staff("staff_install_room_feature", kind="Notice Board")
            if self.standing() != (self.board.pk, 1):
                kept.append(strategy)
        self.assertEqual(kept, [RoomFeatureServiceStrategy.SANCTUM])

    def test_the_limits_the_game_seeds_apply_to_a_players_install(self) -> None:
        vessel_only = (ensure_siege_deck_kind, ensure_captains_quarters_kind, ensure_brig_kind)
        for ensure in vessel_only:
            kind = ensure()
            self.assertEqual(
                self.start(kind),
                f"The {kind.name} can only be built in a building of this kind: Vessel.",
            )

        house = OrganizationFactory(
            name="House Vell", org_type=OrganizationTypeFactory(name="noble_family")
        )
        OrganizationMembershipFactory(
            organization=house, persona=self.ysmay.sheet_data.primary_persona, rank=1
        )
        hall = RoomProfileFactory()
        LocationOwnershipFactory(
            on_room=True,
            room_profile=hall,
            holder_type=HolderType.ORGANIZATION,
            holder_persona=None,
            holder_organization=house,
        )
        for ensure, owners in (
            (ensure_vault_kind, "a person"),
            (ensure_social_hub_kind, "a person or a trade guild"),
        ):
            kind = ensure()
            answer = self.web(
                self.ysmay,
                "start_room_feature_project",
                room_profile=hall,
                feature_kind=kind,
                target_level=1,
            )
            self.assertEqual(
                answer.detail.message,
                f"The {kind.name} can only be built in a room owned by {owners}.",
            )
        self.assertFalse(Project.objects.exists())

    def test_a_grid_import_replaces_a_removed_feature_and_leaves_an_old_sanctum(self) -> None:
        grid = build_sample_grid()
        for profile in (grid.market, grid.taproom):
            RoomFeatureInstanceFactory(room_profile=profile, feature_kind=self.board)
        with tempfile.TemporaryDirectory() as folder:
            export_grid_bundles(Path(folder))
            removed = RoomFeatureInstance.objects.get(room_profile=grid.market)
            removed.dissolved_at = timezone.now()
            removed.save(update_fields=["dissolved_at"])
            RoomFeatureInstance.objects.get(room_profile=grid.taproom).delete()
            sanctum_kind = RoomFeatureKindFactory(
                name="Sanctum", service_strategy=RoomFeatureServiceStrategy.SANCTUM
            )
            RoomFeatureInstanceFactory(
                room_profile=grid.taproom, feature_kind=sanctum_kind, dissolved_at=timezone.now()
            )

            result = load_grid_bundles(Path(folder))

        active = RoomFeatureInstance.objects.active()
        self.assertEqual(
            list(active.values_list("room_profile_id", "feature_kind_id")),
            [(grid.market.pk, self.board.pk)],
        )
        self.assertIn(
            f"room arx-city/golden-hart-taproom: bundle 'Notice Board' was skipped. {OLD_SANCTUM}",
            result.reports,
        )

    def test_a_dissolved_sanctum_keeps_the_room_before_anyone_pays(self) -> None:
        sanctum_kind = RoomFeatureKindFactory(
            name="Sanctum", service_strategy=RoomFeatureServiceStrategy.SANCTUM
        )
        instance = RoomFeatureInstanceFactory(
            room_profile=self.profile, feature_kind=sanctum_kind, dissolved_at=timezone.now()
        )
        sanctum = SanctumDetails.objects.create(
            feature_instance=instance,
            resonance_type=ResonanceFactory(),
            owner_mode=SanctumOwnerMode.PERSONAL,
            founder_character_sheet=self.ysmay.sheet_data,
        )

        self.assertEqual(self.start(self.board), OLD_SANCTUM)
        self.assertIn(OLD_SANCTUM, self.telnet(self.ysmay, "lab install"))
        self.assertEqual(self.staff("staff_install_room_feature", kind="Notice Board"), OLD_SANCTUM)

        self.assertFalse(Project.objects.exists())
        self.assertIsNone(self.standing())
        self.assertTrue(SanctumDetails.objects.filter(pk=sanctum.pk).exists())

    def test_a_limit_on_building_kinds_stops_an_install(self) -> None:
        tower = BuildingKindFactory(name="Tower")
        self.board.allowed_building_kinds.add(tower)
        refused = "The Notice Board can only be built in a building of this kind: Tower."

        self.assertEqual(self.start(self.board), refused)  # no building at all
        building = BuildingFactory(kind=BuildingKindFactory(name="Cottage"))
        profile = self.profile
        profile.area = building.area
        profile.save()
        self.assertEqual(self.start(self.board), refused)
        self.assertFalse(Project.objects.exists())

        building.kind = tower
        building.save()
        self.assertEqual(self.start(self.board), BEGINS.format("Notice Board", 1))

    def test_a_limit_on_owners_stops_an_install_but_no_upgrade_and_not_staff(self) -> None:
        RoomFeatureKindOwnerTypeFactory(
            feature_kind=self.board, owner_type=RoomFeatureOwnerType.ORGANIZATION_NOBLE
        )
        RoomFeatureKindOwnerTypeFactory(
            feature_kind=self.board, owner_type=RoomFeatureOwnerType.ORGANIZATION_COVENANT
        )
        self.assertEqual(
            self.start(self.board),
            "The Notice Board can only be built in a room owned by a noble house or a covenant.",
        )
        self.assertFalse(Project.objects.exists())

        self.assertEqual(
            self.staff("staff_install_room_feature", kind="Notice Board"),
            "Notice Board installed at level 1.",
        )
        self.assertEqual(self.start(self.board, level=2), BEGINS.format("Notice Board", 2))
