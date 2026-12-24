"""Effective combat level seam + bond adjustment math for Mentor's Vow (#1165).

Public API
----------
- covenant_band(covenant) -> tuple[int, int]
- is_in_band(covenant, raw_level) -> bool
- active_bond_adjusting(sheet) -> MentorBond | None
- bond_adjusted_level(sheet) -> int | None
- effective_combat_level(sheet) -> int
- is_bond_graduated(bond) -> bool
- establish_mentor_bond(*, covenant, mentor_sheet, sidekick_sheet) -> MentorBond
- dissolve_mentor_bond(bond) -> None
- assert_membership_level_allowed(*, covenant, character_sheet) -> None
- power_tier_of_sheet(sheet) -> int

Adjustment rule
---------------
- SIDEKICK adjusted: effective = clamp(mentor_raw_level - offset, band).
- MENTOR adjusted: top = max raw primary level over all active sidekick bonds
  (fetched in one bulk query); effective = clamp(top + offset, band).
- clamp(x, (lo, hi)) = max(lo, min(hi, x)).
- Graduated (adjusted party's raw primary level is already in band) =>
  treated as inactive => returns raw primary level (bond row untouched).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.covenants.models import Covenant, MentorBond


def covenant_band(covenant: Covenant) -> tuple[int, int]:
    """Return (low, high) inclusive band for the covenant.

    band_width is loaded from MentorBondConfig (pk=1).
    """
    from world.covenants.services import get_mentor_bond_config  # noqa: PLC0415

    cfg = get_mentor_bond_config()
    return (covenant.level - cfg.band_width, covenant.level + cfg.band_width)


def is_in_band(covenant: Covenant, raw_level: int) -> bool:
    """Return True if raw_level is within [low, high] inclusive."""
    lo, hi = covenant_band(covenant)
    return lo <= raw_level <= hi


def _raw_primary_level(sheet: CharacterSheet) -> int:
    """Return the raw primary class level for a sheet via get_character_path_level."""
    from world.progression.services.skill_development import (  # noqa: PLC0415
        get_character_path_level,
    )

    return get_character_path_level(sheet.character)


def power_tier_of_sheet(sheet: CharacterSheet) -> int:
    """Return the power tier of a sheet's raw primary class level (min tier is 1).

    One reader for both the Court induction gulf and the Court master check in
    ``Covenant.clean`` (#4439), so the two cannot disagree about who is powerful
    enough to lead.
    """
    from world.covenants.power_tier import power_tier_for_level  # noqa: PLC0415

    return power_tier_for_level(_raw_primary_level(sheet))


def is_bond_graduated(bond: MentorBond) -> bool:
    """Return True if the adjusted party's raw primary level is already in band.

    Graduation means the bond is mechanically inactive — the adjusted party
    has leveled into the covenant's natural range and no longer needs
    compensation. The bond row is NOT dissolved here (Task 6 owns that).
    """
    from world.covenants.constants import MentorBondAdjusted  # noqa: PLC0415

    if bond.adjusted_party == MentorBondAdjusted.SIDEKICK:
        adjusted_sheet = bond.sidekick_sheet
    else:
        adjusted_sheet = bond.mentor_sheet

    raw = _raw_primary_level(adjusted_sheet)
    return is_in_band(bond.covenant, raw)


def active_bond_adjusting(sheet: CharacterSheet) -> MentorBond | None:
    """Return the active, non-graduated bond where sheet is the adjusted party.

    Returns None if no such bond exists (no bond, dissolved, or graduated).
    """
    from world.covenants.constants import MentorBondAdjusted  # noqa: PLC0415
    from world.covenants.models import MentorBond  # noqa: PLC0415

    # A sheet can be the SIDEKICK adjusted party or the MENTOR adjusted party.
    # Check both relations and return the first non-graduated active bond.
    sidekick_bond: MentorBond | None = (
        MentorBond.objects.active()
        .filter(sidekick_sheet=sheet, adjusted_party=MentorBondAdjusted.SIDEKICK)
        .select_related("covenant", "mentor_sheet")
        .first()
    )
    if sidekick_bond is not None and not is_bond_graduated(sidekick_bond):
        return sidekick_bond

    mentor_bond: MentorBond | None = (
        MentorBond.objects.active()
        .filter(mentor_sheet=sheet, adjusted_party=MentorBondAdjusted.MENTOR)
        .select_related("covenant")
        .first()
    )
    if mentor_bond is not None and not is_bond_graduated(mentor_bond):
        return mentor_bond

    return None


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def _adjusted_level_for_sidekick(bond: MentorBond) -> int:
    """Compute effective level for the SIDEKICK adjusted party."""
    from world.covenants.services import get_mentor_bond_config  # noqa: PLC0415

    cfg = get_mentor_bond_config()
    mentor_raw = _raw_primary_level(bond.mentor_sheet)
    lo, hi = covenant_band(bond.covenant)
    return _clamp(mentor_raw - cfg.adjacency_offset, lo, hi)


def _adjusted_level_for_mentor(bond: MentorBond) -> int:
    """Compute effective level for the MENTOR adjusted party.

    Fetches all active MENTOR-adjusted sidekick bonds for this mentor in
    this covenant, then resolves their primary levels in ONE bulk
    CharacterClassLevel query (no per-sidekick loop queries).
    """
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.covenants.constants import MentorBondAdjusted  # noqa: PLC0415
    from world.covenants.models import MentorBond  # noqa: PLC0415
    from world.covenants.services import get_mentor_bond_config  # noqa: PLC0415

    cfg = get_mentor_bond_config()

    # All active MENTOR-adjusted bonds for this mentor in this covenant.
    sidekick_bonds = list(
        MentorBond.objects.active()
        .filter(
            mentor_sheet=bond.mentor_sheet,
            covenant=bond.covenant,
            adjusted_party=MentorBondAdjusted.MENTOR,
        )
        .values_list("sidekick_sheet__character_id", flat=True)
    )

    assert sidekick_bonds, "unreachable: caller active_bond_adjusting guarantees >=1 bond"  # noqa: S101

    # Bulk fetch: one query — primary class level per sidekick character.
    # We need the primary level (is_primary=True) or highest level per character.
    # Strategy: fetch all is_primary=True rows for the sidekick characters in
    # one query, then fall back to highest for any without a primary.
    primary_rows = CharacterClassLevel.objects.filter(
        character_id__in=sidekick_bonds,
        is_primary=True,
    ).values("character_id", "level")
    primary_by_char: dict[int, int] = {row["character_id"]: row["level"] for row in primary_rows}

    # Characters without a primary row: fetch their highest level in one query.
    without_primary = [cid for cid in sidekick_bonds if cid not in primary_by_char]
    if without_primary:
        # Use a subquery approach: order by -level, distinct on character (PG-safe
        # in the test SQLite tier via Python-side grouping).
        highest_rows = (
            CharacterClassLevel.objects.filter(character_id__in=without_primary)
            .order_by("character_id", "-level")
            .values("character_id", "level")
        )
        seen: set[int] = set()
        for row in highest_rows:
            cid = row["character_id"]
            if cid not in seen:
                primary_by_char[cid] = row["level"]
                seen.add(cid)

    # Characters with no CharacterClassLevel at all default to 1.
    all_levels = [primary_by_char.get(cid, 1) for cid in sidekick_bonds]
    top = max(all_levels) if all_levels else 1

    lo, hi = covenant_band(bond.covenant)
    return _clamp(top + cfg.adjacency_offset, lo, hi)


def bond_adjusted_level(sheet: CharacterSheet) -> int | None:
    """Return the adjusted level if an active, non-graduated bond reshapes sheet.

    Returns None if no such bond exists (no bond, dissolved, or graduated).
    """
    from world.covenants.constants import MentorBondAdjusted  # noqa: PLC0415

    bond = active_bond_adjusting(sheet)
    if bond is None:
        return None

    if bond.adjusted_party == MentorBondAdjusted.SIDEKICK:
        return _adjusted_level_for_sidekick(bond)
    return _adjusted_level_for_mentor(bond)


def effective_combat_level(sheet: CharacterSheet) -> int:
    """Return the effective combat level for a character sheet.

    Uses bond_adjusted_level when an active non-graduated bond reshapes
    the sheet, otherwise falls back to the raw primary class level via
    get_character_path_level.
    """
    adjusted = bond_adjusted_level(sheet)
    if adjusted is not None:
        return adjusted
    return _raw_primary_level(sheet)


def mentor_band_problem(
    *, covenant: Covenant, mentor_sheet: CharacterSheet, sidekick_sheet: CharacterSheet
) -> str:
    """Why the pair breaks the band rule (exactly one party outside it), else ""."""
    mentor_in = is_in_band(covenant, _raw_primary_level(mentor_sheet))
    sidekick_in = is_in_band(covenant, _raw_primary_level(sidekick_sheet))
    if mentor_in and sidekick_in:
        return "Both parties are already within the covenant band — no Mentor's Vow bond needed."
    if not mentor_in and not sidekick_in:
        return (
            "Both parties are outside the covenant band — "
            "the in-band partner required for a Mentor's Vow is absent."
        )
    return ""


@transaction.atomic
def establish_mentor_bond(
    *,
    covenant: Covenant,
    mentor_sheet: CharacterSheet,
    sidekick_sheet: CharacterSheet,
    staff_override: bool = False,
) -> MentorBond:
    """Create an active MentorBond between mentor_sheet and sidekick_sheet in covenant.

    Determines the adjusted_party by checking which of the two is outside the
    covenant band via their raw primary level. Exactly one must be out of band
    and the other in band; otherwise raises MentorBondError. With
    ``staff_override`` (#4229, staff edit mode) a pair that breaks the band rule
    is bonded anyway, the sidekick as the adjusted party; the caller shows staff
    ``mentor_band_problem`` as a warning.

    Enforces max_sidekicks_per_mentor when set on the config singleton: counts
    the mentor's currently active sidekick bonds in this covenant and raises
    MentorBondError when the cap would be exceeded, staff or not.

    Returns the created MentorBond.
    """
    from world.covenants.constants import MentorBondAdjusted  # noqa: PLC0415
    from world.covenants.exceptions import MentorBondError  # noqa: PLC0415
    from world.covenants.models import MentorBond  # noqa: PLC0415
    from world.covenants.services import get_mentor_bond_config  # noqa: PLC0415

    problem = mentor_band_problem(
        covenant=covenant, mentor_sheet=mentor_sheet, sidekick_sheet=sidekick_sheet
    )
    if problem and not staff_override:
        raise MentorBondError(problem)

    if not problem and is_in_band(covenant, _raw_primary_level(sidekick_sheet)):
        # mentor is out-of-band → adjusted_party = MENTOR
        adjusted_party = MentorBondAdjusted.MENTOR
    else:
        # sidekick is out-of-band (or staff bonded a pair outside the rule)
        adjusted_party = MentorBondAdjusted.SIDEKICK

    # Enforce max_sidekicks_per_mentor cap: counts all active bonds in this covenant
    # where this character is the mentor, regardless of adjusted_party.
    cfg = get_mentor_bond_config()
    if cfg.max_sidekicks_per_mentor is not None:
        active_sidekick_count = (
            MentorBond.objects.active()
            .filter(
                covenant=covenant,
                mentor_sheet=mentor_sheet,
            )
            .count()
        )
        if active_sidekick_count >= cfg.max_sidekicks_per_mentor:
            msg = (
                f"This mentor already has the maximum number of sidekicks "
                f"({cfg.max_sidekicks_per_mentor}) in this covenant."
            )
            raise MentorBondError(msg)

    bond = MentorBond.objects.create(
        covenant=covenant,
        mentor_sheet=mentor_sheet,
        sidekick_sheet=sidekick_sheet,
        adjusted_party=adjusted_party,
    )
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(mentor_sheet)
    recompute_max_health_with_threads(sidekick_sheet)
    return bond


def dissolve_mentor_bond(bond: MentorBond) -> None:
    """Dissolve an active MentorBond by setting dissolved_at to now."""
    bond.dissolved_at = timezone.now()
    bond.save(update_fields=["dissolved_at"])
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415

    recompute_max_health_with_threads(bond.mentor_sheet)
    recompute_max_health_with_threads(bond.sidekick_sheet)


def assert_membership_level_allowed(
    *,
    covenant: Covenant,
    character_sheet: CharacterSheet,
) -> None:
    """Raise VowGateError unless the character is level-eligible to join covenant.

    A character passes the gate if ANY of:
      - The MentorBondConfig singleton is not yet seeded (gate inactive).
      - Their raw primary level is within the covenant band.
      - They have an active MentorBond (as mentor or sidekick) in this covenant.

    Raises VowGateError otherwise.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.covenants.constants import CovenantType  # noqa: PLC0415
    from world.covenants.exceptions import CourtGulfViolationError, VowGateError  # noqa: PLC0415
    from world.covenants.models import MentorBond, MentorBondConfig  # noqa: PLC0415

    # Court covenants enforce a >=1 power-tier gulf: the servant must be strictly
    # below the leader's tier. This check runs BEFORE the MentorBondConfig gate so
    # it is enforced even when the config singleton is not seeded (production default).
    if covenant.covenant_type == CovenantType.COURT:
        leader = covenant.leader
        if leader is None:
            raise CourtGulfViolationError
        if power_tier_of_sheet(character_sheet) >= power_tier_of_sheet(leader):
            raise CourtGulfViolationError
        return

    # Gate is inactive when the config singleton has not been seeded.
    if not MentorBondConfig.objects.filter(pk=1).exists():
        return

    raw = _raw_primary_level(character_sheet)
    if is_in_band(covenant, raw):
        return

    # Check for an active bond in this covenant (as mentor or sidekick).
    has_bond = (
        MentorBond.objects.active()
        .filter(covenant=covenant)
        .filter(Q(mentor_sheet=character_sheet) | Q(sidekick_sheet=character_sheet))
        .exists()
    )

    if not has_bond:
        raise VowGateError
