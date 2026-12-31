"""Crafting Actions: facet attach/detach, style attach (#1866).

Thin wrappers over ``world.items.services.crafting``/``world.items.services
.facets`` — the same service functions ``ItemFacetViewSet``/
``ItemStyleCraftViewSet`` call. Operate directly on ``ItemInstance``
(never a physical ``ObjectDB``) — crafting's ownership model is
body/tenure-keyed (``OwnsItemInstancePrerequisite``), matching
``_user_holds_item`` in ``world/items/views.py``, not physical possession.
Domain exceptions raised by the service layer are translated to failure
``ActionResult``s (mirrors the ViewSets' own exception handling) rather
than propagating.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.utils.utils import iter_to_str

from actions.base import Action
from actions.definitions.item_helpers import (
    ANY_FACET,
    ANY_STYLE,
    ATTACHED_FACET,
    CRAFTABLE_TEMPLATE,
    HELD_ITEM,
)
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Record, Target, Text
from actions.inputs.shapes import FaceScope, KnownFace
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    OwnsItemInstancePrerequisite,
    Prerequisite,
)
from actions.types import ActionResult, PersonInput, TargetType
from world.items.crafting.constants import CraftingRecipeKind
from world.items.crafting.services import _resolve_recipe_for_run
from world.items.exceptions import (
    CraftingCostUnaffordable,
    CraftingNotConfigured,
    CraftingStationBroken,
    CraftingStationRequired,
    FacetAlreadyAttached,
    FacetCapacityExceeded,
    InherentFacetNotRemovable,
    ItemError,
    StyleAlreadyAttached,
    StyleCapacityExceeded,
)
from world.items.gems.services import cut_gem, set_held_gem
from world.items.services.crafting import craft_attach_facet, craft_attach_style, craft_create_item
from world.items.services.facets import remove_facet_from_item
from world.roster.selectors import get_account_for_character

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.items.crafting.services import CraftingQuoteCost
    from world.items.models import ItemFacet, ItemInstance, ItemTemplate
    from world.magic.models import Facet

_CRAFT_EXCEPTIONS = (
    FacetAlreadyAttached,
    FacetCapacityExceeded,
    InherentFacetNotRemovable,
    StyleAlreadyAttached,
    StyleCapacityExceeded,
    CraftingNotConfigured,
    CraftingCostUnaffordable,
    CraftingStationRequired,
    CraftingStationBroken,
    ItemError,
)

_NO_ACCOUNT_MSG = "No account plays this character."


def _client_pks(raw: object) -> list[int]:
    """The pks of optional ingredients (#5125) or materials (#6158) a crafter named; client
    data, so anything else is dropped rather than trusted."""
    if not isinstance(raw, list | tuple):
        return []
    return [pk for pk in raw if isinstance(pk, int) and not isinstance(pk, bool)]


def _named_material(kwargs: dict[str, Any]) -> list[int]:
    """The one material a typed ``craft create`` names (#6158)."""
    material = kwargs.get("material")
    return [material.pk] if material is not None else []


@dataclass
class AttachFacetAction(Action):
    """Roll the facet-attach crafting recipe and (on success) attach it."""

    key: str = "craft_attach_facet"
    name: str = "Attach Facet"
    icon: str = "gem"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "facet": Record(ANY_FACET),
        "item_instance": Target(HELD_ITEM, label="item"),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        item_instance: ItemInstance | None = kwargs.get("item_instance")
        facet: Facet | None = kwargs.get("facet")
        if item_instance is None or facet is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        crafter_account = get_account_for_character(actor)
        if crafter_account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT_MSG)
        try:
            result = craft_attach_facet(
                crafter_account=crafter_account,
                crafter_character=actor,
                item_instance=item_instance,
                facet=facet,
                optional_requirements=_client_pks(kwargs.get("optional_requirements")),
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=_worked_in_message(facet.name, item_instance, result),
            data={"result": result},
        )


def _worked_in_message(name: str, item_instance: ItemInstance, result: Any) -> str:
    """What the crafter is told after a facet or style attempt (#3657 tranche 14: the
    actions had answered with data alone, so telnet said nothing either way)."""
    if not result.attached:
        return f"The work fails and {name} does not take."
    tier = result.quality_tier.name if result.quality_tier is not None else "unrated"
    return f"You work {name} into {item_instance.display_name} ({tier} quality)."


@dataclass
class CraftQuoteAction(Action):
    """Say what a facet or style attempt on a held piece would cost, and nothing more.

    Nothing is rolled, spent or changed; the same ``build_crafting_quote`` the web quote
    endpoints read answers it.
    """

    key: str = "craft_quote"
    name: str = "Quote Craft"
    icon: str = "calculator"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "facet": Record(ANY_FACET, optional=True),
        "style": Record(ANY_STYLE, optional=True),
        "item_instance": Target(HELD_ITEM, label="item"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.items.crafting.services import build_crafting_quote  # noqa: PLC0415

        facet = kwargs.get("facet")
        style = kwargs.get("style")
        if facet is None and style is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        kind = (
            CraftingRecipeKind.FACET_ATTACH
            if facet is not None
            else CraftingRecipeKind.STYLE_ATTACH
        )
        try:
            quote = build_crafting_quote(
                kind=kind,
                crafter_character=actor,
                crafter_character_sheet=actor.sheet_data,
                target=facet if facet is not None else style,
            )
        except CraftingNotConfigured as exc:
            return ActionResult(success=False, message=exc.user_message)
        lines = [_cost_line(quote.costs)]
        if not quote.affordable:
            lines.append("You can't do this yet.")
        if quote.max_quality_tier is not None:
            lines.append(f"The best quality you can reach is {quote.max_quality_tier.name}.")
        return ActionResult(success=True, message=" ".join(lines))


def _cost_line(costs: CraftingQuoteCost) -> str:
    """What a craft costs, and how much of each the crafter has."""
    parts = [
        f"{needed} {noun} (you have {have})"
        for needed, noun, have in (
            (costs.action_points, "action points", costs.action_points_have),
            (costs.anima, "anima", costs.anima_have),
        )
        if needed
    ]
    for row in costs.materials:
        quality = f", {row['min_quality_name']} or better" if row["min_quality_name"] else ""
        optional = ", optional" if row["is_optional"] else ""
        parts.append(
            f"{row['quantity_required']} {row['name']}{quality} (you have {row['have']}{optional})"
        )
    return f"Cost: {iter_to_str(parts, endsep=', and')}." if parts else "This costs nothing."


@dataclass
class CutGemAction(Action):
    """Roll the GEM_CUT crafting recipe and cut a held gem (Build 0b slice 3, #3006 Task 3).

    Consumes ``cut_gem`` (``world.items.gems.services``) directly, not
    ``run_crafting_recipe`` — gem cutting is a single skill-check-and-resolve with
    no attach/create handler, no consequence pool, and no material staging, so it
    doesn't share the generic FACET_ATTACH/STYLE_ATTACH/ITEM_CREATE handler shape.
    Resolves the ``GEM_CUT`` recipe through the same ``_resolve_recipe_for_run``
    seam ``run_crafting_recipe`` uses, so the Task 2 seeded default row
    (``CONFIG_PREREQUISITES["crafting"]``) is what makes a fresh deploy playable —
    without it, a missing recipe fails clean via ``CraftingNotConfigured`` rather
    than there being no way at all to cut a gem.

    Market service-craft (cutting a catalog-row gem that has never been minted
    as an ``ItemInstance``) is deliberately out of scope: like
    ``AttachFacetAction``, this action only ever targets an already-minted,
    actor-held instance. A market-side cut would need its own catalog-row
    target resolution and is a separable surface, not a variant of this one.
    """

    key: str = "cut_gem"
    name: str = "Cut Gem"
    icon: str = "gem"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"item_instance": Target(HELD_ITEM, label="item")}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        item_instance: ItemInstance | None = kwargs.get("item_instance")
        if item_instance is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            recipe = _resolve_recipe_for_run(kind=CraftingRecipeKind.GEM_CUT)
            result = cut_gem(
                gem_instance=item_instance,
                crafter_character=actor,
                recipe=recipe,
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        if result.shattered:
            message = f"The stone shatters! You lose {result.worth_lost} coppers of worth."
        else:
            grade_label = result.new_cut_grade.label if result.new_cut_grade else "cut"
            message = (
                f"The cut improves to {grade_label}. The stone is now worth {result.worth} coppers."
            )
        return ActionResult(success=True, message=message, data={"result": result})


@dataclass
class SetGemAction(Action):
    """Set a gem the actor holds into a piece the actor holds (#6158). There is no roll.

    ``narration`` is the player's own words for where the stone sits ("small rubies sewn
    into the hem"), shown on examine.
    """

    key: str = "set_gem"
    name: str = "Set Gem"
    icon: str = "gem"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "gem": Target(HELD_ITEM),
        "item_instance": Target(HELD_ITEM, label="item"),
        "narration": Text(optional=True, label="description"),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        item_instance: ItemInstance | None = kwargs.get("item_instance")
        gem: ItemInstance | None = kwargs.get("gem")
        if item_instance is None or gem is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            adornment = set_held_gem(
                sheet=actor.sheet_data,
                account=get_account_for_character(actor),
                host_instance=item_instance,
                gem_instance=gem,
                narration=str(kwargs.get("narration") or ""),
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You set {gem.display_name} into {item_instance.display_name}.",
            data={"adornment": adornment},
        )


@dataclass
class DetachFacetAction(Action):
    """Detach a crafter-attached facet from an item.

    An **inherent** facet (``ItemFacet.is_inherent``, #3776) is refused: it is the
    template's own identity, stamped once at creation by ``stamp_inherent_facets``
    and never re-stamped, so detaching one strips the item permanently. The service
    raises ``InherentFacetNotRemovable``, translated here to a failure result like
    every other domain exception in this module.
    """

    key: str = "craft_detach_facet"
    name: str = "Detach Facet"
    icon: str = "gem-off"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"item_facet": Target(ATTACHED_FACET, label="facet")}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        item_facet: ItemFacet | None = kwargs.get("item_facet")
        if item_facet is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            remove_facet_from_item(item_facet=item_facet)
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"You strip {item_facet.facet.name} from {item_facet.item_instance.display_name}."
            ),
        )


@dataclass
class AttachStyleAction(Action):
    """Roll the style-attach crafting recipe and (on success) attach it.

    Permanent by design — no ``DetachStyleAction`` exists; the underlying
    ``remove_style_from_item`` service doesn't exist anywhere, on the web or
    otherwise (verified during spec — see #1866's anti-reinvention ledger).
    """

    key: str = "craft_attach_style"
    name: str = "Attach Style"
    icon: str = "brush"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "style": Record(ANY_STYLE),
        "item_instance": Target(HELD_ITEM, label="item"),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        item_instance: ItemInstance | None = kwargs.get("item_instance")
        style = kwargs.get("style")
        if item_instance is None or style is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        crafter_account = get_account_for_character(actor)
        if crafter_account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT_MSG)
        try:
            result = craft_attach_style(
                crafter_account=crafter_account,
                crafter_character=actor,
                item_instance=item_instance,
                style=style,
                optional_requirements=_client_pks(kwargs.get("optional_requirements")),
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=_worked_in_message(style.name, item_instance, result),
            data={"result": result},
        )


@dataclass
class CreateItemAction(Action):
    """Roll the ITEM_CREATE recipe and (on success) mint a new ItemInstance.

    The player may supply a custom name and description for the created item
    (mirrors the market's ``finish_ware`` pattern — player prose, not generated); the
    maker is credited as designer only when they write one. Optional ``dedicate_to`` (a
    Persona) makes the piece for one other character, permanently, and ``worked_from``
    (an ItemInstance the maker holds) is used up and recorded as the piece's lineage
    (#4512). The maker may pick the materials (#6158): ``materials`` is the web's list of
    pks, and ``material`` the one a typed line names.
    No ``OwnsItemInstancePrerequisite`` — there is no pre-existing item to own.
    """

    key: str = "craft_create_item"
    name: str = "Create Item"
    icon: str = "hammer"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    # ``made_for`` and ``worked_from`` are the typed line's words for the two optional
    # inputs; ``dedicate_to`` (a Persona) is what the web view resolves and sends, and stays
    # an undeclared kwarg the action reads second.
    inputs: ClassVar[dict[str, InputKind]] = {
        "output_template": Record(CRAFTABLE_TEMPLATE, label="template"),
        "custom_name": Text(optional=True, label="name"),
        "custom_description": Text(optional=True, label="description"),
        "made_for": Target(KnownFace(FaceScope.RECORD), optional=True, label="person"),
        "worked_from": Target(HELD_ITEM, optional=True, label="source"),
        "material": Target(HELD_ITEM, optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        output_template: ItemTemplate | None = kwargs.get("output_template")
        if output_template is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        custom_name = kwargs.get("custom_name", "")
        custom_description = kwargs.get("custom_description", "")
        accent_targets = kwargs.get("accent_targets") or []
        silhouette_id = kwargs.get("silhouette_id")
        styles = kwargs.get("styles") or []
        made_for = kwargs.get("made_for")
        dedicate_to = (
            made_for.persona if isinstance(made_for, PersonInput) else kwargs.get("dedicate_to")
        )
        worked_from = kwargs.get("worked_from")
        crafter_account = get_account_for_character(actor)
        if crafter_account is None:
            return ActionResult(success=False, message=_NO_ACCOUNT_MSG)
        try:
            result = craft_create_item(
                crafter_account=crafter_account,
                crafter_character=actor,
                output_template=output_template,
                custom_name=custom_name,
                custom_description=custom_description,
                accent_targets=accent_targets,
                silhouette_id=silhouette_id,
                styles=styles,
                dedicate_to=dedicate_to,
                worked_from=worked_from,
                optional_requirements=_client_pks(kwargs.get("optional_requirements")),
                materials=_client_pks(kwargs.get("materials")) or _named_material(kwargs),
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        if result.created and result.item_instance is not None:
            tier = result.quality_tier.name if result.quality_tier is not None else "unrated"
            message = f"You craft {result.item_instance.display_name} ({tier} quality)."
        else:
            message = "The work fails and nothing is made."
        return ActionResult(success=True, message=message, data={"result": result})


@dataclass
class RemoveAccentAction(Action):
    """Strip one worked-in Accent off an owned piece (#2886). No refund."""

    key: str = "craft_remove_accent"
    name: str = "Remove Accent"
    icon: str = "eraser"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.items.services.recycle import remove_item_accent  # noqa: PLC0415

        item_instance: ItemInstance | None = kwargs.get("item_instance")
        target = kwargs.get("accent_target")
        if item_instance is None or target is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            remove_item_accent(
                item_instance=item_instance,
                target=target,
                actor_sheet=item_instance.holder_character_sheet,
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, data={})


@dataclass
class RecycleItemAction(Action):
    """Destroy an owned piece for a fraction of its materials (#2886).

    Story-protected items (legend attached) need a GM-approved RecycleRequest
    first — the action surfaces that as its failure message.
    """

    key: str = "recycle_item"
    name: str = "Recycle Item"
    icon: str = "recycle"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [OwnsItemInstancePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.items.services.recycle import recycle_item  # noqa: PLC0415

        item_instance: ItemInstance | None = kwargs.get("item_instance")
        if item_instance is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        try:
            result = recycle_item(
                item_instance=item_instance,
                actor_sheet=item_instance.holder_character_sheet,
            )
        except _CRAFT_EXCEPTIONS as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, data={"salvaged": list(result.salvaged)})
