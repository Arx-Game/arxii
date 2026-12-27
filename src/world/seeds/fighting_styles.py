"""Removing the old fighting styles once the ones the game starts with are there (#5961).

The default-rows press makes the new styles (``default_rows.fighting_style_rows``) and never
deletes, so this makes nothing. For the styles staff tick, every character and every draft on
a ticked style moves to the new style staff picked for it, with the rating they had in its
skill, and then the old style goes. It is one transaction, so a failure leaves everything as
it was.

An old style's skill goes too, unless something else still points at it, such as the history
of a rating. Then it is switched off instead, and the press says so.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Model

from core.identity_map import CacheGuard
from world.character_creation.models import CharacterDraft, DraftApplication
from world.character_creation.sheet_preview import WAITING_STATUSES
from world.character_sheets.models import CharacterSheet
from world.covenants.models import CombatStyle, CombatStyleGear
from world.mechanics.models import ModifierTarget
from world.seeds.default_rows.fighting_style_rows import FIGHTING_STYLES, FightingStyle
from world.seeds.default_rows.reader import Held
from world.skills.models import TrainingAllocation
from world.skills.services import set_skill_trait
from world.traits.handlers import reload_trait_handlers
from world.traits.models import CharacterTraitValue, Trait, TraitChangeSource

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
    #: The id of the new style most like it, or ``None`` when there is no new style yet.
    suggested: int | None


@dataclass(frozen=True)
class StyleLeft:
    """A ticked style that stayed, why the new one picked for it could not be used, and that
    one's name when there is still such a style."""

    old: str
    reason: str
    new: str = ""


@dataclass
class StylesReplaced:
    """What one press did."""

    #: The old styles that went, as they were.
    removed: list[CombatStyle] = field(default_factory=list)
    #: The names of the skills switched off because something still points at them.
    skills_kept: list[str] = field(default_factory=list)
    stayed: list[StyleLeft] = field(default_factory=list)
    characters_moved: int = 0
    drafts_moved: int = 0


def _listed() -> dict[int, FightingStyle]:
    """Each listed style the database holds, by its id. One staff renamed is still the listed
    one (``DefaultRowRecord``)."""
    held = Held()
    found = ((held.find(CombatStyle, style.lookup), style) for style in FIGHTING_STYLES)
    return {pk: style for pk, style in found if pk is not None}


def new_styles() -> list[CombatStyle]:
    """The listed styles the database holds, under the names they have now."""
    return list(CombatStyle.objects.filter(pk__in=_listed()).order_by("name"))


def _closest(
    style: CombatStyle, kinds: Collection[str], choices: Mapping[int, FightingStyle]
) -> int | None:
    """The listed style with the same defense and the most gear kinds in common."""

    def likeness(pk: int) -> tuple[bool, int, int]:
        listed = choices[pk]
        shared = set(listed.gear) & set(kinds)
        return listed.defense == style.defense_style, len(shared), -len(listed.gear)

    return max(choices, key=likeness, default=None)


def _count_by_style(model: type[Model], column: str) -> dict[int, int]:
    counts: dict[int, int] = {}
    for pk in model.objects.exclude(**{column: None}).values_list(column, flat=True):
        counts[pk] = counts.get(pk, 0) + 1
    return counts


def old_styles() -> list[OldStyle]:
    """Every style that is not a listed one, in name order. It writes nothing."""
    listed = _listed()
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
            suggested=_closest(
                style, [row.gear_archetype for row in gear.get(style.pk, [])], listed
            ),
        )
        for style in CombatStyle.objects.exclude(pk__in=listed).order_by("name")
    ]


def applications_without_a_style() -> list[DraftApplication]:
    """Applications waiting for staff whose character has a Tradition and no style.

    Every Tradition teaches a style once the listed ones exist, so approving one of these is
    refused until its player chooses. It writes nothing.
    """
    return list(
        DraftApplication.objects.filter(
            status__in=WAITING_STATUSES,
            draft__selected_tradition__isnull=False,
            draft__selected_combat_style__isnull=True,
        )
        .select_related("draft__account")
        .order_by("submitted_at")
    )


class _Replacing:
    """One press, and the guard that puts the cached rows back if it does not commit."""

    def __init__(self, done: StylesReplaced, guard: CacheGuard) -> None:
        self.done = done
        self.guard = guard
        #: The characters whose ratings changed, whose live handlers a failure must reload.
        self.rated: set[int] = set()

    def replace(self, old: CombatStyle, new: CombatStyle) -> None:
        skill = old.skill
        for sheet in CharacterSheet.objects.filter(combat_style=old):
            self.guard.keep(sheet)
            sheet.combat_style = new
            sheet.save(update_fields=["combat_style"])
            # Which of her vows work, and what they grant her, follows the style (#5967).
            sheet.character.threads.invalidate()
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
            self.rated.add(sheet.pk)
            if held is None or held.value < value.value:
                set_skill_trait(sheet, new, value.value, TraitChangeSource.STAFF_EDIT)
            value.delete()
        training = set(
            TrainingAllocation.objects.filter(skill=new).values_list("character_id", flat=True)
        )
        for plan in TrainingAllocation.objects.filter(skill=old):
            self.guard.keep(plan)
            if plan.character_id in training:
                # She trains the new skill already, and a plan left here would go on
                # spending her action points on the old one.
                plan.delete()
            else:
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


def replace_fighting_styles(moves: Mapping[int, int]) -> StylesReplaced:
    """Replace each old style in ``moves``, which gives the id of the new one for each.

    An old style already gone is passed over. One whose new style is not a listed one the
    database holds stays, and so does one whose ratings have no new skill to go to.
    ``stayed`` names both.
    """
    guard = CacheGuard()
    rated: set[int] = set()
    done = StylesReplaced()
    try:
        with transaction.atomic():
            listed = _listed()
            replacing = _Replacing(done, guard)
            rated = replacing.rated
            old = CombatStyle.objects.filter(pk__in=moves).exclude(pk__in=listed)
            for style in old.order_by("name"):
                picked = moves[style.pk]
                if picked not in listed:
                    done.stayed.append(StyleLeft(style.name, "no longer exists"))
                    continue
                new = CombatStyle.objects.get(pk=picked)
                if style.skill_id is not None and new.skill_id is None:
                    done.stayed.append(StyleLeft(style.name, "has no skill", new.name))
                    continue
                replacing.replace(style, new)
    except BaseException:
        guard.restore()
        reload_trait_handlers(rated)
        raise
    return done
