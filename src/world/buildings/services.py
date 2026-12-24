"""Service functions for the buildings system.

- ``issue_permit_handler`` — the real PERMIT effect handler for
  ``NPCServiceOffer`` (replaces Plan 2's stub). Creates a BuildingPermit
  ``ItemInstance`` + ``BuildingPermitDetails`` row.
- ``validate_permit_site`` — runs the permit-activation checks (ward,
  outdoor, persona match, kind allowed, size cap).
- ``activate_permit`` — consumes a permit and opens the construction
  flow (sets up the Project).
- ``complete_building_construction`` — runs when a BUILDING_CONSTRUCTION
  project completes; spawns the Building, generates placeholder rooms,
  snapshots materials.
- ``contribution_value_for_construction`` — formula computing how much
  a ``Contribution`` is worth toward a BUILDING_CONSTRUCTION project.
  Materials are 110%+ of monetary value; lore-bearing materials scale
  with ``ItemInstance.lore_value``.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from world.buildings.constants import (
    TARGET_GRANDEUR_MAX,
    TARGET_GRANDEUR_MIN,
    TARGET_SIZE_MAX,
    TARGET_SIZE_MIN,
    PermitEligibility,
)
from world.buildings.models import (
    ArchitecturalStyle,
    Building,
    BuildingListing,
    BuildingMaterial,
    BuildingPermitDetails,
    BuildingSizeTier,
    DecorationKind,
    RoomDecoration,
)
from world.locations.constants import KeyType, LocationParentType, StatKey
from world.locations.models import LocationValueModifier

if TYPE_CHECKING:
    from evennia_extensions.models import RoomProfile
    from world.areas.models import Area
    from world.items.models import ItemInstance, QualityTier
    from world.npc_services.effects import EffectResult
    from world.npc_services.models import NPCServiceOffer
    from world.projects.models import Contribution, Project
    from world.scenes.models import Persona
    from world.societies.models import Organization


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Typed exceptions — carry ``user_message`` separate from internal context
# so callers (DRF actions etc.) never need to pass ``str(exc)`` to a
# response (per ``feedback_codeql_exceptions``).
# ---------------------------------------------------------------------------


class PermitValidationError(ValueError):
    """Base for permit-site validation failures."""

    user_message: str = "This permit cannot be used here."


class PermitAlreadyConsumedError(PermitValidationError):
    user_message = "This permit has already been used."


class PermitHolderMismatchError(PermitValidationError):
    user_message = "This permit was issued to a different persona."


class PermitWardNotApprovedError(PermitValidationError):
    user_message = "This permit is not valid in this ward."


class PermitKindNotAllowedError(PermitValidationError):
    user_message = "This ward does not allow that kind of building."


class PermitSizeExceedsCapError(PermitValidationError):
    user_message = "The requested building size exceeds the permit's cap."


class PermitSiteNotOutdoorError(PermitValidationError):
    user_message = "Buildings must be founded on an outer-grid (outdoor) site."


class PermitIssuanceError(ValueError):
    """Authoring problem at offer-grant time (PermitOfferDetails misconfigured)."""

    user_message = "Permit could not be issued."


# ---------------------------------------------------------------------------
# Effect handler — replaces Plan 2's stub. Wired in via the registry update.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _IssuedPermit:
    """Convenience return shape for issue_permit_handler internals."""

    instance: ItemInstance
    details: BuildingPermitDetails


@transaction.atomic
def issue_permit(offer: NPCServiceOffer, persona: Persona) -> EffectResult:
    """Real PERMIT effect handler — creates the BuildingPermit ItemInstance + details.

    Reads ``offer.permit_offer_details`` for which BuildingKind to
    authorize, default wards, max target size. Creates the ``ItemInstance``
    (owned by the persona's account) and a ``BuildingPermitDetails`` row
    decorating it (holder_persona = the IC persona who interacted).

    Raises ``PermitIssuanceError`` if the offer's PermitOfferDetails is
    missing or its building_kind is unset.
    """
    from world.items.constants import OwnershipEventType  # noqa: PLC0415
    from world.items.models import ItemInstance, ItemTemplate, OwnershipEvent  # noqa: PLC0415
    from world.npc_services.effects import EffectResult  # noqa: PLC0415

    details = offer.permit_offer_details_or_none
    if details is None:
        msg = f"NPCServiceOffer {offer.pk} (kind=PERMIT) has no PermitOfferDetails row."
        raise PermitIssuanceError(msg)
    if details.building_kind_id is None:
        msg = (
            f"PermitOfferDetails for offer {offer.pk} has no building_kind set; "
            "cannot issue permit."
        )
        raise PermitIssuanceError(msg)

    template = ItemTemplate.objects.filter(name=BUILDING_PERMIT_TEMPLATE_NAME).first()
    if template is None:
        msg = (
            f"BuildingPermit ItemTemplate {BUILDING_PERMIT_TEMPLATE_NAME!r} "
            "is missing — seed it via world.buildings.seeds first."
        )
        raise PermitIssuanceError(msg)
    # #684: ownership lives on the body (CharacterSheet). The persona is the
    # IC face the issuer saw at the moment — captured below as a display-only
    # snapshot. The audit truth is the holder CharacterSheet.
    # Row-only on purpose: a permit is read and used from its own list, and keeps its row
    # after use, so an object would stay in the pack for good.
    instance = ItemInstance.objects.create(
        template=template,
        holder_character_sheet=persona.character_sheet,
        crafter_persona_display=persona,
        charges=1,
    )
    holder_persona_name = persona.display_ic()
    permit = BuildingPermitDetails.objects.create(
        item_instance=instance,
        holder_persona_name=holder_persona_name,
        building_kind=details.building_kind,
        max_target_size=details.default_max_target_size,
        issued_by_role=offer.role,
    )
    permit.approved_wards.set(details.cached_default_approved_wards)

    OwnershipEvent.objects.create(
        item_instance=instance,
        event_type=OwnershipEventType.CREATED,
        notes=f"Permit issued by {offer.role.name} to {persona}",
    )

    return EffectResult(
        kind=offer.kind,
        object_pk=permit.pk,
        object_label=f"Permit: {details.building_kind.name}",
        message=f"You receive a permit authorizing one {details.building_kind.name}.",
        payload={"permit_pk": permit.pk, "holder_persona_pk": persona.pk},
    )


BUILDING_PERMIT_TEMPLATE_NAME = "building_permit"


# ---------------------------------------------------------------------------
# Permit site validation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidationResult:
    """Result of a successful ``validate_permit_site`` call."""

    permit: BuildingPermitDetails
    ward: Area
    site_room: object  # ObjectDB; intentionally untyped to avoid evennia import


def validate_permit_site(
    permit_details: BuildingPermitDetails,
    site_room,
    acting_persona: Persona,
    target_size: int,
) -> ValidationResult:
    """Validate a permit can be used at this site for this size.

    Checks (raise ``PermitValidationError`` subclass on failure):

    - permit not already consumed
    - acting persona matches the permit's holder
    - site room is outdoor (outer grid)
    - site's ward is in the permit's approved_wards
    - permit's building_kind is in the ward's allowed_building_kinds
    - target_size <= permit.max_target_size

    Returns ``ValidationResult`` on success (callers use ``result.ward``
    for subsequent construction-project setup).
    """
    if permit_details.consumed_at is not None:
        msg = f"Permit {permit_details.pk} was already consumed at {permit_details.consumed_at}."
        raise PermitAlreadyConsumedError(msg)
    # #684: ownership is on the body. The check is "does the acting persona's
    # body own this permit?" — switching personas mid-flow does NOT pull a
    # permit out from under a character that already owns it.
    holder_sheet_id = permit_details.item_instance.holder_character_sheet_id
    if holder_sheet_id != acting_persona.character_sheet_id:
        msg = (
            f"Permit {permit_details.pk} is held by sheet "
            f"{holder_sheet_id}, not {acting_persona.character_sheet_id}."
        )
        raise PermitHolderMismatchError(msg)

    room_profile = site_room.room_profile_or_none
    if room_profile is None:
        msg = f"Site {site_room.pk} has no RoomProfile (not a room)."
        raise PermitSiteNotOutdoorError(msg)
    if not room_profile.is_outdoor:
        msg = f"Site {site_room.pk} is not an outdoor room."
        raise PermitSiteNotOutdoorError(msg)

    ward = _ward_for_room(site_room)
    if ward is None or not permit_details.approved_wards.filter(pk=ward.pk).exists():
        msg = f"Site's ward {ward and ward.pk} is not in the permit's approved_wards."
        raise PermitWardNotApprovedError(msg)

    if not ward.allowed_building_kinds.filter(pk=permit_details.building_kind_id).exists():
        msg = f"Ward {ward.pk} does not allow BuildingKind {permit_details.building_kind_id}."
        raise PermitKindNotAllowedError(msg)
    if ward.permit_eligibility == PermitEligibility.CLOSED:
        msg = f"Ward {ward.pk} is closed to new construction."
        raise PermitWardNotApprovedError(msg)

    if not (TARGET_SIZE_MIN <= target_size <= TARGET_SIZE_MAX):
        msg = f"target_size {target_size} outside the {TARGET_SIZE_MIN}-{TARGET_SIZE_MAX} range."
        raise PermitSizeExceedsCapError(msg)
    if target_size > permit_details.max_target_size:
        msg = (
            f"target_size {target_size} exceeds permit's max_target_size "
            f"{permit_details.max_target_size}."
        )
        raise PermitSizeExceedsCapError(msg)

    return ValidationResult(permit=permit_details, ward=ward, site_room=site_room)


def _ward_for_room(site_room) -> Area | None:
    """Walk the AreaClosure to find the WARD ancestor of a Room.

    Rooms in Evennia don't directly link to wards — they link via
    ``RoomProfile`` → ``Area`` (or via ``LocationOwnership``). For
    Plan 3 we read ``room_profile.area`` and walk up the closure until
    we hit a level=WARD area. ``select_related("ancestor")`` so we get
    the Ward row in one query instead of two.
    """
    from world.areas.constants import AreaLevel  # noqa: PLC0415
    from world.areas.models import AreaClosure  # noqa: PLC0415

    room_profile = site_room.room_profile_or_none
    site_area = room_profile.area if room_profile else None
    if site_area is None:
        return None
    closure = (
        AreaClosure.objects.select_related("ancestor")
        .filter(descendant=site_area, ancestor__level=AreaLevel.WARD)
        .first()
    )
    return closure.ancestor if closure else None


# ---------------------------------------------------------------------------
# Permit consumption
# ---------------------------------------------------------------------------


@transaction.atomic
def activate_permit(
    permit_details: BuildingPermitDetails,
    site_room,
    acting_persona: Persona,
    target_size: int,
    target_grandeur: int,
) -> Project:
    """Consume a permit + spawn a BUILDING_CONSTRUCTION project.

    Re-runs ``validate_permit_site`` (defense in depth — callers should
    have validated already, but the consumer is the authoritative gate).
    Locks the permit row via ``select_for_update`` so concurrent
    activations can't both pass the ``consumed_at is None`` check.
    Sets ``consumed_at`` + ``consumed_by_persona`` and writes an
    ``OwnershipEvent(ACTIVATED, then CONSUMED)`` audit row.
    """
    from world.items.constants import OwnershipEventType  # noqa: PLC0415
    from world.items.models import OwnershipEvent  # noqa: PLC0415

    if not (TARGET_GRANDEUR_MIN <= target_grandeur <= TARGET_GRANDEUR_MAX):
        msg = (
            f"target_grandeur {target_grandeur} outside "
            f"{TARGET_GRANDEUR_MIN}-{TARGET_GRANDEUR_MAX} range."
        )
        raise PermitSizeExceedsCapError(msg)
    # Lock the permit row inside the atomic — concurrent activations
    # must serialize. Re-read consumed_at from the lock so we don't act
    # on stale in-memory state.
    permit_details = BuildingPermitDetails.objects.select_for_update().get(pk=permit_details.pk)
    validation = validate_permit_site(permit_details, site_room, acting_persona, target_size)
    now = timezone.now()
    permit_details.consumed_at = now
    permit_details.consumed_by_persona = acting_persona
    permit_details.save(update_fields=["consumed_at", "consumed_by_persona"])
    OwnershipEvent.objects.create(
        item_instance=permit_details.item_instance,
        event_type=OwnershipEventType.ACTIVATED,
        notes=(
            f"Activated by {acting_persona} at site {validation.site_room} "
            f"(ward {validation.ward.pk}); size={target_size}, "
            f"grandeur={target_grandeur}"
        ),
    )
    project = _spawn_construction_project(
        permit_details=permit_details,
        ward=validation.ward,
        site_room=validation.site_room,
        acting_persona=acting_persona,
        target_size=target_size,
        target_grandeur=target_grandeur,
    )
    OwnershipEvent.objects.create(
        item_instance=permit_details.item_instance,
        event_type=OwnershipEventType.CONSUMED,
        notes=f"Consumed by Project {project.pk}",
    )
    return project


def _spawn_construction_project(  # noqa: PLR0913
    *,
    permit_details: BuildingPermitDetails,
    ward: Area,
    site_room,  # noqa: ARG001
    acting_persona: Persona,
    target_size: int,
    target_grandeur: int,
) -> Project:
    """Create the Project shell for a building under construction.

    Plan 1's Project framework owns the project surface; we just author
    a row with the right kind + details payload. The threshold/time-
    limit are sensible defaults pre-content; tuning per BuildingKind +
    target_size happens via a later content-authoring layer.
    """
    from datetime import timedelta  # noqa: PLC0415

    from world.buildings.models import BuildingConstructionDetails  # noqa: PLC0415
    from world.projects.constants import (  # noqa: PLC0415
        CompletionMode,
        ProjectKind,
        ProjectStatus,
    )
    from world.projects.models import Project  # noqa: PLC0415

    now = timezone.now()
    # Default threshold scales linearly with size×grandeur — content
    # authoring can override per kind. Time limit defaults to 30 days
    # for SINGLE_THRESHOLD construction (#673 will tune by kind).
    threshold = target_size * target_grandeur * 100
    project = Project.objects.create(
        kind=ProjectKind.BUILDING_CONSTRUCTION,
        completion_mode=CompletionMode.SINGLE_THRESHOLD,
        status=ProjectStatus.ACTIVE,
        owner_persona=acting_persona,
        started_at=now,
        time_limit=now + timedelta(days=30),
        threshold_target=threshold,
        description=f"Construct {permit_details.building_kind.name} at {ward.name}",
    )
    BuildingConstructionDetails.objects.create(
        project=project,
        permit_details=permit_details,
        ward=ward,
        target_size=target_size,
        target_grandeur=target_grandeur,
        constructed_by_persona=acting_persona,
    )
    return project


# ---------------------------------------------------------------------------
# Construction completion
# ---------------------------------------------------------------------------


@transaction.atomic
def complete_building_construction(
    project: Project,
    outcome_tier: object | None = None,  # noqa: ARG001
) -> Building:
    """Spawn a Building from a completed BUILDING_CONSTRUCTION project.

    Registered with ``world.projects.services.register_kind_handler`` at
    app-ready time. Signature matches the framework's ``KindHandler``
    callable (project, outcome_tier).

    Reads the project's ``BuildingConstructionDetails`` for kind / size /
    grandeur / ward. Creates the Building (with an Area shell at level
    BUILDING parented to the ward), snapshots ``space_budget`` from
    ``BuildingSizeTier[target_size]`` (seeded rows — see ``seeds.py``),
    snapshots material contributions to ``BuildingMaterial`` rows
    (bulk_create), destroys each contributed ItemInstance through
    ``destroy_consumed_item_instance`` (always preserved: the contribution PROTECTs it),
    and generates the entry Room (``_generate_entry_room``).

    Idempotent: if a Building already exists for this project, return it
    without re-creating. The unique constraint on
    ``Building.source_project`` enforces this at the DB level too.
    """
    from world.areas.constants import AreaLevel  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415
    from world.items.services.usage import destroy_consumed_item_instance  # noqa: PLC0415
    from world.projects.constants import ContributionKind  # noqa: PLC0415

    existing = Building.objects.filter(source_project=project).first()
    if existing is not None:
        return existing

    details = project.building_construction_details
    permit = details.permit_details
    kind = permit.building_kind
    target_size = details.target_size
    target_grandeur = details.target_grandeur

    area = Area.objects.create(
        name=f"{kind.name} at {details.ward.name}",
        level=AreaLevel.BUILDING,
        parent=details.ward,
    )
    building = Building.objects.create(
        area=area,
        kind=kind,
        target_size=target_size,
        target_grandeur=target_grandeur,
        space_budget=BuildingSizeTier.objects.get(tier=target_size).space_budget,
        constructed_by_persona=details.constructed_by_persona,
        source_project=project,
    )

    # A natural weapon (#4898) is never built into anything; the sweep leaves one alone
    # rather than raising mid-completion (add_contribution refuses one up front).
    contributions = list(
        project.contributions.filter(
            kind=ContributionKind.ITEM, item_instance__natural_weapon_gift__isnull=True
        ).select_related(
            "item_instance__template__minimum_quality_tier",
            "item_instance__quality_tier",
            "item_instance__holder_character_sheet",
            # #4099: destroy_consumed_item_instance reads the game object and its
            # location (the holder whose carried_items it invalidates); load both here
            # so the per-item loop does writes only.
            "item_instance__game_object__db_location",
            "contributor_persona",
        )
    )
    materials = [
        BuildingMaterial(
            building=building,
            item_template=c.item_instance.template,
            item_instance_pk=c.item_instance.pk,
            units=c.item_instance.quantity,
            # Use the instance's actual quality tier; fall back to
            # template floor only when the instance has none set.
            quality_tier=(
                c.item_instance.quality_tier or c.item_instance.template.minimum_quality_tier
            ),
            lore_value=c.item_instance.lore_value,
            contributed_by_persona=c.contributor_persona,
        )
        for c in contributions
    ]
    if materials:
        BuildingMaterial.objects.bulk_create(materials)
        # #4099: each contributed item leaves play by the canonical destroy rule, never a
        # queryset delete. That delete left every carried item's game object on its
        # contributor as a ghost, and raised ProtectedError besides: the Contribution
        # row PROTECTs its item. Contributed items are therefore always preserved
        # (soft-deleted, game object out of play, one CONSUMED event); the soft-delete
        # purge already skips contribution-referenced rows. Per-item writes, over a
        # project's bounded contribution set.
        note = f"Consumed by building construction (Project {project.pk})"
        for contribution in contributions:
            item = contribution.item_instance
            item.quantity = 0
            destroy_consumed_item_instance(item, preserve=True, note=note)

    _generate_entry_room(building)
    return building


def create_entry_room(building: Building, name: str) -> RoomProfile:
    """Create one Evennia Room ObjectDB + ``RoomProfile`` for *building*, named *name*.

    Shared low-level step behind construction flows that need exactly one
    immediately-enterable room in a freshly created ``Building``: house
    construction's fixed "Entry Hall" (``_generate_entry_room`` below) and ship
    construction's deck room (``world.ships.services.complete_ship_construction``).
    The room gets the default size tier (seeded ``Modest``; NULL if seeds are
    absent) and the map origin (0, 0, floor 0).

    Does NOT set ``Building.entry_room`` — callers assign that themselves (and
    ``.save()``) so they control their own field list / logging.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from evennia_extensions.models import RoomProfile, RoomSizeTier  # noqa: PLC0415
    from evennia_extensions.seeds import DEFAULT_ROOM_SIZE_NAME  # noqa: PLC0415

    room = ObjectDB.objects.create(
        db_key=name,
        db_typeclass_path="typeclasses.rooms.Room",
    )
    profile, _ = RoomProfile.objects.update_or_create(
        objectdb=room,
        defaults={
            "area": building.area,
            "is_outdoor": False,
            "size": RoomSizeTier.objects.filter(name=DEFAULT_ROOM_SIZE_NAME).first(),
            "grid_x": 0,
            "grid_y": 0,
            "floor": 0,
        },
    )
    return profile


def _generate_entry_room(building: Building) -> None:
    """Create the building's entry Room and point ``Building.entry_room`` at it.

    Construction creates exactly ONE Evennia Room ObjectDB so the Building
    is immediately enterable; owners lay out the rest with the Room Builder
    (dig/resize/drop, #670) against the space budget. Its "Entry Hall" name is
    PLACEHOLDER — owners rename it like any other room.
    """
    profile = create_entry_room(building, "Entry Hall")
    building.entry_room = profile
    building.save(update_fields=["entry_room"])
    logger.info(
        "Building %s constructed (entry room %s; space budget %d units).",
        building.pk,
        profile.pk,
        building.space_budget,
    )


# ---------------------------------------------------------------------------
# Contribution-value formula for BUILDING_CONSTRUCTION
# ---------------------------------------------------------------------------

MATERIAL_BASE_BOOST = 1.10  # baseline 110% of monetary value
LORE_VALUE_DIVISOR = 100  # lore_value=100 = 2× multiplier on top of base


def contribution_value_for_construction(contribution: Contribution) -> int:
    """How much a single contribution is worth toward a BUILDING_CONSTRUCTION project.

    - AP: not value-bearing (gates labor checks elsewhere); returns 0.
    - MONEY: face value.
    - ITEM (material): ``monetary × max(0, 1 + lore_value / 100) × MATERIAL_BASE_BOOST × units``.
      Materials are 110% of base monetary value; lore-bearing materials
      scale up substantially (lore_value=100 → 2× on top of base = 220%
      effective; lore_value=900 → 10× on top of base = 1100% effective).
      Negative lore_value is clamped at zero — sabotaged / corrupted
      materials don't subtract from project value; the construction just
      gets no benefit from them.
    - CHECK: pass-through value depends on the check's success_level; for
      Plan 3 we treat it as 0 (the project's labor surface lives elsewhere).
    """
    from world.projects.constants import ContributionKind  # noqa: PLC0415

    if contribution.kind == ContributionKind.MONEY:
        return contribution.money_amount or 0
    if contribution.kind == ContributionKind.ITEM:
        instance = contribution.item_instance
        if instance is None:
            return 0
        monetary = instance.template.value
        units = instance.quantity
        lore_multiplier = max(0, 1 + (instance.lore_value / LORE_VALUE_DIVISOR))
        return int(monetary * lore_multiplier * MATERIAL_BASE_BOOST * units)
    return 0


def _style_modifier_source(building: Building) -> str:
    """The ``source`` tag for a building's style-derived modifiers (clean replacement)."""
    return f"style:{building.area_id}"


def sync_building_style_modifiers(building: Building) -> None:
    """Re-materialize a building's architectural-style affinities as cascade modifiers (#1514).

    Deletes the building's prior style-sourced ``LocationValueModifier`` rows on its Area, then
    creates one per ``StyleAffinity`` of the current style (permanent baselines,
    ``change_per_day=0``). They cascade to the building's rooms via the location-stats substrate
    and feed comfort. Idempotent — safe to call after any style change.
    """
    source = _style_modifier_source(building)
    LocationValueModifier.objects.filter(source=source, area_id=building.area_id).delete()
    style = building.architectural_style
    if style is None:
        return
    for affinity in style.affinities.all():
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.AREA,
            area=building.area,
            key_type=KeyType.STAT,
            stat_key=affinity.stat_key,
            value=affinity.value,
            change_per_day=0,
            source=source,
        )


def _recompute_room_comfort_effect(room_profile) -> None:
    """A room's comfort changed → recompute its residents' AP-regen modifiers (#1514)."""
    from world.locations.comfort_effect import (  # noqa: PLC0415
        recompute_room_residents_comfort,
    )

    recompute_room_residents_comfort(room_profile.objectdb)


def _recompute_building_comfort_effect(building: Building) -> None:
    """Every room in the building had its comfort change → recompute their residents (#1514)."""
    from world.areas.services import get_rooms_in_area  # noqa: PLC0415

    for profile in get_rooms_in_area(building.area):
        _recompute_room_comfort_effect(profile)


def can_build_style(persona: Persona, style: ArchitecturalStyle) -> bool:
    """Whether this persona may build in this style (#1469).

    Default (living-realm) styles are open to everyone. Non-default styles are
    the discoverable throwback tier: buildable only once the persona's character
    KNOWS at least one codex entry under the style's ``codex_subject`` — the
    state the clue→RESEARCH pipeline grants on completion. A throwback style
    with no codex subject is unbuildable by construction (nothing can unlock it).
    """
    if not style.is_active:
        return False
    if style.is_default:
        return True
    if style.codex_subject_id is None:
        return False
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.codex.constants import CodexKnowledgeStatus  # noqa: PLC0415
    from world.codex.models import CharacterCodexKnowledge  # noqa: PLC0415

    try:
        roster_entry = persona.character_sheet.roster_entry
    except (AttributeError, ObjectDoesNotExist):
        return False
    return CharacterCodexKnowledge.objects.filter(
        roster_entry=roster_entry,
        entry__subject=style.codex_subject,
        status=CodexKnowledgeStatus.KNOWN,
    ).exists()


@transaction.atomic
def set_building_style(building: Building, style: ArchitecturalStyle | None) -> Building:
    """Assign (or clear) a building's architectural style and re-sync its climate modifiers.

    Permission gating is the caller's concern (owner standing, renovation-Project completion;
    the knowledge gate is ``can_build_style``, checked by ``SetBuildingStyleAction``).
    The style→modifier materialization lives here so callers don't reimplement it.
    """
    building.architectural_style = style
    building.save(update_fields=["architectural_style"])
    sync_building_style_modifiers(building)
    _recompute_building_comfort_effect(building)  # style shifted room comfort → AP regen (#1514)
    return building


class DecorationPlacementError(Exception):
    """A decoration placement was refused; carries a player-facing ``user_message``.

    Never surface ``str(exc)`` to API responses — use ``exc.user_message``.
    """

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


def crafted_decoration_amenity(kind: DecorationKind, quality_tier: QualityTier | None) -> int:
    """The amenity a crafted-furniture placement contributes (#2991 amendment, ADR-0192).

    ADR-0192: quality is the single aggregator that scales everything a crafted item
    contributes — "the crafter's finished quality multiplies everything the item ever grows
    into." Applied here exactly as it scales stat lines elsewhere
    (``ItemInstance.effective_weapon_damage``/``effective_armor_soak``):
    ``round(kind.amenity * quality_tier.stat_multiplier)``. An uncrafted/qualityless instance
    (``quality_tier is None`` — not yet resolved, or the kind isn't crafted-furniture) falls
    back to the kind's plain ``amenity``, matching pre-#2991 behavior.
    """
    if quality_tier is None:
        return kind.amenity
    return round(kind.amenity * float(quality_tier.stat_multiplier))


def _decoration_amenity_value(decoration: RoomDecoration) -> int:
    """The amenity to materialize for one placed decoration (#2991 amendment).

    A crafted-furniture placement (``source_item_instance`` set) scales the kind's base
    ``amenity`` by the anchored item's crafting quality via ``crafted_decoration_amenity``;
    an ordinary catalog placement uses the kind's flat ``amenity`` unchanged.
    """
    kind = decoration.kind
    instance = decoration.source_item_instance
    if instance is None:
        return kind.amenity
    return crafted_decoration_amenity(kind, instance.quality_tier)


def _decoration_modifier_source(decoration: RoomDecoration) -> str:
    """The ``source`` tag for one placed decoration's modifiers (clean removal)."""
    return f"decor:{decoration.pk}"


def _materialize_decoration(decoration: RoomDecoration) -> None:
    """Create the room-scoped comfort modifiers for one placed decoration (#1514).

    The kind's ``amenity`` (quality-scaled for a crafted-furniture placement — #2991
    amendment, see ``_decoration_amenity_value``) becomes an AMENITY modifier; each
    ``DecorationAffinity`` becomes a mitigation modifier on its discomfort axis. All
    room-scoped, permanent (``change_per_day=0``), and source-tagged so removal is a single
    filtered delete. Decorations stack — each one's modifiers sum in the cascade.
    """
    source = _decoration_modifier_source(decoration)
    room_profile = decoration.room_profile
    kind = decoration.kind
    amenity = _decoration_amenity_value(decoration)
    if amenity:
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=room_profile,
            key_type=KeyType.STAT,
            stat_key=StatKey.AMENITY,
            value=amenity,
            change_per_day=0,
            source=source,
        )
    for affinity in kind.affinities.all():
        LocationValueModifier.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=room_profile,
            key_type=KeyType.STAT,
            stat_key=affinity.stat_key,
            value=affinity.value,
            change_per_day=0,
            source=source,
        )


def _anchor_crafted_item_in_room(item_instance: ItemInstance, room_profile) -> None:
    """Physically move a crafted-furniture item into the room and un-hold it (review fix, #2991).

    Mirrors the possession-transfer half of ``give()``/``drop()``
    (``flows.service_functions.inventory``) — a placed piece must stop being carryable/
    giveable/droppable, not just gain a ``RoomDecoration.source_item_instance`` pointer.
    ``ItemState.is_in_possession`` is purely ``game_object.location``-based, so moving the
    object out from under the former holder and clearing ``holder_character_sheet`` (the same
    "unowned item lying in a room" state ``pick_up`` already handles, per the vault-deposit
    precedent in ``drop()``) is what actually closes off Give/Drop/market-sale on the placed
    instance. A test-only ``ItemInstance`` with no ``game_object`` (no physical representation)
    skips the move — nothing to relocate — but still loses its holder.
    """
    from world.items.services.holding import (  # noqa: PLC0415
        carrier_of,
        leave_container_and_body,
        refresh_carried_items,
    )

    former_carrier = carrier_of(item_instance)
    if item_instance.game_object is not None and not item_instance.game_object.move_to(
        room_profile.objectdb, quiet=True
    ):
        msg = f"item_instance {item_instance.pk} could not be moved into the room."
        raise DecorationPlacementError(msg, user_message="That piece can't be placed here.")
    leave_container_and_body(item_instance)
    item_instance.holder_character_sheet = None
    item_instance.save(update_fields=["holder_character_sheet"])
    refresh_carried_items(former_carrier)


def _validate_crafted_decoration_placement(
    *,
    kind: DecorationKind,
    item_instance: ItemInstance | None,
    buyer_persona: Persona | None,
) -> None:
    """Validate a crafted-furniture decoration placement before anything moves (#2991).

    Raises ``DecorationPlacementError`` on any mismatch: missing item_instance, wrong
    template, missing buyer_persona, item not held by the buyer, or item already placed.
    """
    if item_instance is None:
        msg = f"DecorationKind {kind.pk} requires a crafted item_instance."
        raise DecorationPlacementError(
            msg, user_message=f"{kind.name} must be placed from a crafted piece."
        )
    if item_instance.template_id != kind.crafted_item_template_id:
        msg = f"item_instance {item_instance.pk} is not a {kind.crafted_item_template_id}."
        raise DecorationPlacementError(
            msg, user_message=f"That isn't a {kind.crafted_item_template.name}."
        )
    if buyer_persona is None:
        msg = f"DecorationKind {kind.pk} is crafted-furniture but no buyer_persona given."
        raise DecorationPlacementError(msg, user_message="You need to be holding that piece.")
    if item_instance.holder_character_sheet_id != buyer_persona.character_sheet_id:
        msg = f"item_instance {item_instance.pk} is not held by persona {buyer_persona.pk}."
        raise DecorationPlacementError(msg, user_message="You aren't holding that piece.")
    if RoomDecoration.objects.filter(source_item_instance=item_instance).exists():
        msg = f"item_instance {item_instance.pk} is already placed as decor."
        raise DecorationPlacementError(msg, user_message="That piece is already placed.")


def _charge_decoration_cost(*, kind: DecorationKind, buyer_persona: Persona | None) -> None:
    """Charge ``buyer_persona``'s purse for a priced catalog decoration (#2991 decision 3).

    ``buyer_persona=None`` with a priced kind is a caller bug (raises).
    """
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415

    if buyer_persona is None:
        msg = f"DecorationKind {kind.pk} costs {kind.cost_coppers}c but no buyer_persona given."
        raise DecorationPlacementError(msg, user_message="You need to be buying this fixture.")
    try:
        transfer(
            amount=kind.cost_coppers,
            reason=f"decoration placed: {kind.name}",
            from_purse=get_or_create_purse(buyer_persona.character_sheet),
        )
    except ValidationError as exc:
        raise DecorationPlacementError(str(exc), user_message=exc.messages[0]) from exc


@transaction.atomic
def place_decoration(
    room_profile,
    kind: DecorationKind,
    *,
    buyer_persona: Persona | None = None,
    item_instance: ItemInstance | None = None,
) -> RoomDecoration:
    """Place a decoration in a room and materialize its comfort modifiers (#1514, priced #2991).

    Cosmetic/instant. Permission gating (owner/tenant standing) is the caller's concern; this
    owns the place + charge + modifier materialization.

    Two placement shapes:

    - **Ordinary catalog decoration** (``kind.crafted_item_template`` is null): when
      ``kind.cost_coppers > 0``, charges ``buyer_persona``'s purse via ``transfer()`` before
      creating the row — no partial placement on insufficient funds. ``buyer_persona=None``
      with a priced kind is a caller bug (raises), matching #2991's decision 3.
    - **Crafted-furniture decoration** (#2991 amendment): ``item_instance`` must be a held
      ItemInstance of ``kind.crafted_item_template``, not already placed elsewhere. No
      ``cost_coppers`` charge — the crafting itself was the inherent material/labor cost.
      The instance's ``quality_tier`` feeds the decor's amenity via ``crafted_decoration_amenity``.
      Placement **physically moves the item into the room and clears its holder** (review
      fix, matching what ``give()``/``drop()`` do for every other possession change — see
      ``flows.service_functions.inventory``): a placed piece is no longer carryable, giveable,
      or droppable (``ItemState.is_in_possession`` is location-based), so the same physical
      instance can't simultaneously decorate a room and be handed off/sold elsewhere. This is
      the same "unowned item lying around" state ``pick_up`` already expects (the vault-deposit
      precedent in ``drop()``) — removing the decoration leaves the item sitting in the room,
      reachable and pick-up-able by anyone, not auto-returned to a specific holder. Distinct
      from — and NOT wired to — the older, uncalled ``RoomItem``/``place_item_in_room``
      (``world.items.polish_services``, #676 Phase F, feeds ``RoomPolish``/prestige, not
      comfort); flagged in the buildings glossary so the two don't drift further apart.
      ``buyer_persona`` is REQUIRED for a crafted placement (fails closed) — unlike the
      catalog branch, there's no zero-cost case that could omit it.

    Raises ``DecorationPlacementError`` on a funds/kwarg/item mismatch.
    """
    if kind.crafted_item_template_id is not None:
        _validate_crafted_decoration_placement(
            kind=kind, item_instance=item_instance, buyer_persona=buyer_persona
        )
        _anchor_crafted_item_in_room(item_instance, room_profile)
    elif kind.cost_coppers:
        _charge_decoration_cost(kind=kind, buyer_persona=buyer_persona)

    decoration = RoomDecoration.objects.create(
        room_profile=room_profile, kind=kind, source_item_instance=item_instance
    )
    _materialize_decoration(decoration)
    _recompute_room_comfort_effect(room_profile)  # decor shifted room comfort → AP regen (#1514)
    return decoration


@transaction.atomic
def remove_decoration(decoration: RoomDecoration) -> None:
    """Remove a placed decoration and delete its comfort modifiers (#1514).

    A crafted-furniture placement's anchored item (``source_item_instance``, #2991 review
    fix) is NOT moved anywhere further here — it was already relocated into the room and
    un-held at placement time (``_anchor_crafted_item_in_room``), so removing the decoration
    just leaves it sitting there as an ordinary, unowned, pick-up-able object (the same state
    ``pick_up`` already expects) rather than teleporting it back into a specific holder's
    hands — "unplace" returns the item to normal object status, not to any one player.
    """
    room_profile = decoration.room_profile
    LocationValueModifier.objects.filter(
        source=_decoration_modifier_source(decoration),
        room_profile=room_profile,
    ).delete()
    decoration.delete()
    _recompute_room_comfort_effect(room_profile)  # decor removed → AP regen recompute (#1514)


# ---------------------------------------------------------------------------
# Building purchase (#2991) — a real coin front door onto LocationOwnership,
# alongside the existing CG-time grant_property_house freebie.
# ---------------------------------------------------------------------------

_PLACEHOLDER_TREASURY_ORG_NAME = "Unclaimed Properties Ward Office (placeholder)"
_PLACEHOLDER_TREASURY_ORG_TYPE_NAME = "ward-office"


class BuildingPurchaseError(Exception):
    """A building purchase was refused; carries a player-facing ``user_message``.

    Never surface ``str(exc)`` to API responses — use ``exc.user_message``.
    """

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        self.user_message = user_message or message


def _placeholder_treasury_organization() -> Organization:
    """Get-or-create the shared fallback ward/crown org a listing's sale coin sinks into.

    Name-keyed for concurrency-safe idempotency, mirroring
    ``property_grant_services._placeholder_ward_area``. Real content sets ``BuildingListing.
    organization`` per listing via fixture upsert; this is only the fresh-DB/no-org fallback
    (Adopted defaults).
    """
    from world.societies.models import Organization, OrganizationType  # noqa: PLC0415

    org_type, _ = OrganizationType.objects.get_or_create(name=_PLACEHOLDER_TREASURY_ORG_TYPE_NAME)
    from world.channels.services import provision_org_channel  # noqa: PLC0415

    organization, created = Organization.objects.get_or_create(
        name=_PLACEHOLDER_TREASURY_ORG_NAME, defaults={"org_type": org_type}
    )
    if created:
        provision_org_channel(organization)
    return organization


@transaction.atomic
def purchase_building(*, persona: Persona, listing: BuildingListing) -> BuildingListing:
    """Buy a listed ``Building`` with coin (#2991): deed transfer + treasury sink.

    Validates the listing is still available, debits ``persona``'s purse into the listing's
    (or the shared placeholder) ward/crown treasury via ``transfer()``, transfers
    ``LocationOwnership`` of the building's ``Area`` to ``persona`` via the existing
    ``transfer_ownership`` lifecycle helper (ends any prior active ownership row, cascades
    most-specific-wins to every room inside — unchanged mechanism), stamps
    ``Building.owner_persona`` (the polish/prestige + upkeep-purse anchor —
    ``upkeep_services``/``polish_services`` both read this field, not ``LocationOwnership``,
    so both must move together for upkeep/prestige to actually reach the new owner), and flips
    the listing to sold. Raises ``BuildingPurchaseError`` on an already-sold listing or
    insufficient funds.
    """
    from world.currency.services import (  # noqa: PLC0415
        get_or_create_purse,
        get_or_create_treasury,
        transfer,
    )
    from world.locations.services import transfer_ownership  # noqa: PLC0415

    if not listing.is_available:
        msg = f"listing {listing.pk} already sold"
        raise BuildingPurchaseError(msg, user_message="That property has already sold.")

    building = listing.building
    organization = listing.organization or _placeholder_treasury_organization()
    try:
        transfer(
            amount=listing.price_coppers,
            reason=f"building purchase: {building}",
            from_purse=get_or_create_purse(persona.character_sheet),
            to_treasury=get_or_create_treasury(organization),
        )
    except ValidationError as exc:
        raise BuildingPurchaseError(str(exc), user_message=exc.messages[0]) from exc

    transfer_ownership(
        area=building.area, to_persona=persona, notes=f"purchased listing #{listing.pk}"
    )
    building.owner_persona = persona
    building.save(update_fields=["owner_persona"])

    listing.is_available = False
    listing.sold_to_persona = persona
    listing.sold_at = timezone.now()
    listing.save(update_fields=["is_available", "sold_to_persona", "sold_at"])
    return listing
