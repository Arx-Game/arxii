"""Skill-gated quality cap clamp and quality resolution.

Provides ``resolve_capped_tier``, which computes a quality score from a check
result, optionally clamps it to the crafter's skill ceiling, and returns the
matching ``QualityTier``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.items.crafting.constants import BASE_MAX_QUALITY_RUNG
from world.items.crafting.models import CraftingSkillCap
from world.items.exceptions import CraftingNotConfigured
from world.items.services.crafting import compute_quality_score

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.types import CheckResult
    from world.items.crafting.models import CraftingRecipe
    from world.items.models import QualityTier
    from world.traits.models import Trait


def thread_count_for_skill(crafter_character: ObjectDB, skill_trait: Trait | None) -> int:
    """Active threads the crafter has woven into ``skill_trait`` (#2878).

    Each one raises the reachable quality rung (and accent level) by one —
    this is how divine-and-above stays Gifted-only.
    """
    return len(thread_levels_for_skill(crafter_character, skill_trait))


def thread_levels_for_skill(crafter_character: ObjectDB, skill_trait: Trait | None) -> list[int]:
    """The stored level of each non-retired TRAIT ``Thread`` woven into ``skill_trait``."""
    if skill_trait is None:
        return []
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models.threads import Thread  # noqa: PLC0415

    return list(
        Thread.objects.filter(
            owner__character=crafter_character,
            target_kind=TargetKind.TRAIT,
            target_trait=skill_trait,
            retired_at__isnull=True,
        ).values_list("level", flat=True)
    )


def crafter_skill_value(crafter_character: ObjectDB, recipe: CraftingRecipe) -> int:
    """The value the recipe's skill cap is read with: the skill plus its specialization.

    Specialization is ADDITIVE with the skill everywhere (Apostate: skill 50 +
    spec 50 ≡ skill 100) (#2886) — this feeds the cap lookup, for the quote and the
    craft alike; the roll gets it via the runtime-specialization path in
    perform_check. The recipe must name a ``skill_trait``.
    """
    value = crafter_character.traits.get_trait_value(recipe.skill_trait.name)
    if recipe.specialization_id is None:
        return value
    from world.skills.services import get_specialization_value  # noqa: PLC0415

    return value + get_specialization_value(crafter_character, recipe.specialization)


def _thread_ceiling(allowed_rung: int) -> QualityTier | None:
    """The highest quality rung ≤ ``allowed_rung``, or None when nothing lies above it.

    Rung = ``QualityTier.sort_order``. None when the ladder has no rows above
    the allowed rung (short test ladders, unconfigured deployments) — the cap
    only bites when there is genuinely a tier the crafter cannot reach.
    """
    from world.items.models import QualityTier  # noqa: PLC0415

    beyond = QualityTier.objects.filter(sort_order__gt=allowed_rung).exists()
    if not beyond:
        return None
    return QualityTier.objects.filter(sort_order__lte=allowed_rung).order_by("-sort_order").first()


def best_reachable_tier(
    recipe: CraftingRecipe, crafter_character: ObjectDB, *, thread_count: int | None = None
) -> QualityTier | None:
    """The best quality this crafter can reach with ``recipe``; None when nothing limits them.

    The lower of two limits: the skill cap of the recipe, and the rung their woven threads
    allow (``BASE_MAX_QUALITY_RUNG`` plus one per thread, #2878). The quote names it and the
    craft clamps to it.
    """
    limits = []
    if recipe.skill_trait is not None:
        skill = crafter_skill_value(crafter_character, recipe)
        limits.append(CraftingSkillCap.for_skill(recipe, skill))
    threads = (
        thread_count
        if thread_count is not None
        else thread_count_for_skill(crafter_character, recipe.skill_trait)
    )
    limits.append(_thread_ceiling(BASE_MAX_QUALITY_RUNG + threads))
    return min(
        (tier for tier in limits if tier is not None),
        key=lambda tier: tier.numeric_max,
        default=None,
    )


def resolve_capped_tier(
    *,
    recipe: CraftingRecipe,
    crafter_character: ObjectDB,
    check_result: CheckResult,
    material_grade_bonus: int = 0,
    thread_count: int | None = None,
) -> QualityTier:
    """Compute the quality tier for a crafting outcome, clamped by skill cap.

    1. Compute the raw quality score from the check result using the recipe's
       ``success_level_step`` and ``min_success_level``, plus the staged
       materials' grade term (#2878) — the material's head start toward the
       fixed quality landscape. Divine silk is a master's good day; divine
       plain cloth means the roll covered the whole distance unaided.
    2. Clamp it to the best quality the crafter can reach (``best_reachable_tier``): their
       skill cap and the rung their woven threads allow.
    3. Resolve the (possibly clamped) score to a ``QualityTier`` and return it.

    Args:
        recipe: The ``CraftingRecipe`` driving this attempt.
        crafter_character: The ``ObjectDB`` whose ``traits`` handler is queried.
        check_result: A ``CheckResult`` (or compatible duck-typed object) exposing
            ``.total_points`` and ``.success_level``.
        material_grade_bonus: Quantity-weighted mean ``material_grade`` of the
            staged materials (0 when the recipe stages none).

    Returns:
        The resolved ``QualityTier`` for this crafting outcome.

    Raises:
        CraftingNotConfigured: No ``QualityTier`` rows are seeded (``for_score``
            returns ``None`` only in an unconfigured deployment).
    """
    from world.items.models import QualityTier  # noqa: PLC0415

    score = (
        compute_quality_score(
            check_result,
            step=recipe.success_level_step,
            min_success_level=recipe.min_success_level,
        )
        + material_grade_bonus
    )

    best = best_reachable_tier(recipe, crafter_character, thread_count=thread_count)
    if best is not None:
        score = min(score, best.numeric_max)

    tier = QualityTier.for_score(score)
    if tier is None:
        raise CraftingNotConfigured
    return tier
