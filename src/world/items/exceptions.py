"""Typed exceptions for the items app.

Per CLAUDE.md `ViewSet & API Design`: typed exceptions with `user_message`
property + `SAFE_MESSAGES` allowlist for safe API surfacing. View and
inputfunc layers read `exc.user_message` — never `str(exc)`.

Two families share `ItemError` as the base so `except ItemError:` catches
both:

* Data-layer errors raised by `world.items.services.*` for invalid slot,
  facet capacity, etc.
* Inventory action errors raised by `flows.service_functions.inventory.*`
  for permission denial, possession mismatches, container constraints, etc.
"""

from typing import ClassVar


class ItemError(Exception):
    """Base for items typed exceptions."""

    user_message: str = "An items error occurred."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"An items error occurred."})


# ---------------------------------------------------------------------------
# Configuration errors (misconfigured game systems)
# ---------------------------------------------------------------------------


class CraftingNotConfigured(Exception):
    """Raised when a crafting-adjacent operation needs configuration that isn't seeded.

    Covers "no CheckType is wired for this recipe" and "no QualityTier rows exist
    in this database" — the latter also covers stamp_inherent_facets
    (services/facets.py), which resolves a baseline QualityTier for its
    auto-stamped rows even though stamping itself isn't a crafting action.
    """

    user_message = "Crafting is not available yet."


# ---------------------------------------------------------------------------
# Data-layer errors (slot validity, facet capacity, etc.)
# ---------------------------------------------------------------------------


class SlotConflict(ItemError):
    """Another item already occupies the requested (body_region, equipment_layer) slot."""

    user_message = "Something is already worn there."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"Something is already worn there."})


class SlotIncompatible(ItemError):
    """The item's template does not declare the requested (body_region, equipment_layer)."""

    user_message = "That item cannot be worn there."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That item cannot be worn there."})


class ItemPlacedNotEquippable(ItemError):
    """Item is currently placed in a room as decor and can't be equipped.

    #676 enforces the placed-XOR-equipped invariant at the service layer:
    a decorative item must be removed from its room before it can be worn.
    """

    user_message = "That item is on display. Remove it from the room first."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That item is on display. Remove it from the room first."},
    )


class FacetCapacityExceeded(ItemError):
    """The item already carries the maximum number of facets its template allows."""

    user_message = "This item has no remaining facet slots."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"This item has no remaining facet slots."},
    )


class FacetAlreadyAttached(ItemError):
    """That facet is already attached to this item."""

    user_message = "That facet is already attached to this item."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That facet is already attached to this item."},
    )


class InherentFacetNotRemovable(ItemError):
    """That facet is the template's own identity, not a crafter's addition (#3776).

    ``ItemTemplate.inherent_facets`` rows are auto-stamped by
    ``stamp_inherent_facets`` at instance creation and are never re-stampable
    afterwards (stamping only ever runs on a brand-new instance), so a detach
    would strip a Scythe of its Scythe facet permanently. Detach is for the
    crafter-attached "decorated BY the thing" case only.
    """

    user_message = "That facet is part of what this item is, and cannot be removed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That facet is part of what this item is, and cannot be removed."},
    )


class StyleCapacityExceeded(ItemError):
    """The item already carries the maximum number of styles its template allows (#546)."""

    user_message = "This item has no remaining style slots."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"This item has no remaining style slots."},
    )


class StyleAlreadyAttached(ItemError):
    """That style is already attached to this item (#546)."""

    user_message = "That style is already attached to this item."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That style is already attached to this item."},
    )


class FashionPresentationError(ItemError):
    """A fashion presentation or peer judging could not be completed (#514).

    Raised for a missing host society, self/alt judging, and duplicate judging.
    The specific ``user_message`` is supplied per raise site via the
    constructor; every such message is enumerated in ``SAFE_MESSAGES`` so the
    API layer may surface it.
    """

    user_message = "That fashion action could not be completed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That fashion action could not be completed.",
            "This event has no host society to judge fashion.",
            "You are not wearing that outfit.",
            "You cannot judge your own presentation.",
            "You cannot judge a presentation by your own character.",
            "You have already judged this presentation.",
        },
    )

    def __init__(self, message: str | None = None) -> None:
        if message is not None:
            self.user_message = message
        super().__init__(message or self.user_message)


class ItemNotUsable(ItemError):
    """The item has no on-use pool, or is not a consumable."""

    user_message = "That item can't be used."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That item can't be used."})


class NoChargesRemaining(ItemError):
    """The item has no charges left to spend."""

    user_message = "That item has no uses left."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That item has no uses left."})


class ItemNotAttuned(ItemError):
    """The template requires attunement (#3430) and this holder isn't attuned to it.

    Authored flavor only — never computed detail about which bonus was withheld
    (per the spec's leak analysis).
    """

    user_message = "The item does not answer to you."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"The item does not answer to you."})


class MakeoverNotPermitted(ItemError):
    """The target's consent settings exclude the actor from makeovers (#2632)."""

    user_message = "They are not letting you restyle them."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"They are not letting you restyle them."})


class MakeoverRequiresConsent(ItemError):
    """The target must be asked first (#4187); the caller records the ask instead of using."""

    user_message = "They have to agree first."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"They have to agree first."})


class MakeoverAlreadyAsked(ItemError):
    """An ask from this stylist to this target is still open (#4187)."""

    # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #4187)
    user_message = "You've already asked."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You've already asked."})


class MakeoverNotReceptive(ItemError):
    """A block or mute closes the ask (#5846). The line is the closed social action's."""

    def __init__(self, user_message: str) -> None:
        self.user_message = user_message
        super().__init__(user_message)


class MakeoverRequestLapsed(ItemError):
    """The ask can no longer be granted: stylist gone, kit gone or spent (#4187)."""

    # PLACEHOLDER (agent-drafted player-facing copy — Apostate to rewrite, #4187)
    user_message = "They are no longer here to do it."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"They are no longer here to do it."})


class MakeoverRequestResolved(ItemError):
    """The ask was already answered (#4187)."""

    user_message = "That offer has already been answered."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That offer has already been answered."})


class StyleChoiceRequired(ItemError):
    """A choose-at-use cosmetic was used without a valid option choice (#2632)."""

    user_message = "Choose what look you're going for first."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Choose what look you're going for first."}
    )


class CraftingStationRequired(ItemError):
    """Raised when a recipe requiring a station has none active in the room (#1234)."""

    user_message = "This crafting requires an installed workspace here."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"This crafting requires an installed workspace here."},
    )


class CraftingStationBroken(ItemError):
    """Raised when the room's station is too worn (durability 0) to use (#1234)."""

    user_message = "The station here is too worn to use — it needs repair first."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"The station here is too worn to use — it needs repair first."},
    )


class RecipeNotKnown(ItemError):
    """Raised when a character acts on a gated recipe they have not learned (#2242)."""

    user_message = "You don't know that recipe."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You don't know that recipe.", "You can't teach a recipe you don't know."},
    )

    def __init__(self, message: str | None = None) -> None:
        if message:
            self.user_message = message
        super().__init__(self.user_message)


class AdornmentCapacityExceeded(ItemError):
    """Raised when a host item is already at its template's adornment_capacity (Build 0b)."""

    user_message = "There is no room for another adornment on this piece."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"There is no room for another adornment on this piece."},
    )


class CannotAdorn(ItemError):
    """Raised when an item that is neither a gem nor a ticked material is offered (#6189)."""

    user_message = "That cannot adorn a piece."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That cannot adorn a piece."})


class NotAGem(ItemError):
    """Raised when an item that is not a gem is offered for cutting (Build 0b)."""

    user_message = "That is not a gem."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That is not a gem."})


class GemAlreadyAdorned(ItemError):
    """Raised when what already adorns a piece is offered for adornment again (Build 0b)."""

    user_message = "That already adorns a piece."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That already adorns a piece."})


class InsufficientMaterialStock(ItemError):
    """Raised when a material bucket/stock lacks the value a bulk requirement needs (#2540).

    NOTE: this is deliberately NOT named ``InsufficientMaterials`` — that name is already
    taken by the instance-consumption exception below (``requirement``/``provided_qty``
    shape, raised by ``gather_consumable_pks``). Renaming this one to match would have
    silently clobbered a distinct, actively-used exception; see task-1-report.md deviations.
    """

    user_message = "There is not enough of that material."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"There is not enough of that material."},
    )


class MaterialStewardshipRequired(ItemError):
    """Raised when an org-materials act needs stewardship standing the actor lacks (#696 gap 6).

    The gate is ``houses.services.can_steward_org`` - an org leader or the
    ``domain-steward`` office holder.
    """

    user_message = "You don't have standing to manage this house's materials."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You don't have standing to manage this house's materials."},
    )


class GrantRecipientNotMember(ItemError):
    """Raised when a material grant names a recipient with no active membership (#696 gap 6)."""

    user_message = "That character is not an active member of this house."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That character is not an active member of this house."},
    )


class AskingPriceOutOfBounds(ItemError):
    """Raised when ``set_asking_price`` gets a pct outside 0..MAX_ASKING_PRICE_PCT (#696 gap 6)."""

    user_message = "The asking price must be between 0 and 100 percent."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"The asking price must be between 0 and 100 percent."},
    )


# ---------------------------------------------------------------------------
# Inventory action errors (pick_up, drop, give, equip, etc.)
# ---------------------------------------------------------------------------


class InventoryError(ItemError):
    """Base for inventory-action failures (pick_up, drop, give, equip, etc.)."""

    user_message: str = "That action could not be completed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That action could not be completed."})


class PermissionDenied(InventoryError):
    user_message = "You cannot do that with that item."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You cannot do that with that item."})


class NotInPossession(InventoryError):
    user_message = "You are not carrying that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You are not carrying that."})


class NotWearable(InventoryError):
    """The item's template declares no place on the body to put it."""

    user_message = "That is nothing you can wear or wield."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That is nothing you can wear or wield."})


class NotEquipped(InventoryError):
    user_message = "You are not wearing that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You are not wearing that."})


class ContainerFull(InventoryError):
    user_message = "That container is already full."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That container is already full."})


class ContainerClosed(InventoryError):
    user_message = "That container is closed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That container is closed."})


class ItemTooLarge(InventoryError):
    user_message = "That item is too large to fit in there."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That item is too large to fit in there."},
    )


class NotAContainer(InventoryError):
    user_message = "That isn't a container."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That isn't a container."})


class NoDropLocation(InventoryError):
    user_message = "You have nowhere to drop that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You have nowhere to drop that."},
    )


class RecipientNotAdjacent(InventoryError):
    user_message = "They are not here to receive it."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"They are not here to receive it."})


class RecipientConsentDenied(InventoryError):
    """The recipient's consent settings refuse this transfer (#1985).

    Deliberately category-generic: the message must never reveal WHY the
    transfer was refused (naming the stolen-goods category would leak the
    item's hot provenance to both parties).
    """

    user_message = "Their consent settings do not permit this transfer."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Their consent settings do not permit this transfer."}
    )


class NotReachable(InventoryError):
    user_message = "You can't reach that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You can't reach that."})


class NotInContainer(InventoryError):
    user_message = "That isn't in a container."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That isn't in a container."})


class OutfitNominated(InventoryError):
    """The outfit is up for this year's Fashion Review, where others may have paid to vote."""

    user_message = "That outfit is nominated in the Fashion Review. Delete it after New Year's Day."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class OutfitIncomplete(InventoryError):
    user_message = "Some pieces of that outfit are missing."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Some pieces of that outfit are missing."},
    )


class OwnedByAnother(InventoryError):
    """Raised when a plain take targets a room item owned by someone else (#1909).

    Steal is the deliberate bypass (with consequences); plain pick_up never
    reassigns another character's item.
    """

    user_message = "That belongs to someone else."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That belongs to someone else."})


class ContainerAccessDenied(InventoryError):
    """Raised when a container's access policy bars a taker from its contents (#1909)."""

    user_message = "You aren't permitted to take things from there."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You aren't permitted to take things from there."},
    )


class TheftNotPermitted(InventoryError):
    """Raised when ``steal`` is refused: no ownership gate to bypass, or consent denies it.

    Covers both "this item doesn't require steal" (steal is not a synonym for
    take) and "the owner's consent settings exclude this actor" (#1909).
    """

    user_message = "You can't bring yourself to take that."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You can't bring yourself to take that."})


class VaultAccessDenied(InventoryError):
    """Raised when take is refused: item in a vault room, taker lacks access (#2179).

    The vault access list gates ``take`` for unheld room items. ``steal``
    bypasses this gate with the existing consent-gated theft machinery.
    """

    user_message = "You cannot take that from here."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"You cannot take that from here."})


class VaultFull(InventoryError):
    """Raised when dropping an item into a vault room that is at capacity (#2179)."""

    user_message = "The vault is full."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"The vault is full."})


class NaturalWeaponNotRemovable(InventoryError):
    """Raised when anything would take a natural weapon off its holder (#4898).

    Claws, a bite or horns from a gift are part of the character: they are never
    unequipped, dropped, given, traded, stolen, sold, stored, offered or used up.
    """

    user_message = "That is part of the body and cannot be removed."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That is part of the body and cannot be removed."}
    )


class NaturalWeaponInTheWay(InventoryError):
    """Raised when equipping an item would push a natural weapon out of its slot (#4898)."""

    user_message = "Something that is part of the body is already there."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Something that is part of the body is already there."}
    )


class ItemFixedInPlace(InventoryError):
    """Raised when plain take targets an item anchored as an active room decoration (#2991).

    A crafted-furniture ``RoomDecoration`` (``source_item_instance`` set) leaves the item
    un-held (``holder_character_sheet is None``, see ``buildings.services.
    _anchor_crafted_item_in_room``) so ownership alone no longer blocks pickup — this is the
    dedicated denial that closes that gap. Only an ACTIVE decoration denies; once removed via
    ``RemoveFixtureAction``/``remove_decoration`` the item is ordinarily takeable again. The
    owner's sanctioned un-anchor path is removing the fixture, not stealing it back.
    """

    user_message = "It is fixed in place."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"It is fixed in place."})


# ---------------------------------------------------------------------------
# Material consumption errors (services/materials.py)
# ---------------------------------------------------------------------------


class CraftingCostUnaffordable(ItemError):
    """Raised when a crafter cannot afford the AP, Anima, or material cost of a recipe.

    Raised by ``stage_and_assert_affordable`` when any resource is short.
    The ``user_message`` is surfaced directly to the player via the API layer.
    """

    user_message = "You cannot afford the cost of this crafting attempt."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You cannot afford the cost of this crafting attempt."},
    )

    def __init__(self, message: str | None = None) -> None:
        if message is not None:
            self.user_message = message
        super().__init__(message or self.user_message)


class CrafterSpent(CraftingCostUnaffordable):
    """The crafter has too few action points or too little anima for the recipe.

    The message names the crafter's own numbers, so it is for the crafter alone.
    ``run_service_craft`` tells a buyer about it in a line of its own (#5775).
    """


class InsufficientMaterials(ItemError):
    """Raised when a material-consumption check finds an unsatisfied requirement.

    Carries structured data so callers can compose context-appropriate messages.

    Attributes:
        requirement: The duck-typed requirement object that failed
            (e.g. RitualComponentRequirement, CraftingMaterialRequirement).
        provided_qty: Total quantity of matching instances found (may be 0).
    """

    user_message = "You do not have the required materials."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You do not have the required materials."},
    )

    def __init__(self, *, requirement: object, provided_qty: int) -> None:
        self.requirement = requirement
        self.provided_qty = provided_qty
        super().__init__(self.user_message)


class MaterialNotUsable(ItemError):
    """Raised when a crafter picks a material the recipe has no use for (#6158)."""

    user_message = "Invalid material for recipe."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class StyleNotKnown(ItemError):
    """The acting character doesn't know an exotic (requires_teaching) option (#2632)."""

    user_message = "You don't know how to produce that look."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You don't know how to produce that look."}
    )


class BlendNotSupported(ItemError):
    """A blend was requested on a trait with no composite option (#2632)."""

    user_message = "Those can't be blended together."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"Those can't be blended together."})


class InvalidAccentTarget(ItemError):
    """An Accent was requested on a non-styleable or duplicate axis (#2878)."""

    user_message = "That quality can't be worked into a piece."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That quality can't be worked into a piece."}
    )


class InvalidSilhouetteChoice(ItemError):
    """A silhouette pick that doesn't fit the piece's wear family (#2907)."""

    user_message = "That form does not suit this kind of piece."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That form does not suit this kind of piece.",
            "That silhouette does not exist.",
            "That item has no form to reshape.",
        }
    )


class RefinementNotPossible(ItemError):
    """A refinement project can't be started for this goal (#2878)."""

    user_message = "That piece can't be refined toward that goal."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That piece can't be refined toward that goal."}
    )


class RefinementAwaitsMaster(ItemError):
    """The crossing contribution needs a sufficiently capped crafter (#2878)."""

    user_message = "Only a more skilled crafter can finish this work."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"Only a more skilled crafter can finish this work."}
    )


class ItemNotInPlay(ItemError):
    """The item was destroyed (soft-deleted) and is held by nobody (#4099)."""

    user_message = "That item is no longer in play."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That item is no longer in play."})


class NotItemOwner(ItemError):
    """The actor does not hold the item (#2886 owner-only lifecycle acts)."""

    user_message = "That isn't yours to alter."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That isn't yours to alter."})


class AccentNotPresent(ItemError):
    """The item carries no such accent (#2886)."""

    user_message = "That piece has no such accent."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({"That piece has no such accent."})


class RecycleNeedsGMApproval(ItemError):
    """A story-significant item needs a GM sign-off to recycle (#2886)."""

    user_message = "That piece is part of a story. A GM must approve before it can be unmade."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That piece is part of a story. A GM must approve before it can be unmade."}
    )


# ---------------------------------------------------------------------------
# The commission loop (#4512): design text, dedication and lineage
# ---------------------------------------------------------------------------


class ItemAlreadyDedicated(ItemError):
    """The piece already has a dedication; a dedication is permanent."""

    user_message = "That piece is already made for someone, and a dedication is permanent."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"That piece is already made for someone, and a dedication is permanent."}
    )


class CannotDedicateToSelf(ItemError):
    """A dedication names one other character."""

    user_message = "A piece can only be made for someone else."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"A piece can only be made for someone else."}
    )


#: The longest name an item can have: its game object's key (``ObjectDB.db_key``) holds no more.
ITEM_NAME_MAX_LENGTH = 255


class ItemNameTooLong(ItemError):
    """The name is longer than the item's game object can keep."""

    user_message = f"A name can be at most {ITEM_NAME_MAX_LENGTH} characters long."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset({user_message})


class DesignAlreadyWritten(ItemError):
    """The item already carries someone else's name or description."""

    user_message = (
        "That piece already has a name or description from someone else, "
        "so you cannot write over it."
    )
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {
            "That piece already has a name or description from someone else, "
            "so you cannot write over it."
        }
    )


class WorkedFromUnavailable(ItemError):
    """The item chosen to be worked in is not one the crafter can use up."""

    user_message = "You can only work in an item you are holding."
    SAFE_MESSAGES: ClassVar[frozenset[str]] = frozenset(
        {"You can only work in an item you are holding."}
    )


class KeepsakeRefused(ItemError):
    """A keepsake could not be declared or released; the message says why (#4530)."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class FashionReviewError(ItemError):
    """A nomination or a vote was refused; the message says why (#6166)."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message
