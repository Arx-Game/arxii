"""Skill terms for magical rolls (#4450), and what a magic check rolls (#5394).

A magical roll keeps its own check type and adds skills as ``ExtraTraitTerm`` rows.
Two sources feed them: staff-mapped ``MagicActivitySkill`` rows (per kind of roll) and
the technique skill (the override, else the casting style's skill, #5002). Nothing here
names a skill; unmapped configuration means no term.

The magic check of a character with a Path rolls the shared "Magic Check" check type,
the technique skill and each of the Path's stats, all as terms (``resolve_cast_check``).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.types import ExtraTraitTerm
from world.magic.constants import MagicActivity
from world.magic.models.magic_activity import MagicActivitySkill
from world.magic.seeds_cast import get_magic_check_type
from world.magic.services.casting_style import casting_style, casting_style_for_path
from world.magic.skill_choices import MAGIC_SKILL_CHOICES
from world.magic.types.magic_skills import CastCheck
from world.skills.models import Skill
from world.traits.constants import TraitType

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.classes.models import Path
    from world.magic.models import Technique
    from world.traits.models import Trait

TECHNIQUE_SKILL_WEIGHT = Decimal("1.00")
# Each of a Path's stats counts in full in a magic check (#5394).
PATH_STAT_WEIGHT = Decimal("1.00")


def magic_category_skills() -> QuerySet[Skill]:
    """The active skills whose trait is in the Magic category.

    Staff control the set by a skill's category, never by name. Called by character
    creation (the skills a Tradition's schooling stance lifts at finalize, the points a
    draft may not spend on them), the Anima Check filter, which excludes them so a
    skill is never counted twice in a magical roll (#4450, #4457), and the Required
    content dashboard. ``MAGIC_SKILL_CHOICES`` is its filter; this adds the active flag.
    It holds every combat style's own skill too: the four magic skill pickers offer
    ``MAGIC_PICKER_SKILL_CHOICES``, which leaves those out (#4547, #4921), and character
    creation trains only the chosen style's (``magic_training.training_skills``).
    """
    return Skill.objects.filter(MAGIC_SKILL_CHOICES, is_active=True)


def activity_skill_terms(activity: MagicActivity) -> tuple[ExtraTraitTerm, ...]:
    """The skill terms staff mapped to ``activity``; empty when none are mapped.

    Rows whose skill is inactive are skipped.
    """
    rows = MagicActivitySkill.objects.filter(
        activity=activity, skill__is_active=True
    ).select_related("skill")
    return tuple(ExtraTraitTerm(trait=row.skill, weight=row.weight) for row in rows)


def path_magic_skill(path: Path | None) -> Skill | None:
    """The magic skill of ``path``: the active skill of its casting style, or None (#5394).

    The one home for "the magic skill of a Path" (``Path.style.skill``, ADR-5002). None
    when there is no Path, the Path has no style, the style names no skill or the skill is
    inactive. The Path card, the creation training pool (which starts this skill at 10)
    and the sheet's magic check line all read it here.

    This is the Path's own skill and takes no technique. What one technique adds to its
    magic check can differ, because the technique's own skill and its Gift's own style
    come first (:func:`technique_skill_term_for_path`).
    """
    if path is None or path.style_id is None:
        return None
    skill = path.style.skill
    return skill if skill is not None and skill.is_active else None


def _skill_for_path(technique: Technique, path: Path | None) -> Skill | None:
    """The skill a technique adds for a caster whose current Path is ``path``.

    The technique's own skill wins. Otherwise the skill of the style the cast is worked
    in (``casting_style_for_path``: the Gift's own style, else the Path's), so a cast's
    skill and its manner follow one rule (#5002, ADR-5002).

    An override wins even when its skill is inactive: the technique then adds no term and
    does NOT fall back to the style's skill. Staff deactivating a skill means that skill
    is off, not that the technique should borrow another (deliberate ruling, #4450).
    """
    if technique.skill is not None:
        return technique.skill
    style = casting_style_for_path(technique, path)
    return style.skill if style is not None else None


def _skill_term(skill: Skill | None) -> ExtraTraitTerm | None:
    """``skill`` as a roll term, or None when there is no skill or it is inactive."""
    if skill is None or not skill.is_active:
        return None
    return ExtraTraitTerm(trait=skill, weight=TECHNIQUE_SKILL_WEIGHT)


def technique_skill_term_for_path(technique: Technique, path: Path | None) -> ExtraTraitTerm | None:
    """The technique skill term for a caster whose current Path is ``path``.

    Same rule as :func:`technique_skill_term` with the Path already in hand, so a caller
    resolving many techniques for one caster reads the Path once.
    """
    return _skill_term(_skill_for_path(technique, path))


def technique_skill_term(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM — Evennia character
    technique: Technique,
) -> ExtraTraitTerm | None:
    """The technique skill as a roll term for ``character``, or None.

    None when no skill resolves (no override, and the style the cast is worked in has no
    skill or there is no style) or the resolved skill is inactive. The caster's current
    Path is read only when the technique has no override and its Gift sets no style.
    """
    if technique.skill is not None:
        return _skill_term(technique.skill)
    style = casting_style(character, technique)
    return _skill_term(style.skill if style is not None else None)


def technique_learning_terms(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM — Evennia character
    technique: Technique,
    check_type: CheckType,
) -> tuple[ExtraTraitTerm, ...]:
    """The skill terms a roll to learn ``technique`` adds to ``check_type`` (#2740).

    The skills staff mapped to technique learning, then the skill the technique is cast
    with (its own skill, else its casting style's, :func:`technique_skill_term`), so a
    technique is learned with the skill it is worked with. The technique skill is never
    added on top of itself: it is left out when it is already one of the mapped skills or
    one of the check type's own traits. A mapped skill the check type also weights is
    staff's own doing and still counts twice (the Required content dashboard lists those
    check types). Nothing here names a skill.
    """
    mapped = activity_skill_terms(MagicActivity.TECHNIQUE_LEARNING)
    technique_term = technique_skill_term(character, technique)
    if technique_term is None:
        return mapped
    already_counted = {term.trait.pk for term in mapped}
    already_counted.update(check_type.traits.values_list("trait_id", flat=True))  # type: ignore[attr-defined]
    if technique_term.trait.pk in already_counted:
        return mapped
    return (*mapped, technique_term)


def cast_check_type(path: Path | None, technique: Technique) -> CheckType | None:
    """The check type a magic check of ``technique`` rolls for a caster on ``path`` (#5394).

    Held in one place: a caster with a current Path rolls the shared "Magic Check" check
    type; a caster with none rolls the technique's action template check, else None. A
    caller resolving many techniques for one caster reads the Path once and passes it in.
    """
    if path is not None:
        return get_magic_check_type()
    template = technique.action_template
    return template.check_type if template is not None else None


def path_stat_terms(path: Path | None) -> tuple[ExtraTraitTerm, ...]:
    """Each stat of ``path`` as a term of a magic check, in name order (#5394).

    Empty for no Path and for a Path staff have given no stat yet: that magic check rolls
    without a stat. Reads ``Path.cached_stats``, so a Path already read costs no query.
    """
    if path is None:
        return ()
    return tuple(ExtraTraitTerm(trait=stat, weight=PATH_STAT_WEIGHT) for stat in path.cached_stats)


def resolve_cast_check_for_path(technique: Technique, path: Path | None) -> CastCheck | None:
    """What a magic check of ``technique`` rolls for a caster whose current Path is ``path``.

    Same rule as :func:`resolve_cast_check` with the Path already in hand, so a caller
    resolving many techniques for one caster reads the Path once. The terms are in a fixed
    order: the technique skill first, when one resolves, then the Path's stats by name.
    """
    check_type = cast_check_type(path, technique)
    if check_type is None:
        return None
    skill_term = technique_skill_term_for_path(technique, path)
    skill_terms = (skill_term,) if skill_term is not None else ()
    return CastCheck(check_type=check_type, extra_traits=(*skill_terms, *path_stat_terms(path)))


def resolve_cast_check(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM — Evennia character
    technique: Technique,
) -> CastCheck | None:
    """The check type and the terms a magic check of ``technique`` rolls, or None (#5394).

    A caster with a current Path rolls the shared "Magic Check" check type, the technique
    skill (the technique's own, else its casting style's) and each of the Path's stats. A
    caster with no Path rolls the technique's action template check and the technique
    skill. None when the caster has no Path and the technique has no template; callers
    that require a concrete check guard on that. The Path is read once.
    """
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    return resolve_cast_check_for_path(technique, current_path_for_character(character))


def cast_skill_term(cast_check: CastCheck) -> ExtraTraitTerm | None:
    """The technique skill term of a magic check, or None when it adds no skill (#5394).

    The skill term is the first term when there is one; a Path's stats follow it, so the
    first term of a magic check with no skill is a stat and this returns None.
    """
    if not cast_check.extra_traits:
        return None
    first = cast_check.extra_traits[0]
    return first if first.trait.trait_type == TraitType.SKILL else None


def cast_term_stat(cast_check: CastCheck | None) -> Trait | None:
    """The stat of a magic check's own roll, when the roll adds a stat as a term (#5394).

    For ``PullActionContext.stat``: the stat a pull's worth check borrows from the action.
    None when no term is a stat (a caster with no Path, or a Path with no stat yet); the
    pull then reads the stat off the check type, and only if it rolls a worth check. With
    a stat term this is ``resonance_checks.act_stat`` over the check type and the terms,
    which costs one query.
    """
    if cast_check is None:
        return None
    if not any(term.trait.trait_type == TraitType.STAT for term in cast_check.extra_traits):
        return None
    from world.magic.services.resonance_checks import act_stat  # noqa: PLC0415

    return act_stat(cast_check.check_type, cast_check.extra_traits)


def involved_trait_ids(
    check_type: CheckType, extra_traits: Sequence[ExtraTraitTerm]
) -> tuple[int, ...]:
    """Trait ids a roll involves: the check type's traits, then the terms', once each."""
    # check_type.traits is the reverse FK manager from CheckTypeTrait.
    type_ids = check_type.traits.values_list("trait_id", flat=True)  # type: ignore[attr-defined]
    return tuple(dict.fromkeys([*type_ids, *(term.trait.pk for term in extra_traits)]))


def cast_involved_trait_ids(cast_check: CastCheck | None) -> tuple[int, ...]:
    """Trait ids a cast rolls, for the thread pulls that cast can use; empty without a check.

    A TRAIT thread is in a cast's action when its trait is one of these, so the Path's
    stats, the technique skill and any trait on the check type all count. One query: call
    it once per cast.
    """
    if cast_check is None:
        return ()
    return involved_trait_ids(cast_check.check_type, cast_check.extra_traits)
