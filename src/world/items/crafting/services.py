"""Generic crafting orchestration — ``run_crafting_recipe`` (#1031).

This is the integration keystone of the crafting framework. It ties together the
recipe model, the kind-specific handler, the cost-staging/consumption layer, the
consequence pool, and the skill-capped quality resolver into one transactional
entry point.

The facet/style wrappers in ``world.items.services.crafting`` delegate here; this
module knows nothing about facets or styles directly — it dispatches through the
handler registry on ``CraftingRecipeKind``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from django.db import transaction
from django.db.models import Q

from actions.types import WeightedConsequence
from world.checks.consequence_resolution import (
    apply_resolution,
    select_consequence_from_result,
)
from world.checks.services import difficulty_points, own_level_points, perform_check_with_modifiers
from world.checks.types import ResolutionContext
from world.items.crafting.constants import CostConsumption, CraftingRecipeKind
from world.items.crafting.cost import (
    PLAINEST_FIRST,
    StagedCost,
    consume_cost,
    stage_and_assert_affordable,
)
from world.items.crafting.models import (
    CraftedItemRecipe,
    CraftingRecipe,
    ItemAccent,
    ItemMaterial,
)
from world.items.crafting.quality import best_reachable_tier, resolve_capped_tier
from world.items.crafting.registry import get_handler
from world.items.exceptions import (
    CraftingNotConfigured,
    CraftingStationBroken,
    CraftingStationRequired,
)
from world.items.models import (
    EquippedItem,
    ItemInstance,
    ItemStyle,
    ItemTemplate,
    QualityTier,
)
from world.items.services.materials import meets_quality_tier
from world.items.services.primum_items import stamp_primum_substances
from world.progression.services.skill_development import get_character_path_level
from world.room_features.constants import RoomFeatureServiceStrategy

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.items.crafting.models import (
        CraftedItemRecipe,
        CraftingMaterialRequirement,
        LabStationDetails,
    )
    from world.traits.models import CheckOutcome


def _resolve_active_lab_station(room: ObjectDB | None) -> LabStationDetails | None:
    """Resolve the LabStationDetails of ``room``, where the work is done, or None (#1234).

    Uses ``RoomFeatureInstance.objects.filter(...).active().first()`` — NOT
    ``room_profile.feature_instance``, which is a single-object OneToOneField
    reverse accessor that raises ``DoesNotExist`` rather than being filterable.
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.items.crafting.models import LabStationDetails  # noqa: PLC0415
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    if room is None:
        return None
    room_profile = RoomProfile.objects.filter(objectdb=room).first()
    if room_profile is None:
        return None
    instance = (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind__service_strategy=RoomFeatureServiceStrategy.LAB,
        )
        .active()
        .first()
    )
    if instance is None:
        return None
    return LabStationDetails.objects.filter(feature_instance=instance).first()


@dataclass(frozen=True)
class CraftRunResult:
    """Generic outcome of a ``run_crafting_recipe`` attempt.

    The facet/style wrappers map this onto their domain-specific result
    dataclasses (``FacetCraftResult`` / ``StyleCraftResult``).
    """

    attached: bool
    outcome: CheckOutcome | None
    row: object | None
    quality_tier: QualityTier | None
    consumed: dict
    consequence_label: str | None
    crafted_recipe: CraftedItemRecipe | None = None
    accents: tuple[ItemAccent, ...] = ()
    styles: tuple[ItemStyle, ...] = ()


@dataclass(frozen=True)
class CraftingQuoteCost:
    """Resource cost entry for a single cost vector in a crafting quote."""

    action_points: int
    action_points_have: int
    anima: int
    anima_have: int
    # tuple (not list) so the frozen snapshot is genuinely immutable (#1243).
    materials: tuple[dict, ...]


@dataclass(frozen=True)
class CraftingQuoteRisk:
    """A single failure-risk row in a crafting quote."""

    outcome_name: str | None
    cost_consumption: str
    label: str | None


@dataclass(frozen=True)
class StationStatus:
    """Read-only snapshot of the crafter's room's LAB station, for the quote (#1234).

    ``feature_instance_id`` is populated only when ``present`` is True — it lets
    the frontend act on the station (repair) directly from quote data, since
    there is no "current room" context primitive elsewhere in the frontend to
    resolve it independently (see Task 14).
    """

    present: bool
    durability: int
    max_durability: int
    is_broken: bool
    feature_instance_id: int | None = None


@dataclass(frozen=True)
class CraftingQuote:
    """Read-only snapshot of what a crafting attempt would cost and what quality it could yield."""

    costs: CraftingQuoteCost
    affordable: bool
    max_quality_tier: QualityTier | None
    # tuple (not list) so the frozen snapshot is genuinely immutable (#1243).
    failure_risk: tuple[CraftingQuoteRisk, ...] = ()
    station_status: StationStatus | None = None
    #: The recipe's check, as the quote names it ("" when the recipe has none).
    check_name: str = ""
    #: The new item's template minimum, when the skill cap is below it; else None (#5839).
    minimum_quality_tier: QualityTier | None = None


def _station_status_snapshot(station: object | None) -> tuple[StationStatus, bool]:
    """Build a ``StationStatus`` from a resolved lab station.

    Returns ``(status, broken)`` where ``broken`` is True when the station is
    missing or broken — the caller uses it to narrow ``affordable`` to False.
    """
    if station is None:
        return (
            StationStatus(present=False, durability=0, max_durability=0, is_broken=True),
            True,
        )
    return (
        StationStatus(
            present=True,
            durability=station.durability,
            max_durability=station.max_durability,
            is_broken=station.is_broken,
            feature_instance_id=station.feature_instance_id,
        ),
        station.is_broken,
    )


def _resolve_recipe_for_quote(
    *,
    kind: CraftingRecipeKind,
    output_template: object = None,
) -> CraftingRecipe:
    """Resolve the recipe for a quote, raising ``CraftingNotConfigured`` if missing.

    For ``ITEM_CREATE`` with an ``output_template``, the recipe is resolved by
    ``(kind, output_item_template)``; otherwise by ``kind`` alone.
    """
    try:
        if kind == CraftingRecipeKind.ITEM_CREATE and output_template is not None:
            recipe = CraftingRecipe.objects.get(kind=kind, output_item_template=output_template)
        else:
            recipe = CraftingRecipe.objects.get(kind=kind)
    except CraftingRecipe.DoesNotExist as exc:
        raise CraftingNotConfigured from exc
    if recipe.check_type is None:
        raise CraftingNotConfigured
    return recipe


def _quote_material_rows(
    recipe: CraftingRecipe, crafter_character_sheet: CharacterSheet
) -> tuple[list[dict], bool]:
    """The quote's material rows, and whether every non-optional row is covered.

    A row names a template or a material category (``name`` is the template's or the
    category's), the lowest quality that counts (``min_quality_name``, "" for any), how many
    are required, and how many the crafter holds that count: in
    bulk mode (``required_value``) the required value and the value in her bucket.
    ``choices`` are the held stacks that count, plainest first, for the crafter to pick from
    (#6158); bulk mode has none. An
    optional row is quoted but never holds ``affordable`` back (#5125).
    """
    from world.items.gems.buckets import material_value  # noqa: PLC0415

    requirements = list(
        recipe.material_requirements.all().select_related(
            "item_template", "min_quality_tier", "material_category"
        )
    )
    instance_reqs = [r for r in requirements if r.required_value is None]
    held: list[ItemInstance] = list(
        ItemInstance.objects.in_play()
        .filter(holder_character_sheet=crafter_character_sheet)
        .filter(
            Q(template_id__in=[r.item_template_id for r in instance_reqs if r.item_template_id])
            | Q(
                template__material_category_id__in=[
                    r.material_category_id for r in instance_reqs if r.material_category_id
                ]
            )
        )
        .select_related("quality_tier", "template")
        .order_by(*PLAINEST_FIRST)
    )
    rows: list[dict] = []
    all_satisfied = True
    for req in requirements:
        choices: list[dict] = []
        if req.required_value is not None:
            required = req.required_value
            have = material_value(crafter_character_sheet, req.material_category)
        else:
            required = req.quantity
            counting = [
                inst
                for inst in held
                if _holding_matches(inst, req) and meets_quality_tier(inst, req)
            ]
            have = sum(inst.quantity for inst in counting)
            choices = [
                {"id": inst.pk, "name": _choice_name(inst), "quantity": inst.quantity}
                for inst in counting
            ]
        target = req.item_template if req.item_template_id else req.material_category
        rows.append(
            {
                "requirement_id": req.pk,
                "material_category_id": req.material_category_id,
                "item_template_id": req.item_template_id,
                "name": target.name,
                "quantity_required": required,
                "have": have,
                "is_optional": req.is_optional,
                "min_quality_name": (
                    req.min_quality_tier.name if req.min_quality_tier is not None else ""
                ),
                "choices": choices,
            }
        )
        if have < required and not req.is_optional:
            all_satisfied = False
    return rows, all_satisfied


def _choice_name(inst: ItemInstance) -> str:
    """A held stack's name with its quality, which is all that tells two of a kind apart."""
    if inst.quality_tier is None:
        return inst.display_name
    return f"{inst.display_name} ({inst.quality_tier.name})"


def _holding_matches(inst: ItemInstance, req: CraftingMaterialRequirement) -> bool:
    """Whether a held item counts toward ``req``: its template, or its template's category."""
    if req.material_category_id is not None:
        return inst.template.material_category_id == req.material_category_id
    return inst.template_id == req.item_template_id


def build_crafting_quote(
    *,
    kind: CraftingRecipeKind,
    crafter_character: ObjectDB,
    crafter_character_sheet: CharacterSheet,
    target: object = None,  # noqa: ARG001  # kept for API symmetry with run_crafting_recipe
    output_template: object = None,
) -> CraftingQuote:
    """Return a read-only cost+quality snapshot for a potential crafting attempt.

    Does NOT mutate any state — no cost deduction, no roll, no attachment.
    Resolves the recipe for ``kind``, inspects the crafter's current resources
    and skill, and returns a ``CraftingQuote`` describing:

    * ``costs``: AP, Anima, and material requirements with current holdings.
    * ``affordable``: True iff all cost vectors are satisfied.
    * ``max_quality_tier``: The best quality within reach, by skill and woven threads
      (None if nothing limits it).
    * ``failure_risk``: Consequence pool rows mapped to risk summaries.
    * ``station_status``: LAB station snapshot (#1234) when ``recipe.requires_station``
      is True (None otherwise). ``affordable`` is narrowed to False when the
      station is missing or broken.

    Args:
        kind: Which recipe to quote for.
        crafter_character: The ObjectDB whose AP pool, Anima, and traits are read.
        crafter_character_sheet: The CharacterSheet whose inventory is checked.
        target: Unused at quote time (kept for API symmetry with run_crafting_recipe).
        output_template: For ITEM_CREATE, the ItemTemplate being crafted.

    Returns:
        A ``CraftingQuote`` dataclass (frozen, read-only).

    Raises:
        CraftingNotConfigured: No recipe for ``kind``, or it has no ``check_type``.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.magic.models import CharacterAnima  # noqa: PLC0415

    # 1. Resolve recipe ---
    recipe = _resolve_recipe_for_quote(kind=kind, output_template=output_template)

    # 2. AP availability ---
    ap_cost = recipe.action_point_cost
    pool = ActionPointPool.get_or_create_for_character(crafter_character)
    ap_have = pool.current if pool is not None else 0

    # 3. Anima availability ---
    anima_cost = recipe.anima_cost
    anima_row = CharacterAnima.objects.filter(character=crafter_character_sheet).first()
    anima_have = anima_row.current if anima_row is not None else 0

    # 4. Materials availability ---
    material_rows, all_materials_satisfied = _quote_material_rows(recipe, crafter_character_sheet)

    # 5. Affordability ---
    affordable = ap_have >= ap_cost and anima_have >= anima_cost and all_materials_satisfied

    # 6. Best quality within reach: the limits the craft itself applies ---
    max_quality_tier = best_reachable_tier(recipe, crafter_character)

    minimum_above_cap: QualityTier | None = None
    if kind == CraftingRecipeKind.ITEM_CREATE and max_quality_tier is not None:
        minimum = recipe.output_item_template.minimum_quality_tier
        if minimum is not None and minimum.sort_order > max_quality_tier.sort_order:
            minimum_above_cap = minimum

    # 6.5. Station status (#1234) ---
    station_status: StationStatus | None = None
    if recipe.requires_station:
        station = _resolve_active_lab_station(crafter_character.location)
        station_status, station_broken = _station_status_snapshot(station)
        if station_broken:
            affordable = False

    # 7. Failure risk from consequence pool ---
    consequence_rows = list(
        recipe.consequence_rows.all().select_related("consequence", "consequence__outcome_tier")
    )
    failure_risk = [
        CraftingQuoteRisk(
            outcome_name=(
                row.consequence.outcome_tier.name if row.consequence.outcome_tier else None
            ),
            cost_consumption=row.cost_consumption,
            label=row.consequence.label,
        )
        for row in consequence_rows
    ]

    return CraftingQuote(
        costs=CraftingQuoteCost(
            action_points=ap_cost,
            action_points_have=ap_have,
            anima=anima_cost,
            anima_have=anima_have,
            materials=tuple(material_rows),
        ),
        affordable=affordable,
        max_quality_tier=max_quality_tier,
        failure_risk=tuple(failure_risk),
        station_status=station_status,
        check_name=recipe.check_type.name if recipe.check_type_id else "",
        minimum_quality_tier=minimum_above_cap,
    )


def _resolve_recipe_for_run(
    *,
    kind: CraftingRecipeKind,
    output_overrides: dict | None = None,
) -> CraftingRecipe:
    """Resolve the recipe for ``kind`` for a crafting run.

    For ``ITEM_CREATE``, the output template is pulled from ``output_overrides``.
    Raises ``CraftingNotConfigured`` when no recipe exists or it lacks a check_type.
    """
    try:
        if kind == CraftingRecipeKind.ITEM_CREATE:
            output_template = (output_overrides or {}).get("output_template")
            recipe = CraftingRecipe.objects.get(kind=kind, output_item_template=output_template)
        else:
            recipe = CraftingRecipe.objects.get(kind=kind)
    except CraftingRecipe.DoesNotExist as exc:
        raise CraftingNotConfigured from exc
    if recipe.check_type is None:
        raise CraftingNotConfigured
    return recipe


def _check_recipe_knowledge(
    recipe: CraftingRecipe,
    crafter_character: ObjectDB,
) -> None:
    """Enforce the recipe-knowledge gate (#2242).

    A gated recipe needs a learned pattern; raises ``RecipeNotKnown`` when the
    crafter has no sheet or does not know the recipe.
    """
    if not recipe.requires_knowledge:
        return
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.items.crafting.knowledge import character_knows_recipe  # noqa: PLC0415
    from world.items.exceptions import RecipeNotKnown  # noqa: PLC0415

    crafter_sheet = CharacterSheet.objects.filter(character=crafter_character).first()
    if crafter_sheet is None or not character_knows_recipe(crafter_sheet, recipe):
        raise RecipeNotKnown


def _gate_station(recipe: CraftingRecipe, room: ObjectDB | None) -> LabStationDetails | None:
    """Resolve and validate the Lab station of ``room`` when ``recipe.requires_station`` (#1234).

    Raises ``CraftingStationRequired`` if none is installed, or
    ``CraftingStationBroken`` if at 0 durability. Returns the resolved station
    (or None when no station is required).
    """
    _gate_required_feature(recipe, room)
    if not recipe.requires_station:
        return None
    station = _resolve_active_lab_station(room)
    if station is None:
        raise CraftingStationRequired
    if station.is_broken:
        raise CraftingStationBroken
    return station


def _gate_required_feature(recipe: CraftingRecipe, room: ObjectDB | None) -> None:
    """Require an active feature of ``recipe.required_feature_kind`` in ``room`` (#2862).

    Generalizes the LAB hardcode: a recipe may name any RoomFeatureKind (e.g.
    the Workshop of Iniquity gating illicit refinement). Presence-only — no
    durability concept outside the LAB path.
    """
    if recipe.required_feature_kind_id is None:
        return
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

    try:
        room_profile = room.room_profile if room is not None else None
    except (AttributeError, ObjectDoesNotExist):
        room_profile = None
    if room_profile is None:
        raise CraftingStationRequired
    present = (
        RoomFeatureInstance.objects.filter(
            room_profile=room_profile,
            feature_kind_id=recipe.required_feature_kind_id,
        )
        .active()
        .exists()
    )
    if not present:
        raise CraftingStationRequired


def _resolve_crafter_sheet(
    crafter_character: ObjectDB,
    item_instance: ItemInstance | None,
) -> CharacterSheet:
    """Return the crafter's CharacterSheet from the item or the character."""
    if item_instance is not None:
        return item_instance.holder_character_sheet
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    return CharacterSheet.objects.get(character=crafter_character)


def _resolve_silhouette_choice(output_overrides: dict | None) -> None:
    """Resolve + validate the crafter's silhouette pick (#2907), in place.

    Turns ``output_overrides["silhouette_id"]`` into a ``Silhouette`` under the
    ``"silhouette"`` key for the ITEM_CREATE handler. A pick must share the
    template's authored silhouette's wear family (a boots recipe can yield a
    thigh-high boot, never a circlet); a template with no authored silhouette
    is formless and accepts no pick. No pick = template's default applies.
    """
    from world.items.exceptions import InvalidSilhouetteChoice  # noqa: PLC0415
    from world.items.models import Silhouette  # noqa: PLC0415

    if not output_overrides:
        return
    silhouette_id = output_overrides.pop("silhouette_id", None)
    if silhouette_id is None:
        return
    template = output_overrides.get("output_template")
    try:
        chosen = Silhouette.objects.get(pk=silhouette_id, is_active=True)
    except Silhouette.DoesNotExist as exc:
        msg = "That silhouette does not exist."
        raise InvalidSilhouetteChoice(msg) from exc
    authored = template.silhouette if template is not None else None
    if authored is None:
        msg = "That item has no form to reshape."
        raise InvalidSilhouetteChoice(msg)
    if chosen.wear_family != authored.wear_family:
        msg = "That form does not suit this kind of piece."
        raise InvalidSilhouetteChoice(msg)
    output_overrides["silhouette"] = chosen


def _validate_accent_targets(
    accent_targets: list | None,
    item_instance: ItemInstance | None = None,
    template: object | None = None,
) -> list:
    """Reject non-styleable, inactive, duplicate, excluded, or misplaced axes.

    Exclusion pairs (#2886, e.g. Dramatic ⊥ Unassuming) are checked across the
    request AND the item's existing accents when a host item is given; the
    archetype allowlist (no stealthy jewelry) is checked against the piece's
    ``gear_archetype`` when a template is resolvable.
    """
    from world.items.crafting.models import (  # noqa: PLC0415
        AccentArchetypeAllowance,
        AccentExclusion,
        ItemAccent,
    )
    from world.items.exceptions import InvalidAccentTarget  # noqa: PLC0415

    if template is None and item_instance is not None:
        template = item_instance.template
    targets = list(accent_targets or [])
    seen_pks = set()
    for target in targets:
        if not target.is_styleable or not target.is_active or target.pk in seen_pks:
            raise InvalidAccentTarget
        if template is not None and not AccentArchetypeAllowance.permits(
            target, template.gear_archetype
        ):
            raise InvalidAccentTarget
        seen_pks.add(target.pk)
    if seen_pks:
        combined = set(seen_pks)
        if item_instance is not None:
            combined |= set(
                ItemAccent.objects.filter(item_instance=item_instance).values_list(
                    "target_id", flat=True
                )
            )
        if AccentExclusion.conflict_exists(list(combined)) is not None:
            raise InvalidAccentTarget
    return targets


def _accent_rung_for_score(score: int, *, cap: int) -> object | None:
    """Resolve an accent-check score to the AccentLevel it realizes.

    Rung = ``score // ACCENT_SCORE_PER_LEVEL`` clamped to [1, cap]; the row
    returned is the highest ladder level ≤ that rung (short-ladder tolerant).
    Returns None when the score doesn't reach rung 1.
    """
    from world.items.crafting.constants import ACCENT_SCORE_PER_LEVEL  # noqa: PLC0415
    from world.items.models import AccentLevel  # noqa: PLC0415

    rung = min(score // ACCENT_SCORE_PER_LEVEL, cap)
    if rung < 1:
        return None
    return AccentLevel.objects.filter(level__lte=rung).order_by("-level").first()


def _thread_check_contributions(
    crafter_character: ObjectDB, recipe: CraftingRecipe, thread_levels: list[int] | None = None
) -> list:
    """Woven threads are an edge on the roll, not just the ceiling (#2886).

    ``THREAD_CRAFT_CHECK_BONUS`` per active TRAIT thread on the recipe's
    skill, delivered as a CHARACTER contribution on the craft AND accent
    checks — the Gifted artisan's hands are simply better, exactly as the
    thread caps already say their ceiling is higher. Each thread counts at its own
    level, never the crafter's; one under 10 counts at level 1. Pass ``thread_levels``
    when already known (query discipline — one read per craft).
    """
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.types import ModifierContribution  # noqa: PLC0415
    from world.items.crafting.constants import THREAD_CRAFT_CHECK_BONUS  # noqa: PLC0415
    from world.items.crafting.quality import thread_levels_for_skill  # noqa: PLC0415
    from world.magic.services.threads import thread_rung  # noqa: PLC0415

    if thread_levels is None:
        thread_levels = thread_levels_for_skill(crafter_character, recipe.skill_trait)
    if not thread_levels:
        return []
    return [
        ModifierContribution(
            source_kind=ModifierSourceKind.CHARACTER,
            source_label="Woven threads",
            value=sum(
                own_level_points(THREAD_CRAFT_CHECK_BONUS, max(1, thread_rung(level)))
                for level in thread_levels
            ),
        )
    ]


def _accent_penalty_contributions(crafter_character: ObjectDB, accent_count: int) -> list:
    """The ambition penalty (#2886): −ACCENT_CHECK_PENALTY per accent chosen.

    Applied to the craft roll AND every accent roll — each accent worked in
    makes the whole piece harder to realize well, smoothly (a share of a rank at
    the crafter's own level, #6099).
    """
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.types import ModifierContribution  # noqa: PLC0415
    from world.items.crafting.constants import ACCENT_CHECK_PENALTY  # noqa: PLC0415

    if accent_count <= 0:
        return []
    return [
        ModifierContribution(
            source_kind=ModifierSourceKind.CHARACTER,
            source_label="Accent ambition",
            value=own_level_points(
                -ACCENT_CHECK_PENALTY * accent_count, get_character_path_level(crafter_character)
            ),
        )
    ]


def _resolve_accents(  # noqa: PLR0913 — orchestrator context passthrough
    *,
    recipe: CraftingRecipe,
    crafter_character: ObjectDB,
    target_item: ItemInstance,
    accent_targets: list,
    difficulty: int,
    ambition_count: int | None = None,
) -> tuple[ItemAccent, ...]:
    """Roll each requested Accent's own check and record what realized (#2878).

    Each Accent rolls at the same (accent-raised) difficulty as the piece
    itself; a roll below the recipe's minimum success level means that intent
    simply didn't take — a masterwork piece with a weak menace roll is a
    story, and a refinement candidate. Realized level is thread-capped
    (``BASE_MAX_ACCENT_LEVEL`` + one per thread on the recipe's skill).
    """
    from world.items.crafting.constants import BASE_MAX_ACCENT_LEVEL  # noqa: PLC0415
    from world.items.crafting.quality import thread_count_for_skill  # noqa: PLC0415
    from world.items.services.crafting import compute_quality_score  # noqa: PLC0415

    cap = BASE_MAX_ACCENT_LEVEL + thread_count_for_skill(crafter_character, recipe.skill_trait)
    accent_contribs = _thread_check_contributions(crafter_character, recipe)
    accent_contribs += _accent_penalty_contributions(
        crafter_character, len(accent_targets) if ambition_count is None else ambition_count
    )
    realized: list[ItemAccent] = []
    for target in accent_targets:
        result = perform_check_with_modifiers(
            crafter_character,
            recipe.check_type,
            difficulty,
            specialization=recipe.specialization,
            extra_contributions=accent_contribs or None,
        )
        if result.success_level < recipe.min_success_level:
            continue
        score = compute_quality_score(
            result, step=recipe.success_level_step, min_success_level=recipe.min_success_level
        )
        level = _accent_rung_for_score(score, cap=cap)
        if level is None:
            continue
        accent, _created = ItemAccent.objects.update_or_create(
            item_instance=target_item,
            target=target,
            defaults={"level": level},
        )
        realized.append(accent)
    return tuple(realized)


def _validate_style_choices(styles: list | None, template: ItemTemplate | None) -> list:
    """Validate create-time Style picks (#2985) — before any staging or rolling.

    A dress is designed Lycene from the first stitch: styles are chosen at the
    bench like accents and silhouette (STYLE_ATTACH remains the *restyle* path
    for existing pieces). Dedupes preserving order; caps at the output
    template's ``style_capacity``.
    """
    from world.items.exceptions import StyleCapacityExceeded  # noqa: PLC0415

    chosen = list(dict.fromkeys(styles or []))
    if not chosen:
        return []
    capacity = template.style_capacity if template is not None else 0
    if len(chosen) > capacity:
        raise StyleCapacityExceeded
    return chosen


def _resolve_styles_at_create(  # noqa: PLR0913 — mirrors _resolve_accents' context passthrough
    *,
    recipe: CraftingRecipe,
    crafter_account: AccountDB,
    crafter_character: ObjectDB,
    target_item: ItemInstance,
    styles_requested: list,
    difficulty: int,
    tier: QualityTier,
    ambition_count: int,
) -> tuple[ItemStyle, ...]:
    """Roll each create-time Style's own check and attach what takes (#2985).

    Mirrors ``_resolve_accents``: each style rolls at the ambition-penalized
    difficulty; a roll below the recipe's minimum means the register didn't
    come through — the piece is made, but it isn't convincingly Lycene (a
    restyle candidate via STYLE_ATTACH). A style that takes attaches at the
    piece's own quality tier.
    """
    from world.items.services.styles import attach_style_to_item  # noqa: PLC0415

    style_contribs = _thread_check_contributions(crafter_character, recipe)
    style_contribs += _accent_penalty_contributions(crafter_character, ambition_count)
    realized: list[ItemStyle] = []
    for style in styles_requested:
        result = perform_check_with_modifiers(
            crafter_character,
            recipe.check_type,
            difficulty,
            specialization=recipe.specialization,
            extra_contributions=style_contribs or None,
        )
        if result.success_level < recipe.min_success_level:
            continue
        realized.append(
            attach_style_to_item(
                crafter=crafter_account,
                item_instance=target_item,
                style=style,
                attachment_quality_tier=tier,
            )
        )
    return tuple(realized)


def _resolve_expressive_layers(  # noqa: PLR0913 — orchestrator context passthrough
    *,
    recipe: CraftingRecipe,
    crafter_account: AccountDB,
    crafter_character: ObjectDB,
    item_instance: ItemInstance | None,
    row: object | None,
    attached: bool,
    tier: QualityTier | None,
    accents_requested: list,
    styles_requested: list,
    difficulty: int,
    ambition_count: int,
) -> tuple[tuple[ItemAccent, ...], tuple[ItemStyle, ...]]:
    """Post-piece sub-rolls for the expressive layers (steps 10c/10c2).

    Accents attach to the host item (attach kinds included); create-time
    styles only ever target the freshly minted piece.
    """
    accents: tuple[ItemAccent, ...] = ()
    accent_host = item_instance if item_instance is not None else row
    if attached and accents_requested and isinstance(accent_host, ItemInstance):
        accents = _resolve_accents(
            recipe=recipe,
            crafter_character=crafter_character,
            target_item=accent_host,
            accent_targets=accents_requested,
            difficulty=difficulty,
            ambition_count=ambition_count,
        )
    styles: tuple[ItemStyle, ...] = ()
    if attached and styles_requested and tier is not None and isinstance(row, ItemInstance):
        styles = _resolve_styles_at_create(
            recipe=recipe,
            crafter_account=crafter_account,
            crafter_character=crafter_character,
            target_item=row,
            styles_requested=styles_requested,
            difficulty=difficulty,
            tier=tier,
            ambition_count=ambition_count,
        )
    return accents, styles


def _resolve_outcome_tier(  # noqa: PLR0913 — orchestrator context passthrough
    *,
    kind: CraftingRecipeKind,
    recipe: CraftingRecipe,
    crafter_character: ObjectDB,
    check_result: CheckResult,
    staged: StagedCost,
    thread_count: int | None = None,
) -> QualityTier | None:
    """The tier this attempt lands at — a making NEVER fails to create (#2886).

    The prose a player writes into an item is the one unrecoverable
    ingredient, and losing it feels worse than any lost time/AP/coin/
    materials (which the consequence pool still charges). A failed
    ITEM_CREATE therefore lands at the ladder's floor — the player then
    chooses: recycle and retry, or refine it up the long road. Attach kinds
    keep failure semantics (None — nothing is lost there).

    A newly made item is never below its template's ``minimum_quality_tier``,
    whatever the roll, skill cap or thread ceiling say (#5839).
    """
    succeeded = check_result.success_level >= recipe.min_success_level
    if not succeeded and kind != CraftingRecipeKind.ITEM_CREATE:
        return None
    from world.items.models import QualityTier  # noqa: PLC0415

    if succeeded:
        tier = resolve_capped_tier(
            recipe=recipe,
            crafter_character=crafter_character,
            check_result=check_result,
            material_grade_bonus=_material_grade_bonus(staged),
            thread_count=thread_count,
        )
    else:
        tier = QualityTier.objects.order_by("sort_order").first()
    if kind != CraftingRecipeKind.ITEM_CREATE or tier is None:
        return tier
    minimum = recipe.output_item_template.minimum_quality_tier
    if minimum is not None and minimum.sort_order > tier.sort_order:
        return minimum
    return tier


def _material_grade_bonus(staged: StagedCost) -> int:
    """Quantity-weighted mean ``material_grade`` of the staged materials (#2878).

    The grade term is computed from what the craft *draws on* (the staged
    allocations), not what the consequence ultimately consumed — a merciful
    consumption outcome must not change the quality of the finished piece.
    Bucket spends (common-gem bulk, Build 0b) carry no grade.
    """
    total = 0
    weight = 0
    for inst, amount in staged.material_allocations:
        total += inst.template.material_grade * amount
        weight += amount
    if weight == 0:
        return 0
    return round(total / weight)


def _record_materials(item: ItemInstance, staged: StagedCost) -> None:
    """Write what the new piece is made of (#6158).

    Reads what the craft drew on, as ``_material_grade_bonus`` does. A Primum is left out:
    the piece already carries its substance. A result that uses nothing up records nothing,
    or the same silk would go into every piece.
    """
    totals: Counter[ItemTemplate] = Counter()
    for inst, amount in staged.material_allocations:
        if inst.template.primum_substance_id is None:
            totals[inst.template] += amount
    ItemMaterial.objects.bulk_create(
        ItemMaterial(item_instance=item, template=template, quantity=quantity)
        for template, quantity in totals.items()
    )


def _apply_station_wear(station: LabStationDetails | None) -> None:
    """Decrement the station's durability by 1, unconditionally (#1234)."""
    if station is None:
        return
    station.durability = max(0, station.durability - 1)
    station.save(update_fields=["durability"])


def _record_crafted_recipe(
    *,
    recipe: CraftingRecipe,
    item_instance: ItemInstance | None,
    row: object | None,
    tier: QualityTier | None,
) -> CraftedItemRecipe | None:
    """Record the recipe on the item (#1567).

    For ``ITEM_CREATE``, ``row`` is the newly created ItemInstance; for attach
    kinds, ``row`` is the attachment and ``item_instance`` is the item it was
    attached to. Maker/designer credits live on ItemInstance's #2066
    dual-provenance fields (stamped by ItemCreateHandler), never here.
    """
    if row is None:
        return None
    target_item = item_instance if item_instance is not None else row
    crafted_recipe, _ = CraftedItemRecipe.objects.update_or_create(
        item_instance=target_item,
        recipe=recipe,
        defaults={"quality_tier": tier},
    )
    # Invalidate the wearer's equipped_items handler cache if the item is
    # currently equipped — same pattern as attach_facet_to_item.
    for equipped in EquippedItem.objects.filter(item_instance=target_item):
        # EquippedItem.character is a CharacterSheet; the handler is on its Character.
        equipped.character.character.equipped_items.invalidate()

    # Fame at first making moved to run_crafting_recipe step 10d (#2878) —
    # it scales with Accents, which resolve after this record step.
    return crafted_recipe


@dataclass(frozen=True)
class PreparedCraft:
    """An attempt that passed every check and has not begun (``prepare_craft``, #5757)."""

    kind: CraftingRecipeKind
    recipe: CraftingRecipe
    crafter_account: AccountDB
    crafter_character: ObjectDB
    room: ObjectDB | None
    item_instance: ItemInstance | None
    target: object | None
    output_overrides: dict | None
    accents: list
    styles: list
    station: LabStationDetails | None
    staged: StagedCost

    @property
    def ambition_count(self) -> int:
        """How many accents and styles the crafter works in, which every roll pays for."""
        return len(self.accents) + len(self.styles)


@transaction.atomic
def run_crafting_recipe(  # noqa: PLR0913
    *,
    kind: CraftingRecipeKind,
    crafter_account: AccountDB,
    crafter_character: ObjectDB,
    item_instance: ItemInstance | None = None,
    target: object | None = None,
    output_overrides: dict | None = None,
    accent_targets: list | None = None,
    optional_requirement_ids: Collection[int] = (),
    material_ids: Collection[int] = (),
) -> CraftRunResult:
    """Run a crafting attempt where the crafter stands: ``prepare_craft``, then ``perform_craft``.

    A caller that takes a payment for the work calls the two itself and takes it between
    them, so that a refused attempt was never paid for (``run_service_craft``).
    """
    return perform_craft(
        prepare_craft(
            kind=kind,
            crafter_account=crafter_account,
            crafter_character=crafter_character,
            room=crafter_character.location,
            item_instance=item_instance,
            target=target,
            output_overrides=output_overrides,
            accent_targets=accent_targets,
            optional_requirement_ids=optional_requirement_ids,
            material_ids=material_ids,
        )
    )


def prepare_craft(  # noqa: PLR0913
    *,
    kind: CraftingRecipeKind,
    crafter_account: AccountDB,
    crafter_character: ObjectDB,
    room: ObjectDB | None,
    item_instance: ItemInstance | None = None,
    target: object | None = None,
    output_overrides: dict | None = None,
    accent_targets: list | None = None,
    optional_requirement_ids: Collection[int] = (),
    material_ids: Collection[int] = (),
) -> PreparedCraft:
    """Check everything a crafting attempt can be refused for, and change nothing.

    ``accent_targets`` (#2878) are styleable ``ModifierTarget`` rows the
    crafter chose to work into the piece. Each subtracts
    ``ACCENT_CHECK_PENALTY`` tenths of a rank from every roll and doubles the
    craft's AP/anima cost (#2886 — ambition priced smoothly), then rolls its own
    check after the piece resolves. Credits render from ItemInstance's
    #2066 dual-provenance fields.

    ``optional_requirement_ids`` (#5125) are the pks of the recipe's ``is_optional``
    material requirements the crafter chose to bring. Only those are staged and consumed.
    When one is a Primum item, the finished item (or the item a facet or style is worked
    into) carries its substance, set by the Primum's quality.

    ``material_ids`` (#6158) are the pks of the held materials the crafter picked.

    1. Resolve the recipe for ``kind``; raise ``CraftingNotConfigured`` if it is
       missing or has no ``check_type``. For ITEM_CREATE, resolve by
       ``(kind, output_item_template)`` from ``output_overrides``.
    2. Pre-validate via the kind's handler — BEFORE rolling, so a
       full/duplicate item never wastes a roll.
    3. Station gate (#1234) — if ``recipe.requires_station``, resolve the active
       Lab station in ``room``; raise ``CraftingStationRequired`` if none is
       installed, or ``CraftingStationBroken`` if it is at 0 durability.
    4. Stage and assert affordability of AP / Anima / materials. Raises
       ``CraftingCostUnaffordable`` before any roll occurs.

    Args:
        kind: Which recipe drives this attempt.
        crafter_account: The account performing the craft (provenance).
        crafter_character: The ObjectDB whose traits roll the check + hold AP/Anima.
        room: Where the work is done: the crafter's own room, or the shop for work
            ordered there. Its station is the one that counts.
        item_instance: The item receiving the attachment (None for ITEM_CREATE).
        target: The Facet or Style to attach (None for ITEM_CREATE).
        output_overrides: Dict for ITEM_CREATE carrying output_template,
            custom_name, custom_description. None for attach kinds.

    Returns:
        A ``PreparedCraft`` for ``perform_craft``, in the same transaction.

    Raises:
        CraftingNotConfigured: No recipe for ``kind``, it has no ``check_type``, or no
            ``QualityTier`` rows exist.
        CraftingStationRequired: The recipe requires a station and none is
            installed in ``room``.
        CraftingStationBroken: The recipe requires a station and the one
            installed in ``room`` is at 0 durability.
        CraftingCostUnaffordable: The crafter cannot afford the recipe cost.
    """
    # --- 1. Resolve the recipe ---
    recipe = _resolve_recipe_for_run(kind=kind, output_overrides=output_overrides)
    if not QualityTier.objects.exists():
        raise CraftingNotConfigured

    # Recipe-knowledge gate (#2242) — a gated recipe needs a learned pattern.
    _check_recipe_knowledge(recipe, crafter_character)

    # Accent validation (#2878) — before any staging or rolling. Ambition is
    # priced as a PENALTY IN TENTHS OF A RANK on the rolls (#2886 — the rank-quantized
    # difficulty step was a step function; a penalty bites smoothly) plus a
    # per-accent doubling of the craft's AP/anima cost.
    create_template = (output_overrides or {}).get("output_template")
    accents_requested = _validate_accent_targets(
        accent_targets, item_instance, template=create_template
    )
    # Silhouette pick (#2907) — validated before any staging or rolling.
    _resolve_silhouette_choice(output_overrides)
    # Create-time Style picks (#2985) — designed-in registers, same ambition
    # pricing as accents; STYLE_ATTACH remains the restyle path.
    styles_requested = _validate_style_choices(
        (output_overrides or {}).pop("styles", None), create_template
    )
    from world.items.crafting.constants import ACCENT_CRAFT_COST_BASE  # noqa: PLC0415

    ambition_count = len(accents_requested) + len(styles_requested)
    accent_cost_multiplier = ACCENT_CRAFT_COST_BASE**ambition_count

    # --- 2. Pre-validate (never waste a roll) ---
    get_handler(kind).pre_validate(
        item_instance=item_instance, target=target, output_overrides=output_overrides
    )

    # --- 3. Station gate (#1234) — before affordability-staging ---
    station = _gate_station(recipe, room)

    # --- 4. Stage + assert affordability (before rolling) ---
    crafter_sheet = _resolve_crafter_sheet(crafter_character, item_instance)
    staged = stage_and_assert_affordable(
        recipe=recipe,
        crafter_character=crafter_character,
        crafter_character_sheet=crafter_sheet,
        item_instance=item_instance,
        cost_multiplier=accent_cost_multiplier,
        optional_requirement_ids=optional_requirement_ids,
        material_ids=material_ids,
    )
    return PreparedCraft(
        kind=kind,
        recipe=recipe,
        crafter_account=crafter_account,
        crafter_character=crafter_character,
        room=room,
        item_instance=item_instance,
        target=target,
        output_overrides=output_overrides,
        accents=accents_requested,
        styles=styles_requested,
        station=station,
        staged=staged,
    )


def perform_craft(craft: PreparedCraft, *, spare_crafter: bool = False) -> CraftRunResult:
    """Do the work ``prepare_craft`` checked: roll, wear the station, spend, attach.

    5. Roll the recipe's check.
    6. Station wear (#1234) — decrement the durability of the station from step 3 by 1,
       unconditionally (regardless of roll outcome).
    7. Select a weighted consequence from the recipe's pool for the rolled tier.
    8. Consume cost per the selected consequence's consumption policy (or the
       recipe default when the tier has no authored consequence).
    9. Apply the consequence's effects, in ``craft.room``.
    10. On sufficient success level, resolve the skill-capped quality tier and
        apply via the handler (attach for FACET/STYLE, create for ITEM_CREATE).

    The caller owns the transaction, which is the one ``prepare_craft`` ran in.
    ``spare_crafter`` leaves out of step 9 all that would land on the crafter.

    Returns:
        A ``CraftRunResult`` describing the outcome.
    """
    recipe = craft.recipe
    crafter_character = craft.crafter_character
    item_instance = craft.item_instance
    output_overrides = craft.output_overrides
    staged = craft.staged
    ambition_count = craft.ambition_count
    difficulty = difficulty_points(recipe.base_difficulty_level)

    # --- 5. Roll (thread edge + accent ambition penalty, #2886) ---
    from world.items.crafting.quality import thread_levels_for_skill  # noqa: PLC0415

    thread_levels = thread_levels_for_skill(crafter_character, recipe.skill_trait)
    craft_contribs = _thread_check_contributions(
        crafter_character, recipe, thread_levels=thread_levels
    )
    craft_contribs += _accent_penalty_contributions(crafter_character, ambition_count)
    check_result = perform_check_with_modifiers(
        crafter_character,
        recipe.check_type,
        difficulty,
        specialization=recipe.specialization,
        extra_contributions=craft_contribs or None,
    )

    # --- 6. Station wear (#1234) — unconditional, regardless of roll outcome ---
    _apply_station_wear(craft.station)

    # --- 7. Select a weighted consequence for the rolled tier ---
    rows = list(
        recipe.consequence_rows.all().select_related("consequence", "consequence__outcome_tier")
    )
    rows_by_id = {r.consequence_id: r for r in rows}
    weighted = [
        WeightedConsequence(
            consequence=r.consequence,
            weight=(r.weight_override if r.weight_override is not None else r.consequence.weight),
            character_loss=r.consequence.character_loss,
        )
        for r in rows
    ]
    pending = select_consequence_from_result(crafter_character, check_result, weighted)
    check_result = pending.check_result
    selected = pending.selected_consequence
    row_for_selected = rows_by_id.get(selected.pk)
    consumption = (
        row_for_selected.cost_consumption
        if row_for_selected is not None
        else recipe.default_cost_consumption
    )
    consequence_label = selected.label

    # --- 8. Consume cost per the selected consumption policy ---
    consumed = consume_cost(
        crafter_character=crafter_character,
        staged=staged,
        consumption=consumption,
    )

    # --- 9. Apply the consequence's effects ---
    apply_resolution(
        pending,
        ResolutionContext(character=crafter_character, place=craft.room),
        spare_roller=spare_crafter,
    )

    # --- 10. Resolve quality + apply via the handler ---
    tier = _resolve_outcome_tier(
        kind=craft.kind,
        recipe=recipe,
        crafter_character=crafter_character,
        check_result=check_result,
        staged=staged,
        thread_count=len(thread_levels),
    )
    if tier is not None:
        # Thread the crafter_character into output_overrides so ItemCreateHandler
        # can resolve the CharacterSheet for provenance stamping.
        if output_overrides is not None:
            output_overrides["crafter_character"] = crafter_character
        row = get_handler(craft.kind).apply(
            crafter_account=craft.crafter_account,
            item_instance=item_instance,
            target=craft.target,
            quality_tier=tier,
            output_overrides=output_overrides,
        )
        attached = True
        # --- 10a. The Primum used makes the item carry its substance (#5125) ---
        # ITEM_CREATE hands back the new ItemInstance as ``row``; attach kinds work on
        # ``item_instance``.
        stamped_item = item_instance if item_instance is not None else cast("ItemInstance", row)
        stamp_primum_substances(target_item=stamped_item, staged=staged, consumption=consumption)
        if craft.kind == CraftingRecipeKind.ITEM_CREATE and consumption != CostConsumption.NONE:
            _record_materials(stamped_item, staged)
    else:
        row = None
        attached = False

    # --- 10b. Record the recipe on the item (#1567) ---
    crafted_recipe = (
        _record_crafted_recipe(
            recipe=recipe,
            item_instance=item_instance,
            row=row,
            tier=tier,
        )
        if attached
        else None
    )

    # --- 10c. Roll the expressive layers' own checks: accents (#2878) + styles (#2985) ---
    accents, styles = _resolve_expressive_layers(
        recipe=recipe,
        crafter_account=craft.crafter_account,
        crafter_character=crafter_character,
        item_instance=item_instance,
        row=row,
        attached=attached,
        tier=tier,
        accents_requested=craft.accents,
        styles_requested=craft.styles,
        difficulty=difficulty,
        ambition_count=ambition_count,
    )

    # --- 10d. Fame at first making (#2878, generalizes #2243) ---
    # First making = the ITEM_CREATE path (item_instance None, row is the new
    # instance). Attach/enhancement kinds don't re-fame the original maker.
    if attached and tier is not None and item_instance is None and isinstance(row, ItemInstance):
        from world.items.crafting.reward import award_crafting_fame  # noqa: PLC0415

        award_crafting_fame(
            crafter_persona=row.crafter_persona_display,
            designer_persona=row.designer_persona_display,
            tier=tier,
            accents=accents,
            item_label=str(row.template),
            item_instance=row,
        )

    return CraftRunResult(
        attached=attached,
        outcome=check_result.outcome,
        row=row,
        quality_tier=tier,
        consumed=consumed,
        consequence_label=consequence_label,
        crafted_recipe=crafted_recipe,
        accents=accents,
        styles=styles,
    )
