"""Wounds a heal can mend: recording fight damage, the healable share, choosing one (#5436).

A wound is its own record (ADR-5436). Every point of damage a character takes in a fight
lands in one: a hit at or past the major-wound threshold is a major wound of its own, and
the rest of a round's damage below that threshold collects in one minor wound per
character per round. A heal names the wound it mends.

The healable share of a wound is ``NEVER_TO_FULL_FRACTION`` (75 percent) of its size,
less ``MovementConfig.wound_cap_shrink_per_round`` percentage points for each round that
has passed since the end of the round after it landed. The clock is read from the wound's
own fight and stays at that fight's last round once the fight is over, so the share never
grows back (ADR-5436). ``mend_wound`` in ``world.vitals.services`` is the only writer that
raises health; this module decides which wounds are open and how much of each is left.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from world.scenes.constants import RoundStatus
from world.vitals.constants import NEVER_TO_FULL_FRACTION, WoundKind
from world.vitals.models import Wound

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet


def record_minor_damage(sheet: CharacterSheet | None, amount: int) -> Wound | None:
    """Add ``amount`` to the character's minor wound for the current fight round.

    The caller has already judged the hit: this is called only for damage that did not
    reach the major-wound threshold (and for reflected damage, which never runs the wound
    tier). Does nothing, and returns None, for a body with no character sheet, for
    ``amount`` of zero or less, and outside a fight. The round is the fight's current
    round, with damage taken before round 1 counted as round 1.
    """
    if sheet is None or amount <= 0:
        return None
    from world.combat.services.damage.damage import combat_wound_origin  # noqa: PLC0415

    origin = combat_wound_origin(sheet)
    if origin is None:
        return None
    wound, created = Wound.objects.get_or_create(
        character_sheet=sheet,
        kind=WoundKind.MINOR,
        created_encounter=origin.encounter,
        created_round=max(1, origin.round_number),
        defaults={"damage_taken": amount},
    )
    if not created:
        wound.damage_taken += amount
        wound.save(update_fields=["damage_taken"])
    return wound


def _rounds_shrunk(wound: Wound) -> int:
    """Rounds the wound's healable share has been falling.

    The share starts falling at the end of the round after the wound landed, so a wound
    is at its full share in the round after it landed and one round further on loses one
    step. Read from the wound's own fight, live or finished, so the share never grows back
    after the fight. Zero for a wound that did not land in a fight.
    """
    if wound.created_round is None or wound.created_encounter_id is None:
        return 0
    return max(0, wound.created_encounter.round_number - wound.created_round - 1)


def wound_label(wound: Wound) -> str:
    """The name a heal's picker gives a wound: never its condition's name (#5436).

    "Major wound" for a wound that reached the major-wound size, "Round N injuries" for a
    round's minor wound.
    """
    if wound.kind == WoundKind.MAJOR:
        return "Major wound"
    return f"Round {wound.created_round} injuries"


def wound_summary(wound: Wound) -> str:
    """One line for a wound in a text listing: its name, size and what can still be healed.

    A minor wound still collecting damage in its own round says it heals next round.
    """
    left = "heals next round" if is_filling(wound) else f"can still heal {healable_left(wound)}"
    return f"{wound_label(wound)} (round {wound.created_round}, size {wound.damage_taken}, {left})"


def wound_share(wound: Wound) -> Decimal:
    """The fraction of the wound's size a heal can still reach, before any mend (never below 0)."""
    from world.combat.services.reactions import reaction_tuning  # noqa: PLC0415

    step = Decimal(reaction_tuning().wound_cap_shrink_per_round) / 100
    return max(Decimal(0), NEVER_TO_FULL_FRACTION - step * _rounds_shrunk(wound))


def healable_left(wound: Wound) -> int:
    """Health still mendable on the wound: its current share of its size, less what healed."""
    share_total = int(wound_share(wound) * wound.damage_taken)
    return max(0, share_total - wound.health_mended_total)


def is_filling(wound: Wound) -> bool:
    """Whether this is a minor wound of a fight round that is still going on.

    A round's minor wound is still collecting damage during its own round, so a heal cannot
    reach it until the next round.
    """
    if wound.kind != WoundKind.MINOR or wound.created_encounter_id is None:
        return False
    encounter = wound.created_encounter
    return (
        encounter.status != RoundStatus.COMPLETED and wound.created_round == encounter.round_number
    )


def is_open(wound: Wound) -> bool:
    """Whether a heal can mend the wound now: health is still healable and it is not filling."""
    return not is_filling(wound) and healable_left(wound) > 0


def _listing_order(wound: Wound) -> tuple[bool, int, int]:
    """Major wounds first, then by round, then oldest first."""
    return (
        wound.kind != WoundKind.MAJOR,
        wound.created_round if wound.created_round is not None else 0,
        wound.pk,
    )


def open_wounds(sheet: CharacterSheet) -> list[Wound]:
    """The sheet's open wounds, major first, then by round, then oldest first."""
    wounds = Wound.objects.filter(character_sheet=sheet).select_related("created_encounter")
    return sorted((wound for wound in wounds if is_open(wound)), key=_listing_order)


def listed_wounds(wounds: Iterable[Wound]) -> list[Wound]:
    """The wounds a healer is shown: each open one, and each minor wound still filling.

    A filling minor wound is listed so the picker can say it heals next round, though a heal
    cannot reach it yet. Ordered as ``open_wounds`` is.
    """
    return sorted(
        (wound for wound in wounds if is_filling(wound) or healable_left(wound) > 0),
        key=_listing_order,
    )


def listed_wounds_of(sheet: CharacterSheet) -> list[Wound]:
    """The wounds a healer is shown for one character, in the order the web list and the telnet
    ``wounds`` listing number them (``listed_wounds`` over all of the sheet's wounds)."""
    return listed_wounds(
        Wound.objects.filter(character_sheet=sheet).select_related("created_encounter")
    )


def shares_scene_or_fight(requester: ObjectDB, patient_sheet_id: int) -> bool:  # noqa: OBJECTDB_PARAM - any played character may ask
    """Whether the requester may read the patient's wounds (#5436).

    True for the patient herself, for a character in the same unfinished fight (both active
    participants), and for a character standing with the patient in a room that has an active
    scene. Wounds are public to the people at the table, never to anyone else.
    """
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    if requester.pk == patient_sheet_id:
        return True
    in_a_fight_together = (
        CombatParticipant.objects.filter(
            character_sheet_id=patient_sheet_id,
            status=ParticipantStatus.ACTIVE,
            encounter__participants__character_sheet_id=requester.pk,
            encounter__participants__status=ParticipantStatus.ACTIVE,
        )
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .exists()
    )
    if in_a_fight_together:
        return True
    scene = Scene.objects.active_for_room(requester.location).first()
    return scene is not None and scene.has_character_present({patient_sheet_id})


def wound_aim_refusal(wound: Wound, patient_sheet_id: int) -> str | None:
    """The ``ActionDispatchError`` code that refuses aiming a heal at *wound*, or None.

    The wound must be the patient's (``TARGET_INVALID`` otherwise), and a heal must be able to
    reach it now: not a minor wound still filling, with health left to heal
    (``TARGET_UNAVAILABLE``). A fight declaration and a scene cast refuse by the same codes.
    """
    from actions.errors import ActionDispatchError  # noqa: PLC0415

    if wound.character_sheet_id != patient_sheet_id:
        return ActionDispatchError.TARGET_INVALID
    if not is_open(wound):
        return ActionDispatchError.TARGET_UNAVAILABLE
    return None


def choose_mend_wound(target_sheet: CharacterSheet, chosen: Wound | None) -> Wound | None:
    """The wound a heal mends: the one named when it is the target's and open, else the best.

    The best wound is the open one with the most health left to heal (the newest breaks a
    tie). None when the target has no open wound.
    """
    open_ones = open_wounds(target_sheet)
    if chosen is not None:
        for wound in open_ones:
            if wound.pk == chosen.pk:
                return wound
    if not open_ones:
        return None
    return max(open_ones, key=lambda wound: (healable_left(wound), wound.pk))
