"""The rows character creation writes, as public services on a live sheet (#3988 piece B).

Each writer takes the sheet and explicit values instead of a draft, so character
creation's finalize and staff edit mode (#4221) go through one writer per family.
Staff skip CG's point budgets and costs; structural rules (ranges, uniqueness,
species-allowed options) hold for both. The ``*_consequences`` functions fire the
grants a choice carries in CG (codex entries, languages, ritual knowledge), all
idempotent, so a staff-built sheet ends where CG would have left it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from django.db import transaction

from world.character_creation.validators import stat_value_error

if TYPE_CHECKING:
    from world.character_creation.models import Beginnings
    from world.character_sheets.models import (
        CharacterEnemy,
        CharacterSheet,
        Gender,
        ProfileBeginnings,
    )
    from world.classes.models import Path
    from world.distinctions.models import Distinction
    from world.forms.models import CharacterFormValue, FormTrait, FormTraitOption
    from world.forms.types import TraitColoring
    from world.realms.models import Realm
    from world.roster.models import RosterEntry
    from world.scenes.models import Persona
    from world.skills.models import Skill, Specialization
    from world.traits.models import Trait
    from world.worship.models import WorshippedBeing


class SheetWriteError(ValueError):
    """A sheet write the rules refuse, with a message safe to show."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


def set_stat_values(sheet: CharacterSheet, values: Mapping[Trait, int], *, source: str) -> None:
    """Set stats (10 to 50 in steps of 10), creating missing rows and updating others.

    Values are stored as given; nothing converts (#5091, ADR-5091). Every row that
    changes, or is new, gets a ``CharacterTraitChange`` with ``source`` (#3055).
    """
    from world.traits.models import CharacterTraitChange, CharacterTraitValue  # noqa: PLC0415

    for trait, value in values.items():
        if error := stat_value_error(trait.name, value):
            raise SheetWriteError(error)
    existing = {
        row.trait_id: row
        for row in CharacterTraitValue.objects.filter(
            character=sheet, trait__in=list(values)
        ).select_related("trait")
    }
    changes: list[CharacterTraitChange] = []
    created: list[CharacterTraitValue] = []
    with transaction.atomic():
        for trait, stored in values.items():
            row = existing.get(trait.pk)
            if row is None:
                created.append(CharacterTraitValue(character=sheet, trait=trait, value=stored))
                old = 0
            elif row.value != stored:
                old = row.value
                row.value = stored
                row.save(update_fields=["value"])
            else:
                continue
            changes.append(
                CharacterTraitChange(
                    character_sheet=sheet,
                    trait=trait,
                    old_value=old,
                    new_value=stored,
                    source=source,
                )
            )
        CharacterTraitValue.objects.bulk_create(created)
        CharacterTraitChange.objects.bulk_create(changes)


def _check_skill_caps(
    skills: Mapping[Skill, int], specializations: Mapping[Specialization, int]
) -> None:
    from world.skills.models import SkillPointBudget  # noqa: PLC0415

    budget = SkillPointBudget.get_active_budget()
    for skill, value in skills.items():
        if not 0 <= value <= budget.max_skill_value:
            msg = f"{skill.name} must be between 0 and {budget.max_skill_value}."
            raise SheetWriteError(msg)
    for spec, value in specializations.items():
        if not 0 <= value <= budget.max_specialization_value:
            msg = f"{spec.name} must be between 0 and {budget.max_specialization_value}."
            raise SheetWriteError(msg)


def _check_band_skill_cap(
    sheet: CharacterSheet,
    skills: Mapping[Skill, int],
    specializations: Mapping[Specialization, int],
) -> None:
    """Refuse a value above the sheet's level band skill cap (#4585)."""
    from world.skills.services import stored_skill_cap  # noqa: PLC0415

    cap = stored_skill_cap(sheet)
    if cap is None:
        return
    for item, value in [*skills.items(), *specializations.items()]:
        if value > cap:
            msg = f"{item.name} cannot exceed {cap}, the skill cap for this character's band."
            raise SheetWriteError(msg)


def set_skill_values(
    sheet: CharacterSheet,
    skills: Mapping[Skill, int],
    specializations: Mapping[Specialization, int],
    *,
    source: str,
    enforce_caps: bool = True,
) -> None:
    """Set skill and specialization values, creating missing rows and updating others.

    A skill's rating is its trait's ``CharacterTraitValue`` (#2894, #5010), written at
    the 1 to 100 value through ``set_skill_trait``, which also aligns its
    ``DevelopmentPoints`` ledger to that rating. ``enforce_caps`` holds the configured
    ``max_skill_value`` / ``max_specialization_value`` and the sheet's level band
    skill cap (#4585); character creation already validated its picks and passes False.
    Lowering a skill to 0 keeps its row at 0.
    """
    from world.skills.models import CharacterSpecializationValue  # noqa: PLC0415
    from world.skills.services import set_skill_trait  # noqa: PLC0415

    if enforce_caps:
        _check_skill_caps(skills, specializations)
        _check_band_skill_cap(sheet, skills, specializations)
    with transaction.atomic():
        for skill, value in skills.items():
            set_skill_trait(sheet, skill, value, source)
        for spec, value in specializations.items():
            row, created = CharacterSpecializationValue.objects.get_or_create(
                character=sheet,
                specialization=spec,
                defaults={"value": value, "development_points": 0},
            )
            if not created and row.value != value:
                row.value = value
                row.save(update_fields=["value"])


def set_true_form_values(
    sheet: CharacterSheet,
    selections: Mapping[FormTrait, FormTraitOption],
    colorings: Mapping[int, TraitColoring] | None = None,
) -> None:
    """Set the TRUE form's trait options, creating the form if the sheet has none.

    An option must belong to its trait and, when the sheet has a species, be one
    the species allows. A changed option moves the natural baseline with it: this
    is the character as made, not a disguise.

    ``colorings`` (#5611) is the natural coloring of each customized color feature, by
    trait id: its exact shade, its second color and where that sits. A feature with a
    pattern is stored on its trait's composite option, whatever ``selections`` names
    for it, with its two colors as natural color rows. A feature whose option changes
    with no coloring given loses the natural colors written for the old option.
    """
    from world.forms.models import CharacterForm, CharacterFormValue, FormType  # noqa: PLC0415
    from world.forms.services import create_true_form  # noqa: PLC0415

    colorings = colorings or {}
    chosen = _stored_options(selections, colorings)
    with transaction.atomic():
        form = CharacterForm.objects.filter(character=sheet, form_type=FormType.TRUE).first()
        written: dict[int, CharacterFormValue] = {}
        if form is None:
            form = create_true_form(sheet.character, chosen)
            before: dict[int, int] = {}
        else:
            before = dict(form.values.values_list("trait_id", "option_id"))
            for trait, option in chosen.items():
                written[trait.pk], _made = CharacterFormValue.objects.update_or_create(
                    form=form,
                    trait=trait,
                    defaults={"option": option, "natural_option": option},
                )
        for trait, option in chosen.items():
            coloring = colorings.get(trait.pk)
            moved = trait.pk in before and before[trait.pk] != option.pk
            if coloring is None and not moved:
                continue
            value = written.get(trait.pk) or CharacterFormValue.objects.get(form=form, trait=trait)
            _write_natural_colors(value, coloring)


def _stored_options(
    selections: Mapping[FormTrait, FormTraitOption],
    colorings: Mapping[int, TraitColoring],
) -> dict[FormTrait, FormTraitOption]:
    """The option each trait is stored on: the pick, or the composite one for a pattern."""
    chosen = dict(selections)
    for trait, option in selections.items():
        if option.trait_id != trait.pk:
            msg = f"{option} is not an option of {trait.name}."
            raise SheetWriteError(msg)
        coloring = colorings.get(trait.pk)
        if coloring is not None and coloring.pattern and trait.composite_option is not None:
            chosen[trait] = trait.composite_option
    return chosen


def _write_natural_colors(value: CharacterFormValue, coloring: TraitColoring | None) -> None:
    """The value's natural color rows: the coloring's, or none when it has no coloring."""
    from world.forms.services.coloring import set_natural_coloring  # noqa: PLC0415

    if coloring is None:
        set_natural_coloring(value, [])
    else:
        set_natural_coloring(value, coloring.colors, coloring.pattern)


def set_trait_descriptors(persona: Persona, descriptors: Mapping[FormTrait, str]) -> None:
    """Write per-trait descriptors on a face (#2632); a blank text clears one."""
    from world.forms.models import PersonaTraitDescriptor  # noqa: PLC0415
    from world.forms.services import clear_trait_descriptor  # noqa: PLC0415

    for trait, text in descriptors.items():
        if text.strip():
            PersonaTraitDescriptor.objects.update_or_create(
                persona=persona, trait=trait, defaults={"text": text.strip()}
            )
        else:
            clear_trait_descriptor(persona, trait)


def set_beginnings(sheet: CharacterSheet, beginnings: Beginnings) -> ProfileBeginnings:
    """Set where play began: the one ``character_creation`` ProfileBeginnings (#3775).

    Replaces an existing creation row, so a sheet holds at most one; the
    other sources (a recovered memory, a past life) are untouched.
    """
    from world.character_sheets.models import ProfileBeginnings  # noqa: PLC0415
    from world.character_sheets.services import ensure_true_profile  # noqa: PLC0415
    from world.character_sheets.types import ProfileBeginningsSource  # noqa: PLC0415

    profile = ensure_true_profile(sheet)
    with transaction.atomic():
        ProfileBeginnings.objects.filter(
            profile=profile, source=ProfileBeginningsSource.CHARACTER_CREATION
        ).exclude(beginnings=beginnings).delete()
        row, _ = ProfileBeginnings.objects.update_or_create(
            profile=profile,
            beginnings=beginnings,
            defaults={"source": ProfileBeginningsSource.CHARACTER_CREATION},
        )
    return row


def creation_beginnings(sheet: CharacterSheet) -> Beginnings | None:
    """The Beginnings the sheet's play began in, or None."""
    from world.character_sheets.models import ProfileBeginnings  # noqa: PLC0415
    from world.character_sheets.types import ProfileBeginningsSource  # noqa: PLC0415

    if sheet.true_profile_id is None:
        return None
    row = (
        ProfileBeginnings.objects.filter(
            profile_id=sheet.true_profile_id, source=ProfileBeginningsSource.CHARACTER_CREATION
        )
        .select_related("beginnings")
        .first()
    )
    return row.beginnings if row else None


def creation_beginnings_by_sheet(sheet_ids: Sequence[int]) -> dict[int, Beginnings]:
    """``creation_beginnings`` for many sheets in one query; a sheet with none is absent."""
    from world.character_sheets.models import ProfileBeginnings  # noqa: PLC0415
    from world.character_sheets.types import ProfileBeginningsSource  # noqa: PLC0415

    if not sheet_ids:
        return {}
    rows = ProfileBeginnings.objects.filter(
        profile__owning_sheet__in=sheet_ids, source=ProfileBeginningsSource.CHARACTER_CREATION
    ).select_related("beginnings", "profile__owning_sheet")
    return {row.profile.owning_sheet.pk: row.beginnings for row in rows}


def set_worship_declaration(
    sheet: CharacterSheet,
    public: WorshippedBeing | None,
    secret: WorshippedBeing | None,
) -> None:
    """Create or update the worship declaration; mint the Secret for a secret being (#2355).

    A secret equal to the public being is stored public-only: there is nothing to hide.
    Both None removes nothing; an unaffiliated character simply has no row.
    """
    from world.worship.models import WorshipDeclaration  # noqa: PLC0415
    from world.worship.secrets import mint_worship_secret  # noqa: PLC0415

    if public is None and secret is None:
        return
    if secret is not None and public is not None and secret.pk == public.pk:
        secret = None
    declaration, created = WorshipDeclaration.objects.get_or_create(
        character_sheet=sheet,
        defaults={"public_being": public, "secret_being": secret},
    )
    if not created:
        declaration.public_being = public
        declaration.secret_being = secret
        declaration.save(update_fields=["public_being", "secret_being"])
    if declaration.secret_being is not None:
        mint_worship_secret(declaration)


#: Default pronoun forms by gender key; any other gender reads they/them/their.
_PRONOUNS_BY_GENDER_KEY = {
    "male": ("he", "him", "his"),
    "female": ("she", "her", "her"),
}


def set_pronouns_from_gender(sheet: CharacterSheet, gender: Gender) -> None:
    """Set the sheet's three pronoun strings from a gender (not saved; the caller saves)."""
    subject, obj, possessive = _PRONOUNS_BY_GENDER_KEY.get(gender.key, ("they", "them", "their"))
    sheet.pronoun_subject = subject
    sheet.pronoun_object = obj
    sheet.pronoun_possessive = possessive


def initialize_full_vitals(sheet: CharacterSheet) -> None:
    """Create the vitals row and fill health to the derived maximum.

    ``derive_base_max_health`` needs class levels and stats, so this runs after
    them. Recompute alone never heals from 0, hence the explicit fill.
    """
    from world.magic.services.threads import recompute_max_health_with_threads  # noqa: PLC0415
    from world.vitals.health import move_health  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals, _ = CharacterVitals.objects.get_or_create(character_sheet=sheet)
    recompute_max_health_with_threads(sheet)
    vitals.refresh_from_db()
    move_health(vitals, "initialize")


def _roster_entry(sheet: CharacterSheet) -> RosterEntry | None:
    """The sheet's roster entry, or None for a sheet that has none yet (a GM draft)."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        return sheet.roster_entry
    except ObjectDoesNotExist:
        return None


def grant_codex_entries(
    sheet: CharacterSheet, entry_ids: Iterable[int], *, require_roster_entry: bool = False
) -> None:
    """Grant every entry to the sheet's character as KNOWN.

    A sheet with no roster entry yet gets nothing; ``require_roster_entry`` (CG's
    finalize) makes that loud instead, so a grant is never silently lost.
    """
    from world.codex.models import CodexEntry  # noqa: PLC0415
    from world.codex.services import grant_codex_entry  # noqa: PLC0415

    entry_ids = list(entry_ids)
    if not entry_ids:
        return
    roster_entry = sheet.roster_entry if require_roster_entry else _roster_entry(sheet)
    if roster_entry is None:
        return
    for entry in CodexEntry.objects.filter(pk__in=entry_ids):
        grant_codex_entry(roster_entry, entry)


def grant_path_codex(sheet: CharacterSheet, path: Path) -> None:
    """The codex entries a Path teaches."""
    from world.codex.models import PathCodexGrant  # noqa: PLC0415

    grant_codex_entries(
        sheet, PathCodexGrant.objects.filter(path=path).values_list("entry_id", flat=True)
    )


def grant_beginnings_codex(sheet: CharacterSheet, beginnings: Beginnings) -> None:
    """The codex entries a Beginnings teaches."""
    from world.codex.models import BeginningsCodexGrant  # noqa: PLC0415

    grant_codex_entries(
        sheet,
        BeginningsCodexGrant.objects.filter(beginnings=beginnings).values_list(
            "entry_id", flat=True
        ),
    )


def grant_realm_codex(sheet: CharacterSheet, realm: Realm | None) -> None:
    """The codex entries public within the realm the character began in (#4531)."""
    from world.codex.models import RealmCodexGrant  # noqa: PLC0415

    if realm is None:
        return
    grant_codex_entries(
        sheet,
        RealmCodexGrant.objects.filter(realm=realm).values_list("entry_id", flat=True),
    )


def grant_distinction_codex(sheet: CharacterSheet, distinctions: Iterable[Distinction]) -> None:
    """The codex entries the given distinctions teach."""
    from world.codex.models import DistinctionCodexGrant  # noqa: PLC0415

    ids = [distinction.pk for distinction in distinctions]
    if not ids:
        return
    grant_codex_entries(
        sheet,
        DistinctionCodexGrant.objects.filter(distinction_id__in=ids).values_list(
            "entry_id", flat=True
        ),
    )


def grant_species_codex(sheet: CharacterSheet, *, require_roster_entry: bool = False) -> None:
    """The codex entries owed to the sheet's species and its parents (#2880)."""
    from world.codex.services import grant_codex_entry  # noqa: PLC0415
    from world.species.layers import species_layers  # noqa: PLC0415

    if sheet.species is None:
        return
    # Both layers of a layered species are owed their entries (#5612).
    entries = [
        layer.codex_entry
        for layer in species_layers(sheet.species, sheet.base_species)
        if layer.codex_entry_id is not None
    ]
    if not entries:
        return
    roster_entry = sheet.roster_entry if require_roster_entry else _roster_entry(sheet)
    if roster_entry is None:
        return
    for entry in entries:
        grant_codex_entry(roster_entry, entry)


def grant_beginnings_rituals(sheet: CharacterSheet, beginnings: Beginnings) -> None:
    """The rituals a Beginnings teaches (``BeginningsRitualGrant``). Idempotent.

    Beginnings is not one of the sources ``reconcile_ritual_knowledge`` walks, so it
    is granted directly; the caller reconciles after. Nothing without a roster entry.
    """
    from world.magic.models import CharacterRitualKnowledge  # noqa: PLC0415
    from world.magic.models.grants import BeginningsRitualGrant  # noqa: PLC0415

    roster_entry = _roster_entry(sheet)
    if roster_entry is None:
        return
    for ritual_id in BeginningsRitualGrant.objects.filter(beginnings=beginnings).values_list(
        "ritual_id", flat=True
    ):
        CharacterRitualKnowledge.objects.get_or_create(
            roster_entry=roster_entry, ritual_id=ritual_id, defaults={"learned_from": None}
        )


def species_consequences(sheet: CharacterSheet) -> None:
    """What choosing a species carries: its gifts, its languages and its codex."""
    from world.species.services import (  # noqa: PLC0415
        provision_species_gifts,
        provision_starting_languages,
    )

    if sheet.species is None:
        return
    provision_species_gifts(sheet)
    provision_starting_languages(sheet, beginnings=creation_beginnings(sheet))
    grant_species_codex(sheet)


def beginnings_consequences(sheet: CharacterSheet, beginnings: Beginnings) -> None:
    """What a Beginnings carries: its rituals, its codex, its languages, then origin state."""
    from world.character_creation.services import refresh_origin_story_state  # noqa: PLC0415
    from world.magic.services.ritual_knowledge import reconcile_ritual_knowledge  # noqa: PLC0415
    from world.species.services import provision_starting_languages  # noqa: PLC0415

    grant_beginnings_rituals(sheet, beginnings)
    roster_entry = _roster_entry(sheet)
    if roster_entry is not None:
        reconcile_ritual_knowledge(roster_entry)
    grant_beginnings_codex(sheet, beginnings)
    provision_starting_languages(sheet, beginnings=beginnings)
    refresh_origin_story_state(sheet)


def path_consequences(sheet: CharacterSheet, path: Path) -> None:
    """What a Path carries: its codex, and for Path of the Chosen the worship patronage."""
    grant_path_codex(sheet, path)
    establish_chosen_patronage(sheet, path)


def establish_chosen_patronage(sheet: CharacterSheet, path: Path) -> None:
    """Path of the Chosen binds the declared being as patron (#2550) and grants the
    designated Chosen distinction, which carries the Chosen bonuses (#4341); other paths,
    nothing."""
    from world.character_creation.constants import PATH_OF_THE_CHOSEN_NAME  # noqa: PLC0415
    from world.worship.models import PatronageValence, WorshipDeclaration  # noqa: PLC0415
    from world.worship.services import (  # noqa: PLC0415
        establish_patronage,
        grant_chosen_distinction,
    )

    if path.name != PATH_OF_THE_CHOSEN_NAME:
        return
    declaration = WorshipDeclaration.objects.filter(character_sheet=sheet).first()
    being = declaration and (declaration.secret_being or declaration.public_being)
    if being:
        establish_patronage(sheet, being, valence=PatronageValence.DEVOTIONAL)
        grant_chosen_distinction(sheet)


def distinction_consequences(sheet: CharacterSheet, distinction: Distinction) -> None:
    """What a distinction carries beyond its row: its codex entries."""
    grant_distinction_codex(sheet, [distinction])


def set_enemy(
    sheet: CharacterSheet,
    *,
    enemy: CharacterEnemy | None = None,
    validate: bool = True,
    **fields: object,
) -> CharacterEnemy:
    """Write the Actor's Sheet enemy row (#3621): a new one, or ``enemy`` updated.

    Only the row: CG's finalize collects the enemy's debt (the group's opinion, pursuit
    heat) from the draft, which staff editing a sheet have no business repeating. The
    model's own validation decides what a person or a group enemy needs; CG resolved
    its enemy already and passes ``validate=False``.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.character_sheets.models import CharacterEnemy  # noqa: PLC0415

    row = enemy or CharacterEnemy(character=sheet)
    for name, value in fields.items():
        setattr(row, name, value)
    if validate:
        try:
            row.full_clean(exclude=["secret"])
        except ValidationError as exc:
            msg = "; ".join(exc.messages)
            raise SheetWriteError(msg) from exc
    row.save()
    return row
