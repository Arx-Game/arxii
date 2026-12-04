"""What a persona or a kit disguise shows: the editor's one read and one write (#5403).

A non-primary persona and a worn kit disguise each hold a ``DetailsBox``. Eyes, Hair and Skin
are ``PersonaTraitDescriptor`` rows for a persona and ``CharacterFormValue`` rows for a kit.
A part or a scar is hidden by a ``HiddenFeature`` row that says how.

Everything is scoped to one character sheet: a persona must be that character's, a kit must be
the one that character wears, and a hidden marking or scar must be on that character.

A write changes only what the caller sends. A row whose words the caller does not send is
kept; a "how hidden" sent blank is the player taking those words back.

``edit_details`` never drops a look roll, so editing a worn kit gives no viewer a new one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from django.db import transaction

from world.forms.constants import BOX_TRAIT_LABELS
from world.forms.models import (
    CharacterForm,
    CharacterFormValue,
    DetailsBox,
    FormMarking,
    FormTrait,
    FormTraitOption,
    FormType,
    HeightBand,
    HiddenFeature,
    PersonaTraitDescriptor,
    SpeciesFormTrait,
    TraitType,
)
from world.forms.services.appearance import body_values, walk_species_chain
from world.forms.types import (
    DetailsChoice,
    DetailsEditorState,
    DetailsFeatureRow,
    DetailsScarRow,
    DetailsTraitRow,
    HiddenEdit,
    TraitEdit,
)
from world.scenes.constants import PersonaType
from world.species.models import Species

if TYPE_CHECKING:
    from django.db.models import Model, QuerySet

    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona

#: Claim names a caller sends, with the DetailsBox column and the catalog each one points at.
_CLAIM_ROWS = {
    "species_id": ("shown_species", Species),
    "gender_id": ("shown_gender", None),
    "pronouns_id": ("shown_pronouns", None),
    "height_band_id": ("shown_height_band", HeightBand),
}
AGE_CLAIM = "age"
CLAIM_NAMES = (*_CLAIM_ROWS, AGE_CLAIM)
MAX_AGE = 32767


class DetailsEditError(ValueError):
    """A refused read or write of a persona's or kit's details."""

    user_message = "That could not be saved."


class PersonaNotOwn(DetailsEditError):
    user_message = "That is not one of your identities."


class PrimaryHasNoBox(DetailsEditError):
    user_message = "A primary persona has no details box."


class NoKitDisguiseWorn(DetailsEditError):
    user_message = "No kit disguise is worn."


class NotOnThisCharacter(DetailsEditError):
    user_message = "That is not on this character."


class HiddenFeatureTargets(DetailsEditError):
    user_message = "A hidden feature names one thing."


class UnknownDetail(DetailsEditError):
    user_message = "That choice is not on the list."


class OptionOfAnotherTrait(DetailsEditError):
    user_message = "This option belongs to another trait."


class DetailTextTooLong(DetailsEditError):
    user_message = "That text is too long."


class KitTakesNoDescription(DetailsEditError):
    user_message = "A kit disguise takes no description."


# --- Whose box ---


def editable_persona(sheet: CharacterSheet, persona_id: int) -> Persona:
    """This character's own persona that has a details box.

    Raises:
        PersonaNotOwn: another character's persona, a system one, or none at all.
        PrimaryHasNoBox: the primary persona, which reads the character sheet.
    """
    from world.scenes.models import Persona  # noqa: PLC0415

    persona = Persona.objects.filter(
        pk=persona_id, character_sheet_id=sheet.pk, is_system=False
    ).first()
    if persona is None:
        raise PersonaNotOwn
    if persona.persona_type == PersonaType.PRIMARY:
        raise PrimaryHasNoBox
    return persona


def worn_kit_disguise(sheet: CharacterSheet) -> CharacterForm | None:
    """The kit disguise this character wears now, or None.

    A kit lays on the character's own player-made disguise form. A disguise applied any
    other way is not the player's to edit.
    """
    state = sheet.form_state_or_none
    overlay = state.active_fake_overlay if state is not None else None
    if overlay is None or overlay.character_id != sheet.pk:
        return None
    if overlay.form_type != FormType.DISGUISE or not overlay.is_player_created:
        return None
    return overlay


def _required_kit(sheet: CharacterSheet) -> CharacterForm:
    kit = worn_kit_disguise(sheet)
    if kit is None:
        raise NoKitDisguiseWorn
    return kit


def _scar_instances(sheet: CharacterSheet) -> QuerySet:
    """This character's Mage Scars that mark the body: the ones that can be hidden."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.constants import AlterationKind  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        target_id=sheet.pk,
        resolved_at__isnull=True,
        condition__magical_alteration__kind=AlterationKind.MAGE_SCAR,
        condition__magical_alteration__marks_body=True,
    ).select_related("condition__magical_alteration")


# --- The write ---


def _catalog_row(model: type[Model], pk: int | None) -> Model | None:
    if pk is None:
        return None
    row = model.objects.filter(pk=pk).first()
    if row is None:
        raise UnknownDetail
    return row


def _claim_values(claims: Mapping[str, int | None]) -> dict[str, object]:
    """The DetailsBox columns the sent claims set. A claim not sent is not in the result."""
    from world.character_sheets.models import Gender, Pronouns  # noqa: PLC0415

    catalogs = {"gender_id": Gender, "pronouns_id": Pronouns}
    values: dict[str, object] = {}
    for name, value in claims.items():
        if name == AGE_CLAIM:
            if value is not None and not 0 <= value <= MAX_AGE:
                raise UnknownDetail
            values["shown_age"] = value
            continue
        column, model = _CLAIM_ROWS[name]
        values[column] = _catalog_row(model or catalogs[name], value)
    return values


def _checked_traits(
    traits: Sequence[TraitEdit], *, kit: bool
) -> list[tuple[FormTrait, FormTraitOption | None, str]]:
    limit = PersonaTraitDescriptor._meta.get_field("text").max_length  # noqa: SLF001
    checked = []
    for edit in traits:
        trait = _catalog_row(FormTrait, edit.trait_id)
        option = _catalog_row(FormTraitOption, edit.option_id)
        if option is not None and option.trait_id != trait.pk:
            raise OptionOfAnotherTrait
        text = edit.text.strip()
        if kit and text:
            raise KitTakesNoDescription
        if len(text) > limit:
            raise DetailTextTooLong
        checked.append((trait, option, text))
    return checked


def _checked_hidden(
    sheet: CharacterSheet, hidden: Sequence[HiddenEdit]
) -> list[tuple[dict[str, int], str]]:
    """Each entry as the one target column it names, and its words."""
    limit = HiddenFeature._meta.get_field("how").max_length  # noqa: SLF001
    checked = []
    for edit in hidden:
        targets = {
            column: value
            for column, value in (
                ("trait_id", edit.trait_id),
                ("marking_id", edit.marking_id),
                ("scar_template_id", edit.scar_template_id),
            )
            if value is not None
        }
        if len(targets) != 1:
            raise HiddenFeatureTargets
        how = edit.how.strip()
        if len(how) > limit:
            raise DetailTextTooLong
        if edit.trait_id is not None:
            _catalog_row(FormTrait, edit.trait_id)
        elif edit.marking_id is not None:
            if not FormMarking.objects.filter(
                pk=edit.marking_id, form__character_id=sheet.pk
            ).exists():
                raise NotOnThisCharacter
        elif (
            not _scar_instances(sheet)
            .filter(condition__magical_alteration__pk=edit.scar_template_id)
            .exists()
        ):
            raise NotOnThisCharacter
        checked.append((targets, how))
    return checked


def _set_persona_trait(
    persona: Persona, trait: FormTrait, option: FormTraitOption | None, text: str
) -> None:
    """What the persona shows for one trait. Neither an option nor words means no row."""
    if option is None and not text:
        row = PersonaTraitDescriptor.objects.filter(persona=persona, trait=trait).first()
        if row is not None:
            row.delete()
        return
    PersonaTraitDescriptor.objects.update_or_create(
        persona=persona, trait=trait, defaults={"option": option, "text": text}
    )


def _set_kit_trait(kit: CharacterForm, trait: FormTrait, option: FormTraitOption | None) -> None:
    """What the kit shows for one trait. None leaves the line to the persona underneath."""
    row = CharacterFormValue.objects.filter(form=kit, trait=trait).first()
    if option is None:
        if row is not None:
            row.delete()
    elif row is None:
        CharacterFormValue.objects.create(form=kit, trait=trait, option=option)
    elif row.option_id != option.pk:
        row.components.all().delete()
        row.option = option
        row.save(update_fields=["option"])
    # The form keeps its values on the shared instance for the forms list.
    kit.__dict__.pop("cached_values", None)


def _set_hidden(box: DetailsBox, target: dict[str, int], how: str) -> None:
    row = HiddenFeature.objects.filter(box=box, **target).first()
    if not how:
        if row is not None:
            row.delete()
    elif row is None:
        HiddenFeature.objects.create(box=box, how=how, **target)
    elif row.how != how:
        row.how = how
        row.save(update_fields=["how"])


@transaction.atomic
def edit_details(
    sheet: CharacterSheet,
    *,
    persona_id: int | None,
    claims: Mapping[str, int | None],
    traits: Sequence[TraitEdit] = (),
    hidden: Sequence[HiddenEdit] = (),
) -> DetailsBox:
    """Save what one of this character's faces shows.

    Args:
        sheet: the character whose face it is.
        persona_id: the persona; None for the kit disguise the character wears.
        claims: any of ``CLAIM_NAMES``. A name left out is kept; None unfills the line.
        traits: the traits to set. A trait left out is kept.
        hidden: the parts, markings and scars to set. One left out is kept; blank words
            stop hiding it.

    Raises:
        DetailsEditError: nothing is written.
    """
    persona = None if persona_id is None else editable_persona(sheet, persona_id)
    kit = _required_kit(sheet) if persona is None else None
    # Everything is checked before the shared box instance is touched.
    values = _claim_values(claims)
    checked_traits = _checked_traits(traits, kit=kit is not None)
    checked_hidden = _checked_hidden(sheet, hidden)

    owner = {"persona": persona} if persona is not None else {"disguise_form": kit}
    box, _created = DetailsBox.objects.get_or_create(**owner)
    if values:
        for column, value in values.items():
            setattr(box, column, value)
        box.save(update_fields=list(values))
    for trait, option, text in checked_traits:
        if persona is not None:
            _set_persona_trait(persona, trait, option, text)
        else:
            _set_kit_trait(kit, trait, option)
    for target, how in checked_hidden:
        _set_hidden(box, target, how)
    return box


# --- The read ---


def _choices(rows: Sequence[Model], label: str) -> list[DetailsChoice]:
    return [DetailsChoice(row.pk, getattr(row, label)) for row in rows]


def _trait_rows(*, persona: Persona | None, kit: CharacterForm | None) -> list[DetailsTraitRow]:
    """Eyes, Hair and Skin, with what this face shows now."""
    by_name = {
        trait.name: trait
        for trait in FormTrait.objects.filter(name__in=[name for name, _ in BOX_TRAIT_LABELS])
    }
    options: dict[int, list[DetailsChoice]] = {}
    for option in FormTraitOption.objects.filter(trait__in=by_name.values()).order_by(
        "sort_order", "display_name"
    ):
        options.setdefault(option.trait_id, []).append(
            DetailsChoice(option.pk, option.display_name)
        )
    if persona is not None:
        shown = {
            row.trait_id: (row.option_id, row.text)
            for row in PersonaTraitDescriptor.objects.filter(persona=persona)
        }
    else:
        shown = {
            row.trait_id: (row.option_id, "") for row in CharacterFormValue.objects.filter(form=kit)
        }
    rows = []
    for name, label in BOX_TRAIT_LABELS:
        trait = by_name.get(name)
        if trait is None:
            continue
        option_id, text = shown.get(trait.pk, (None, ""))
        rows.append(DetailsTraitRow(trait.pk, label, option_id, text, options.get(trait.pk, [])))
    return rows


def _feature_rows(
    sheet: CharacterSheet, hidden: list[HiddenFeature], species: list[Species]
) -> list[DetailsFeatureRow]:
    """The body's features, each with the species that have it and how this face hides it."""
    box_names = {name for name, _ in BOX_TRAIT_LABELS}
    traits = {
        value.trait.pk: value.trait
        for value in body_values(sheet).values()
        if value.trait.trait_type == TraitType.FEATURE and value.trait.name not in box_names
    }
    how = {row.trait_id: row.how for row in hidden if row.trait_id is not None}
    for row in hidden:
        if row.trait is not None:
            traits.setdefault(row.trait_id, row.trait)
    if not traits:
        return []
    offered: dict[int, set[int]] = {}
    for trait_id, species_id in SpeciesFormTrait.objects.filter(
        trait_id__in=traits, is_available_in_cg=True
    ).values_list("trait_id", "species_id"):
        offered.setdefault(trait_id, set()).add(species_id)
    chains = {one.pk: {link.pk for link in walk_species_chain(one)} for one in species}
    return [
        DetailsFeatureRow(
            trait.pk,
            trait.display_name,
            how.get(trait.pk, ""),
            # A species has a part when character creation offers it to it or an ancestor.
            [pk for pk, chain in chains.items() if chain & offered.get(trait.pk, set())],
        )
        for trait in sorted(traits.values(), key=lambda item: (item.sort_order, item.pk))
    ]


def _scar_rows(
    sheet: CharacterSheet, hidden: list[HiddenFeature], *, kit: bool
) -> list[DetailsScarRow]:
    """The markings and Mage Scars this face can hide.

    A kit lays its own form's markings over the body's, so the body's markings are listed
    only for a persona. One that already has words is always listed.
    """
    marking_how = {row.marking_id: row.how for row in hidden if row.marking_id is not None}
    markings = {row.marking_id: row.marking for row in hidden if row.marking is not None}
    if not kit:
        for marking in FormMarking.objects.filter(
            form__character_id=sheet.pk, form__form_type=FormType.TRUE
        ):
            markings[marking.pk] = marking
    rows = [
        DetailsScarRow(marking.pk, None, marking.name, marking_how.get(marking.pk, ""))
        for marking in sorted(markings.values(), key=lambda item: item.pk)
    ]
    scar_how = {row.scar_template_id: row.how for row in hidden if row.scar_template_id is not None}
    scars = {
        instance.condition.magical_alteration.pk: instance.condition.name
        for instance in _scar_instances(sheet).order_by("pk")
    }
    for row in hidden:
        if row.scar_template is not None:
            scars.setdefault(row.scar_template_id, row.scar_template.condition_template.name)
    rows.extend(
        DetailsScarRow(None, template_id, name, scar_how.get(template_id, ""))
        for template_id, name in scars.items()
    )
    return rows


def _species_beneath(sheet: CharacterSheet) -> int | None:
    """The species the persona under a kit shows, which a blank kit line leaves standing."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    persona = active_persona_for_sheet(sheet)
    if persona.persona_type == PersonaType.PRIMARY:
        return sheet.species_id
    box = DetailsBox.objects.filter(persona=persona).first()
    return box.shown_species_id if box is not None else None


def read_details_editor(sheet: CharacterSheet, *, persona_id: int | None) -> DetailsEditorState:
    """The editor for one of this character's personas, or its worn kit when None.

    Raises:
        DetailsEditError: the same refusals as ``edit_details``.
    """
    from world.character_sheets.models import Gender, Pronouns  # noqa: PLC0415

    persona = None if persona_id is None else editable_persona(sheet, persona_id)
    kit = _required_kit(sheet) if persona is None else None
    owner = {"persona": persona} if persona is not None else {"disguise_form": kit}
    box = DetailsBox.objects.filter(**owner).first()
    hidden: list[HiddenFeature] = []
    if box is not None:
        hidden = list(
            HiddenFeature.objects.filter(box=box).select_related(
                "trait", "marking", "scar_template__condition_template"
            )
        )
    species = list(Species.objects.order_by("name"))
    state = sheet.form_state_or_none
    return DetailsEditorState(
        persona_id=persona.pk if persona is not None else None,
        kit_instance_id=state.applied_kit_instance_id if kit is not None else None,
        species_id=box.shown_species_id if box is not None else None,
        gender_id=box.shown_gender_id if box is not None else None,
        pronouns_id=box.shown_pronouns_id if box is not None else None,
        age=box.shown_age if box is not None else None,
        height_band_id=box.shown_height_band_id if box is not None else None,
        fallback_species_id=_species_beneath(sheet) if kit is not None else None,
        species=_choices(species, "name"),
        genders=_choices(list(Gender.objects.order_by("display_name")), "display_name"),
        pronouns=[
            DetailsChoice(row.pk, f"{row.subject} / {row.object} / {row.possessive}")
            for row in Pronouns.objects.order_by("display_name")
        ],
        height_bands=_choices(list(HeightBand.objects.order_by("min_inches")), "display_name"),
        traits=_trait_rows(persona=persona, kit=kit),
        features=_feature_rows(sheet, hidden, species),
        scars=_scar_rows(sheet, hidden, kit=kit is not None),
    )
