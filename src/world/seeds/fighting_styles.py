"""Replacing the placeholder fighting styles with the ones the game starts with (#5961).

The default-rows press makes the new styles (``default_rows.fighting_style_rows``) and never
deletes. This does the rest, for the styles staff tick: every character and every draft on a
ticked style moves to the new style staff picked for it, with the rating they had in its
skill, and then the old style goes. It is one transaction, so a failure leaves everything as
it was.

An old style's skill goes too, unless something else still points at it, such as the history
of a rating. Then it is switched off instead, and the press says so.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Model

from core.identity_map import CacheGuard
from world.character_creation.models import CharacterDraft
from world.character_sheets.models import CharacterSheet
from world.covenants.models import CombatStyle, CombatStyleGear
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows import DefaultRowsCreated, create_missing_default_rows
from world.seeds.default_rows.fighting_style_rows import (
    FIGHTING_STYLES,
    SMALL_WEAPON_GROUP,
    STYLE_GROUP,
    FightingStyle,
)
from world.seeds.default_rows.reader import Held
from world.skills.models import Skill, TrainingAllocation
from world.skills.services import set_skill_trait
from world.traits.models import CharacterTraitValue, Trait, TraitChangeSource

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

#: What the name of a row nobody has written yet starts with, in any case.
_UNWRITTEN = "placeholder"
#: Where a draft keeps the points it spent on each magic skill, by the skill's id.
_DRAFT_SKILLS = "magic_skills"


@dataclass(frozen=True)
class OldStyle:
    """A fighting style that is not one of the listed ones, and who uses it."""

    style: CombatStyle
    gear: tuple[str, ...]
    characters: int
    drafts: int
    #: Whether its name still says nobody has written it.
    unwritten: bool
    #: The name of the listed style most like it.
    suggested: str


@dataclass
class StylesReplaced:
    """What one press did."""

    created: DefaultRowsCreated
    #: The old styles that went, as they were.
    removed: list[CombatStyle] = field(default_factory=list)
    #: The names of the skills switched off because something still points at them.
    skills_kept: list[str] = field(default_factory=list)
    #: An old style that stayed, and the new one picked for it, which staff have deleted.
    stayed: list[tuple[str, str]] = field(default_factory=list)
    characters_moved: int = 0
    drafts_moved: int = 0


def _listed_ids() -> dict[str, int]:
    """The id of each listed style the database holds, by its listed name. One staff renamed
    is still the listed one (``DefaultRowRecord``)."""
    held = Held()
    found = {style.name: held.find(CombatStyle, style.lookup) for style in FIGHTING_STYLES}
    return {name: pk for name, pk in found.items() if pk is not None}


def _closest(style: CombatStyle, kinds: Collection[str]) -> str:
    """The listed style with the same defense and the most gear kinds in common."""

    def likeness(listed: FightingStyle) -> tuple[bool, int, int]:
        shared = set(listed.gear) & set(kinds)
        return listed.defense == style.defense_style, len(shared), -len(listed.gear)

    return max(FIGHTING_STYLES, key=likeness).name


def _count_by_style(model: type[Model], column: str) -> dict[int, int]:
    counts: dict[int, int] = {}
    for pk in model.objects.exclude(**{column: None}).values_list(column, flat=True):
        counts[pk] = counts.get(pk, 0) + 1
    return counts


def old_styles() -> list[OldStyle]:
    """Every style that is not a listed one, in name order. It writes nothing."""
    gear: dict[int, list[CombatStyleGear]] = {}
    for row in CombatStyleGear.objects.order_by("pk"):
        gear.setdefault(row.style_id, []).append(row)
    characters = _count_by_style(CharacterSheet, "combat_style_id")
    drafts = _count_by_style(CharacterDraft, "selected_combat_style_id")
    return [
        OldStyle(
            style=style,
            gear=tuple(row.get_gear_archetype_display() for row in gear.get(style.pk, [])),
            characters=characters.get(style.pk, 0),
            drafts=drafts.get(style.pk, 0),
            unwritten=style.name.lower().startswith(_UNWRITTEN),
            suggested=_closest(style, [row.gear_archetype for row in gear.get(style.pk, [])]),
        )
        for style in CombatStyle.objects.exclude(pk__in=_listed_ids().values()).order_by("name")
    ]


class _Replacing:
    """One press, and the guard that puts the cached rows back if it does not commit."""

    def __init__(self, done: StylesReplaced, guard: CacheGuard) -> None:
        self.done = done
        self.guard = guard

    def replace(self, old: CombatStyle, new: CombatStyle) -> None:
        skill = old.skill
        for sheet in CharacterSheet.objects.filter(combat_style=old):
            self.guard.keep(sheet)
            sheet.combat_style = new
            sheet.save(update_fields=["combat_style"])
            self.done.characters_moved += 1
        for draft in CharacterDraft.objects.filter(selected_combat_style=old):
            self.guard.keep(draft)
            draft.selected_combat_style = new
            if skill is not None:
                draft.draft_data = _with_points_moved(draft.draft_data, skill.pk, new.skill_id)
            draft.save(update_fields=["selected_combat_style", "draft_data"])
            self.done.drafts_moved += 1
        if skill is not None:
            self._move_ratings(skill, new.skill)
        self.guard.keep(old)
        pk = old.pk
        old.delete()
        # Django clears the key of the row it deletes, and the admin log needs it.
        old.pk = pk
        self.done.removed.append(old)
        if skill is not None:
            self._drop_skill(skill)

    def _move_ratings(self, old: Trait, new: Trait) -> None:
        """Each character's rating in ``old`` becomes theirs in ``new``, the higher of the two."""
        for value in CharacterTraitValue.objects.filter(trait=old).select_related("character"):
            sheet = value.character
            held = CharacterTraitValue.objects.filter(character=sheet, trait=new).first()
            self.guard.keep(value, held)
            if held is None or held.value < value.value:
                set_skill_trait(sheet, new, value.value, TraitChangeSource.STAFF_EDIT)
            value.delete()
        training = set(
            TrainingAllocation.objects.filter(skill=new).values_list("character_id", flat=True)
        )
        for plan in TrainingAllocation.objects.filter(skill=old):
            if plan.character_id not in training:
                self.guard.keep(plan)
                plan.skill = new
                plan.save(update_fields=["skill"])

    def _drop_skill(self, skill: Trait) -> None:
        """Delete the skill and its bonus row, or switch it off when either is still used."""
        target = ModifierTarget.get_for_trait(skill)
        self.guard.keep(skill, target)
        if _is_used(skill, besides=ModifierTarget) or (target is not None and _is_used(target)):
            skill.is_active = False
            skill.save(update_fields=["is_active"])
            self.done.skills_kept.append(skill.name)
            return
        if target is not None:
            target.delete()
        skill.delete()


def _with_points_moved(data: Mapping[str, object], old: int, new: int) -> dict[str, object]:
    """``data`` with the points a draft spent on the skill ``old`` spent on ``new``."""
    moved = dict(data)
    spent = moved.get(_DRAFT_SKILLS)
    if isinstance(spent, dict) and str(old) in spent:
        kept = dict(spent)
        kept[str(new)] = kept.pop(str(old))
        moved[_DRAFT_SKILLS] = kept
    return moved


def _is_used(row: Model, *, besides: type[Model] | None = None) -> bool:
    """Whether any row of any table points at ``row``, apart from the model ``besides``."""
    for relation in row._meta.get_fields(include_hidden=True):  # noqa: SLF001 - every pointer
        if not relation.auto_created or relation.concrete or relation.many_to_many:
            continue
        pointing = relation.related_model
        if pointing is besides or pointing._meta.proxy:  # noqa: SLF001
            continue
        if pointing._base_manager.filter(**{relation.field.name: row.pk}).exists():  # noqa: SLF001
            return True
    return False


def replace_fighting_styles(
    moves: Mapping[int, str], *, written_by: ContentContributor | None = None
) -> StylesReplaced:
    """Make the listed styles, then replace each old style in ``moves``.

    ``moves`` gives the listed name of the new style for the id of each old one. An old style
    already gone is passed over. One whose new style staff deleted stays, since the press never
    makes a listed row twice, and ``stayed`` names it.
    """
    guard = CacheGuard()
    guard.watch_created(CombatStyle, CombatStyleGear, Trait, Skill, ModifierTarget)
    try:
        with transaction.atomic():
            created = create_missing_default_rows(
                (STYLE_GROUP, SMALL_WEAPON_GROUP), written_by=written_by
            )
            done = StylesReplaced(created)
            listed = _listed_ids()
            replacing = _Replacing(done, guard)
            old = CombatStyle.objects.filter(pk__in=moves).exclude(pk__in=listed.values())
            for style in old.order_by("name"):
                target = listed.get(moves[style.pk])
                if target is None:
                    done.stayed.append((style.name, moves[style.pk]))
                else:
                    replacing.replace(style, CombatStyle.objects.get(pk=target))
    except BaseException:
        guard.restore()
        raise
    return done
