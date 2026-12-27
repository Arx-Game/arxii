"""Fall / Redemption service functions (#1583).

- ``grant_compromise_resonance`` — grants non-native resonance from a
  compromising act (thin wrapper over ``grant_resonance``).
- ``perform_fall`` — the full Fall/Redemption conversion ceremony.
- ``get_fall_redemption_config`` — lazy-create singleton (re-exported from
  conversion.py for convenience).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction

from world.magic.constants import GainSource
from world.magic.exceptions import (
    ConversionMappingError,
    FallEligibilityError,
    UnknownAffinity,
)
from world.magic.models.aura import CharacterAura
from world.magic.models.fall_redemption import (
    ConversionType,
    FallRedemptionRecord,
)
from world.magic.services.conversion import (
    ConversionResult,
    conversion_pair,
    conversion_restored_on_raise,
    convert_resonance,
    get_fall_redemption_config,
)
from world.magic.services.earn_scaling import crowded_aura_percent
from world.magic.services.resonance import grant_resonance

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models.affinity import Affinity, AffinityInteraction
    from world.magic.models.fall_redemption import CompromiseActType


def resolve_target_affinity(affinity_id: object) -> Affinity:
    """Resolve the ``target_affinity`` id a ritual caller sends to its ``Affinity``.

    The one resolver the telnet ``ritual`` command and the web ritual-perform view
    share, so ``perform_fall`` always receives an ``Affinity``, never a bare id.
    Raises ``UnknownAffinity`` (player-safe ``user_message``) for a non-integer or
    unknown id.
    """
    from world.magic.models.affinity import Affinity  # noqa: PLC0415

    if isinstance(affinity_id, bool) or not isinstance(affinity_id, int | str):
        raise UnknownAffinity(affinity_id)
    try:
        pk = int(affinity_id)
    except ValueError:
        raise UnknownAffinity(affinity_id) from None
    affinity = Affinity.objects.filter(pk=pk).first()
    if affinity is None:
        raise UnknownAffinity(affinity_id)
    return affinity


def grant_compromise_resonance(
    character_sheet: CharacterSheet,
    act_type: CompromiseActType,
) -> object:
    """Grant non-native resonance from a compromising act.

    Thin wrapper over ``grant_resonance`` with ``source=GainSource.COMPROMISE``.
    Aura drifts automatically via ``recompute_aura``.

    Args:
        character_sheet: The character performing the compromising act.
        act_type: The authored act type (carries target_resonance + amount).

    Returns:
        The updated CharacterResonance instance.
    """
    return grant_resonance(
        character_sheet,
        act_type.target_resonance,
        act_type.amount,
        source=GainSource.COMPROMISE,
    )


@dataclass(frozen=True)
class FallResult:
    """Frozen result of a Fall/Redemption conversion ceremony."""

    conversion_result: ConversionResult
    conversion_type: ConversionType
    from_affinity: Affinity
    to_affinity: Affinity
    record_id: int


def perform_fall(
    character_sheet: CharacterSheet,
    *,
    target_affinity: Affinity,
    scene: object | None = None,
    **_ritual_dispatch_kwargs: object,  # ritual dispatch also forwards ``ritual=``
) -> FallResult:
    """Perform the full Fall/Redemption conversion ceremony.

    Converts ALL of the character's resonance balances, threads, and claimed
    resonances from their current dominant affinity to the target affinity.
    Irreversible — a ``FallRedemptionRecord`` is created.

    Gates:
    1. The character's aura must have the target affinity >= fall_threshold_percent.
    2. The character must not have already undergone this exact conversion.

    Args:
        character_sheet: The character undergoing the Fall/Redemption.
        target_affinity: The destination Affinity row. Whether the path is a Fall
            or a Redemption comes from the authored ``AffinityInteraction`` pair.
        scene: Optional scene FK for the audit record.

    Returns:
        FallResult with conversion details.

    Raises:
        FallEligibilityError: if aura threshold not met, already converted, or no
            conversion is authored for the path.

    A raise anywhere in the ceremony rolls it all back, and the cached resonance and
    thread rows it moved are put back to match (``conversion_restored_on_raise``, #4735).
    """
    with conversion_restored_on_raise(character_sheet), transaction.atomic():
        return _perform_fall(character_sheet, target_affinity=target_affinity, scene=scene)


def _open_pair(
    character_sheet: CharacterSheet,
    aura: CharacterAura,
    from_affinity: Affinity,
    target_affinity: Affinity,
) -> AffinityInteraction:
    """The authored pair of this path, or ``FallEligibilityError`` saying why it is shut."""
    threshold = get_fall_redemption_config().fall_threshold_percent
    # Gate 1: target affinity must have crossed the threshold
    target_percent = aura.percent_for(target_affinity)
    if target_percent < threshold:
        msg = (
            f"Your {target_affinity.name} affinity is only {target_percent}%; "
            f"you must reach {threshold}% to convert."
        )
        raise FallEligibilityError(msg)

    # Can't convert to the same affinity
    if from_affinity.pk == target_affinity.pk:
        msg = f"You are already dominant in {target_affinity.name}."
        raise FallEligibilityError(msg)

    # Gate 2: irreversibility — check for existing record
    if FallRedemptionRecord.objects.filter(
        character_sheet=character_sheet,
        from_affinity=from_affinity,
        to_affinity=target_affinity,
    ).exists():
        msg = "You have already undergone this conversion."
        raise FallEligibilityError(msg)

    # The authored pair carries the multiplier and whether this is a Fall or Redemption
    try:
        pair = conversion_pair(from_affinity, target_affinity)
    except ConversionMappingError as exc:
        msg = (
            f"No conversion is authored from {from_affinity.name} to "
            f"{target_affinity.name}; the ceremony cannot be performed."
        )
        raise FallEligibilityError(msg) from exc
    return pair


def affinities_open_to_fall(character_sheet: CharacterSheet) -> list[Affinity]:
    """The affinities ``perform_fall`` would take from this character now (#5765)."""
    from world.magic.models.affinity import Affinity  # noqa: PLC0415

    aura = CharacterAura.objects.filter(character=character_sheet).first()
    if aura is None or not aura.cached_shares:
        return []
    dominant = aura.dominant_affinity
    found = []
    for affinity in Affinity.objects.order_by("name"):
        try:
            _open_pair(character_sheet, aura, dominant, affinity)
        except FallEligibilityError:
            continue
        found.append(affinity)
    return found


def _perform_fall(
    character_sheet: CharacterSheet,
    *,
    target_affinity: Affinity,
    scene: object | None,
) -> FallResult:
    """The ceremony itself; ``perform_fall`` owns its transaction and the cache restore."""
    # Resolve current dominant affinity from CharacterAura
    try:
        aura = CharacterAura.objects.get(character=character_sheet)
    except CharacterAura.DoesNotExist as exc:
        msg = "This character has no aura — they are not magically active."
        raise FallEligibilityError(msg) from exc

    if not aura.cached_shares:
        msg = "This character has no aura — they are not magically active."
        raise FallEligibilityError(msg)
    from_affinity = aura.dominant_affinity

    pair = _open_pair(character_sheet, aura, from_affinity, target_affinity)
    conversion_type = ConversionType(pair.conversion_type)
    # A crowded aura slows what the ceremony gives, by how much of the target affinity she
    # holds (#5347, call 52). Nothing is taken from her (rule 32a).
    multiplier = (
        pair.conversion_multiplier * crowded_aura_percent(character_sheet, target_affinity) / 100
    )

    # Perform the conversion
    result = convert_resonance(
        character_sheet,
        source_affinity=from_affinity,
        target_affinity=target_affinity,
        multiplier=multiplier,
    )

    # A Fall or Redemption also moves who she is: her settled shares follow the new aura, so
    # she comes out of the rite settled (#5123, owner ruling 2026-11-14).
    from world.magic.services.drift import settle_shares  # noqa: PLC0415

    settle_shares(character_sheet)

    # Create the irreversibility record
    record = FallRedemptionRecord.objects.create(
        character_sheet=character_sheet,
        conversion_type=conversion_type,
        from_affinity=from_affinity,
        to_affinity=target_affinity,
        multiplier=multiplier,
        scene=scene,
    )

    return FallResult(
        conversion_result=result,
        conversion_type=conversion_type,
        from_affinity=from_affinity,
        to_affinity=target_affinity,
        record_id=record.pk,
    )
