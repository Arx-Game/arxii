"""Journeys for a new room feature after the old one is gone, and for the limits on a kind.

Ysmay owns the Workroom. Hobb pays. The warden is staff. A room keeps one feature row, and a
removed feature leaves that row behind. A dissolved Sanctum keeps it, since its threads and
payouts hang off it. Every other kind gives the room back.
"""

from __future__ import annotations

from django.test import tag
from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.buildings.factories import BuildingFactory, BuildingKindFactory
from world.currency.services import get_or_create_purse, transfer
from world.items.crafting.models import LabStationDetails
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import ResonanceFactory
from world.magic.models.sanctum import SanctumDetails, SanctumOwnerMode
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.constants import (
    RoomFeatureInstallMechanism,
    RoomFeatureOwnerType,
    RoomFeatureServiceStrategy,
)
from world.room_features.factories import (
    RoomFeatureInstanceFactory,
    RoomFeatureKindFactory,
    RoomFeatureKindOwnerTypeFactory,
)
from world.room_features.models import RoomFeatureInstance, RoomFeatureKind
from world.room_features.seeds import ensure_lab_kind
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
        project = Project.objects.order_by("-pk").first()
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
