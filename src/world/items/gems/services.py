"""Gem worth computation, adornment, risky prying, and cutting (Build 0b slices 1-2, 3, 6)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.services import difficulty_points, perform_check_with_modifiers
from world.items.exceptions import (
    AdornmentCapacityExceeded,
    CraftingCostUnaffordable,
    CraftingNotConfigured,
    GemAlreadyAdorned,
    NotAGem,
    NotItemOwner,
)
from world.items.gems.constants import GemAxis
from world.items.gems.models import Adornment, GemGrade
from world.items.services.holding import (
    carrier_of,
    hand_item_over,
    leave_container_and_body,
    refresh_carried_items,
    set_item_holder,
)
from world.items.services.usage import destroy_consumed_item_instance

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.items.crafting.models import CraftingRecipe
    from world.items.gems.models import GemInstanceDetails
    from world.items.models import ItemInstance, ItemTemplate


def compute_gem_worth(gem: GemInstanceDetails) -> int:
    """Return a gem's worth in coppers: ``template.value × size × purity × cut``.

    The base value comes from the gem *type* (``ItemTemplate.value``, set by the
    type's quality level); the three grade multipliers scale it. Rounded to a whole
    copper. Consumed by ``world.items.services.pricing.appraise`` for gem instances.
    """
    base = gem.item_instance.template.value
    factor = (
        Decimal(str(gem.size_grade.multiplier))
        * Decimal(str(gem.purity_grade.multiplier))
        * Decimal(str(gem.cut_grade.multiplier))
    )
    return int((Decimal(base) * factor).to_integral_value())


def adorn_item(
    *,
    host_instance: ItemInstance,
    gem_instance: ItemInstance,
    narration: str = "",
    set_by_account: AccountDB | None = None,
) -> Adornment:
    """Set ``gem_instance`` into ``host_instance`` as adornment (Build 0b, safe path).

    Raises ``NotAGem`` if the offered instance is not a gem, ``GemAlreadyAdorned`` if
    it is already set somewhere, or ``AdornmentCapacityExceeded`` if the host is full.
    On success: creates the ``Adornment`` (keeping the gem's identity/provenance inside
    the piece), embeds the gem (clears its holder — it's now in the piece, not carried),
    and adds the gem's worth to the host's ``lore_value`` so the wired ``appraise()``
    reflects it. This is the craft-time / safe adorning path; risky re-setting (prying
    a gem back out) is a later, check-gated slice.
    """
    gem = gem_instance.gem_or_none
    if gem is None:
        raise NotAGem
    if Adornment.objects.filter(gem_instance=gem_instance).exists():
        raise GemAlreadyAdorned
    if host_instance.adornments.count() >= host_instance.template.adornment_capacity:
        raise AdornmentCapacityExceeded

    with transaction.atomic():
        adornment = Adornment.objects.create(
            host_instance=host_instance,
            gem_instance=gem_instance,
            narration=narration,
            set_by_account=set_by_account,
        )
        _take_out_of_play(gem_instance)
        host_instance.lore_value = (host_instance.lore_value or 0) + compute_gem_worth(gem)
        host_instance.save(update_fields=["lore_value"])
    return adornment


def _take_out_of_play(gem_instance: ItemInstance) -> None:
    """The stone is part of the piece now: nobody holds it, and its object is nowhere, so it
    is off its last holder's inventory (#6158). ``pry_adornment`` hands it back."""
    carrier = carrier_of(gem_instance)
    leave_container_and_body(gem_instance)
    set_item_holder(gem_instance, None)
    if gem_instance.game_object is not None:
        gem_instance.game_object.location = None
        gem_instance.game_object.save()
    refresh_carried_items(carrier)


def set_held_gem(
    *,
    sheet: CharacterSheet,
    account: AccountDB | None,
    host_instance: ItemInstance,
    gem_instance: ItemInstance,
    narration: str = "",
) -> Adornment:
    """``adorn_item`` for a character who holds both the piece and the stone (#6158).

    Raises ``NotItemOwner`` when they hold only one of the two, and whatever ``adorn_item``
    raises. A piece being worn has its wearer's prestige worked out again.
    """
    from world.items.models import ItemInstance  # noqa: PLC0415
    from world.items.services.recycle import recompute_wearer_prestige  # noqa: PLC0415
    from world.items.trade.services import take_off_the_table  # noqa: PLC0415

    with transaction.atomic():
        # Locked in the order a trade locks what is staked, so neither can be given away while
        # it is set. The holders are read from the table, not from the rows in memory.
        both = ItemInstance.objects.select_for_update().filter(
            pk__in=(host_instance.pk, gem_instance.pk)
        )
        holders = list(both.order_by("pk").values_list("holder_character_sheet_id", flat=True))
        if holders != [sheet.pk, sheet.pk]:
            raise NotItemOwner
        adornment = adorn_item(
            host_instance=host_instance,
            gem_instance=gem_instance,
            narration=narration.strip(),
            set_by_account=account,
        )
        take_off_the_table(gem_instance)
        recompute_wearer_prestige(host_instance)
    return adornment


def unset_gem(adornment: Adornment) -> int:
    """End the setting, and take the stone's worth off the piece. Returns that worth.

    The caller says where the stone goes.
    """
    host = adornment.host_instance
    worth = compute_gem_worth(adornment.gem_instance.gem_or_none)
    host.lore_value = max(0, (host.lore_value or 0) - worth)
    host.save(update_fields=["lore_value"])
    adornment.delete()
    return worth


def adorned_materials(host_instance: ItemInstance) -> list[ItemTemplate]:
    """The gem types set into ``host_instance`` — the queryable "materials on this piece".

    The seam the magic app reads to answer "does this piece carry a ruby (or any
    precious-tier material)". Each returned template is a gem type; its
    ``material_category`` is its tier and its ``tied_resonance`` its motif.
    """
    return [
        adornment.gem_instance.template
        for adornment in host_instance.adornments.select_related("gem_instance__template")
    ]


@dataclass(frozen=True)
class PryResult:
    """Outcome of a ``pry_adornment`` attempt.

    The gem leaves the piece either way (so ``worth_removed`` always drops from the
    host). On success ``freed_gem`` is the stone, returned to the pryer's inventory;
    on a botch the stone shatters (``shattered=True``, ``freed_gem=None``).
    """

    shattered: bool
    freed_gem: ItemInstance | None
    worth_removed: int


def pry_adornment(  # noqa: PLR0913 — keyword-only adornment + crafter + check-config params
    *,
    adornment: Adornment,
    crafter_character: ObjectDB,
    crafter_character_sheet: CharacterSheet,
    check_type: CheckType,
    base_difficulty: int = 0,
    min_success_level: int = 1,
    ap_cost: int = 0,
) -> PryResult:
    """Attempt to pry a set gem out of its piece — the risky end of the adornment lifecycle.

    Reuses ``perform_check`` (skill feeds the roll). The gem *leaves the piece regardless*
    of outcome, so the host's ``lore_value`` drops by the gem's worth. On success the gem
    is **freed** to the pryer's inventory; on a botch it **shatters** (destroyed). Spends
    the ``ap_cost`` up front. Same high-risk/high-reward spine as gem cutting.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415

    gem_instance = adornment.gem_instance

    if ap_cost > 0:
        pool = ActionPointPool.get_or_create_for_character(crafter_character)
        if not pool.spend(ap_cost):
            msg = f"You need {ap_cost} action points but only have {pool.current}."
            raise CraftingCostUnaffordable(msg)

    with transaction.atomic():
        worth = unset_gem(adornment)
        check_result = perform_check_with_modifiers(crafter_character, check_type, base_difficulty)
        if check_result.success_level < min_success_level:
            # #4099: the setting goes either way; the stone leaves play by the canonical
            # destroy rule (soft-delete if it has a history, else its whole footprint),
            # never a bare delete that would leave its game object behind.
            destroy_consumed_item_instance(gem_instance, note="Shattered while being pried.")
            return PryResult(shattered=True, freed_gem=None, worth_removed=worth)

        hand_item_over(gem_instance, crafter_character_sheet, event=None)
        return PryResult(shattered=False, freed_gem=gem_instance, worth_removed=worth)


@dataclass(frozen=True)
class CutResult:
    """Outcome of a ``cut_gem`` attempt.

    On a botch the stone shatters (``shattered=True``, gem instance deleted); the
    forfeited worth is reported in ``worth_lost``. On success the cut grade improves
    and ``worth`` is the gem's new worth.
    """

    shattered: bool
    new_cut_grade: GemGrade | None
    worth: int
    worth_lost: int


def resolve_cut_grade(current_cut: GemGrade, success_level: int) -> GemGrade:
    """Return the cut grade a successful cut reaches from ``current_cut``.

    Advances up the CUT-axis grade ladder by ``success_level`` positions (a better
    roll = a finer cut), capped at the top grade and never below the current grade.
    Skill therefore gates the achievable cut through the check outcome (a hard,
    skill-value cap à la ``CraftingSkillCap`` is a deferred refinement).
    """
    cuts = list(GemGrade.objects.filter(axis=GemAxis.CUT).order_by("sort_order"))
    current_index = cuts.index(current_cut)
    target_index = min(current_index + max(success_level, 1), len(cuts) - 1)
    return cuts[target_index]


def cut_gem(
    *,
    gem_instance: ItemInstance,
    crafter_character: ObjectDB,
    recipe: CraftingRecipe,
) -> CutResult:
    """Attempt to cut/improve a gem via ``recipe`` (a ``GEM_CUT`` CraftingRecipe).

    Reuses the crafting config + ``perform_check`` (the crafter's ``skill_trait`` feeds
    the roll). Spends the recipe's AP cost up front. On success
    (``success_level >= recipe.min_success_level``) the cut grade improves and worth
    rises; on a botch the stone **shatters** (deleted). Raises ``NotAGem`` if the
    instance is not a gem, ``CraftingNotConfigured`` if the recipe has no check, or
    ``CraftingCostUnaffordable`` if the crafter can't pay the AP.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415

    gem = gem_instance.gem_or_none
    if gem is None:
        raise NotAGem
    if recipe.check_type is None:
        raise CraftingNotConfigured

    ap_cost = recipe.action_point_cost
    if ap_cost > 0:
        pool = ActionPointPool.get_or_create_for_character(crafter_character)
        if not pool.spend(ap_cost):
            msg = f"You need {ap_cost} action points but only have {pool.current}."
            raise CraftingCostUnaffordable(msg)

    check_result = perform_check_with_modifiers(
        crafter_character, recipe.check_type, difficulty_points(recipe.base_difficulty_level)
    )

    if check_result.success_level < recipe.min_success_level:
        worth_lost = compute_gem_worth(gem)
        # #4099: canonical destroy rule, never a bare delete (ghost game object).
        destroy_consumed_item_instance(gem_instance, note="Shattered while being cut.")
        return CutResult(shattered=True, new_cut_grade=None, worth=0, worth_lost=worth_lost)

    new_cut = resolve_cut_grade(gem.cut_grade, check_result.success_level)
    gem.cut_grade = new_cut
    gem.save(update_fields=["cut_grade"])
    return CutResult(
        shattered=False, new_cut_grade=new_cut, worth=compute_gem_worth(gem), worth_lost=0
    )


#: Surfaced to the player at quote time — before the attempt, since ``cut_gem``
#: deletes the stone outright on a botch (#3006 Task 3).
GEM_CUT_SHATTER_RISK_MESSAGE = (
    "A botched cut shatters the stone outright: you lose the gem and its worth."
)


@dataclass(frozen=True)
class GemCutQuote:
    """Read-only cost + shatter-risk snapshot for a potential ``cut_gem`` attempt.

    Deliberately not ``world.items.crafting.services.CraftingQuote`` — ``cut_gem``
    bypasses ``run_crafting_recipe`` entirely (no material staging, no
    consequence pool), so the generic quote's materials/failure-risk-pool shape
    doesn't apply. This is the bespoke, much smaller snapshot cut_gem's own risk
    profile needs.
    """

    ap_cost: int
    ap_have: int
    base_difficulty: int
    min_success_level: int
    affordable: bool
    shatter_risk_message: str


def build_gem_cut_quote(*, crafter_character: ObjectDB) -> GemCutQuote:
    """Return a read-only cost+risk snapshot for cutting a gem (no mutation).

    Resolves the ``GEM_CUT`` recipe via the same ``_resolve_recipe_for_quote``
    seam ``build_crafting_quote`` uses (Task 2 seeds the floor row), and reports
    the AP cost/difficulty alongside the shatter-risk sentence a player must see
    before committing. Raises ``CraftingNotConfigured`` if the recipe is
    missing or has no ``check_type``.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.items.crafting.constants import CraftingRecipeKind  # noqa: PLC0415
    from world.items.crafting.services import _resolve_recipe_for_quote  # noqa: PLC0415

    recipe = _resolve_recipe_for_quote(kind=CraftingRecipeKind.GEM_CUT)
    pool = ActionPointPool.get_or_create_for_character(crafter_character)
    ap_have = pool.current if pool is not None else 0
    return GemCutQuote(
        ap_cost=recipe.action_point_cost,
        ap_have=ap_have,
        base_difficulty=difficulty_points(recipe.base_difficulty_level),
        min_success_level=recipe.min_success_level,
        affordable=ap_have >= recipe.action_point_cost,
        shatter_risk_message=GEM_CUT_SHATTER_RISK_MESSAGE,
    )
