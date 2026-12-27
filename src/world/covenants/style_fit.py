"""Whether a character is fighting their combat style's way, roll by roll (#4884).

A ``CombatStyle`` adds its own skill to the Strike, to a technique's hit roll and to the
defense roll, but only while the character fights the way it teaches. The bonus lapses:

- on an attack roll (a Strike or a technique), when the weapon used is not one of the
  style's weapon kinds, or a held vow is not on the style's list. A technique cast with no
  weapon in hand has no weapon to test; only the vow test applies;
- on a defense roll, when any worn armor piece's kind is not one of the style's armor
  kinds, or a held vow is not on the list.

Bare hands are the Unarmed weapon kind. A "held vow" is every engaged PRIMARY covenant
role (``engaged_primary_roles_any_style``); a sub-role counts as listed when it or its
anchor vow is. Holding no vow never lapses, and neither does any vow under a style marked
as working with every vow (#5961). A lapse drops the style skill only: the hit stat and
the defense type still apply, and the style's armor share is unchanged (owner rulings,
2026-11-01). A character with no style, or a style with no skill, has no style term at all.

A held vow the style does not list also gives her nothing (owner ruling, 2026-12-27, #5967):
``vow_allows_style`` is the test, and the ``covenant_roles`` handler's working views leave such
a vow out, so every reader of what a vow gives agrees. Armor the style does not list takes
away only the vow's defense (``armor_fits_style``).

``StyleFit`` is what a roll needs: the term to add (or none), the style's hit stat, and,
when lapsed, the reason as the roll's breakdown says it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db.models import Q

from world.covenants.constants import STYLE_LAPSE_GEAR_WORDS, StyleLapse
from world.items.constants import ARMOR_ARCHETYPES, WEAPON_ARCHETYPES, GearArchetype

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from typeclasses.characters import Character
    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm
    from world.covenants.models import CombatStyle, CovenantRole

#: The style skill counts once, like a weapon skill.
STYLE_SKILL_WEIGHT = Decimal(1)


@dataclass(frozen=True)
class StyleFit:
    """A character's combat style on one roll (#4884).

    ``style`` is None when the character has no style. ``lapse`` is None while the style
    fits; set, the style skill does not count and ``lapse_note`` says why ("two-handed
    weapons are not this style's").
    """

    style: CombatStyle | None
    lapse: StyleLapse | None = None
    lapse_note: str = ""

    @property
    def has_skill_term(self) -> bool:
        """Whether the style has an active skill a roll could add (fitting or not)."""
        return (
            self.style is not None and self.style.skill is not None and self.style.skill.is_active
        )

    @property
    def counts(self) -> bool:
        """Whether the style skill counts on this roll."""
        return self.has_skill_term and self.lapse is None

    @property
    def hit_stat_name(self) -> str | None:
        """The stat a Strike hits with under this style (lapsed or not), or None."""
        if self.style is None or self.style.hit_stat is None:
            return None
        return self.style.hit_stat.name

    def extra_traits(
        self, check_type: CheckType | None = None, counted: Sequence[ExtraTraitTerm] = ()
    ) -> list[ExtraTraitTerm]:
        """The style skill as a roll term while it counts, else an empty list.

        Never a second time: when the roll already counts the style skill's trait, through
        ``check_type``'s own trait rows or one of the ``counted`` terms (a Path, Gift or
        technique skill that is also a style's skill), the style adds nothing more.
        """
        if not self.counts:
            return []
        from world.checks.types import ExtraTraitTerm  # noqa: PLC0415

        trait = self.style.skill
        if any(term.trait.pk == trait.pk for term in counted):
            return []
        if check_type is not None and check_type.traits.filter(trait_id=trait.pk).exists():
            return []
        return [ExtraTraitTerm(trait=trait, weight=STYLE_SKILL_WEIGHT)]


def _style_of(character: Character) -> CombatStyle | None:
    sheet = character.character_sheet if hasattr(character, "character_sheet") else None
    return sheet.combat_style if sheet is not None else None


def _held_vows(character: Character) -> list[CovenantRole]:
    if not hasattr(character, "covenant_roles"):
        return []
    return list(character.covenant_roles.engaged_primary_roles_any_style())


def _lists(listed: Collection[int], role: CovenantRole) -> bool:
    return role.pk in listed or role.parent_role_id in listed


def styles_listing_vow(role: CovenantRole) -> set[int]:
    """The pk of every style that lists ``role``'s vow, in one query (#4932).

    The batched form of ``style_lists_vow``: a style lists a sub-role when it lists the
    sub-role or its anchor. The vow page reads it for every style at once.
    """
    from world.covenants.models import CombatStyle  # noqa: PLC0415

    vow_ids = {role.pk} if role.parent_role_id is None else {role.pk, role.parent_role_id}
    return set(
        CombatStyle.objects.filter(Q(works_with_all_vows=True) | Q(compatible_roles__in=vow_ids))
        .values_list("pk", flat=True)
        .distinct()
    )


def vow_allows_style(style: CombatStyle | None, role: CovenantRole) -> bool:
    """Whether ``role``'s vow gives anything to a character who fights in ``style`` (#5967).

    A character with no style has none for the vow to refuse, so her vow works.
    """
    if style is None or style.works_with_all_vows:
        return True
    return _lists(style.cached_vow_ids, role)


def style_vow_ids(style: CombatStyle) -> set[int]:
    """The pk of every vow ``style`` works with, in one query (#4932).

    Read once, then ask ``lists_vow`` for each held vow, so a page checking one style
    against several vows costs one query.
    """
    if style.works_with_all_vows:
        from world.covenants.models import CovenantRole  # noqa: PLC0415

        return set(CovenantRole.objects.values_list("pk", flat=True))
    return set(style.compatible_roles.values_list("pk", flat=True))


def lists_vow(listed: set[int], role: CovenantRole) -> bool:
    """Whether ``listed`` (a style's vow pks) covers ``role``; a sub-role counts by its anchor."""
    return _lists(listed, role)


def style_lists_vow(style: CombatStyle, role: CovenantRole) -> bool:
    """Whether ``style`` lists ``role``'s vow; a sub-role counts by its anchor (#4921).

    The Sphinx's style line and the kit view read it; the roll's lapse test is the same
    rule.
    """
    return style.pk in styles_listing_vow(role)


def _unlisted_vow(style: CombatStyle, character: Character) -> CovenantRole | None:
    """The first held vow the style does not list (a sub-role counts by its anchor)."""
    if style.works_with_all_vows:
        return None
    for role in _held_vows(character):
        if not vow_allows_style(style, role):
            return role
    return None


#: The kinds a combat style can list: weapons and armor. Every other kind always fits.
COMBAT_GEAR_ARCHETYPES = WEAPON_ARCHETYPES | ARMOR_ARCHETYPES


@dataclass(frozen=True)
class StyleGearReach:
    """Which gear kinds work with a character's vows, through their combat style (#4975).

    A weapon or armor kind is compatible with a vow when the character's style lists the
    kind (``CombatStyleGear``) and lists the vow (``compatible_roles``; a sub-role counts by
    its anchor). Clothing, jewelry and other kinds fit every style and every vow (owner
    ruling, 2026-11-02). With no style no weapon or armor kind is compatible.

    Built once per call site by ``style_gear_reach`` (two queries when the character has a
    style, none otherwise), then asked per piece, so a walk over worn items never queries
    per piece.
    """

    kinds: frozenset[str] = frozenset()
    vow_ids: frozenset[int] = frozenset()

    def allows(self, role: CovenantRole, archetype: str) -> bool:
        """Whether ``role``'s bonuses add to gear of this kind."""
        if archetype not in COMBAT_GEAR_ARCHETYPES:
            return True
        return archetype in self.kinds and lists_vow(set(self.vow_ids), role)


def style_gear_reach(character: Character) -> StyleGearReach:
    """The weapon and armor kinds and vows of ``character``'s combat style (#4975)."""
    style = _style_of(character)
    if style is None:
        return StyleGearReach()
    return StyleGearReach(
        kinds=frozenset(style.gear.values_list("gear_archetype", flat=True)),
        vow_ids=frozenset(style_vow_ids(style)),
    )


def armor_fits_style(character: Character) -> bool:
    """Whether her style lists every kind of armor she wears, so her vow's defense counts (#5967).

    The armor test her style skill meets on a defense roll. True with no armor on, and for a
    character with no style.
    """
    style = _style_of(character)
    if style is None or not hasattr(character, "equipped_items"):
        return True
    worn = worn_armor_kinds(character)
    if not worn:
        return True
    return set(style.gear.values_list("gear_archetype", flat=True)).issuperset(worn)


def _gear_note(archetype: str) -> str:
    words = STYLE_LAPSE_GEAR_WORDS.get(archetype)
    if words is None:
        words = f"{GearArchetype(archetype).label.lower()} is"
    return f"{words} not this style's"


def _fit(
    character: Character,
    gear_test: frozenset[str],
    kinds_used: list[str],
    lapse_kind: StyleLapse,
) -> StyleFit:
    """The style fit when ``kinds_used`` must all be in the style's ``gear_test`` kinds."""
    style = _style_of(character)
    if style is None or style.skill is None or not style.skill.is_active:
        return StyleFit(style=style)
    listed = (
        {kind for kind in style.gear.values_list("gear_archetype", flat=True) if kind in gear_test}
        if kinds_used
        else set()
    )
    for kind in kinds_used:
        if kind not in listed:
            return StyleFit(style=style, lapse=lapse_kind, lapse_note=_gear_note(kind))
    vow = _unlisted_vow(style, character)
    if vow is not None:
        return StyleFit(
            style=style, lapse=StyleLapse.VOW, lapse_note=f"{vow.name} is not this style's vow"
        )
    return StyleFit(style=style)


def style_fit_for_attack(character: Character, weapon_archetype: str | None) -> StyleFit:
    """The style fit for an attack made with ``weapon_archetype``.

    A Strike always names its kind (bare hands are ``UNARMED``). ``None`` is a technique
    cast with no weapon in hand: there is no weapon to test, so only the vow test applies
    and a caster keeps the style skill on every spell.
    """
    kinds = [weapon_archetype] if weapon_archetype is not None else []
    return _fit(character, WEAPON_ARCHETYPES, kinds, StyleLapse.WEAPON)


def worn_armor_kinds(character: Character) -> list[str]:
    """The gear kind of each armor piece ``character`` wears, in equipped order, once each."""
    kinds: list[str] = []
    for equipped in character.equipped_items:
        kind = equipped.item_instance.template.gear_archetype
        if kind in ARMOR_ARCHETYPES and kind not in kinds:
            kinds.append(kind)
    return kinds


def style_fit_for_defense(character: Character) -> StyleFit:
    """The style fit for a defense roll in what ``character`` wears now."""
    if not hasattr(character, "equipped_items"):
        return _fit(character, ARMOR_ARCHETYPES, [], StyleLapse.ARMOR)
    return _fit(character, ARMOR_ARCHETYPES, worn_armor_kinds(character), StyleLapse.ARMOR)
