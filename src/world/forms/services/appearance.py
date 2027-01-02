"""The one appearance resolver (#5403): what a character looks like to a viewer.

Every reader of a body or a face reads it here. A face is composed in layers:

- **A kit disguise** (``CharacterFormState.active_fake_overlay``) lays over the persona being
  worn, and over no other face. It writes nothing of its own: a kit is worn as a persona
  (``CharacterForm.persona``) and what it shows is that persona's box. It brings only its
  concealment level, and the trait values of a disguise form staff filled in.
- **The persona.** The PRIMARY face reads the character sheet and the body. Any other face
  reads its own ``DetailsBox`` and ``PersonaTraitDescriptor`` rows, and an unfilled line is
  unknown: nothing is copied from the sheet.
- **The body** (the active form laid over the true form, plus temporary changes). A feature
  (``TraitType.FEATURE``) is a physical part, so it shows on every face unless hidden. A
  changed value (shapeshift or temporary change) shows wherever the face claims nothing.

A trait is hidden by a ``HiddenFeature`` row or by clothing over its ``body_region``. A
feature the shown species is not offered in character creation is an oddity.

The real values are read only when the viewer's ``AppearanceReveal`` asks for them.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from django.utils import timezone
from django.utils.functional import cached_property

from evennia_extensions.cached_property import fill_cold_lists
from world.forms.constants import BOX_TRAIT_LABELS, DEFAULT_PRONOUNS, UNKNOWN_VALUE, BoxField
from world.forms.models import (
    CharacterForm,
    CharacterFormValue,
    ConcealmentLevel,
    DetailsBox,
    FormTrait,
    FormTraitOption,
    FormType,
    HeightBand,
    HiddenFeature,
    PersonaTraitDescriptor,
    SpeciesFormTrait,
    TraitType,
)
from world.forms.services.coloring import load_natural_colors, value_look
from world.forms.types import (
    NOTHING_REVEALED,
    Appearance,
    AppearanceReveal,
    BoxLine,
    FaceClaims,
    FaceKind,
    FaceMarkings,
    FaceReading,
    OddityLine,
    PresentedTrait,
    ShownPronouns,
    ValueLook,
    described_value,
    trait_detail_key,
)
from world.scenes.constants import PersonaType
from world.species.layers import species_layers
from world.species.models import Species

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet, Gender
    from world.character_sheets.types import PronounsData
    from world.conditions.models import ConditionInstance
    from world.magic.models import MagicalAlterationTemplate
    from world.magic.services.sight_reading import _Mark
    from world.scenes.models import Persona


@dataclass(frozen=True)
class BodyValue:
    """One trait of the body as it is now. ``changed`` means it differs from the true form.

    ``label`` is what the value reads as with no words of the player's in it. ``look``
    (#5611) adds the reading that carries the player's own words for a color, and the
    natural colors the sheet draws; a value with neither has the label for both.
    """

    trait: FormTrait
    option: FormTraitOption
    label: str
    changed: bool
    look: ValueLook | None = None

    @property
    def described(self) -> str:
        """The label with the player's own words for a color in it, when there are any."""
        return self.look.described if self.look is not None else self.label


@dataclass(frozen=True)
class _Shown:
    """One trait as a face fills it: a value, the player's words, or both."""

    trait: FormTrait
    value: str
    words: str
    look: ValueLook | None = None

    def presented(self) -> PresentedTrait:
        return PresentedTrait(
            trait_name=self.trait.name,
            trait_display=self.trait.display_name,
            normalized=self.value,
            descriptor=self.words,
            display=described_value(self.value, self.words) if self.value else self.words,
            plain=self.look.plain if self.look is not None else self.value,
            pattern=self.look.pattern if self.look is not None else "",
            colors=self.look.colors if self.look is not None else (),
            eye=self.look.eye if self.look is not None else False,
        )


@dataclass(frozen=True)
class _Face:
    """The layers one face is composed from."""

    primary: bool
    overlay: CharacterForm | None
    concealment: str
    persona_box: DetailsBox | None
    rows: dict[int, PersonaTraitDescriptor]
    kit: dict[int, BodyValue]
    hidden: frozenset[int]

    @property
    def full(self) -> bool:
        """The strongest concealment: nothing of the face or the body is filled in."""
        return self.overlay is not None and self.concealment == ConcealmentLevel.FULL


def walk_species_chain(species: Species) -> list[Species]:
    """Return [species, parent, grandparent, ...] walking the parent chain.

    Mirrors ``world.species.services._species_and_ancestors``; duplicated
    locally to avoid a cross-app services import.
    """
    chain, node = [], species
    while node is not None:
        chain.append(node)
        node = node.parent
    return chain


def get_height_band(height_inches: int, gender: Gender | None = None) -> HeightBand | None:
    """
    Get the HeightBand for a given height in inches, as the bands run for ``gender``.

    Returns None if no band matches the height.
    """
    # The authored bands, kept whole in the identity map: a repeat read costs nothing.
    bands = sorted(HeightBand.objects.cached_all(), key=lambda band: band.pk)
    for band in bands:
        shortest, tallest = band.inches_for(gender)
        if shortest <= height_inches <= tallest:
            return band
    return None


# --- The body ---


def _form_values(form: CharacterForm | None) -> list[CharacterFormValue]:
    """The form's values in trait order, from the form's cached list (#5403)."""
    if form is None:
        return []
    return sorted(form.cached_values, key=lambda v: (v.trait.sort_order, v.pk))


def true_form(sheet: CharacterSheet) -> CharacterForm | None:
    """The character's TRUE form, from the sheet's cached forms (#5403)."""
    return next((form for form in sheet.cached_forms if form.form_type == FormType.TRUE), None)


def _looks(values: list[CharacterFormValue]) -> dict[int, ValueLook]:
    """How each value reads, by trait id (#2632, #5611).

    A blend made in play reads as its components, and a natural coloring as its colors
    and pattern (``world.forms.services.coloring.value_look``). Only a value holding its
    trait's composite option has components, each read once from the value's cached
    list. The natural colors of every value are read in one query the first time.
    """
    load_natural_colors(values)
    return {v.trait_id: value_look(v) for v in values}


def _body_value(value: CharacterFormValue, look: ValueLook, *, changed: bool) -> BodyValue:
    return BodyValue(value.trait, value.option, look.plain, changed=changed, look=look)


def body_values(sheet: CharacterSheet) -> dict[int, BodyValue]:
    """The body as it is now, by trait id.

    The active form lays over the true form, so a trait the active form says nothing about
    keeps its true value. Temporary changes lay over both.
    """
    state = sheet.form_state_or_none
    active = state.active_form if state is not None else None
    if active is not None and active.form_type == FormType.TRUE:
        true_values = _form_values(active)
        values = {v.trait_id: v for v in true_values}
    else:
        true_values = _form_values(true_form(sheet))
        values = {v.trait_id: v for v in true_values}
        if active is not None:
            values.update({v.trait_id: v for v in _form_values(active)})
    # A real-time change that has run out is skipped by its own clock, never cached.
    now = timezone.now()
    changes = [
        change for change in sheet.cached_temporary_form_changes if not change.is_lapsed_at(now)
    ]

    true_options = {v.trait_id: v.option_id for v in true_values}

    looks = _looks(list(values.values()))
    body = {
        v.trait_id: _body_value(
            v, looks[v.trait_id], changed=true_options.get(v.trait_id) != v.option_id
        )
        for v in values.values()
    }
    for change in changes:
        body[change.trait_id] = BodyValue(
            trait=change.trait,
            option=change.option,
            label=change.option.display_name,
            changed=true_options.get(change.trait_id) != change.option_id,
        )
    return body


def presented_form(character_sheet: CharacterSheet, *, pierced: bool) -> CharacterForm | None:
    """The one form whose body-bound rows (markings) a viewer sees (#1110).

    A kit overlay until it is pierced, else the true form.
    """
    state = character_sheet.form_state_or_none
    if state is not None and not pierced and state.active_fake_overlay is not None:
        return state.active_fake_overlay
    return true_form(character_sheet)


# --- The face ---


def _active_persona(sheet: CharacterSheet) -> Persona | None:
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def _box(persona: Persona) -> DetailsBox | None:
    """The face's details box, from the persona's cached box (#5403)."""
    return persona.details_box_or_none


def worn_overlay(sheet: CharacterSheet, persona: Persona | None) -> CharacterForm | None:
    """The kit disguise over ``persona``: only the face worn now has one.

    A kit laid over any face asked about would change an earlier mask's lines the moment it
    went on, and so link the two masks (#5403). The face worn now is read off the sheet's
    own columns, so this costs no query.
    """
    state = sheet.form_state_or_none
    if state is None:
        return None
    if persona is not None:
        if sheet.active_persona_id is None:
            worn = persona.persona_type == PersonaType.PRIMARY
        else:
            worn = persona.pk == sheet.active_persona_id
        if not worn:
            return None
    return state.active_fake_overlay


def _face(
    sheet: CharacterSheet,
    persona: Persona | None,
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None = None,
    *,
    under_kit: bool = True,
) -> _Face:
    """The layers ``persona``'s face is composed from. ``read_hidden`` gives the rows the
    persona's box says how it hides, from a caller that reads them once. ``under_kit`` False
    leaves a worn kit disguise off."""
    primary = persona is None or persona.persona_type == PersonaType.PRIMARY
    overlay = worn_overlay(sheet, persona) if under_kit else None
    rows: list[PersonaTraitDescriptor] = []
    if persona is not None:
        rows = list(persona.cached_trait_descriptors)
    persona_box = None if primary or persona is None else _box(persona)
    kit_values = _form_values(overlay)
    kit_looks = _looks(kit_values)
    kit = {v.trait_id: _body_value(v, kit_looks[v.trait_id], changed=True) for v in kit_values}

    persona_hidden: set[int] = set()
    if persona_box is not None and read_hidden is not None:
        persona_hidden = {row.trait_id for row in read_hidden() if row.trait_id is not None}
    elif persona_box is not None:
        persona_hidden = {
            row.trait_id for row in persona_box.cached_hidden_features if row.trait_id is not None
        }

    return _Face(
        primary=primary,
        overlay=overlay,
        concealment=overlay.concealment_level if overlay is not None else ConcealmentLevel.NONE,
        persona_box=persona_box,
        rows={row.trait_id: row for row in rows},
        kit=kit,
        # A part the disguise form fills is the form's part, so the persona's way of hiding
        # the one underneath does not hide it.
        hidden=frozenset(persona_hidden - kit.keys()),
    )


def _fill(face: _Face, trait_id: int, body: BodyValue | None) -> _Shown | None:
    """What ``face`` shows for one trait, before hiding. None is unfilled."""
    if face.full:
        return None
    if trait_id in face.kit:
        # The persona's words describe what the kit covers, so they do not follow.
        kit = face.kit[trait_id]
        return _Shown(kit.trait, kit.label, "")
    row = face.rows.get(trait_id)
    words = row.text.strip() if row is not None else ""
    concealed = face.overlay is not None and face.concealment == ConcealmentLevel.DESCRIPTOR
    if concealed:
        words = ""
    if face.primary:
        if body is None:
            return None
        # A disguise that hides descriptions hides the player's words for a color too
        # (#5611). The exact shade and the pattern are what a witness sees, so they stay.
        value = body.label if concealed else body.described
        # The words describe the true body, not a changed one.
        return _Shown(body.trait, value, "" if body.changed else words, look=body.look)
    return _fill_other(row, words, body)


def _fill_other(
    row: PersonaTraitDescriptor | None, words: str, body: BodyValue | None
) -> _Shown | None:
    """What a face that is not the primary one shows for one trait the kit leaves alone."""
    if row is not None and row.option is not None:
        return _Shown(row.trait, row.option.display_name, words)
    if body is not None and body.trait.trait_type == TraitType.FEATURE:
        return _Shown(body.trait, body.label, words)
    if row is not None and words:
        return _Shown(row.trait, "", words)
    if body is not None and body.changed:
        return _Shown(body.trait, body.label, "")
    return None


def _fill_all(face: _Face, body: dict[int, BodyValue]) -> dict[int, _Shown]:
    shown = {
        trait_id: _fill(face, trait_id, body.get(trait_id))
        for trait_id in body.keys() | face.kit.keys() | face.rows.keys()
    }
    filled = [item for item in shown.values() if item is not None]
    filled.sort(key=lambda item: (item.trait.sort_order, item.trait.pk))
    return {item.trait.pk: item for item in filled}


def _real_face(rows: Sequence[PersonaTraitDescriptor]) -> _Face:
    """The character with no mask, no kit and nothing hidden."""
    return _Face(
        primary=True,
        overlay=None,
        concealment=ConcealmentLevel.NONE,
        persona_box=None,
        rows={row.trait_id: row for row in rows},
        kit={},
        hidden=frozenset(),
    )


def _primary_rows(sheet: CharacterSheet) -> list[PersonaTraitDescriptor]:
    """The primary face's words, from its cached rows (#5403)."""
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        primary = sheet.primary_persona
    except Persona.DoesNotExist:
        return []
    return list(primary.cached_trait_descriptors)


def _covered_traits(sheet: CharacterSheet, traits: list[FormTrait]) -> set[int]:
    """The ids of ``traits`` that worn clothing covers."""
    if not any(trait.body_region for trait in traits):
        return set()
    from world.items.services.appearance import covered_regions  # noqa: PLC0415

    regions = covered_regions(sheet.character)
    return {trait.pk for trait in traits if trait.body_region in regions}


# --- Species, gender, age, height, pronouns ---


def _column_claims(sheet: CharacterSheet, height_band: HeightBand | None = None) -> FaceClaims:
    """The sheet's own species, gender, age and pronouns.

    No height band is read here: a caller that has read one passes it in.
    """
    return FaceClaims(
        species=sheet.species,
        gender=sheet.gender,
        age=sheet.apparent_age,
        height_band=height_band,
        pronouns=ShownPronouns(
            sheet.pronoun_subject, sheet.pronoun_object, sheet.pronoun_possessive
        ),
        base_species=sheet.base_species,
    )


def _height_inches(
    sheet: CharacterSheet, body: dict[int, BodyValue], skip: set[int] | frozenset[int]
) -> int | None:
    """The body's height. ``skip`` names the traits whose height does not count."""
    if sheet.true_height_inches is None:
        return None
    return sheet.true_height_inches + sum(
        value.option.height_modifier_inches or 0
        for trait_id, value in body.items()
        if trait_id not in skip
    )


def _sheet_claims(
    sheet: CharacterSheet,
    body: dict[int, BodyValue],
    skip: set[int] | frozenset[int],
    shown_gender: Gender | None = None,
) -> FaceClaims:
    """The sheet's own claims. ``skip`` names the traits whose height does not count.

    The height word is the one for ``shown_gender``, so that it compares with what a mask
    claims: a woman who passes for an average man is really a very short one. The sheet's
    own gender decides when none is shown.
    """
    inches = _height_inches(sheet, body, skip)
    band = get_height_band(inches, shown_gender or sheet.gender) if inches is not None else None
    return _column_claims(sheet, band)


def _tall_covered(sheet: CharacterSheet, body: dict[int, BodyValue]) -> set[int]:
    """The traits under clothing among those that add height."""
    return _covered_traits(
        sheet, [value.trait for value in body.values() if value.option.height_modifier_inches]
    )


def _unfilled_claims() -> FaceClaims:
    return FaceClaims(None, None, None, None, ShownPronouns(*DEFAULT_PRONOUNS))


def _over(claims: FaceClaims, box: DetailsBox) -> FaceClaims:
    """``claims`` with every line ``box`` fills in laid over them."""
    pronouns = box.shown_pronouns
    return FaceClaims(
        species=box.shown_species or claims.species,
        gender=box.shown_gender or claims.gender,
        age=box.shown_age if box.shown_age is not None else claims.age,
        height_band=box.shown_height_band or claims.height_band,
        pronouns=(
            ShownPronouns(pronouns.subject, pronouns.object, pronouns.possessive)
            if pronouns is not None
            else claims.pronouns
        ),
        base_species=claims.base_species if box.shown_species is None else None,
    )


def _layered(claims: FaceClaims, box: DetailsBox | None) -> FaceClaims:
    """``claims`` with the persona's box laid over them."""
    return claims if box is None else _over(claims, box)


def _unseen_height(sheet: CharacterSheet, face: _Face, body: dict[int, BodyValue]) -> set[int]:
    """A part that is hidden, covered or replaced by the kit adds no visible height."""
    return face.hidden | face.kit.keys() | _tall_covered(sheet, body)


def _claims(sheet: CharacterSheet, face: _Face, body: dict[int, BodyValue]) -> FaceClaims:
    if face.full:
        return _unfilled_claims()
    claims = _unfilled_claims()
    if face.primary:
        claims = _sheet_claims(sheet, body, _unseen_height(sheet, face, body))
    return _layered(claims, face.persona_box)


def _field_texts(claims: FaceClaims) -> dict[str, str]:
    return {
        BoxField.SPECIES: claims.species_name,
        BoxField.GENDER: claims.gender.display_name if claims.gender is not None else "",
        BoxField.AGE: str(claims.age) if claims.age is not None else "",
        BoxField.HEIGHT: (
            claims.height_band.display_name if claims.height_band is not None else ""
        ),
    }


def _species_parts(claims: FaceClaims, traits: list[FormTrait]) -> dict[int, int]:
    """For each of ``traits`` the claimed species has: how many ways it can look.

    A species has a part when character creation offers it to the species or an ancestor
    (#5403, call 78). A vampire has the parts of the species it was before too (#5612).
    A trait missing from the result is one the species lacks.
    """
    if claims.species is None or not traits:
        return {}
    wanted = {trait.pk: trait for trait in traits}
    # The authored catalogs, kept whole in the identity map: a repeat read costs nothing.
    chain = {s.pk for s in species_layers(claims.species, claims.base_species)}
    allowed: dict[int, set[int]] = {}
    for link in SpeciesFormTrait.objects.cached_all():
        if link.species_id in chain and link.trait_id in wanted and link.is_available_in_cg:
            allowed.setdefault(link.trait_id, set()).update(
                option.pk for option in link.cached_allowed_options
            )
    # No restriction means every option; only a feature's count is ever read.
    open_ids = {
        trait_id
        for trait_id, options in allowed.items()
        if not options and wanted[trait_id].trait_type == TraitType.FEATURE
    }
    if open_ids:
        for option in FormTraitOption.objects.cached_all():
            if option.trait_id in open_ids:
                allowed[option.trait_id].add(option.pk)
    return {
        trait_id: len(options - {wanted[trait_id].unnatural_option_id})
        for trait_id, options in allowed.items()
    }


def _oddity_text(trait: FormTrait, display: str) -> str:
    if not display:
        return ""
    return trait.oddity_line or f"{trait.display_name}: {display}"


# --- The view ---


@dataclass(frozen=True)
class _Reading:
    """One viewer's read of a face's traits."""

    visible: dict[int, PresentedTrait]
    real: dict[int, _Shown]
    covered: set[int]
    hidden: frozenset[int]
    shows: Callable[[str], bool] | None
    through_clothing: bool

    def value(self, trait_id: int) -> str:
        """What the face visibly shows for one trait, empty when nothing."""
        shown = self.visible.get(trait_id)
        return shown.display if shown is not None else ""

    def truth(self, trait_id: int) -> str:
        """The real value this viewer's reveal gives for one trait, empty when none."""
        if self.shows is None or trait_id not in self.real:
            return ""
        if not self.shows(trait_detail_key(trait_id)):
            return ""
        # Clothing hides outright. A part the face says it hides is what a reveal finds.
        clothed = trait_id in self.covered and trait_id not in self.hidden
        if clothed and not self.through_clothing:
            return ""
        real = self.real[trait_id].presented().display
        return "" if real == self.value(trait_id) else real


def _field_lines(
    claims: FaceClaims, real: FaceClaims | None, shows: Callable[[str], bool] | None
) -> list[BoxLine]:
    """Species, Gender, Age and Height. ``real`` is None when the viewer revealed nothing."""
    real_texts = _field_texts(real) if real is not None else {}
    lines = []
    for field, text in _field_texts(claims).items():
        truth = ""
        if shows is not None and shows(field) and real_texts.get(field, text) != text:
            truth = real_texts[field]
        lines.append(BoxLine(field.value, field.label, text or UNKNOWN_VALUE, truth))
    return lines


def _box_trait_lines(
    box_traits: list[FormTrait], parts: dict[int, int], reading: _Reading
) -> list[BoxLine]:
    """Eyes, Hair and Skin.

    A line is there when there is a value, and reads unknown when the shown species has the
    part but the face gives none.
    """
    labels = dict(BOX_TRAIT_LABELS)
    lines = []
    for trait in box_traits:
        value, truth = reading.value(trait.pk), reading.truth(trait.pk)
        if trait.pk in parts:
            value = value or UNKNOWN_VALUE
        if value or truth:
            lines.append(BoxLine(trait_detail_key(trait.pk), labels[trait.name], value, truth))
    return lines


def _lacked_part_lines(trait: FormTrait, value: str, truth: str) -> list[OddityLine]:
    """The Oddities lines for a part the shown species lacks: what shows, then the real one."""
    key = trait_detail_key(trait.pk)
    text, real_text = _oddity_text(trait, value), _oddity_text(trait, truth)
    lines = []
    if text:
        lines.append(OddityLine(key, text))
    if real_text and real_text != text:
        lines.append(OddityLine(key, real_text, revealed=True))
    return lines


def _feature_lines(
    traits: list[FormTrait], parts: dict[int, int], reading: _Reading
) -> tuple[list[BoxLine], list[OddityLine]]:
    """Body features: an ordinary part is a box line, a part the species lacks is an oddity.

    An ordinary part that can only look one way in the species is left out.
    """
    box: list[BoxLine] = []
    oddities: list[OddityLine] = []
    labels = dict(BOX_TRAIT_LABELS)
    for trait in traits:
        if trait.trait_type != TraitType.FEATURE or trait.name in labels:
            continue
        value, truth = reading.value(trait.pk), reading.truth(trait.pk)
        if trait.pk not in parts:
            oddities.extend(_lacked_part_lines(trait, value, truth))
        elif parts[trait.pk] > 1 and (value or truth):
            box.append(BoxLine(trait_detail_key(trait.pk), trait.display_name, value, truth))
    return box, oddities


def _box_traits(known: list[FormTrait]) -> list[FormTrait]:
    """The Eyes, Hair and Skin traits in box order, read only when ``known`` lacks one."""
    by_name = {trait.name: trait for trait in known}
    missing = [name for name, _label in BOX_TRAIT_LABELS if name not in by_name]
    if missing:
        # The authored traits, kept whole in the identity map: a repeat read costs nothing.
        by_name.update({t.name: t for t in FormTrait.objects.cached_all() if t.name in missing})
    return [by_name[name] for name, _label in BOX_TRAIT_LABELS if name in by_name]


# --- Public reads ---


@dataclass(frozen=True)
class _Layout:
    """The traits one face is composed over, with the real ones when it is compared."""

    real: dict[int, _Shown]
    ordered: list[FormTrait]
    covered: set[int]
    box_traits: list[FormTrait]
    parts: dict[int, int]


class FaceRead:
    """One character's face as one look or glance reads it, each part read at most once.

    The caller makes one for a single render and passes it down as an argument, so what a
    look could turn up, the details box, the oddities and a sight all come from the same
    reading. It is never kept on a model, a view or the character: the next look reads
    afresh (ADR-0260).

    Args:
        sheet: the character looked at.
        persona: the face being looked at; the character's active persona when None.
    """

    def __init__(self, sheet: CharacterSheet, persona: Persona | None = None) -> None:
        self.sheet = sheet
        self.persona = persona or _active_persona(sheet)
        self._layouts: dict[bool, _Layout] = {}

    @cached_property
    def _body(self) -> dict[int, BodyValue]:
        return body_values(self.sheet)

    @cached_property
    def _layers(self) -> _Face:
        return _face(self.sheet, self.persona, lambda: self.hidden_rows)

    @cached_property
    def hidden_rows(self) -> list[HiddenFeature]:
        """Every part the face's box says how it hides: traits, scars, corruption and
        markings, read once for all of them. Read only when one of them asks."""
        if self.persona is None:
            return []
        box = _box(self.persona)
        return list(box.cached_hidden_features) if box is not None else []

    @cached_property
    def _primary_rows(self) -> list[PersonaTraitDescriptor]:
        """The primary face's words: the rows already read when this face is the primary."""
        persona = self.persona
        if persona is not None and persona.persona_type == PersonaType.PRIMARY:
            return list(self._layers.rows.values())
        return _primary_rows(self.sheet)

    @cached_property
    def _filled(self) -> dict[int, _Shown]:
        return _fill_all(self._layers, self._body)

    @cached_property
    def claims(self) -> FaceClaims:
        """The species, gender, age, height and pronouns the face presents."""
        return _claims(self.sheet, self._layers, self._body)

    @property
    def pronouns(self) -> PronounsData:
        """The pronouns the face goes by, for filling a line told about it."""
        return self.claims.pronouns.for_lines()

    @cached_property
    def _real_claims_under_clothing(self) -> FaceClaims:
        clothed = _tall_covered(self.sheet, self._body) - self._layers.hidden
        return _sheet_claims(self.sheet, self._body, clothed, self.claims.gender)

    def _layout(self, *, compared: bool) -> _Layout:
        # A layout that holds the real traits composes an uncompared read to the same lines.
        layout = self._layouts.get(True) or (None if compared else self._layouts.get(False))
        if layout is None:
            real: dict[int, _Shown] = {}
            if compared:
                real = _fill_all(_real_face(self._primary_rows), self._body)
            traits = {
                item.trait.pk: item.trait for item in (*real.values(), *self._filled.values())
            }
            ordered = sorted(traits.values(), key=lambda trait: (trait.sort_order, trait.pk))
            box_traits = _box_traits(ordered)
            layout = self._layouts[compared] = _Layout(
                real=real,
                ordered=ordered,
                covered=_covered_traits(self.sheet, ordered),
                box_traits=box_traits,
                parts=_species_parts(self.claims, [*ordered, *box_traits]),
            )
        return layout

    def _compose(
        self, shows: Callable[[str], bool] | None, *, through_clothing: bool
    ) -> Appearance:
        """The face for one reveal. ``shows`` None means the viewer revealed nothing."""
        face = self._layers
        layout = self._layout(compared=shows is not None)
        real_claimed: FaceClaims | None = None
        if shows is not None:
            real_claimed = (
                _sheet_claims(self.sheet, self._body, set(), self.claims.gender)
                if through_clothing
                else self._real_claims_under_clothing
            )
        reading = _Reading(
            visible={
                trait_id: item.presented()
                for trait_id, item in self._filled.items()
                if trait_id not in face.hidden and trait_id not in layout.covered
            },
            real=layout.real if shows is not None else {},
            covered=layout.covered,
            hidden=face.hidden,
            shows=shows,
            through_clothing=through_clothing,
        )
        extras, oddities = _feature_lines(layout.ordered, layout.parts, reading)
        return Appearance(
            box=[
                *_field_lines(self.claims, real_claimed, shows),
                *_box_trait_lines(layout.box_traits, layout.parts, reading),
                *extras,
            ],
            oddities=oddities,
            traits=list(reading.visible.values()),
            claims=self.claims,
        )

    def appearance(self, reveal: AppearanceReveal = NOTHING_REVEALED) -> Appearance:
        """What a viewer who revealed ``reveal`` reads of the face."""
        asked = reveal.everything or bool(reveal.keys)
        return self._compose(reveal.shows if asked else None, through_clothing=reveal.everything)

    @cached_property
    def scar_marks(self) -> list[_Mark]:
        """The Mage Scars and corruption marks the face bears."""
        from world.magic.services.sight_reading import read_marks  # noqa: PLC0415

        return read_marks(
            self.sheet,
            self.persona,
            read_pronouns=lambda: self.pronouns,
            active=self.conditions,
            templates=self.scar_templates,
            read_hidden=lambda: self.hidden_rows,
        )

    @cached_property
    def conditions(self) -> list[ConditionInstance]:
        """The character's active conditions, read once for the marks, the corruption looks
        and the Status line."""
        return self.sheet.character.conditions.current()

    @cached_property
    def scar_templates(self) -> dict[int, MagicalAlterationTemplate]:
        """The Mage Scar of each active condition that is one, by condition template id.

        Read once for the marks and for keeping scars off the Status line.
        """
        from world.magic.services.alterations import mage_scars_by_condition  # noqa: PLC0415

        return mage_scars_by_condition(instance.condition_id for instance in self.conditions)

    @cached_property
    def markings(self) -> FaceMarkings:
        """The markings the face puts on show, those a worn kit covers, and those the face
        says it hides. Read once for what a look could turn up and for the Markings line."""
        from world.forms.services.markings import face_markings  # noqa: PLC0415

        return face_markings(self.sheet, self.persona, read_hidden=lambda: self.hidden_rows)

    @cached_property
    def revealable_keys(self) -> frozenset[str]:
        """The detail keys a look could still turn up (``revealable_detail_keys``)."""
        from world.forms.services.markings import revealable_marking_keys  # noqa: PLC0415
        from world.magic.services.sight_reading import (  # noqa: PLC0415
            revealable_corruption_keys,
            revealable_scar_keys,
        )

        appearance = self._compose(lambda _key: True, through_clothing=False)
        return (
            revealable_scar_keys(self.sheet, marks=self.scar_marks)
            | revealable_corruption_keys(
                self.sheet,
                persona=self.persona,
                active=self.conditions,
                read_hidden=lambda: self.hidden_rows,
            )
            | revealable_marking_keys(self.sheet, persona=self.persona, markings=self.markings)
            | frozenset(
                [line.key for line in appearance.box if line.real]
                + [line.key for line in appearance.oddities if line.revealed]
            )
        )


def resolve_appearance(
    sheet: CharacterSheet,
    *,
    reveal: AppearanceReveal = NOTHING_REVEALED,
    persona: Persona | None = None,
) -> Appearance:
    """What a viewer who revealed ``reveal`` reads of this character.

    A caller that also asks what a look could turn up uses one ``FaceRead`` for both.

    Args:
        sheet: the character looked at.
        reveal: what this viewer turned up. The default is a viewer who passed nothing.
        persona: the face being looked at; the character's active persona when None.
    """
    return FaceRead(sheet, persona).appearance(reveal)


def revealable_detail_keys(
    sheet: CharacterSheet, *, persona: Persona | None = None
) -> frozenset[str]:
    """The detail keys a look could still turn up. Empty means there is nothing to reveal.

    Server side only: sending the keys to a viewer would say that something is hidden.
    A hidden Mage Scar counts, and so does a hidden marking.
    """
    return FaceRead(sheet, persona).revealable_keys


def shown_claims(sheet: CharacterSheet, *, persona: Persona | None = None) -> FaceClaims:
    """The species, gender, age, height and pronouns the face presents, without the body list."""
    persona = persona or _active_persona(sheet)
    face = _face(sheet, persona)
    body = body_values(sheet) if face.primary and not face.full else {}
    return _claims(sheet, face, body)


def real_claims(sheet: CharacterSheet) -> FaceClaims:
    """The character's own species, gender, age, height and pronouns (owner and staff)."""
    return _sheet_claims(sheet, body_values(sheet), frozenset())


def _visible(filled: dict[int, _Shown], unseen: set[int] | frozenset[int]) -> list[PresentedTrait]:
    return [item.presented() for trait_id, item in filled.items() if trait_id not in unseen]


def unknown_box_lines(reading: FaceReading) -> list[BoxLine]:
    """The box lines ``reading`` leaves unfilled: the ones look reads as unknown.

    The look box's own two line builders decide, so the character sheet and look agree.
    """
    shown = {trait.trait_name: trait for trait in reading.traits}
    box_traits = _box_traits([])
    box = _Reading(
        visible={trait.pk: shown[trait.name] for trait in box_traits if trait.name in shown},
        real={},
        covered=set(),
        hidden=frozenset(),
        shows=None,
        through_clothing=False,
    )
    lines = [
        *_field_lines(reading.claims, None, None),
        *_box_trait_lines(box_traits, _species_parts(reading.claims, box_traits), box),
    ]
    return [line for line in lines if line.value == UNKNOWN_VALUE]


def presented_traits(
    sheet: CharacterSheet, *, persona: Persona | None = None
) -> list[PresentedTrait]:
    """The form traits the face visibly shows: ``resolve_appearance(...).traits`` alone.

    It skips the box's own reads, so a list page can call it.
    """
    persona = persona or _active_persona(sheet)
    face = _face(sheet, persona)
    filled = _fill_all(face, body_values(sheet))
    covered = _covered_traits(sheet, [item.trait for item in filled.values()])
    return _visible(filled, face.hidden | covered)


def shown_reading(sheet: CharacterSheet, *, persona: Persona | None = None) -> FaceReading:
    """``shown_claims`` and ``presented_traits`` from one read of the face and body."""
    persona = persona or _active_persona(sheet)
    face = _face(sheet, persona)
    body = body_values(sheet)
    filled = _fill_all(face, body)
    covered = _covered_traits(sheet, [item.trait for item in filled.values()])
    return FaceReading(_claims(sheet, face, body), _visible(filled, face.hidden | covered))


def _true_body(sheet: CharacterSheet) -> dict[int, BodyValue]:
    """The body's own values: no shapeshift and no temporary change."""
    values = _form_values(true_form(sheet))
    looks = _looks(values)
    return {v.trait_id: _body_value(v, looks[v.trait_id], changed=False) for v in values}


def page_reading(sheet: CharacterSheet, persona: Persona | None) -> FaceReading:
    """What the roster page of ``persona`` shows anyone but the owner and staff (#5403).

    Nothing of the body as it is now is read: no kit, no shapeshift or temporary change and
    no clothing. A trait with a spot on the body is left out, since only what is worn now
    says whether it shows.
    """
    face = _face(sheet, persona, under_kit=False)
    body = _true_body(sheet)
    filled = _fill_all(face, body)
    spotted = {item.trait.pk for item in filled.values() if item.trait.body_region}
    claims = _unfilled_claims()
    if face.primary:
        claims = _sheet_claims(sheet, body, face.hidden | spotted)
    return FaceReading(_layered(claims, face.persona_box), _visible(filled, face.hidden | spotted))


def _real_filled(
    sheet: CharacterSheet, body: dict[int, BodyValue], *, through_clothing: bool
) -> tuple[dict[int, _Shown], set[int]]:
    """The real body as filled traits, and the ids clothing keeps from this viewer."""
    filled = _fill_all(_real_face(_primary_rows(sheet)), body)
    if through_clothing:
        return filled, set()
    return filled, _covered_traits(sheet, [item.trait for item in filled.values()])


def real_traits(sheet: CharacterSheet, *, through_clothing: bool = True) -> list[PresentedTrait]:
    """The body as it is now with the real face's words.

    The owner and staff read it ``through_clothing``. A viewer who only knows who is under a
    mask does not: clothing still covers.
    """
    filled, covered = _real_filled(sheet, body_values(sheet), through_clothing=through_clothing)
    return _visible(filled, covered)


def real_reading(sheet: CharacterSheet, *, through_clothing: bool = True) -> FaceReading:
    """``real_claims`` and ``real_traits`` from one read of the body."""
    body = body_values(sheet)
    filled, covered = _real_filled(sheet, body, through_clothing=through_clothing)
    return FaceReading(_sheet_claims(sheet, body, covered), _visible(filled, covered))


def apparent_height_inches(sheet: CharacterSheet) -> int | None:
    """The body's height as it shows under the face worn now.

    A hidden, covered or kit-replaced part adds nothing. None when the sheet has no height
    or the strongest concealment is worn. A face's claimed height band is on
    ``shown_claims``, not here.
    """
    face = _face(sheet, _active_persona(sheet))
    if face.full:
        return None
    body = body_values(sheet)
    return _height_inches(sheet, body, _unseen_height(sheet, face, body))


def face_kinds(personas: Sequence[Persona]) -> dict[int, FaceKind]:
    """The species and gender each face presents, by persona id.

    One box query for the whole set, so a page of masks costs no query per face.
    """
    overlays = {p.pk: worn_overlay(p.character_sheet, p) for p in personas}
    masks = [p for p in personas if p.persona_type != PersonaType.PRIMARY]
    # Each mask's own cached box (#5403): the masks whose box nobody has read yet are read in
    # one query and keep it, so a page reads each box once, ever.
    fill_cold_lists(
        masks,
        "cached_details_box",
        lambda pks: (
            (box.persona_id, box)
            for box in DetailsBox.objects.filter(persona_id__in=pks).select_related(
                "shown_species", "shown_gender", "shown_pronouns", "shown_height_band"
            )
        ),
    )
    persona_boxes = {p.pk: _box(p) for p in masks}

    kinds = {}
    for persona in personas:
        overlay = overlays[persona.pk]
        claims = _unfilled_claims()
        if overlay is None or overlay.concealment_level != ConcealmentLevel.FULL:
            if persona.persona_type == PersonaType.PRIMARY:
                sheet = persona.character_sheet
                claims = replace(claims, species=sheet.species, gender=sheet.gender)
            claims = _layered(claims, persona_boxes.get(persona.pk))
        kinds[persona.pk] = FaceKind(claims.species, claims.gender)
    return kinds


def shown_species(sheet: CharacterSheet) -> Species | None:
    """The species the face worn now presents, None when unfilled."""
    persona = _active_persona(sheet)
    if persona is None:
        return shown_claims(sheet).species
    return face_kinds([persona])[persona.pk].species
