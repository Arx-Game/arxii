"""Things take damage into a pool (#5350).

A thing is tough when it holds a property that has a ``PropertyDurability`` row; the property's
value is its toughness level. Nothing is unbreakable: a thing that holds none is tough by the
default durability row (``default_durability``), at that row's ``default_level``. Its pool is
that level's value on the HEALTH lane, and every blow adds to ``ObjectDamage.damage_taken``
until the pool is spent and the thing breaks. A strike at a thing makes no attack roll: a thing
cannot defend itself, so the blow lands as a critical hit (``landed_as_critical``) and only the
impact roll is made, against the thing's toughness.

Striking something harder than the striker costs the striker, unless the strike is magically
enhanced (made with a technique), which never does. A bare hand strikes with the
striker's own toughness and takes the recoil as damage to its health; a weapon strikes with its
own level and takes the recoil as wear. Nothing is immune: a blow does at least 1.

Every number is a row: the toughness level on the property, the pool on the HEALTH lane, the
damage on the damage lanes, and a profile's extra levels per damage type and for area strikes.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from django.utils import timezone

from world.checks.constants import ModifierLane
from world.checks.levels import damage_range, value_at_level
from world.checks.types import round_half_up
from world.combat.services.damage_level import (
    MIDDLE_OF_RANGE,
    DamageGatherer,
    ImpactRoll,
    resolve_impact,
    roll_impact,
    toughness_level,
)
from world.combat.services.defenselessness import landed_as_critical
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.level_terms import LevelTermContext
from world.mechanics.models import ObjectDamage, PropertyDurability
from world.mechanics.property_reader import read_properties

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import DamageType
    from world.items.models import ItemInstance
    from world.magic.models import Technique
    from world.room_features.models import ExitBarsDetails
    from world.scenes.models import Scene


class StrikeNotSetUp(Exception):
    """The strike's check type is not authored, so its damage cannot be read."""


class DoorNotForceable(StrikeNotSetUp):
    """The thing is a door its resident has not let anyone force (#5819): no blow lands."""


@dataclass(frozen=True)
class ThingStrike:
    """What one strike at a thing came to.

    ``damage`` went into the thing's pool and ``broken`` says this blow spent it. ``recoil`` is
    the health the striker lost to a thing tougher than her bare hand, and ``weapon_wear`` the
    durability the weapon lost to one tougher than it.
    """

    damage: int
    broken: bool
    recoil: int
    weapon_wear: int


def default_durability() -> tuple[PropertyDurability, int]:
    """The durability row a thing with no durable property of its own is tough by, with the
    level it has.

    It is the ``PropertyDurability`` of the property named ``DEFAULT_DURABILITY_PROPERTY_NAME``,
    at its ``default_level``. Staff author it, the Required content page lists it, and a
    missing row, or one with no level, is a fatal configuration error (an undefined level is an
    error), as a missing movement capability row is for ``baseline_flight_level``.
    """
    row = (
        PropertyDurability.objects.filter(property__name=DEFAULT_DURABILITY_PROPERTY_NAME)
        .select_related("resistance_profile")
        .first()
    )
    if row is None or row.default_level is None:
        msg = (
            f"No {DEFAULT_DURABILITY_PROPERTY_NAME} property with a durability row and a "
            "default level to say how tough a thing with no durability of its own is."
        )
        raise PropertyDurability.DoesNotExist(msg)
    return row, row.default_level


def _durable_property(thing: ObjectDB) -> tuple[PropertyDurability, int]:  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    """The durability row ``thing`` is tough by, with its value: the one it holds at its highest
    value, else the default row at its default level."""
    readings = read_properties([thing])[thing.pk]
    best: tuple[PropertyDurability, int] | None = None
    if readings:
        for row in PropertyDurability.objects.filter(property_id__in=list(readings)).select_related(
            "resistance_profile"
        ):
            value = readings[row.property_id].value
            if best is None or value > best[1]:
                best = (row, value)
    return best if best is not None else default_durability()


def thing_durability(thing: ObjectDB) -> PropertyDurability:  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    """The durability row ``thing`` is tough by (the one at its highest value, else the
    default row).

    Its repair terms (what a repair project is funded to, and for how long) are on the row.
    """
    return _durable_property(thing)[0]


def thing_toughness_level(
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    *,
    damage_type: DamageType | None,
    is_area: bool = False,
) -> Decimal:
    """``thing``'s toughness against a blow of ``damage_type``, as a level.

    The property's value (a thing with none takes the default row's level), plus the profile's
    extra levels for the damage type (a negative value is a weakness) and its
    ``area_extra_levels`` when the blow is an area strike.
    """
    from world.combat.models import ResistanceProfileEntry  # noqa: PLC0415
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415

    row, value = _durable_property(thing)
    total = Decimal(value)
    profile = row.resistance_profile
    if profile is not None:
        resolved = resolved_damage_type(damage_type)
        if resolved is not None:
            entry = ResistanceProfileEntry.objects.filter(
                profile=profile, damage_type=resolved
            ).first()
            if entry is not None:
                total += Decimal(entry.extra_levels)
        if is_area:
            total += Decimal(profile.area_extra_levels)
    return max(Decimal(0), total)


def thing_pool(
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck
    *,
    level: Decimal | None = None,
) -> int:
    """The damage ``thing`` can take before it breaks: its level's value on the HEALTH lane.

    ``level`` stands in for the durability property's value while something else sets the
    thing's toughness (bars on an exit, whose level is theirs). Raises ``ModifierConfigError``
    when the HEALTH lane has no row for its level (an undefined level is an error).
    """
    if level is None:
        level = Decimal(_durable_property(thing)[1])
    return round_half_up(value_at_level(level, ModifierLane.HEALTH))


def damage_thing(
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck
    amount: int,
    *,
    level: Decimal | None = None,
) -> ObjectDamage:
    """Add ``amount`` to ``thing``'s damage and mark it broken when the pool is spent."""
    pool = thing_pool(thing, level=level)
    row, _made = ObjectDamage.objects.get_or_create(objectdb=thing)
    row.damage_taken += max(0, amount)
    update_fields = ["damage_taken"]
    if row.broken_at is None and row.damage_taken >= pool:
        row.broken_at = timezone.now()
        update_fields.append("broken_at")
    row.save(update_fields=update_fields)
    return row


def reset_thing_damage(thing: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - any object can be struck
    """Empty ``thing``'s damage: what it took and the stamp that it broke."""
    row = ObjectDamage.objects.filter(objectdb=thing).first()
    if row is None:
        return
    row.damage_taken = 0
    row.broken_at = None
    row.save(update_fields=["damage_taken", "broken_at"])


def _resolve_challenges_on(thing: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM - any object can be struck
    """A thing that broke no longer embodies a challenge: each live one is resolved for
    everyone, the way a DESTROY consequence resolves it (``is_active`` cleared). A conjured
    wall's prop is the case: its gate is read as open once it is inactive."""
    from world.mechanics.models import ChallengeInstance  # noqa: PLC0415

    for challenge in ChallengeInstance.objects.filter(target_object=thing, is_active=True):
        challenge.is_active = False
        challenge.save(update_fields=["is_active"])


def _standing_bars(thing: ObjectDB) -> ExitBarsDetails | None:  # noqa: OBJECTDB_PARAM - any object can be struck
    """The bars standing across ``thing`` when it is an exit that has them, else None."""
    from evennia_extensions.services.exits import profile_of  # noqa: PLC0415
    from world.room_features.models import ExitBarsDetails  # noqa: PLC0415

    profile = profile_of(thing)
    if profile is None:
        return None
    return ExitBarsDetails.objects.filter(exit_profile=profile).active().first()


def _open_broken_exit(thing: ObjectDB, bars: ExitBarsDetails | None) -> None:  # noqa: OBJECTDB_PARAM - any object can be struck
    """What breaking an exit does, by any blow (a ``break`` or a Strike in a fight): its bars
    dissolve, or with none its lock breaks, and its pool starts over for what stands behind.
    A thing that is not an exit is left as it is."""
    from evennia_extensions.services.exits import profile_of, set_locked  # noqa: PLC0415

    if profile_of(thing) is None:
        return
    reset_thing_damage(thing)
    if bars is not None:
        bars.dissolved_at = timezone.now()
        bars.save(update_fields=["dissolved_at"])
    else:
        from world.apartments.doors import holding_halves  # noqa: PLC0415

        # The same door may be locked from both sides: one break opens it.
        for half in holding_halves(thing):
            set_locked(half, False)


def things_to_strike(room: ObjectDB) -> list[ObjectDB]:  # noqa: OBJECTDB_PARAM - the room
    """What a fighter in ``room`` can strike: each thing there that has not broken, and each prop
    a live challenge here is embodied by (a conjured wall's prop has no place of its own, so the
    challenge placed in the room is how it is found). Nothing is unbreakable, so this is every
    object but a person: a character, or an opponent's game object."""
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.mechanics.models import ChallengeInstance  # noqa: PLC0415

    found: dict[int, ObjectDB] = {each.pk: each for each in room.contents}
    for challenge in ChallengeInstance.objects.filter(location=room, is_active=True).select_related(
        "target_object"
    ):
        found[challenge.target_object_id] = challenge.target_object
    people = set(CharacterSheet.objects.filter(pk__in=found).values_list("pk", flat=True)) | set(
        CombatOpponent.objects.filter(objectdb_id__in=found).values_list("objectdb_id", flat=True)
    )
    broken = set(
        ObjectDamage.objects.filter(objectdb_id__in=found, broken_at__isnull=False).values_list(
            "objectdb_id", flat=True
        )
    )
    from world.apartments.doors import unstrikable_door_ids  # noqa: PLC0415

    closed = unstrikable_door_ids(found)
    return [
        each
        for pk, each in found.items()
        if pk not in broken and pk not in people and pk not in closed
    ]


def recoil_damage(*, striking_toughness: Decimal, struck_toughness: Decimal) -> int:
    """What a blow costs the one who struck it: 0 against something no tougher than she is,
    else the middle of the damage range at the levels it is tougher by."""
    gap = struck_toughness - striking_toughness
    if gap <= 0:
        return 0
    low, high = damage_range(gap)
    return round_half_up(Decimal(low) + Decimal(high - low) * MIDDLE_OF_RANGE)


def _strike_surface(thing: ObjectDB) -> ObjectDB:  # noqa: OBJECTDB_PARAM - any object can be struck
    """Prefer the held exit half, taking the one with standing bars first."""
    from world.apartments.doors import holding_halves  # noqa: PLC0415

    # What holds a door may be on the way back (#5829): the blow lands there, bars first.
    if thing.db_destination_id is not None:
        held = holding_halves(thing)
        if held:
            thing = next((each for each in held if _standing_bars(each) is not None), held[0])
    return thing


def strike_thing(  # noqa: PLR0913 - who strikes, what, with what, and where
    sheet: CharacterSheet,
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    *,
    weapon: ItemInstance | None,
    technique: Technique | None,
    scene: Scene | None,
    damage_type: DamageType | None = None,
    is_area: bool = False,
    standing_level: int | None = None,
) -> ThingStrike:
    """One strike by ``sheet`` at ``thing``: its damage into the pool, and the recoil.

    No attack roll is made (a thing cannot defend itself); the impact roll is, against the
    thing's toughness, and the strike never does less than 1. A bare hand strikes with the
    striker's own toughness level and a weapon with its own level. ``standing_level`` is a
    toughness something else holds for the thing (an exit's bars): it sets the toughness and the
    pool in place of the durability property.
    """
    from world.apartments.doors import forcing_refused  # noqa: PLC0415
    from world.combat.services.declarations.strike import (  # noqa: PLC0415
        bare_hands,
        strike_check_type,
        strike_weapon_for_item,
    )

    if forcing_refused(thing):
        raise DoorNotForceable

    thing = _strike_surface(thing)
    bars = _standing_bars(thing)
    if standing_level is None and bars is not None:
        standing_level = bars.level
    toughness = (
        thing_toughness_level(thing, damage_type=damage_type, is_area=is_area)
        if standing_level is None
        else Decimal(standing_level)
    )
    strike_weapon = (strike_weapon_for_item(weapon) if weapon is not None else None) or bare_hands()
    check_type = strike_check_type(strike_weapon)
    if check_type is None:
        raise StrikeNotSetUp

    profile = None
    if technique is not None:
        profile = next((p for p in technique.cached_damage_profiles if p.deals_damage), None)
        if damage_type is None and profile is not None:
            damage_type = profile.damage_type
    gatherer = DamageGatherer.build(
        sheet,
        LevelTermContext(damage_type=damage_type, scene=scene),
        check_type=check_type,
    )
    part = gatherer.part(technique=technique, profile=profile, weapon=weapon)
    [level] = gatherer.levels([part])
    impact = ImpactRoll.of(
        roll_impact(
            sheet,
            check_type,
            toughness=toughness,
            attack=landed_as_critical(check_type),
        )
    )
    damage = resolve_impact(level, impact=impact, toughness=toughness).damage

    was_broken = ObjectDamage.objects.filter(objectdb=thing, broken_at__isnull=False).exists()
    row = damage_thing(
        thing, damage, level=None if standing_level is None else Decimal(standing_level)
    )
    broken = row.broken_at is not None and not was_broken

    if broken:
        _resolve_challenges_on(thing)
        _open_broken_exit(thing, bars)

    recoil = weapon_wear = 0
    if technique is None:  # a magically enhanced strike takes no recoil
        recoil, weapon_wear = strike_cost(sheet, weapon, toughness, damage_type)
    return ThingStrike(damage=damage, broken=broken, recoil=recoil, weapon_wear=weapon_wear)


def strike_cost(
    sheet: CharacterSheet,
    weapon: ItemInstance | None,
    toughness: Decimal,
    damage_type: DamageType | None,
) -> tuple[int, int]:
    """What a mundane strike costs the striker against a target of ``toughness``: the recoil a
    bare hand takes into her health, or the wear a weapon takes in its durability. Nothing
    against a target no tougher than she is. A strike made with a technique never costs
    anything: its caller does not ask."""
    from world.items.services.durability import decrement_item_durability  # noqa: PLC0415
    from world.mechanics.effect_handlers import apply_resolved_damage  # noqa: PLC0415

    if weapon is None:
        recoil = recoil_damage(
            striking_toughness=toughness_level(sheet, damage_type=damage_type),
            struck_toughness=toughness,
        )
        if recoil:
            recoil = apply_resolved_damage(sheet.character, recoil, damage_type, lethal=False)
        return recoil, 0
    weapon_wear = recoil_damage(
        striking_toughness=Decimal(weapon.template.item_level or 0),
        struck_toughness=toughness,
    )
    if weapon_wear:
        decrement_item_durability(item_instance=weapon, amount=weapon_wear)
    return 0, weapon_wear
