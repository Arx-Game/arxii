"""Tests for the idempotent Companion content seeder (#672)."""

from __future__ import annotations

from django.test import TestCase

from world.companions.content import (
    ensure_companion_abilities,
    ensure_companion_content,
)
from world.companions.models import CompanionAbility, CompanionArchetype


class EnsureCompanionContentTests(TestCase):
    def test_is_idempotent(self) -> None:
        ensure_companion_content()
        gift_count_before = CompanionArchetype.objects.count()

        ensure_companion_content()

        self.assertEqual(CompanionArchetype.objects.count(), gift_count_before)


class EnsureStablesKindTests(TestCase):
    """Tests for the Stables RoomFeatureKind seed (#1863)."""

    def test_ensure_stables_kind_creates_kind(self) -> None:
        from world.companions.seeds import ensure_stables_kind
        from world.room_features.constants import (
            RoomFeatureInstallMechanism,
            RoomFeatureServiceStrategy,
        )
        from world.room_features.models import RoomFeatureKind

        ensure_stables_kind()

        kind = RoomFeatureKind.objects.get(
            service_strategy=RoomFeatureServiceStrategy.STABLES,
        )
        self.assertEqual(kind.name, "Stables")
        self.assertEqual(kind.max_level, 5)
        self.assertEqual(kind.install_mechanism, RoomFeatureInstallMechanism.PROJECT)

    def test_ensure_stables_kind_is_idempotent(self) -> None:
        from world.companions.seeds import ensure_stables_kind
        from world.room_features.constants import RoomFeatureServiceStrategy
        from world.room_features.models import RoomFeatureKind

        ensure_stables_kind()
        ensure_stables_kind()
        self.assertEqual(
            RoomFeatureKind.objects.filter(
                service_strategy=RoomFeatureServiceStrategy.STABLES,
            ).count(),
            1,
        )


class EnsureCompanionAbilitiesTests(TestCase):
    def test_seeds_abilities_for_archetypes(self) -> None:
        ensure_companion_content()
        ensure_companion_abilities()

        direwolf = CompanionArchetype.objects.get(name="Direwolf")
        rend = direwolf.abilities.get(name="Rend")
        self.assertEqual(rend.base_damage, 8)

        wolf = CompanionArchetype.objects.get(name="Wolf")
        bite = wolf.abilities.get(name="Bite")
        self.assertEqual(bite.base_damage, 5)

    def test_is_idempotent(self) -> None:
        ensure_companion_content()
        ensure_companion_abilities()
        count_before = CompanionAbility.objects.count()

        ensure_companion_abilities()

        self.assertEqual(CompanionAbility.objects.count(), count_before)
