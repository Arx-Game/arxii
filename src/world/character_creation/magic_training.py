"""The Magic skills a draft trains from its Tradition's creation pool, and its style (#4921).

A combat style's own skill is a Magic skill (#4844 decision 16), so
``magic_category_skills()`` holds every style's skill. A draft trains only the chosen
style's: ``training_skills`` is the Magic set less every other style's skill. The rule
that must still see every Magic skill (CG skill points never buy one) keeps reading
``magic_category_skills()``.

A draft is also offered only the affinity skills (Reflection, Heroism, Villainy) its own
Tradition teaches, and none of them with no Tradition (#5326, ``tradition_teaching``).

The Path's skill starts at ``PATH_SKILL_START`` (#5394): "The Path skill starts at 10,
they can raise it higher if they wish" (owner, 2026-12-01). ``path_skill`` names that
skill for a draft: the magic skill of its Path
(``world.magic.services.magic_skills.path_magic_skill``). ``draft_data["magic_skills"]``
still holds only the pool points spent, so ``magic_skill_ratings`` is the one place the
start and the spend are added: finalize writes it and the waiting sheet shows it.

``reconcile_magic_training`` keeps a draft's style and allocation consistent when its
Tradition, style or Path changes: a style the Tradition does not teach is cleared, points
allocated to a skill the draft is no longer offered (another style's skill, or an affinity
skill the Tradition does not teach) are dropped, and points on the Path's skill beyond
what it can still take above its start are trimmed. ``drop_unoffered_tradition`` clears the
Tradition itself when a changed beginning does not offer it (#5773).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q

from world.character_creation.constants import PATH_SKILL_START, skill_headroom
from world.magic.services.magic_skills import magic_category_skills, path_magic_skill

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.character_creation.models import CharacterDraft
    from world.covenants.models import CombatStyle
    from world.skills.models import Skill


def training_skills(draft: CharacterDraft) -> QuerySet[Skill]:
    """The active Magic skills the draft may train.

    None of a style's skills but its own style's, and no affinity skill the draft's
    Tradition does not teach. A draft with no Tradition is offered none of the affinity
    skills (#5326).
    """
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        taught_affinity_skill_filter,
    )

    unstyled = Q(combat_style__isnull=True)
    if draft.selected_combat_style_id is not None:
        unstyled |= Q(combat_style__pk=draft.selected_combat_style_id)
    return (
        magic_category_skills()
        .filter(unstyled)
        .filter(taught_affinity_skill_filter(draft.selected_tradition_id))
    )


def path_skill(draft: CharacterDraft) -> Skill | None:
    """The magic skill of the draft's Path, or None.

    The rule lives in ``world.magic.services.magic_skills.path_magic_skill``: the active
    skill of the Path's casting style.
    """
    return path_magic_skill(draft.selected_path)


def skill_start(start: Skill | None, skill_id: int) -> int:
    """The rating a new character holds in ``skill_id`` before any training is spent.

    ``PATH_SKILL_START`` for the Path's skill and 0 for every other Magic skill.
    ``start`` is the draft's Path skill as ``path_skill(draft)`` gave it, so a caller
    that asks about many skills reads it once.
    """
    return PATH_SKILL_START if start is not None and start.pk == skill_id else 0


def training_capacity(draft: CharacterDraft, maximum: int) -> int:
    """The most pool points the Magic skills offered to the draft can take.

    Each offered skill takes ``maximum`` less the rating it starts at
    (``skill_headroom``), so the Path's skill takes ``PATH_SKILL_START`` less than the
    others.
    """
    start = path_skill(draft)
    offered = training_skills(draft).values_list("pk", flat=True)
    return sum(skill_headroom(maximum, skill_start(start, skill_id)) for skill_id in offered)


def magic_skill_ratings(draft: CharacterDraft) -> dict[int, int]:
    """Skill pk to the rating a new character starts with in each Magic skill.

    The pool points the draft spent on the skill, on top of where the skill starts. The
    Path's skill is in the result even when nothing is spent on it, so a draft with an
    empty pool finishes creation with it at exactly ``PATH_SKILL_START``. A skill at 0
    is left out, and a malformed allocation counts as nothing spent.
    """
    raw = draft.draft_data.get("magic_skills")
    ratings: dict[int, int] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(value, int) and not isinstance(value, bool) and str(key).isdecimal():
                ratings[int(key)] = value
    start = path_skill(draft)
    if start is not None:
        ratings[start.pk] = PATH_SKILL_START + max(ratings.get(start.pk, 0), 0)
    return {skill_id: rating for skill_id, rating in ratings.items() if rating > 0}


def taught_styles(draft: CharacterDraft) -> QuerySet[CombatStyle]:
    """The combat styles the draft's selected Tradition teaches, in name order."""
    from world.covenants.models import CombatStyle  # noqa: PLC0415

    if draft.selected_tradition_id is None:
        return CombatStyle.objects.none()
    return CombatStyle.objects.filter(taught_by__pk=draft.selected_tradition_id).order_by("name")


def tradition_is_offered(draft: CharacterDraft) -> bool:
    """Whether the draft's beginning offers the Tradition it holds (#5773)."""
    from world.character_creation.offers import slate_state  # noqa: PLC0415

    beginning, tradition = draft.selected_beginnings, draft.selected_tradition
    if beginning is None or tradition is None or not tradition.is_active:
        return False
    return slate_state(beginning, tradition) is not None


def drop_unoffered_tradition(draft: CharacterDraft) -> None:
    """Clear a Tradition the draft's beginning does not offer, and what hangs on it (#5773).

    Called when the starting realm, the beginning or the species changes. The card the
    Tradition carried leaves in ``reconcile_offer_picks``, which every draft save runs.
    """
    if draft.selected_tradition_id is None or tradition_is_offered(draft):
        return
    draft.selected_tradition = None
    draft.save(update_fields=["selected_tradition"])
    reconcile_magic_training(draft)


def reconcile_magic_training(draft: CharacterDraft) -> None:
    """Clear a style the Tradition does not teach; drop allocations the draft is not offered.

    A skill is dropped from the allocation when it is another style's skill or an affinity
    skill the draft's Tradition does not teach. Points on the Path's skill are trimmed to
    what it can take above ``PATH_SKILL_START``, which matters when the Path changes under
    an allocation made on another Path (#5394). Saves only what changed.
    """
    from world.skills.models import Skill, SkillPointBudget  # noqa: PLC0415

    update_fields: list[str] = []
    if (
        draft.selected_combat_style_id is not None
        and not taught_styles(draft).filter(pk=draft.selected_combat_style_id).exists()
    ):
        draft.selected_combat_style = None
        update_fields.append("selected_combat_style")

    allocation = draft.draft_data.get("magic_skills")
    if isinstance(allocation, dict) and allocation:
        not_offered = Skill.objects.filter(
            Q(combat_style__isnull=False) | Q(affinity__isnull=False)
        ).exclude(pk__in=training_skills(draft).values("pk"))
        dropped = {str(pk) for pk in not_offered.values_list("pk", flat=True)}
        kept = {key: value for key, value in allocation.items() if key not in dropped}
        start = path_skill(draft)
        if start is not None and str(start.pk) in kept:
            budget = SkillPointBudget.get_active_budget()
            room = skill_headroom(budget.max_skill_value, PATH_SKILL_START, budget.points_per_tier)
            spent = kept[str(start.pk)]
            if isinstance(spent, int) and not isinstance(spent, bool) and spent > room:
                kept[str(start.pk)] = room
        if kept != allocation:
            draft.draft_data["magic_skills"] = kept
            update_fields.append("draft_data")

    if update_fields:
        draft.save(update_fields=update_fields)
