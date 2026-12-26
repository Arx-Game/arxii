"""Journeys for a being's holy places and the rites done in a scene (#5697).

Ysmay owns the Nave and has the chapel house's credit; Hobb owns nothing there. Each founds,
dissolves, dedicates or revokes through the actions the web dispatches, and performs a rite in
a live scene. The gates are those of ``docs/systems/worship.md`` ("Consecration services"):
founding is "on holding the place, never on payment", a room has one feature slot, a building
one active dedication, and "Holding one room inside the building is not holding the building."
"""

from __future__ import annotations

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.action_points.factories import ActionPointPoolFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.buildings.factories import BuildingFactory
from world.buildings.models import Building
from world.checks.test_helpers import force_check_outcome
from world.locations.constants import HolderType, LocationParentType
from world.locations.models import LocationOwnership
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.factories import CheckOutcomeFactory
from world.worship.consecration_services import shrine_at, temple_over
from world.worship.constants import BeingResonanceTier, RiteTier
from world.worship.factories import (
    BeingResonanceFactory,
    RiteKindFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
)
from world.worship.models import DevotionStanding, TempleDedication, WorshipRitePerformance

NOT_HELD = "You do not hold this place."
TAKEN = "This place already has a feature or a dedication."


class TendingAHolyPlace(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.nave = self.make_room("The Nave")
        building = BuildingFactory()
        RoomProfileFactory(objectdb=self.nave, area=building.area)
        self.building_pk = building.pk
        self.ysmay = self.make_player("Ysmay", room=self.nave)
        self.hobb = self.make_player("Hobb", room=self.nave)
        WorshippedBeingFactory(name="The Shepherd")
        WorshippedBeingFactory(name="The Tide")

    def _nave(self) -> RoomProfile:
        return RoomProfile.objects.get(pk=self.nave.pk)

    def _owns_the_nave(self, character) -> None:
        LocationOwnership.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=self._nave(),
            holder_type=HolderType.PERSONA,
            holder_persona=character.sheet_data.primary_persona,
        )

    def _told(self, character, key: str, being: str = "") -> str:
        kwargs = {"being_name": being} if being else {}
        return self.web(character, key, **kwargs).detail.message

    def test_a_shrine_is_founded_by_who_owns_the_room_and_gives_the_room_back(self) -> None:
        self._owns_the_nave(self.ysmay)
        self.assertEqual(self._told(self.hobb, "shrine_found", "The Shepherd"), NOT_HELD)
        self.assertIsNone(shrine_at(self._nave()))

        self.assertEqual(
            self._told(self.ysmay, "shrine_found", "the shepherd"),
            "You found a shrine of The Shepherd here.",
        )
        shrine = shrine_at(self._nave())
        self.assertEqual(shrine.being.name, "The Shepherd")
        self.assertEqual(shrine.founder_character_sheet, self.ysmay.sheet_data)
        self.assertEqual(self._told(self.ysmay, "shrine_found", "The Tide"), TAKEN)

        self.assertEqual(self._told(self.hobb, "shrine_dissolve"), NOT_HELD)
        self.assertEqual(shrine_at(self._nave()).being.name, "The Shepherd")
        self.assertEqual(
            self._told(self.ysmay, "shrine_dissolve"), "The shrine of The Shepherd is dissolved."
        )
        self.assertIsNone(shrine_at(self._nave()))
        self.assertEqual(
            self._told(self.ysmay, "shrine_found", "The Tide"),
            "You found a shrine of The Tide here.",
        )
        self.assertEqual(shrine_at(self._nave()).being.name, "The Tide")

    def test_a_room_that_holds_another_feature_takes_no_shrine(self) -> None:
        self._owns_the_nave(self.ysmay)
        RoomFeatureInstanceFactory(
            room_profile=self._nave(), feature_kind=RoomFeatureKindFactory(name="Library")
        )

        self.assertEqual(self._told(self.ysmay, "shrine_found", "The Shepherd"), TAKEN)
        self.assertIsNone(shrine_at(self._nave()))

    def test_a_temple_is_dedicated_by_who_holds_the_whole_building(self) -> None:
        self._owns_the_nave(self.hobb)
        self.assertEqual(self._told(self.hobb, "temple_dedicate", "The Shepherd"), NOT_HELD)
        building = Building.objects.get(pk=self.building_pk)
        building.owner_persona = self.ysmay.sheet_data.primary_persona
        building.save(update_fields=["owner_persona"])

        self.assertEqual(
            self._told(self.ysmay, "temple_dedicate", "The Shepherd"),
            f"You dedicate {building.area.name} as a temple of The Shepherd.",
        )
        self.assertEqual(temple_over(self._nave()).being.name, "The Shepherd")
        self.assertEqual(self._told(self.ysmay, "temple_dedicate", "The Tide"), TAKEN)

        self.assertEqual(self._told(self.hobb, "temple_revoke"), NOT_HELD)
        self.assertEqual(
            self._told(self.ysmay, "temple_revoke"),
            "The temple of The Shepherd is no longer dedicated.",
        )
        self._told(self.ysmay, "temple_dedicate", "The Tide")
        self.assertEqual(temple_over(self._nave()).being.name, "The Tide")
        # The first dedication is kept as history.
        self.assertEqual(TempleDedication.objects.count(), 2)

    def test_the_holder_of_the_buildings_ground_dedicates_it_too(self) -> None:
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=Building.objects.get(pk=self.building_pk).area,
            holder_type=HolderType.PERSONA,
            holder_persona=self.hobb.sheet_data.primary_persona,
        )

        self.assertEqual(
            self._told(self.hobb, "temple_dedicate", "The Tide"),
            f"You dedicate {Building.objects.get(pk=self.building_pk).area.name} as a temple of "
            "The Tide.",
        )
        self.assertEqual(temple_over(self._nave()).being.name, "The Tide")

    def test_a_yard_outside_any_building_is_no_temple(self) -> None:
        building = Building.objects.get(pk=self.building_pk)
        building.owner_persona = self.ysmay.sheet_data.primary_persona
        building.save(update_fields=["owner_persona"])
        self._told(self.ysmay, "temple_dedicate", "The Shepherd")
        yard = self.make_room("The Yard")
        RoomProfileFactory(objectdb=yard, area=AreaFactory(level=AreaLevel.NEIGHBORHOOD))
        self.ysmay.location = yard

        self.assertEqual(
            self._told(self.ysmay, "temple_dedicate", "The Tide"),
            "This room is not inside a building.",
        )
        # Nor does the dedication next door reach it.
        self.assertIsNone(temple_over(RoomProfile.objects.get(pk=yard.pk)))
        self.assertEqual(TempleDedication.objects.count(), 1)


class PerformingARiteInAScene(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.chapel = self.make_room("The Chapel")
        profile = RoomProfileFactory(objectdb=self.chapel)
        self.ysmay = self.make_player("Ysmay", room=self.chapel)
        self.hobb = self.make_player("Hobb", room=self.chapel)
        scene = SceneFactory(location=profile, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.ysmay))
        for character in (self.ysmay, self.hobb):
            ActionPointPoolFactory(character=character.sheet_data, current=10, maximum=10)
        being = WorshippedBeingFactory(name="The Shepherd")
        resonance = BeingResonanceFactory(
            being=being, resonance__name="Hearth", tier=BeingResonanceTier.ASSOCIATED
        )
        self.success = CheckOutcomeFactory(name="Success", success_level=1)
        WorshipRiteTierAwardFactory(
            tier=RiteTier.DEVOTIONAL, outcome_tier=self.success, resonance_amount=4, favor_amount=2
        )
        for name, tier in (
            ("The Long Watch", RiteTier.DEVOTIONAL),
            ("The Short Watch", RiteTier.DEVOTIONAL),
            ("The Walk of Ash", RiteTier.PERILOUS),
        ):
            WorshipRiteFactory(
                being=being, kind=RiteKindFactory(tier=tier), name=name, resonance=resonance
            )

    def _performs(self, character, name: str):
        with force_check_outcome(self.success):
            return self.web(character, "worship_rite", rite_name=name).detail

    def _favor(self) -> int:
        standings = DevotionStanding.objects.filter(character_sheet=self.ysmay.sheet_data)
        return sum(standings.values_list("favor", flat=True))

    def test_she_is_told_what_it_earned_and_that_a_rite_marks_her_once_a_week(self) -> None:
        told = self._performs(self.ysmay, "the long watch").message
        self.assertIn("You perform The Long Watch in the name of The Shepherd: Success.", told)
        self.assertIn("+4 Hearth resonance.", told)
        self.assertEqual(self._favor(), 2)

        told = self._performs(self.ysmay, "The Long Watch").message
        self.assertIn("+4 Hearth resonance.", told)
        self.assertIn("The Shepherd has already rewarded this rite from you this week.", told)
        self.assertEqual(self._favor(), 2)

        # Another of the being's rites earns its own favor in the same week.
        self.assertNotIn("already rewarded", self._performs(self.ysmay, "The Short Watch").message)
        self.assertEqual(self._favor(), 4)

    def test_she_is_told_why_a_rite_cannot_be_performed(self) -> None:
        for character, name, line in (
            (self.ysmay, "The Lost Hymn", "No such rite."),
            (
                self.ysmay,
                "The Walk of Ash",
                "That rite is a ceremony. Open a ceremony in the being's name.",
            ),
            # Hobb is in the room and has never entered its scene.
            (
                self.hobb,
                "The Long Watch",
                "You can perform a rite only in a live scene that you have joined.",
            ),
        ):
            with self.subTest(rite=name):
                refused = self._performs(character, name)
                self.assertEqual((refused.success, refused.message), (False, line))
        self.ysmay.location = self.make_room("The Alley")
        self.assertEqual(
            self._performs(self.ysmay, "The Long Watch").message,
            "A rite is performed in a live scene.",
        )
        self.assertFalse(WorshipRitePerformance.objects.exists())
