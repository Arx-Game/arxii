"""Cached handlers for covenant relationships (Spec D §3.3)."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from django.utils import timezone

from world.covenants.constants import CovenantType, MembershipStanding
from world.covenants.exceptions import (
    CovenantEngagementPrerequisiteNotMetError,
    MinorStandingRequiresSecondaryEngageError,
)

if TYPE_CHECKING:
    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.covenants.models import CharacterCovenantRole, Covenant, CovenantRole


class CharacterCovenantRoleHandler:
    """Cached handler for a character's covenant role assignments.

    Returns active and historical assignments, read from
    ``CharacterSheet.cached_covenant_role_rows``, the one copy of the rows, which every save
    and delete of a row clears (#5642).
    """

    def __init__(self, character: Character) -> None:
        self._character = character

    @property
    def _rows(self) -> list[CharacterCovenantRole]:
        return self._character.sheet_data.cached_covenant_role_rows

    def has_ever_held(self, role: CovenantRole) -> bool:
        """Return True if the character has ever held ``role`` (active or ended)."""
        return any(r.covenant_role_id == role.pk for r in self._rows)

    def max_covenant_level_for_role(self, role: CovenantRole) -> int:
        """Return the maximum covenant.level across all rows (active or historical) for this role.

        Includes ended memberships — historical peak level matters for the anchor cap formula.
        """
        levels = [r.covenant.level for r in self._rows if r.covenant_role_id == role.pk]
        return max(levels, default=0)

    def days_held_in_role(self, role: CovenantRole) -> int:
        """Return total whole days this character has held ``role``, summed across covenants.

        Active rows (left_at IS NULL) accrue time continuously up to now; historical
        rows count their [joined_at, left_at] span. Cumulative across every row for
        the role — mirrors max_covenant_level_for_role keying off the same all-time set.
        """
        now = timezone.now()
        total = timedelta()
        for r in self._rows:
            if r.covenant_role_id == role.pk:
                total += (r.left_at or now) - r.joined_at
        return total.days

    def covenant_ids_for_role(self, role: CovenantRole) -> list[int]:
        """Return covenant PKs where this character has held ``role`` (active or historical).

        Reads the cached rows — no DB query. Lets callers (e.g. the COVENANT_ROLE
        anchor-cap legend lookup) skip re-querying covenant membership that is
        already in the handler cache.
        """
        return [r.covenant_id for r in self._rows if r.covenant_role_id == role.pk]

    def currently_held_role_in(self, covenant: Covenant) -> CovenantRole | None:
        """Return the active role in the specified covenant, or None.

        Does NOT consider engagement — for that use currently_engaged_roles().
        """
        for r in self._rows:
            if r.left_at is None and r.covenant_id == covenant.pk:
                return r.covenant_role
        return None

    def currently_engaged_roles(self) -> list[CovenantRole]:
        """Return resolved (effective) roles for every active+engaged membership row.

        Derives sub-role specialization on read: if the character's COVENANT_ROLE
        thread on a role qualifies for a resonance sub-role, the sub-role is returned
        instead of the parent. Anchor identity is always stored on the membership row;
        use ``anchor_role_in`` for consumers that must key on the stored parent role.

        Secondary memberships (``is_secondary=True``, #2641) resolve at their
        ANCHOR role ONLY — never a resolved sub-role — since deep rungs/
        graduation/signature/name stay primary-only; primary memberships
        resolve normally. Kept as the ALL-engaged-roles view for non-layer
        callers (eligibility gates, precedence fallbacks); chassis callers
        (Layer 1/3) use ``currently_engaged_primary_roles`` instead, and
        Layer 2/4 callers use ``currently_engaged_roles_with_flags``.
        """
        from world.covenants.services import resolve_effective_role  # noqa: PLC0415

        char = self._character
        roles: list[CovenantRole] = []
        for r in self._rows:
            if not (r.engaged and r.left_at is None):
                continue
            if r.is_secondary:
                roles.append(r.covenant_role)
            else:
                roles.append(resolve_effective_role(character=char, role=r.covenant_role))
        return roles

    def currently_engaged_primary_roles(self) -> list[CovenantRole]:
        """Resolved roles for engaged PRIMARY (``is_secondary=False``) memberships
        only (#2641).

        Chassis layers (Layer 1 combat-identity blend, Layer 3 defense/gear/
        stat scaling) key off primary vows exclusively — sub-role graduation
        is unrestricted here (primary depth has no cap). Secondary vows never
        reach the chassis; see ``currently_engaged_roles_with_flags`` for the
        flagged view Layer 2/4 use instead.
        """
        from world.covenants.services import resolve_effective_role  # noqa: PLC0415

        char = self._character
        return [
            resolve_effective_role(character=char, role=r.covenant_role)
            for r in self._rows
            if r.engaged and r.left_at is None and not r.is_secondary
        ]

    def currently_engaged_roles_with_flags(self) -> list[tuple[CovenantRole, bool]]:
        """``(role, is_secondary)`` pairs for every active+engaged membership row (#2641).

        PRIMARY rows resolve the same way ``currently_engaged_primary_roles``
        does (sub-role graduation applies). SECONDARY rows resolve at their
        ANCHOR role ONLY — a secondary's own sub-role investment never
        surfaces here (depth stays primary-only). Layer 2
        (``covenant_role_specialty_power_term``) and Layer 4 (the perk
        candidate gatherers) read this to scale a secondary-sourced
        contribution by ``SecondaryVowConfig.potency_tenths``.
        """
        from world.covenants.services import resolve_effective_role  # noqa: PLC0415

        char = self._character
        pairs: list[tuple[CovenantRole, bool]] = []
        for r in self._rows:
            if not (r.engaged and r.left_at is None):
                continue
            if r.is_secondary:
                pairs.append((r.covenant_role, True))
            else:
                pairs.append((resolve_effective_role(character=char, role=r.covenant_role), False))
        return pairs

    def anchor_role_in(self, covenant: Covenant) -> CovenantRole | None:
        """Return the stored (parent/anchor) covenant_role for the active membership in
        ``covenant``, ignoring sub-role resolution.

        Consumers that must key on the anchor identity (e.g. thread's
        ``target_covenant_role_id``) use this instead of ``currently_engaged_roles()``.
        Returns None if the character has no active membership in ``covenant``.
        """
        return self.currently_held_role_in(covenant)

    @property
    def active_memberships(self) -> list[CharacterCovenantRole]:
        """All active memberships (left_at IS NULL) for this character."""
        return [m for m in self._rows if m.left_at is None]

    def active_covenant_ids(self) -> frozenset[int]:
        """Return the frozenset of covenant PKs where this character is currently active.

        Used by ``Character.shares_covenant_with`` for the reactive-filter
        ``shares_covenant`` op.
        """
        return frozenset(m.covenant_id for m in self.active_memberships)

    def active_memberships_for_type(
        self,
        covenant_type: str,
    ) -> list[CharacterCovenantRole]:
        """Active memberships filtered by covenant_type — no DB."""
        return [m for m in self.active_memberships if m.covenant.covenant_type == covenant_type]

    def currently_engaged_for_type(
        self,
        covenant_type: str,
    ) -> CharacterCovenantRole | None:
        """At-most-one engaged membership for the given type per Slice A invariant."""
        for m in self.active_memberships_for_type(covenant_type):
            if m.engaged:
                return m
        return None

    def invalidate(self) -> None:
        """Drop the kept rows, for a service that changed what they join to."""
        del self._character.sheet_data.cached_covenant_role_rows


class CovenantMembershipHandler:
    """Cached handler for a Covenant's active memberships.

    Per project SharedMemoryModel discipline: services and serializers route
    membership lookups through this handler, never via .filter() on the
    related manager. It reads ``Covenant.cached_membership_rows``, the one copy of
    the rows, which every save and delete of a row clears (#5642).
    """

    def __init__(self, covenant: Covenant) -> None:
        self._covenant = covenant

    @property
    def _rows(self) -> list[CharacterCovenantRole]:
        return self._covenant.cached_membership_rows

    @property
    def active_memberships(self) -> list[CharacterCovenantRole]:
        return [m for m in self._rows if m.left_at is None]

    @property
    def active_character_sheets(self) -> list[CharacterSheet]:
        return [m.character_sheet for m in self.active_memberships]

    def invalidate(self) -> None:
        """Drop the kept rows, for a service that changed what they join to."""
        del self._covenant.cached_membership_rows


ENDED_MEMBERSHIP_REFUSAL = (
    "Only a member can engage this vow. You can return if the covenant inducts you again."
)
DORMANT_COVENANT_REFUSAL = (
    "This battle covenant is dormant. It must be raised again before you can engage."
)
STYLE_REFUSAL = "This vow does not work with your fighting style."
ARMOR_REFUSAL = "Your fighting style does not work with the armor you are wearing."


def style_refusal(membership: CharacterCovenantRole) -> str | None:
    """Why the member's fighting style keeps this vow dark, or None (#5967).

    The style must list the vow and every kind of armor worn. Otherwise the vow does not
    light, so it gives nothing at all (owner rulings, 2026-12-27). A character with no style
    has none to break.
    """
    from world.covenants.style_fit import (  # noqa: PLC0415
        lists_vow,
        style_covers_armor,
        style_vow_ids,
        worn_armor_kinds,
    )

    sheet = membership.character_sheet
    style = sheet.combat_style
    if style is None:
        return None
    if not lists_vow(style_vow_ids(style), membership.covenant_role):
        return STYLE_REFUSAL
    return None if style_covers_armor(style, worn_armor_kinds(sheet.character)) else ARMOR_REFUSAL


def engage_refusal(membership: CharacterCovenantRole) -> str | None:
    """Why a member who asks to engage this vow is refused, or None when they may.

    One answer for the page, its request and the typed command. Engage asks for the primary
    lane, and a minor member's vow burns only in the secondary one (#2992).
    """
    if membership.left_at is not None:
        return ENDED_MEMBERSHIP_REFUSAL
    if membership.standing == MembershipStanding.MINOR:
        return MinorStandingRequiresSecondaryEngageError.user_message
    if can_engage_membership(membership):
        return None
    if (refusal := style_refusal(membership)) is not None:
        return refusal
    if membership.covenant.covenant_type == CovenantType.BATTLE:
        return DORMANT_COVENANT_REFUSAL
    return CovenantEngagementPrerequisiteNotMetError.message_for(membership.covenant)


def can_engage_membership(membership: CharacterCovenantRole) -> bool:
    """Shared prerequisite check used by manual + auto engage paths.

    A vow of any type is refused while the member's fighting style does not list it or the
    armor worn (``style_refusal``, #5967). Otherwise:

    - BATTLE: engageable iff the covenant is risen (not dormant). A dormant
      battle covenant cannot be engaged — vows lie latent until a "call the
      banners" rise ritual brings the covenant back (Slice E).
    - COURT: the servant is "on the master's business", which is the same check
      an organization thread's free boost uses: ``is_on_organization_business``
      for the Court's backing organization (#2731). It engages in a room the
      organization holds, beside a person it or the master has an opinion of,
      on a mission it gave, or in a story that names it as a subject
      (#1589, #1717).
    - DURANCE: the character is in a room with an active scene AND at least one
      other active member of the same covenant is co-present in that room.

    All membership lookups go through cached handlers per project rule §3.9 of
    the Slice B spec — no .filter() on related managers.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.societies.on_business import is_on_organization_business  # noqa: PLC0415

    if style_refusal(membership) is not None:
        return False
    covenant = membership.covenant
    if covenant.covenant_type == CovenantType.BATTLE:
        return not covenant.is_dormant
    if covenant.covenant_type == CovenantType.COURT:
        return is_on_organization_business(membership.character_sheet, covenant.organization)

    char = membership.character_sheet.character
    location = char.location
    if location is None:
        return False
    if get_active_scene(location) is None:
        return False
    self_sheet = membership.character_sheet
    target_covenant = membership.covenant
    for obj in location.contents:
        sheet = obj.character_sheet
        if sheet is None or sheet == self_sheet:
            continue
        if sheet.character.covenant_roles.currently_held_role_in(target_covenant) is not None:
            return True
    return False
