"""Fuzz: how much of a companion a character can keep, and whose companion an ally is (#5697).

The rules, from ``docs/systems/companions.md`` and the docstrings of
``world.companions.services`` and ``world.companions.models``:

    Capacity: "Sums tier-0 (passive, always-on) FLAT_BONUS ThreadPullEffect rows whose
        min_thread_level is at or below the thread's level", and "Adds a flat Stables
        capacity bonus". A character with no thread for the gift has no capacity to read.
    Used capacity: "Companion Capacity currently consumed by character_sheet's active
        companions via gift".
    Stables: ``capacity_bonus_per_level * instance.level``, for each Stables where the
        character "owns or RESIDES"; "a guest with a key gets no stalls off a friend's
        stables".
    ``resolve_bonded_companion``: "The live, unreleased Companion behind an ALLY
        CombatOpponent, if any ... A plain summon, a persona-backed NPC and every ENEMY
        resolve to None."
    Mounts: ``mount_companion`` "validates ownership, ``is_active``, ``archetype.is_mount``, a
        live ``objectdb``, and that neither side is already mounted/ridden".
    Authoring: "ATTACK abilities must set attack_category", "UTILITY abilities must set
        grants_property", and an order has an encounter or a battle and never both.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from evennia.utils.create import create_object
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionCategory
from evennia_extensions.factories import RoomFactory, RoomProfileFactory
from typeclasses.companions import CompanionObject
from world.battles.factories import BattleFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import CombatAllegiance
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.companions.constants import CompanionAbilityKind, CompanionOrderKind
from world.companions.factories import CompanionArchetypeFactory, CompanionFactory
from world.companions.models import Companion, CompanionAbility, CompanionOrder, StablesDetails
from world.companions.mount_content import ensure_mount_conditions
from world.companions.services import (
    CompanionOrderError,
    MountError,
    NoCompanionThreadError,
    companion_capacity,
    mount_companion,
    order_companion,
    resolve_bonded_companion,
    used_companion_capacity,
)
from world.locations.constants import LocationRole
from world.locations.factories import LocationOwnershipFactory, LocationTenancyFactory
from world.magic.constants import EffectKind, GiftKind, TargetKind
from world.magic.factories import GiftFactory, ResonanceFactory, ThreadPullEffectFactory
from world.magic.specialization.services import provision_latent_gift_thread
from world.mechanics.factories import PropertyFactory
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory

OWNER, STRANGER = "owner", "stranger"
LIVES_THERE = (OWNER, LocationRole.TENANT, LocationRole.TRUSTEE)
standings = st.sampled_from([*LIVES_THERE, LocationRole.GUEST, STRANGER])

tiers = st.dictionaries(st.sampled_from([0, 10, 20, 30]), st.integers(1, 40), max_size=4)
stables = st.lists(st.tuples(st.integers(1, 4), st.integers(1, 5), standings), max_size=2)
bonds = st.lists(st.tuples(st.integers(1, 30), st.booleans()), max_size=4)


class WhatACharacterCanKeep(HypothesisTestCase):
    @settings(max_examples=30)
    @given(tiers=tiers, level=st.sampled_from([0, 9, 10, 19, 20, 30]), stables=stables)
    @example(tiers={}, level=10, stables=[])
    @example(tiers={}, level=0, stables=[(2, 3, LocationRole.TENANT)])
    @example(tiers={}, level=0, stables=[(2, 3, STRANGER)])
    @example(tiers={0: 10}, level=0, stables=[])
    @example(tiers={0: 10, 20: 15}, level=10, stables=[])
    @example(tiers={0: 10, 20: 15}, level=20, stables=[])
    @example(tiers={0: 10}, level=0, stables=[(3, 2, LocationRole.TENANT)])
    @example(tiers={0: 10}, level=0, stables=[(3, 2, LocationRole.GUEST), (2, 3, OWNER)])
    def test_capacity_is_the_tiers_reached_and_the_stables_of_her_homes(
        self, tiers: dict[int, int], level: int, stables: list[tuple[int, int, str]]
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        gift = GiftFactory(kind=GiftKind.MINOR)
        resonance = ResonanceFactory()
        gift.resonances.add(resonance)
        thread = provision_latent_gift_thread(sheet, gift, resonances=[resonance])
        thread.level = level
        thread.save(update_fields=["level"])
        with self.assertRaises(NoCompanionThreadError):
            companion_capacity(sheet, GiftFactory(kind=GiftKind.MINOR))  # no thread for it
        # A paid pull on the same gift is no part of what she can keep.
        ThreadPullEffectFactory(
            target_kind=TargetKind.GIFT,
            resonance=resonance,
            tier=1,
            min_thread_level=0,
            target_gift=gift,
            effect_kind=EffectKind.FLAT_BONUS,
            flat_bonus_amount=7,
        )
        for reached_at, bonus in tiers.items():
            ThreadPullEffectFactory(
                target_kind=TargetKind.GIFT,
                resonance=resonance,
                tier=0,
                min_thread_level=reached_at,
                target_gift=gift,
                effect_kind=EffectKind.FLAT_BONUS,
                flat_bonus_amount=bonus,
            )
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.STABLES)
        for per_level, feature_level, standing in stables:
            profile = RoomProfileFactory(objectdb=RoomFactory())
            StablesDetails.objects.create(
                feature_instance=RoomFeatureInstanceFactory(
                    room_profile=profile, feature_kind=kind, level=feature_level
                ),
                capacity_bonus_per_level=per_level,
            )
            if standing == OWNER:
                LocationOwnershipFactory(
                    on_room=True, room_profile=profile, holder_persona=sheet.primary_persona
                )
            elif standing != STRANGER:
                LocationTenancyFactory(
                    room_profile=profile, tenant_persona=sheet.primary_persona, kind=standing
                )

        reached = sum(bonus for reached_at, bonus in tiers.items() if reached_at <= level)
        stalls = sum(rate * size for rate, size, standing in stables if standing in LIVES_THERE)
        assert companion_capacity(sheet, gift) == reached + stalls

    @settings(max_examples=30)
    @given(bonds=bonds, others=st.integers(0, 30))
    @example(bonds=[(10, True), (15, False)], others=5)
    def test_only_the_companions_she_still_has_through_the_gift_are_counted(
        self, bonds: list[tuple[int, bool]], others: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        gift = GiftFactory(kind=GiftKind.MINOR)
        for cost, kept in bonds:
            CompanionFactory(
                owner=sheet,
                granting_gift=gift,
                archetype__capacity_cost=cost,
                released_at=None if kept else timezone.now(),
            )
        # Through another gift, and somebody else's through this one.
        CompanionFactory(owner=sheet, archetype__capacity_cost=others)
        CompanionFactory(granting_gift=gift, archetype__capacity_cost=others)
        assert used_companion_capacity(sheet, gift) == sum(cost for cost, kept in bonds if kept)


class WhoseCompanionAnAllyIs(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        allegiance=st.sampled_from([CombatAllegiance.ALLY, CombatAllegiance.ENEMY]),
        summoned=st.booleans(),
        has_body=st.booleans(),
        bonded=st.booleans(),
        released=st.booleans(),
    )
    @example(CombatAllegiance.ALLY, True, True, True, False)
    @example(CombatAllegiance.ENEMY, True, True, True, False)
    @example(CombatAllegiance.ALLY, False, True, True, False)
    @example(CombatAllegiance.ALLY, True, False, True, False)
    @example(CombatAllegiance.ALLY, True, True, False, False)
    @example(CombatAllegiance.ALLY, True, True, True, True)
    def test_only_a_summoned_ally_wearing_a_bonded_body_is_one(
        self, allegiance: str, summoned: bool, has_body: bool, bonded: bool, released: bool
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        body = create_object(CompanionObject, key="Ash", nohome=True)
        companion = CompanionFactory(
            owner=sheet,
            objectdb=body if bonded else None,
            released_at=timezone.now() if released else None,
        )
        opponent = CombatOpponentFactory(
            allegiance=allegiance,
            summoned_by=sheet if summoned else None,
            objectdb_id=body.pk if has_body else None,
        )
        is_one = (
            allegiance == CombatAllegiance.ALLY
            and summoned
            and has_body
            and bonded
            and not released
        )
        assert resolve_bonded_companion(opponent) == (companion if is_one else None)


class WhoMayRideWhat(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        hers=st.booleans(),
        ridable=st.booleans(),
        present=st.booleans(),
        released=st.booleans(),
        ridden=st.booleans(),
        riding=st.booleans(),
    )
    @example(hers=True, ridable=True, present=True, released=False, ridden=False, riding=False)
    @example(hers=False, ridable=True, present=True, released=False, ridden=False, riding=False)
    @example(hers=True, ridable=False, present=True, released=False, ridden=False, riding=False)
    @example(hers=True, ridable=True, present=False, released=False, ridden=False, riding=False)
    @example(hers=True, ridable=True, present=True, released=True, ridden=False, riding=False)
    @example(hers=True, ridable=True, present=True, released=False, ridden=True, riding=False)
    @example(hers=True, ridable=True, present=True, released=False, ridden=False, riding=True)
    def test_she_rides_only_a_mount_of_her_own_that_nobody_rides(  # noqa: PLR0913 - one per rule
        self,
        hers: bool,
        ridable: bool,
        present: bool,
        released: bool,
        ridden: bool,
        riding: bool,
    ) -> None:
        flush_cache()
        ensure_mount_conditions()
        rider = CharacterSheetFactory()
        mount = CompanionFactory(
            owner=rider if hers else CharacterSheetFactory(),
            archetype=CompanionArchetypeFactory(is_mount=ridable),
            objectdb=create_object(CompanionObject, key="Ash", nohome=True) if present else None,
            released_at=timezone.now() if released else None,
            ridden_by=CharacterSheetFactory() if ridden else None,
        )
        if riding:
            CompanionFactory(owner=rider, ridden_by=rider)
        before = mount.ridden_by_id
        if hers and ridable and present and not (released or ridden or riding):
            mount_companion(rider, mount)
            before = rider.pk
        else:
            with self.assertRaises(MountError):
                mount_companion(rider, mount)
        now = Companion.objects.values_list("ridden_by_id", flat=True).get(pk=mount.pk)
        assert now == before


def _is_accepted(row: CompanionAbility | CompanionOrder) -> bool:
    try:
        row.full_clean()
    except ValidationError:
        return False
    return True


class WhatStaffMayAuthor(TestCase):
    """The cases are few, so each is listed and none is drawn."""

    def test_an_attack_has_a_category_and_a_utility_grants_a_property(self) -> None:
        archetype, granted = CompanionArchetypeFactory(), PropertyFactory()
        for kind, category, grants, accepted in (
            (CompanionAbilityKind.ATTACK, ActionCategory.PHYSICAL, None, True),
            (CompanionAbilityKind.ATTACK, ActionCategory.PHYSICAL, granted, True),
            (CompanionAbilityKind.ATTACK, "", None, False),
            (CompanionAbilityKind.ATTACK, "", granted, False),
            (CompanionAbilityKind.UTILITY, "", granted, True),
            (CompanionAbilityKind.UTILITY, ActionCategory.PHYSICAL, granted, True),
            (CompanionAbilityKind.UTILITY, "", None, False),
            (CompanionAbilityKind.UTILITY, ActionCategory.PHYSICAL, None, False),
        ):
            with self.subTest(kind=kind, category=category, grants=grants):
                ability = CompanionAbility(
                    archetype=archetype,
                    name="Rend",
                    ability_kind=kind,
                    attack_category=category,
                    grants_property=grants,
                )
                assert _is_accepted(ability) == accepted

    def test_an_order_belongs_to_one_fight_or_one_battle(self) -> None:
        companion = CompanionFactory()
        fight, battle = CombatEncounterFactory(), BattleFactory()
        for encounter, war, accepted in (
            (fight, None, True),
            (None, battle, True),
            (None, None, False),
            (fight, battle, False),
        ):
            with self.subTest(in_fight=encounter is not None, in_battle=war is not None):
                order = CompanionOrder(
                    companion=companion,
                    encounter=encounter,
                    battle=war,
                    round_number=1,
                    order_kind=CompanionOrderKind.HOLD,
                )
                assert _is_accepted(order) == accepted
                if accepted:
                    continue
                with self.assertRaisesMessage(
                    CompanionOrderError, "requires either an encounter or a battle (not both)"
                ):
                    order_companion(
                        companion=companion,
                        encounter=encounter,
                        battle=war,
                        round_number=1,
                        order_kind=CompanionOrderKind.HOLD,
                    )
