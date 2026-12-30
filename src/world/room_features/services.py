"""Service layer for the Room Features framework.

- Service strategy registry — each feature's home app registers a handler
  at app-ready time (Sanctum: ``world.magic``).
- ``complete_room_feature_progression`` — the ROOM_FEATURE_PROGRESSION
  ProjectKind handler. Looks up the project's
  :class:`RoomFeatureProgressionDetails`, finds the right strategy via
  the registry, and invokes it with ``(project, target_level,
  outcome_tier)``.
- ``can_modify_room_features`` — permission gate for install/upgrade.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.room_features.constants import (
    OWNER_TYPE_ORG_TYPE_NAMES,
    OWNER_TYPE_WORDS,
    SOCIAL_HUB_CROWD_DRAW_PER_LEVEL,
    SOCIAL_HUB_TRAFFIC_SOURCE,
    STRATEGIES_THAT_KEEP_THEIR_ROW,
    RoomFeatureOwnerType,
    RoomFeatureServiceStrategy,
)
from world.room_features.exceptions import (
    RoomAlreadyHasFeatureError,
    RoomFeatureError,
    RoomKeepsOldFeatureError,
)
from world.scenes.level_services import level_of

if TYPE_CHECKING:
    from datetime import datetime

    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject

    from evennia_extensions.models import RoomProfile
    from world.checks.types import CheckOutcome
    from world.projects.models import Project
    from world.room_features.models import (
        RoomFeatureInstance,
        RoomFeatureKind,
        RoomFeatureProgressionDetails,
    )
    from world.scenes.models import Persona


# ---------------------------------------------------------------------------
# Service strategy registry
# ---------------------------------------------------------------------------


# Signature: handler(project, target_level, outcome_tier) -> None
RoomFeatureStrategyHandler = Callable[["Project", int, "CheckOutcome | None"], None]


def _default_strategy_not_registered(
    project: Project, target_level: int, outcome_tier: CheckOutcome | None
) -> None:
    msg = (
        "No room-feature strategy registered yet for this kind. Each kind's "
        "home app must call register_room_feature_strategy() at app-ready time."
    )
    raise NotImplementedError(msg)


ROOM_FEATURE_STRATEGIES: dict[str, RoomFeatureStrategyHandler] = {}

# The at-ready baseline: registrations made with ``as_default=True`` (every
# ``AppConfig.ready()`` call site) land here too, so ``reset`` restores the
# fully-wired registry — never the empty import-time state (#2490: an
# import-time snapshot let a tearDown reset wipe sanctum's registration for
# the rest of the CI shard process).
_DEFAULT_STRATEGIES: dict[str, RoomFeatureStrategyHandler] = {}


def register_room_feature_strategy(
    strategy_key: str,
    handler: RoomFeatureStrategyHandler,
    *,
    as_default: bool = False,
) -> None:
    """Register/override the strategy handler for ``strategy_key``.

    Each feature's home app calls this at app-ready time with
    ``as_default=True`` so the registration survives test resets. Sanctum's
    ``world.magic`` registers ``RoomFeatureServiceStrategy.SANCTUM`` →
    ``world.magic.services.sanctum.handle_progression``. Tests wiring a mock
    override omit ``as_default`` and pair with
    :func:`reset_room_feature_strategies` in tearDown.
    """
    ROOM_FEATURE_STRATEGIES[strategy_key] = handler
    if as_default:
        _DEFAULT_STRATEGIES[strategy_key] = handler


def reset_room_feature_strategies() -> None:
    """Restore the at-ready baseline registrations. Test-only escape hatch."""
    ROOM_FEATURE_STRATEGIES.clear()
    ROOM_FEATURE_STRATEGIES.update(_DEFAULT_STRATEGIES)


# ---------------------------------------------------------------------------
# A room's one feature row
# ---------------------------------------------------------------------------


def feature_slot_refusal(room_profile: RoomProfile) -> RoomFeatureError | None:
    """Why no new feature can go into this room, or None when one can.

    A room has one ``RoomFeatureInstance`` row, and removing a feature only dissolves it.
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    occupant = RoomFeatureInstance.objects.filter(room_profile=room_profile).first()
    if occupant is None:
        return None
    if occupant.dissolved_at is None:
        return RoomAlreadyHasFeatureError()
    if occupant.feature_kind.service_strategy in STRATEGIES_THAT_KEEP_THEIR_ROW:
        return RoomKeepsOldFeatureError(occupant.feature_kind.name)
    return None


@transaction.atomic
def put_feature_in_room(
    room_profile: RoomProfile,
    feature_kind: RoomFeatureKind,
    *,
    level: int = 1,
    begun_at: datetime | None = None,
) -> RoomFeatureInstance:
    """Create the room's feature row, replacing a dissolved one that holds no history.

    Every path that puts a feature into a room calls this. Raises the refusal
    ``feature_slot_refusal`` names. ``begun_at`` is when the project that ends here began.
    If the dissolved feature, of the same kind, stood in the room then, the project was an
    upgrade of it. The feature comes back with its details, so a vault keeps its founder
    and its access list.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    # One install at a time for each room: the row found below is deleted, so a second
    # install waits here and then finds the first one's feature.
    list(RoomProfile.objects.select_for_update().filter(pk=room_profile.pk))
    refusal = feature_slot_refusal(room_profile)
    if refusal is not None:
        raise refusal
    dissolved = RoomFeatureInstance.objects.filter(room_profile=room_profile).first()
    if dissolved is not None:
        if (
            begun_at is not None
            and dissolved.feature_kind_id == feature_kind.pk
            and dissolved.installed_at <= begun_at < dissolved.dissolved_at
        ):
            dissolved.dissolved_at = None
            dissolved.level = max(level, dissolved.level)
            dissolved.last_upgraded_at = timezone.now()
            dissolved.save(update_fields=["dissolved_at", "level", "last_upgraded_at"])
            return dissolved
        dissolved.delete()
    return RoomFeatureInstance.objects.create(
        room_profile=room_profile, feature_kind=feature_kind, level=level
    )


def building_rules_refusal(room_profile: RoomProfile, feature_kind: RoomFeatureKind) -> str | None:
    """Why this kind may not be installed here by a player, or None when it may.

    Reads the two limits staff set on a kind: ``allowed_building_kinds`` and
    ``required_building_owner_types``. No rows means no limit.
    """
    from world.buildings.room_services import building_for_room  # noqa: PLC0415
    from world.locations.constants import HolderType  # noqa: PLC0415
    from world.locations.services import effective_owner  # noqa: PLC0415
    from world.room_features.models import RoomFeatureKindOwnerType  # noqa: PLC0415

    allowed_kinds = list(feature_kind.allowed_building_kinds.all())
    if allowed_kinds:
        building = building_for_room(room_profile.objectdb)
        if building is None or building.kind not in allowed_kinds:
            names = " or ".join(kind.name for kind in allowed_kinds)
            return f"The {feature_kind.name} can only be built in a building of this kind: {names}."
    allowed_owners = list(
        RoomFeatureKindOwnerType.objects.filter(feature_kind=feature_kind).values_list(
            "owner_type", flat=True
        )
    )
    if not allowed_owners:
        return None
    ownership = effective_owner(room_profile.objectdb)
    if ownership is not None:
        if ownership.holder_type == HolderType.PERSONA:
            if RoomFeatureOwnerType.PERSONA in allowed_owners:
                return None
        elif ownership.holder_organization.org_type.name in {
            OWNER_TYPE_ORG_TYPE_NAMES.get(owner) for owner in allowed_owners
        }:
            return None
    words = " or ".join(word for owner, word in OWNER_TYPE_WORDS.items() if owner in allowed_owners)
    return f"The {feature_kind.name} can only be built in a room owned by {words}."


# ---------------------------------------------------------------------------
# ROOM_FEATURE_PROGRESSION Project handler — wired in apps.py
# ---------------------------------------------------------------------------


def complete_room_feature_progression(
    project: Project, outcome_tier: CheckOutcome | None = None
) -> None:
    """Handle resolution of a ROOM_FEATURE_PROGRESSION project.

    Loads the per-project ``RoomFeatureProgressionDetails`` payload,
    looks up the target ``RoomFeatureKind.service_strategy`` in the
    registry, and dispatches with ``(project, target_level, outcome_tier)``.
    """
    from world.room_features.models import RoomFeatureProgressionDetails  # noqa: PLC0415

    details = (
        RoomFeatureProgressionDetails.objects.select_related("target_feature_kind")
        .filter(project=project)
        .first()
    )
    if details is None:
        msg = (
            f"Project {project.pk} resolved as ROOM_FEATURE_PROGRESSION but has "
            "no RoomFeatureProgressionDetails row."
        )
        raise RuntimeError(msg)

    strategy_key = details.target_feature_kind.service_strategy
    handler = ROOM_FEATURE_STRATEGIES.get(strategy_key)
    if handler is None:
        handler = _default_strategy_not_registered
    handler(project, details.target_level, outcome_tier)


# ---------------------------------------------------------------------------
# Permission gate
# ---------------------------------------------------------------------------


# Strategy keys the staff-fiat installer refuses (#3269): SANCTUM is
# ritual-installed (its handler needs the ritual/persona context a bare fiat
# lacks) and VAULT's detail row is persona-owned (``VaultDetails.founder_persona``
# non-null PROTECT) — neither can be minted "as staff". Ward/alarm/bars are a
# different seam entirely (ROOM_DEFENSE_INSTALLATION) and never reach here.
STAFF_FIAT_UNSUPPORTED_STRATEGIES: frozenset[str] = frozenset({"SANCTUM", "VAULT"})


def staff_install_feature(
    room_profile: RoomProfile,
    feature_kind,
    *,
    owner_persona: Persona,
    target_level: int = 1,
) -> str | None:
    """Install/level a room feature by staff fiat (#3269 Phase B).

    Runs the IDENTICAL per-kind strategy handler as the player project path —
    by minting a real, instantly-completed ROOM_FEATURE_PROGRESSION project
    and dispatching ``complete_room_feature_progression`` on it. Zero cost,
    zero funding window, full audit trail (the completed project row records
    the fiat), and no second install seam that could drift from the player
    one. Returns a refusal message, or ``None`` on success.
    """
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.projects.constants import CompletionMode, ProjectKind, ProjectStatus  # noqa: PLC0415
    from world.projects.models import Project  # noqa: PLC0415
    from world.room_features.models import (  # noqa: PLC0415
        RoomFeatureInstance,
        RoomFeatureProgressionDetails,
    )

    if feature_kind.service_strategy in STAFF_FIAT_UNSUPPORTED_STRATEGIES:
        return (
            f"{feature_kind.name} cannot be installed by fiat — it needs its own "
            "install path (ritual or founder-owned)."
        )
    existing = RoomFeatureInstance.objects.filter(room_profile=room_profile).active().first()
    if existing is not None and existing.feature_kind_id != feature_kind.pk:
        return (
            f"This room already carries a {existing.feature_kind.name} "
            "(one feature per room); remove it first."
        )
    if existing is not None and target_level <= existing.level:
        return f"{feature_kind.name} is already at level {existing.level}."
    if existing is None:
        refusal = feature_slot_refusal(room_profile)
        if refusal is not None:
            return refusal.user_message
    now = _tz.now()
    project = Project.objects.create(
        kind=ProjectKind.ROOM_FEATURE_PROGRESSION,
        completion_mode=CompletionMode.SINGLE_THRESHOLD,
        owner_persona=owner_persona,
        started_at=now,
        time_limit=now,
        threshold_target=0,
        status=ProjectStatus.COMPLETED,
        description=f"Staff fiat: {feature_kind.name} to level {target_level} (#3269)",
    )
    RoomFeatureProgressionDetails.objects.create(
        project=project,
        target_room_profile=room_profile,
        target_feature_kind=feature_kind,
        target_level=target_level,
    )
    complete_room_feature_progression(project, outcome_tier=None)
    return None


def staff_dissolve_feature(room_profile: RoomProfile) -> str | None:
    """Dissolve the room's active feature by staff fiat (#3269 Phase B).

    Soft-delete (``dissolved_at``), then reconcile the side effects the
    install strategies own: the crowd-draw TRAFFIC modifier drops via
    ``sync_social_hub_traffic`` (correct-after-dissolve by design), and a
    crier's Functionary is removed. ``is_social_hub`` is deliberately left
    set (a staff-set baseline may predate the feature — the same rule the
    install handler documents). Returns a refusal message, or ``None``.
    """
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    instance = RoomFeatureInstance.objects.filter(room_profile=room_profile).active().first()
    if instance is None:
        return "This room has no active feature."
    strategy = instance.feature_kind.service_strategy
    instance.dissolved_at = _tz.now()
    instance.save(update_fields=["dissolved_at"])
    if strategy == RoomFeatureServiceStrategy.SOCIAL_HUB:
        sync_social_hub_traffic(room_profile)
    if strategy == RoomFeatureServiceStrategy.TOWN_CRIER:
        from world.npc_services.functionaries import remove_functionary  # noqa: PLC0415
        from world.room_features.seeds import ensure_town_crier_role  # noqa: PLC0415

        role = ensure_town_crier_role()
        if role is not None:
            remove_functionary(role=role, room=room_profile)
    return None


def can_modify_room_features(persona: Persona, room: DefaultObject) -> bool:
    """Standing required to install or upgrade a feature in this room.

    Composes the existing ``world.locations.services`` checks. A persona
    has standing when they own the room (directly or via cascade through
    org membership) OR have an active tenancy. The Plan 4 spec also
    mentions building-manager standing as a third condition, but the
    ``BuildingManager`` model is not yet built (#670-era work) — the
    install/upgrade UI gates only on owner+tenant for now. When
    ``BuildingManager`` lands, extend this gate before broadening UI
    surfaces that rely on it.
    """
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415

    # TENANT (#3902): "can change a house" in Apostate's words. Furnishing is the
    # tenant's business; the STRUCTURAL work in world.buildings is a Trustee power.
    return has_standing(persona, room, at_least=LocationRole.TENANT)


def _install_or_level_feature(project: Project, target_level: int) -> RoomFeatureProgressionDetails:
    """Shared row-only progression: create the instance at L1 or bump its level.

    Returns the project's progression details so kind-specific handlers can hang
    side effects (e.g. the Town Crier's functionary placement) off the target room.
    """
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.models import (  # noqa: PLC0415
        RoomFeatureInstance,
        RoomFeatureProgressionDetails,
    )

    details = RoomFeatureProgressionDetails.objects.select_related(
        "target_room_profile", "target_feature_kind"
    ).get(project=project)
    instance = (
        RoomFeatureInstance.objects.filter(
            room_profile=details.target_room_profile,
            feature_kind=details.target_feature_kind,
        )
        .active()
        .first()
    )
    if instance is None:
        put_feature_in_room(
            details.target_room_profile,
            details.target_feature_kind,
            level=max(1, target_level),
            begun_at=project.started_at,
        )
        return details
    if target_level > instance.level:
        instance.level = target_level
        instance.last_upgraded_at = _tz.now()
        instance.save(update_fields=["level", "last_upgraded_at"])
    return details


def handle_command_center_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """COMMAND_CENTER strategy (#930): install or level the feature instance.

    Unlike Sanctum (ritual-installed), a Command Center installs through the
    plain ROOM_FEATURE_PROGRESSION project — level 1 creates the instance,
    higher targets bump it. Its 'content' is reachability: the family books
    surface where a Command Center stands.
    """
    _install_or_level_feature(project, target_level)


def handle_bank_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """BANK strategy (#2540 Layer 4): row-only install.

    The feature's 'content' is reachability — where one stands, the org-vault
    deposit/withdraw actions may be performed. Custody itself lives in
    ``world.items``' ``OrganizationVault``, never in the room.
    """
    _install_or_level_feature(project, target_level)


def handle_notice_board_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """NOTICE_BOARD strategy (#1450): row-only install.

    The board's 'content' is reachability — where one stands, the room carries
    the local tidings slice (arrival echo, ``tidings local``, web hub panel).

    #3286: also get-or-creates the player-postable ``boards.Board`` row
    anchored to this room, so a freshly-installed Notice Board is immediately
    postable — no separate lazy-creation step is needed once the feature
    installs (the ``PostToBoardAction`` lazy get_or_create at first post is
    the fallback for a room whose feature installed before #3286 shipped).
    """
    details = _install_or_level_feature(project, target_level)

    from world.boards.services import get_or_create_location_board  # noqa: PLC0415

    get_or_create_location_board(details.target_room_profile)


def handle_town_crier_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """TOWN_CRIER strategy (#1450): install the row AND place the crier NPC.

    The crier is a Functionary of the seeded "Town Crier" NPCRole, placed
    idempotently in the target room — the visible IC anchor for the same
    local-tidings reader the Notice Board provides.

    ``NPCRole`` is content-repo-owned (#2698) — the row still installs even
    when the "Town Crier" role isn't authored/sampled, but no crier
    Functionary is placed in that case (nothing to place it as).
    """
    from world.npc_services.functionaries import place_functionary  # noqa: PLC0415
    from world.room_features.seeds import ensure_town_crier_role  # noqa: PLC0415

    details = _install_or_level_feature(project, target_level)
    role = ensure_town_crier_role()
    if role is not None:
        place_functionary(role=role, room=details.target_room_profile)


def active_hub_feature(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active civic-hub feature (Notice Board or Town Crier), or None.

    ``RoomFeatureInstance`` is a OneToOne per room, so a room carries at most one
    hub surface — board XOR crier. Callers gate every hub read on this.
    """
    return next(
        (
            instance
            for instance in room_profile.cached_room_feature_instances
            if instance.dissolved_at is None
            and instance.feature_kind.service_strategy
            in (
                RoomFeatureServiceStrategy.NOTICE_BOARD,
                RoomFeatureServiceStrategy.TOWN_CRIER,
            )
        ),
        None,
    )


# ---------------------------------------------------------------------------
# #675 feature-kind active-instance helpers — read-time bonus lookups.
# Each mirrors active_hub_feature's shape: filter by service_strategy, .active().
# ---------------------------------------------------------------------------


def active_library_in(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active Library feature, or None.

    Consumed at ``CodexTeachingOffer.accept`` to discount the learner's AP
    cost by ``instance.level * LIBRARY_AP_DISCOUNT_PER_LEVEL``.
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    return (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.LIBRARY,
        )
        .select_related("feature_kind")
        .active()
        .first()
    )


def active_training_room_in(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active Training Room feature, or None.

    Consumed at ``learn_technique`` to discount the learner's AP cost by
    ``instance.level * TRAINING_ROOM_AP_DISCOUNT_PER_LEVEL``.
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    return (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.TRAINING_ROOM,
        )
        .select_related("feature_kind")
        .active()
        .first()
    )


def active_siege_deck_in(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active Siege Deck feature, or None.

    Consumed at the battle bridge to add ``instance.level *
    SIEGE_DECK_ARMAMENT_PER_LEVEL`` to the ship's effective armament.
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    return (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.SIEGE_DECK,
        )
        .select_related("feature_kind")
        .active()
        .first()
    )


def active_captains_quarters_in(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active Captain's Quarters feature, or None.

    Reachability-only — no numeric bonus. Consumed by future surfaces that
    gate on "a Captain's Quarters stands here."
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    return (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.CAPTAINS_QUARTERS,
        )
        .select_related("feature_kind")
        .active()
        .first()
    )


def active_social_hub_in(room_profile: RoomProfile) -> RoomFeatureInstance | None:
    """The room's active Social Hub feature, or None (#1694).

    Consumed at read time by the renown award path (fame/prestige multiplier)
    and the room-traffic substrate (crowd-draw bonus). ``level`` drives every
    magnitude — see the ``SOCIAL_HUB_*`` constants. Returns None once the
    feature is dissolved, so amplification auto-clears without touching
    ``RoomProfile.is_social_hub`` (the baseline designation persists).
    """
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    return (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.SOCIAL_HUB,
        )
        .select_related("feature_kind")
        .active()
        .first()
    )


def handle_library_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """LIBRARY strategy (#675): row-only install/level.

    The discount is read-time — ``active_library_in(room)`` at codex accept.
    """
    _install_or_level_feature(project, target_level)


def handle_workshop_of_iniquity_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """WORKSHOP_OF_INIQUITY strategy (#1825): row-only install/level.

    The workshop gates criminal projects (frame jobs now; future counterfeiting /
    heist planning) — the gate is read-time (``frame_jobs._workshop_in_room``), so
    the handler is a plain install/level.
    """
    _install_or_level_feature(project, target_level)


def handle_training_room_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """TRAINING_ROOM strategy (#675): row-only install/level.

    The discount is read-time — ``active_training_room_in(room)`` at
    ``learn_technique``.
    """
    _install_or_level_feature(project, target_level)


def handle_siege_deck_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """SIEGE_DECK strategy (#675): row-only install/level.

    The armament bonus is read-time — ``active_siege_deck_in(room)`` at
    the battle bridge.
    """
    _install_or_level_feature(project, target_level)


def handle_captains_quarters_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """CAPTAINS_QUARTERS strategy (#675): row-only install.

    Reachability-only feature (like Command Center). No numeric bonus.
    """
    _install_or_level_feature(project, target_level)


def sync_social_hub_traffic(room_profile: RoomProfile) -> None:
    """Reconcile the room's crowd-draw TRAFFIC modifier to its hub's current level.

    Idiomatic crowd draw (#1694): the hub contributes a ``LocationValueModifier``
    on the room's TRAFFIC stat, which flows through the location cascade into
    ``room_activity_band`` — so a busier hub automatically draws bigger crowds AND
    spreads deeds further (more fame from retelling, the spread-path amplification
    Apostate ratified). Reconciled from the *current* active hub, so it is correct
    after install, upgrade, OR dissolve (a future dissolve path need only call
    this): no active hub → value 0 → the cascade row is deleted. Dependency
    direction stays clean — room_features depends on locations, never the reverse.
    """
    from world.locations.constants import StatKey  # noqa: PLC0415
    from world.locations.services import set_room_stat_modifier  # noqa: PLC0415

    instance = active_social_hub_in(room_profile)
    value = instance.level * SOCIAL_HUB_CROWD_DRAW_PER_LEVEL if instance else 0
    set_room_stat_modifier(
        room_profile,
        StatKey.TRAFFIC,
        source=SOCIAL_HUB_TRAFFIC_SOURCE,
        value=value,
    )


def handle_social_hub_progression(
    project: Project,
    target_level: int,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """SOCIAL_HUB strategy (#1694): install/level the feature, mark the hub, draw crowds.

    Beyond the row-only install every other #675 feature does, this:
    - flips the room's ``is_social_hub`` designation on — an amplified hub implies
      a hub; and
    - reconciles the room's crowd-draw TRAFFIC modifier to the new level
      (``sync_social_hub_traffic``), which the deed-spreading path reads via
      ``room_activity_band`` — so higher-level hubs spread deeds further and win
      more fame from the retelling.

    Dissolving the feature does NOT clear ``is_social_hub``: the amplification
    ends (no active instance; ``active_social_hub_in`` returns None and a
    reconcile drops the TRAFFIC modifier) but the baseline gossip-hub
    designation — which staff may also have set independently (#1572) — is
    deliberately left in place rather than risk clobbering a staff-set baseline.
    """
    details = _install_or_level_feature(project, target_level)
    room_profile = details.target_room_profile
    if not room_profile.is_social_hub:
        room_profile.is_social_hub = True
        room_profile.save(update_fields=["is_social_hub"])
    sync_social_hub_traffic(room_profile)


# ---------------------------------------------------------------------------
# ROOM_DEFENSE_INSTALLATION Project handler -- wired in apps.py (#2177)
# ---------------------------------------------------------------------------


def complete_defense_installation(
    project: Project,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """Handle resolution of a ROOM_DEFENSE_INSTALLATION project (#2177).

    Plain three-way branch on defense_kind -- no dict registry, unlike
    ROOM_FEATURE_STRATEGIES, since all three kinds ship in this app and are
    fixed mechanics, not a catalog other apps plug into (Decision 2).
    """
    from world.room_features.constants import DefenseKind  # noqa: PLC0415
    from world.room_features.models import DefenseProgressionDetails  # noqa: PLC0415

    details = (
        DefenseProgressionDetails.objects.select_related(
            "target_exit_profile", "target_room_profile", "resonance"
        )
        .filter(project=project)
        .first()
    )
    if details is None:
        msg = (
            f"Project {project.pk} resolved as ROOM_DEFENSE_INSTALLATION but has "
            "no DefenseProgressionDetails row."
        )
        raise RuntimeError(msg)

    if details.defense_kind == DefenseKind.EXIT_BARS:
        from evennia_extensions.models import ExitProfile  # noqa: PLC0415
        from world.apartments.doors import exits_bars_go_on  # noqa: PLC0415

        ordered = details.target_exit_profile.objectdb
        for half in exits_bars_go_on(ordered, project.owner_persona):
            _install_or_level_bars(ExitProfile.get_or_create_for_exit(half), details.target_level)
    elif details.defense_kind == DefenseKind.ROOM_WARD:
        _install_or_level_ward(
            details.target_room_profile,
            details.target_level,
            details.resonance,
            reaction_condition=details.reaction_condition,
            reaction_damage_amount=details.reaction_damage_amount or 0,
        )
    else:
        _install_or_level_alarm(details.target_room_profile, details.target_level)


# ---------------------------------------------------------------------------
# STRUCTURE_REPAIR Project (#5350): repair is a project
# ---------------------------------------------------------------------------


def start_structure_repair(*, persona: Persona, thing: ObjectDB) -> Project:  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    """Open a ``STRUCTURE_REPAIR`` project that empties the damage ``thing`` has taken.

    What the project is funded to, and the days it has, are the thing's durability row's
    ``repair_threshold`` and ``repair_days``: staff author them with the rest of how tough
    that kind of thing is. Raises ``NothingToRepair`` for a thing with no damage and
    ``RepairUnderWay`` when a repair of it is already open.
    """
    from datetime import timedelta  # noqa: PLC0415

    from django.db import transaction  # noqa: PLC0415

    from world.combat.services.thing_damage import thing_durability  # noqa: PLC0415
    from world.mechanics.models import ObjectDamage  # noqa: PLC0415
    from world.projects.constants import (  # noqa: PLC0415
        ProjectKind,
        ProjectStatus,
    )
    from world.projects.services import open_project  # noqa: PLC0415
    from world.room_features.exceptions import NothingToRepair, RepairUnderWay  # noqa: PLC0415
    from world.room_features.models import StructureRepairDetails  # noqa: PLC0415

    damage = ObjectDamage.objects.filter(objectdb=thing).first()
    if damage is None or (damage.damage_taken == 0 and damage.broken_at is None):
        raise NothingToRepair
    if StructureRepairDetails.objects.filter(
        damage=damage,
        applied_at__isnull=True,
        project__status__in=(ProjectStatus.PLANNING, ProjectStatus.ACTIVE),
    ).exists():
        raise RepairUnderWay

    durability = thing_durability(thing)
    with transaction.atomic():
        project = open_project(
            kind=ProjectKind.STRUCTURE_REPAIR,
            owner_persona=persona,
            lasts=timedelta(days=durability.repair_days),
            threshold_target=durability.repair_threshold,
            description=f"Repair {thing.key}",
        )
        StructureRepairDetails.objects.create(project=project, damage=damage)
    return project


def complete_structure_repair(
    project: Project,
    outcome_tier: CheckOutcome | None = None,  # noqa: ARG001
) -> None:
    """Kind handler: empty the repaired thing's damage and clear its broken stamp, once.

    Registered ``success_only``: a repair that lapsed unfunded leaves the damage as it was.
    The ``applied_at`` claim makes a second run change nothing.
    """
    from django.db import transaction  # noqa: PLC0415
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.models import StructureRepairDetails  # noqa: PLC0415

    with transaction.atomic():
        now = _tz.now()
        claimed = StructureRepairDetails.objects.filter(
            project=project, applied_at__isnull=True
        ).update_with_reason(reason="issue #3817: intentional atomic write", applied_at=now)
        if not claimed:
            return
        details = StructureRepairDetails.objects.select_related("damage").get(project=project)
        # The update above is a raw write; the identity map keeps this instance as it was.
        details.applied_at = now
        damage = details.damage
        damage.damage_taken = 0
        damage.broken_at = None
        damage.save(update_fields=["damage_taken", "broken_at"])


def _install_or_level_bars(exit_profile, target_level: int) -> None:
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.models import ExitBarsDetails  # noqa: PLC0415

    details = ExitBarsDetails.objects.filter(exit_profile=exit_profile).first()
    if details is None:
        ExitBarsDetails.objects.create(exit_profile=exit_profile, level=max(1, target_level))
        return
    if details.dissolved_at is not None:
        # Bars an exit lost to destruction stay as a row (one per exit): new bars reuse it.
        details.dissolved_at = None
        details.level = max(1, target_level)
        details.last_upgraded_at = _tz.now()
        details.save(update_fields=["dissolved_at", "level", "last_upgraded_at"])
        return
    if target_level > details.level:
        details.level = target_level
        details.last_upgraded_at = _tz.now()
        details.save(update_fields=["level", "last_upgraded_at"])


def _install_or_level_ward(
    room_profile: RoomProfile,
    target_level: int,
    resonance,
    *,
    reaction_condition=None,
    reaction_damage_amount: int = 0,
) -> None:
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.models import RoomWardDetails  # noqa: PLC0415

    details = RoomWardDetails.objects.filter(room_profile=room_profile).active().first()
    if details is None:
        RoomWardDetails.objects.create(
            room_profile=room_profile,
            level=max(1, target_level),
            resonance=resonance,
            reaction_condition=reaction_condition,
            reaction_damage_amount=reaction_damage_amount,
        )
        return
    update_fields: list[str] = []
    if target_level > details.level:
        details.level = target_level
        details.last_upgraded_at = _tz.now()
        update_fields.extend(["level", "last_upgraded_at"])
    # Update reaction fields if new values were provided on upgrade.
    # A None condition preserves the existing one; a non-None condition
    # replaces it. Damage is always set (0 is a valid "no damage" choice).
    if reaction_condition is not None:
        details.reaction_condition = reaction_condition
        update_fields.append("reaction_condition")
    if reaction_damage_amount:
        details.reaction_damage_amount = reaction_damage_amount
        update_fields.append("reaction_damage_amount")
    if update_fields:
        details.save(update_fields=update_fields)


def _install_or_level_alarm(room_profile: RoomProfile, target_level: int) -> None:
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.room_features.models import RoomAlarmDetails  # noqa: PLC0415

    details = RoomAlarmDetails.objects.filter(room_profile=room_profile).active().first()
    if details is None:
        RoomAlarmDetails.objects.create(room_profile=room_profile, level=max(1, target_level))
        return
    if target_level > details.level:
        details.level = target_level
        details.last_upgraded_at = _tz.now()
        details.save(update_fields=["level", "last_upgraded_at"])


# ---------------------------------------------------------------------------
# Ward/alarm reaction to unauthorized traversal (#2177)
# ---------------------------------------------------------------------------


def react_to_unauthorized_entry(actor, room) -> None:
    """React to `actor` entering `room` when an active ward/alarm is present
    and the actor lacks owner/tenant standing (#2177).

    Deterministic -- no CheckType roll, mirroring ExitState.can_traverse's
    lock check (Decision 5). Called from
    flows.service_functions.movement.traverse_exit after a successful move.
    """
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return
    persona = active_persona_for_sheet(sheet)
    # GUEST (#3902): same rung as the guard above. A key-holder entering is invited,
    # so the ward stays quiet for them.
    if has_standing(persona, room, at_least=LocationRole.GUEST):
        return

    room_profile = room.room_profile_or_none
    if room_profile is None:
        return

    _trigger_ward(actor, room_profile)
    _trigger_alarm(actor, room, room_profile)


def _ward_installer(
    room_profile: RoomProfile,
    **in_force: object,
) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM
    """The character whose project put ``in_force`` on this room's ward, or None.

    ``in_force`` is the ward's own reaction value, so an upgrade that left it alone keeps
    naming whoever set it (``_install_or_level_ward``). None for a ward staff made with no
    project. The harm's source, which who may kill whom reads (#5664, ADR-0023).
    """
    from world.projects.constants import ProjectStatus  # noqa: PLC0415
    from world.room_features.constants import DefenseKind  # noqa: PLC0415
    from world.room_features.models import DefenseProgressionDetails  # noqa: PLC0415

    built = (
        DefenseProgressionDetails.objects.filter(
            target_room_profile=room_profile,
            defense_kind=DefenseKind.ROOM_WARD,
            project__status=ProjectStatus.COMPLETED,
            **in_force,
        )
        .select_related("project__owner_persona__character_sheet__character")
        .order_by("-project__updated_at")
        .first()
    )
    return built.project.owner_persona.character_sheet.character if built is not None else None


def _trigger_ward(actor, room_profile: RoomProfile) -> None:
    ward = next((row for row in room_profile.cached_ward_details if row.dissolved_at is None), None)
    if ward is None or ward.lapsed_at is not None:
        return

    if ward.reaction_condition_id is not None:
        from world.conditions.services import (  # noqa: PLC0415
            apply_condition,
            can_end_in_death,
        )

        installer = _ward_installer(room_profile, reaction_condition_id=ward.reaction_condition_id)
        apply_condition(
            actor,
            ward.reaction_condition,
            # Only a condition that can end in death names the installer.
            source_character=installer if can_end_in_death(ward.reaction_condition) else None,
            modifier_level=level_of(installer),
            source_description="A ward reacts to your intrusion.",
        )
    if ward.reaction_damage_amount:
        from world.scenes.sudden_harm import arm_or_apply_sudden_harm  # noqa: PLC0415

        arm_or_apply_sudden_harm(
            actor,
            ward.reaction_damage_amount,
            None,
            source_description="A ward lashes out at the intrusion.",
            source_character=_ward_installer(
                room_profile, reaction_damage_amount=ward.reaction_damage_amount
            ),
        )


def _trigger_alarm(actor, room, room_profile: RoomProfile) -> None:
    alarm = next(
        (row for row in room_profile.cached_alarm_details if row.dissolved_at is None), None
    )
    if alarm is None:
        return

    from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415
    from flows.service_functions.communication import message_location  # noqa: PLC0415

    sdm = SceneDataManager()
    actor_state = sdm.initialize_state_for_object(actor)
    message_location(actor_state, "An alarm flares to life -- someone has entered uninvited!")

    from world.locations.constants import (  # noqa: PLC0415
        LOCATION_ROLE_RANK,
        HolderType,
        LocationRole,
    )
    from world.locations.services import current_tenants, effective_owner  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    # Notify every genuine standing-holder able to have installed this alarm in
    # the first place -- can_modify_room_features gates install on
    # is_owner(persona, room) OR is_tenant(persona, room), so notification must
    # reach both an owner-persona (if any) AND active tenant-personas (if any),
    # not just whichever resolves first (#2177 whole-branch review, Important #1:
    # a tenant-only room -- e.g. a starting apartment bedroom,
    # with no LocationOwnership row anywhere in the cascade -- was silently
    # dropping this half of the reaction). Org-held ownership/tenancy is a
    # narrower, separately-tested no-op (test_alarm_org_holder_does_not_crash_or_notify)
    # -- fanning out to org membership is a deliberate non-goal here.
    recipient_sheets: dict[int, object] = {}

    ownership = effective_owner(room)
    # LocationOwnership.get_active_target() (inherited from DiscriminatorMixin)
    # resolves the PARENT discriminator (area/room_profile), not the holder --
    # the holder is a second, independent discriminator on this model
    # (holder_type/holder_persona/holder_organization). Read it directly.
    if (
        ownership is not None
        and ownership.holder_type == HolderType.PERSONA
        and ownership.holder_persona is not None
    ):
        sheet = ownership.holder_persona.character_sheet
        recipient_sheets[sheet.pk] = sheet

    # TENANT and above (#3902, Apostate's ruling): a guest holds a key, not
    # responsibility for the house, and is not woken because somewhere they visit was
    # burgled. This is a NOTIFICATION filter, not a permission one -- the rung that
    # silences the alarm for an entrant is GUEST, two blocks up, and the two questions
    # deliberately have different answers.
    for tenancy in current_tenants(room):
        if tenancy.tenant_type != HolderType.PERSONA or tenancy.tenant_persona is None:
            continue
        if LOCATION_ROLE_RANK.get(tenancy.kind, -1) < LOCATION_ROLE_RANK[LocationRole.TENANT]:
            continue
        sheet = tenancy.tenant_persona.character_sheet
        recipient_sheets[sheet.pk] = sheet

    if not recipient_sheets:
        return
    send_narrative_message(
        recipients=list(recipient_sheets.values()),
        body=f"Your alarm at {room.db_key} was triggered.",
        category=NarrativeCategory.SYSTEM,
    )


#: Resonance drained per ward level per daily tick (#2177). Built from day
#: one per the "ship upkeep/penalties immediately, never retrofit" ruling.
_WARD_UPKEEP_PER_LEVEL = 5


def room_ward_upkeep_tick() -> None:
    """Drain each active ward's resonance_reserve; lapse it if depleted (#2177).

    Registered as a daily task in world.game_clock.tasks, mirroring
    sanctum.resonance_generation_tick's registration shape. Idempotent for an
    already-lapsed ward (draining further past 0 is a no-op on the field, but
    lapsed_at is only (re-)set, never cleared, here -- clearing happens only
    via FundRoomWardAction).
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.room_features.models import RoomWardDetails  # noqa: PLC0415

    for ward in RoomWardDetails.objects.filter(dissolved_at__isnull=True):
        cost = ward.level * _WARD_UPKEEP_PER_LEVEL
        if ward.resonance_reserve >= cost:
            ward.resonance_reserve -= cost
            ward.save(update_fields=["resonance_reserve"])
        elif ward.lapsed_at is None:
            ward.resonance_reserve = 0
            ward.lapsed_at = timezone.now()
            ward.save(update_fields=["resonance_reserve", "lapsed_at"])
