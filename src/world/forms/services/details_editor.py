"""What a persona or a kit disguise shows: the editor's one read and one write (#5403).

A non-primary persona and a worn kit disguise each hold a ``DetailsBox``. Eyes, Hair and Skin
are ``PersonaTraitDescriptor`` rows for a persona and ``CharacterFormValue`` rows for a kit.
A part or a scar is hidden by a ``HiddenFeature`` row that says how.

Everything is scoped to one character sheet: a persona must be that character's, a kit must be
the one that character wears, and a hidden marking or scar must be on that character.

A write changes only what the caller sends. An option, a description or a "how hidden" the
caller does not send is kept; one sent blank is the player taking it back.

Only what the editor can show and clear can be set: Eyes, Hair and Skin, the body's other
features, the character's markings and body-marking Mage Scars, and anything the box
already hides (a healed scar keeps its row until the player clears it). Height is any band
for staff, else a selectable band or the one the box already shows.

``edit_details`` never drops a look roll, so editing a worn kit gives no viewer a new one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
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

HEIGHT_CLAIM = "height_band_id"
#: Claim names a caller sends, with the DetailsBox column and the catalog each one points at.
_CLAIM_ROWS = {
    "species_id": ("shown_species", Species),
    "gender_id": ("shown_gender", None),
    "pronouns_id": ("shown_pronouns", None),
    HEIGHT_CLAIM: ("shown_height_band", HeightBand),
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


def _box_for(persona: Persona | None, kit: CharacterForm | None) -> DetailsBox | None:
    owner = {"persona": persona} if persona is not None else {"disguise_form": kit}
    return DetailsBox.objects.filter(**owner).first()


def _body_features(sheet: CharacterSheet) -> dict[int, FormTrait]:
    """The body's features that are hidden by saying how, by trait id."""
    box_names = {name for name, _ in BOX_TRAIT_LABELS}
    return {
        value.trait.pk: value.trait
        for value in body_values(sheet).values()
        if value.trait.trait_type == TraitType.FEATURE and value.trait.name not in box_names
    }


def _scar_instances(sheet: CharacterSheet) -> QuerySet:
    """This character's Mage Scars that mark the body: the ones that can be hidden."""
    from world.magic.services.alterations import editable_scars  # noqa: PLC0415

    return editable_scars([sheet.pk]).filter(condition__magical_alteration__marks_body=True)


# --- The write ---


def _catalog_row(model: type[Model], pk: int | None) -> Model | None:
    if pk is None:
        return None
    row = model.objects.filter(pk=pk).first()
    if row is None:
        raise UnknownDetail
    return row


def _offered_height_bands(box: DetailsBox | None, *, all_heights: bool) -> list[HeightBand]:
    """The height bands this editor offers: all for staff, else the selectable ones and
    the one the box already shows."""
    from world.forms.services import get_cg_height_bands  # noqa: PLC0415

    bands = {
        band.pk: band
        for band in (HeightBand.objects.all() if all_heights else get_cg_height_bands())
    }
    if box is not None and box.shown_height_band is not None:
        bands[box.shown_height_band_id] = box.shown_height_band
    return sorted(bands.values(), key=lambda band: (band.min_inches, band.pk))


def _claim_values(
    claims: Mapping[str, int | None], box: DetailsBox | None, *, all_heights: bool
) -> dict[str, object]:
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
        row = _catalog_row(model or catalogs[name], value)
        if (
            name == HEIGHT_CLAIM
            and row is not None
            and row not in _offered_height_bands(box, all_heights=all_heights)
        ):
            raise UnknownDetail
        values[column] = row
    return values


def _shown_traits(
    *, persona: Persona | None, kit: CharacterForm | None
) -> dict[int, tuple[int | None, str]]:
    """The option and words this face shows now, by trait id."""
    if persona is not None:
        return {
            row.trait_id: (row.option_id, row.text)
            for row in PersonaTraitDescriptor.objects.filter(persona=persona)
        }
    return {
        row.trait_id: (row.option_id, "") for row in CharacterFormValue.objects.filter(form=kit)
    }


def _unlearned_option_ids(sheet: CharacterSheet) -> set[int]:
    """The options that must be taught (#2632) and this character has not learned."""
    return set(
        FormTraitOption.objects.filter(requires_teaching=True)
        .exclude(knowers__character_sheet_id=sheet.pk)
        .values_list("pk", flat=True)
    )


def _checked_traits(
    sheet: CharacterSheet,
    traits: Sequence[TraitEdit],
    *,
    persona: Persona | None,
    kit: CharacterForm | None,
) -> list[tuple[FormTrait, TraitEdit]]:
    """Each entry with its trait. An unlearned option stays only where the face shows it."""
    shown = _shown_traits(persona=persona, kit=kit)
    unlearned = _unlearned_option_ids(sheet)
    limit = PersonaTraitDescriptor._meta.get_field("text").max_length  # noqa: SLF001
    box_names = {name for name, _ in BOX_TRAIT_LABELS}
    checked = []
    for edit in traits:
        trait = _catalog_row(FormTrait, edit.trait_id)
        if trait is None or trait.name not in box_names:
            raise UnknownDetail
        option = _catalog_row(FormTraitOption, edit.option_id)
        if option is not None and option.trait_id != trait.pk:
            raise OptionOfAnotherTrait
        showing = shown.get(trait.pk, (None, ""))[0]
        if option is not None and option.pk in unlearned and option.pk != showing:
            raise UnknownDetail
        text = None if edit.text is None else edit.text.strip()
        if kit is not None and text:
            raise KitTakesNoDescription
        if text is not None and len(text) > limit:
            raise DetailTextTooLong
        checked.append((trait, replace(edit, text=text)))
    return checked


def _checked_hidden(
    sheet: CharacterSheet, hidden: Sequence[HiddenEdit], box: DetailsBox | None
) -> list[tuple[dict[str, int], str | None]]:
    """Each entry as the one target column it names, and its words (None when not sent).

    A target the box already has a row for stays allowed: a scar that healed, or no longer
    marks the body, is still listed with its words.
    """
    limit = HiddenFeature._meta.get_field("how").max_length  # noqa: SLF001
    kept = list(HiddenFeature.objects.filter(box=box)) if box is not None else []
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
        how = None if edit.how is None else edit.how.strip()
        if how is not None and len(how) > limit:
            raise DetailTextTooLong
        if edit.trait_id is not None:
            on_box = any(row.trait_id == edit.trait_id for row in kept)
            allowed = on_box or edit.trait_id in _body_features(sheet)
        elif edit.marking_id is not None:
            on_box = any(row.marking_id == edit.marking_id for row in kept)
            allowed = (
                on_box
                or FormMarking.objects.filter(
                    pk=edit.marking_id, form__character_id=sheet.pk
                ).exists()
            )
        else:
            on_box = any(row.scar_template_id == edit.scar_template_id for row in kept)
            allowed = (
                on_box
                or _scar_instances(sheet)
                .filter(condition__magical_alteration__pk=edit.scar_template_id)
                .exists()
            )
        if not allowed:
            raise NotOnThisCharacter
        checked.append((targets, how))
    return checked


def _set_persona_trait(persona: Persona, trait: FormTrait, edit: TraitEdit) -> None:
    """What the persona shows for one trait. Neither an option nor words means no row."""
    row = PersonaTraitDescriptor.objects.filter(persona=persona, trait=trait).first()
    option_id = edit.option_id if edit.sends_option else (row.option_id if row else None)
    text = edit.text if edit.text is not None else (row.text if row else "")
    if option_id is None and not text:
        if row is not None:
            row.delete()
        return
    PersonaTraitDescriptor.objects.update_or_create(
        persona=persona,
        trait=trait,
        defaults={"option": _catalog_row(FormTraitOption, option_id), "text": text},
    )


def _set_kit_trait(kit: CharacterForm, trait: FormTrait, edit: TraitEdit) -> None:
    """What the kit shows for one trait. An empty option leaves the line to the persona
    underneath."""
    if not edit.sends_option:
        return
    option = _catalog_row(FormTraitOption, edit.option_id)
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


def _set_hidden(box: DetailsBox, target: dict[str, int], how: str | None) -> None:
    """Words not sent change nothing; blank words stop hiding it."""
    if how is None:
        return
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
def edit_details(  # noqa: PLR0913 - the one write: whose face, and each part of it sent
    sheet: CharacterSheet,
    *,
    persona_id: int | None,
    claims: Mapping[str, int | None],
    traits: Sequence[TraitEdit] = (),
    hidden: Sequence[HiddenEdit] = (),
    all_heights: bool = False,
) -> DetailsBox:
    """Save what one of this character's faces shows.

    An edit of the face being worn sends the room its list again after the commit, since
    the list names an unknown face from its claimed gender (#5403).

    Args:
        sheet: the character whose face it is.
        persona_id: the persona; None for the kit disguise the character wears.
        claims: any of ``CLAIM_NAMES``. A name left out is kept; None unfills the line.
        traits: Eyes, Hair and Skin to set. A trait left out is kept, and so is an option
            or a description an entry does not send.
        hidden: the parts, markings and scars to set. One left out is kept, and so is one
            sent without words; blank words stop hiding it.
        all_heights: every height band may be set (staff).

    Raises:
        DetailsEditError: nothing is written.
    """
    persona = None if persona_id is None else editable_persona(sheet, persona_id)
    kit = _required_kit(sheet) if persona is None else None
    # Everything is checked before the shared box instance is touched.
    existing = _box_for(persona, kit)
    values = _claim_values(claims, existing, all_heights=all_heights)
    checked_traits = _checked_traits(sheet, traits, persona=persona, kit=kit)
    checked_hidden = _checked_hidden(sheet, hidden, existing)

    owner = {"persona": persona} if persona is not None else {"disguise_form": kit}
    box, _created = DetailsBox.objects.get_or_create(**owner)
    if values:
        for column, value in values.items():
            setattr(box, column, value)
        box.save(update_fields=list(values))
    for trait, edit in checked_traits:
        if persona is not None:
            _set_persona_trait(persona, trait, edit)
        else:
            _set_kit_trait(kit, trait, edit)
    for target, how in checked_hidden:
        _set_hidden(box, target, how)

    from world.scenes.place_services import broadcast_room_state_after_commit  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    worn = active_persona_for_sheet(sheet)
    if persona is None or persona.pk == worn.pk:
        broadcast_room_state_after_commit(worn)
    return box


# --- The read ---


def _choices(rows: Sequence[Model], label: str) -> list[DetailsChoice]:
    return [DetailsChoice(row.pk, getattr(row, label)) for row in rows]


def _trait_rows(
    sheet: CharacterSheet, *, persona: Persona | None, kit: CharacterForm | None
) -> list[DetailsTraitRow]:
    """Eyes, Hair and Skin, with what this face shows now and what it may be set to."""
    by_name = {
        trait.name: trait
        for trait in FormTrait.objects.filter(name__in=[name for name, _ in BOX_TRAIT_LABELS])
    }
    shown = _shown_traits(persona=persona, kit=kit)
    withheld = _unlearned_option_ids(sheet) - {option_id for option_id, _text in shown.values()}
    options: dict[int, list[DetailsChoice]] = {}
    for option in FormTraitOption.objects.filter(trait__in=by_name.values()).order_by(
        "sort_order", "display_name"
    ):
        if option.pk not in withheld:
            options.setdefault(option.trait_id, []).append(
                DetailsChoice(option.pk, option.display_name)
            )
    rows = []
    for name, label in BOX_TRAIT_LABELS:
        trait = by_name.get(name)
        if trait is None:
            continue
        option_id, text = shown.get(trait.pk, (None, ""))
        rows.append(DetailsTraitRow(trait.pk, label, option_id, text, options.get(trait.pk, [])))
    return rows


def _feature_rows(
    sheet: CharacterSheet,
    hidden: list[HiddenFeature],
    species: list[Species],
    hidden_beneath: set[int],
) -> list[DetailsFeatureRow]:
    """The body's features, each with the species that have it, how this face hides it and
    whether the persona under a kit already hides it."""
    traits = _body_features(sheet)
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
            trait.pk in hidden_beneath,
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


def _beneath_kit(sheet: CharacterSheet, kit: CharacterForm) -> tuple[int | None, set[int]]:
    """What the persona under a kit leaves standing: its species, and the parts it hides.

    A part the kit gives its own value is no longer hidden by the persona.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    persona = active_persona_for_sheet(sheet)
    if persona.persona_type == PersonaType.PRIMARY:
        return sheet.species_id, set()
    box = DetailsBox.objects.filter(persona=persona).first()
    if box is None:
        return None, set()
    hidden = set(
        HiddenFeature.objects.filter(box=box, trait__isnull=False).values_list(
            "trait_id", flat=True
        )
    )
    kit_traits = set(CharacterFormValue.objects.filter(form=kit).values_list("trait_id", flat=True))
    return box.shown_species_id, hidden - kit_traits


def read_details_editor(
    sheet: CharacterSheet, *, persona_id: int | None, all_heights: bool = False
) -> DetailsEditorState:
    """The editor for one of this character's personas, or its worn kit when None.

    Raises:
        DetailsEditError: the same refusals as ``edit_details``.
    """
    from world.character_sheets.models import Gender, Pronouns  # noqa: PLC0415

    persona = None if persona_id is None else editable_persona(sheet, persona_id)
    kit = _required_kit(sheet) if persona is None else None
    box = _box_for(persona, kit)
    hidden: list[HiddenFeature] = []
    if box is not None:
        hidden = list(
            HiddenFeature.objects.filter(box=box).select_related(
                "trait", "marking", "scar_template__condition_template"
            )
        )
    species = list(Species.objects.order_by("name"))
    fallback_species_id, hidden_beneath = (
        _beneath_kit(sheet, kit) if kit is not None else (None, set())
    )
    state = sheet.form_state_or_none
    return DetailsEditorState(
        persona_id=persona.pk if persona is not None else None,
        kit_instance_id=state.applied_kit_instance_id if kit is not None else None,
        species_id=box.shown_species_id if box is not None else None,
        gender_id=box.shown_gender_id if box is not None else None,
        pronouns_id=box.shown_pronouns_id if box is not None else None,
        age=box.shown_age if box is not None else None,
        height_band_id=box.shown_height_band_id if box is not None else None,
        fallback_species_id=fallback_species_id,
        species=_choices(species, "name"),
        genders=_choices(list(Gender.objects.order_by("display_name")), "display_name"),
        pronouns=[
            DetailsChoice(row.pk, f"{row.subject} / {row.object} / {row.possessive}")
            for row in Pronouns.objects.order_by("display_name")
        ],
        height_bands=_choices(_offered_height_bands(box, all_heights=all_heights), "display_name"),
        traits=_trait_rows(sheet, persona=persona, kit=kit),
        features=_feature_rows(sheet, hidden, species, hidden_beneath),
        scars=_scar_rows(sheet, hidden, kit=kit is not None),
    )
