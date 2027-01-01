"""Stage validation functions for character creation.

Each function takes a CharacterDraft instance and returns a list of
human-readable error messages. An empty list means the stage is complete.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from rest_framework import serializers

from world.character_creation.constants import (
    FAMILY_PATRON_BEING_ID,
    GIFT_RESONANCE_WEIGHTS_KEY,
    PATH_SKILL_START,
    REQUIRED_STATS,
    STAT_ALLOCATION_STEP,
    STAT_MAX_VALUE,
    STAT_MIN_VALUE,
    TECHNIQUE_PERSONALIZATIONS_KEY,
    AnchorSource,
    FamilyPath,
    Parentage,
    QuestionKind,
    Stage,
    skill_headroom,
)
from world.character_creation.resonance_weights import ResonanceWeight, parse_resonance_weights
from world.character_creation.types import StageValidationErrors

if TYPE_CHECKING:
    from world.character_creation.models import (
        CharacterDraft,
        OriginTemplate,
        OriginTemplateSlot,
        OriginTemplateSlotChoice,
    )
    from world.character_creation.questionnaire import DraftAnswers
    from world.goals.types import GoalPointRules
    from world.societies.houses.models import HouseTemplate
    from world.societies.models import CrewSlot


def get_all_stage_errors(draft: CharacterDraft) -> StageValidationErrors:
    """Compute validation errors for every stage.

    Returns a dict mapping stage number to a list of error messages.
    Empty list means the stage is complete.
    """
    return {
        Stage.ORIGIN: get_origin_errors(draft),
        Stage.HERITAGE: get_heritage_errors(draft),
        Stage.LINEAGE: get_lineage_errors(draft),
        Stage.PATH: get_path_errors(draft),
        Stage.GIFT: compute_magic_errors(draft),
        Stage.ATTRIBUTES: get_attributes_errors(draft),
        Stage.APPEARANCE: get_appearance_errors(draft),
        Stage.IDENTITY: get_identity_errors(draft),
        Stage.FINAL_TOUCHES: [*get_purse_errors(draft), *get_goal_point_errors(draft)],
    }


# ---------------------------------------------------------------------------
# Individual stage validators
# ---------------------------------------------------------------------------


def get_origin_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Origin stage.

    The first name is asked on the opening screen (#4872, ruled 2026-10-19), so the
    rail and the life can read "Marisol was born" instead of "you".
    """
    errors: list[str] = []
    if not draft.selected_area:
        # The Origin page asks for a "starting realm"; the stage list says the same (#5331).
        errors.append("Select a starting realm")
    if not draft.draft_data.get("first_name"):
        errors.append("Enter a first name")
    return errors


def get_heritage_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Heritage stage."""
    errors: list[str] = []
    if not draft.selected_beginnings:
        errors.append("Select a beginning")
    if not draft.selected_species:
        errors.append("Select a species")
    if not draft.selected_gender:
        errors.append("Select a gender")

    # Species must be allowed by beginnings
    if draft.selected_beginnings and draft.selected_species:
        available_species = draft.selected_beginnings.get_available_species()
        if draft.selected_species not in available_species:
            errors.append("Selected species is not allowed for this beginning")
    errors.extend(_life_before_undeath_errors(draft))

    # Lineage's errors are Lineage's own row in the stage table (#5199). They were
    # repeated here from when the family was chosen on this stage (#313), which made
    # Heritage ask for a surname it has no way to give.

    # CG points must not be over budget
    remaining = draft.calculate_cg_points_remaining()
    if remaining < 0:
        errors.append(f"CG points over budget by {abs(remaining)}")

    return errors


def _life_before_undeath_errors(draft: CharacterDraft) -> list[str]:
    """A vampire picks the species they were, from the beginning's list (#5612).

    Required, with no default (owner ruling 2026-12-20). A dhampir is not asked:
    their base comes from the vampire parent whose slot they claim (Lineage).
    """
    species = draft.selected_species
    if species is None or not species.is_layered or species.base_from_parent:
        return []
    base = draft.selected_base_species
    if base is None:
        # PLACEHOLDER: Apostate rewrite
        return ["Choose your Life Before Undeath"]
    beginnings = draft.selected_beginnings
    if beginnings is not None and base not in beginnings.get_allowed_base_species():
        # PLACEHOLDER: Apostate rewrite
        return [f"A {base.name} life is not open to this beginning's {species.name}s"]
    return []


def _layered_parent_errors(draft: CharacterDraft) -> list[str]:
    """Lineage checks for vampire and dhampir families (#5612).

    A dhampir is always born to a claimed slot's vampire parent, and a vampire
    named as the other parent is named with the species they were.
    """
    errors: list[str] = []
    species = draft.selected_species
    if species is not None and species.base_from_parent and draft.claimed_kin_slot_id is None:
        # PLACEHOLDER: Apostate rewrite
        errors.append(f"A {species.name} is born to a vampire: claim a slot with a vampire parent")
    other = draft.second_parent_species
    if other is not None and other.is_layered and draft.second_parent_base_species is None:
        # PLACEHOLDER: Apostate rewrite
        errors.append(f"Choose what the {other.name} parent was before")
    return errors


def get_draft_parent_lines(draft: CharacterDraft) -> list:
    """Heredity ParentLines for a draft's parents (#2815).

    Only an Upbringing with known parents has lines (#4024).
    Claimed kin slot: derive from the slot node's authored true edges.
    Invented parents: the dominant line is implicit (the child's species, per
    back-inference) and only a declared cross-species other parent
    contributes; player-invented parents are always band-null.
    """
    from world.roster.services.heredity import ParentLine, derive_lines_for_child  # noqa: PLC0415

    template = draft.selected_origin_template
    if template is not None and template.parentage != Parentage.KNOWN:
        # No known parents have no lines; adoptive parents pass nothing by blood,
        # even a claimed kin slot's authored ones (#4024).
        return []
    if draft.claimed_kin_slot is not None:
        return derive_lines_for_child(draft.claimed_kin_slot)
    if draft.second_parent_species is not None:
        # A vampire child's invented mother was alive at the birth (#5612): she is
        # the child's base species, not a vampire.
        return [
            ParentLine(
                kinsperson=None,
                species=draft.layered_base_species or draft.selected_species,
                band=None,
                is_dominant_role=True,
            ),
            ParentLine(
                kinsperson=None,
                species=draft.second_parent_species,
                band=None,
                is_dominant_role=False,
                base_species=draft.second_parent_base_species,
            ),
        ]
    return []


def _get_heredity_species_errors(draft: CharacterDraft) -> list[str]:
    """Parent Dominance legality for the chosen species (#2815).

    One-directional and creation-time only: a claimed slot's authored parents
    must support the chosen species *now*. When chimeric is possible (both
    parents Grand+), any species is accepted — chimeric offspring are unique
    authored species that no enumeration can predict, and a staff-authored
    slot at that power implies staff intent.
    """
    from world.roster.services.heredity import derivable_species  # noqa: PLC0415

    if draft.selected_species is None or draft.claimed_kin_slot is None:
        return []
    lines = get_draft_parent_lines(draft)
    if not lines:
        return []
    child = draft.selected_species
    base = draft.layered_base_species
    # A child is matched by the species they were born as (#5612): a vampire by
    # their base, a dhampir by the base they carry.
    born_as = base or child
    derivation = derivable_species(lines, fallback_maternal=born_as)
    if derivation.born_layered_base is not None:
        if child.base_from_parent and base == derivation.born_layered_base:
            return []
        # PLACEHOLDER: Apostate rewrite
        return [
            f"This slot's mother or father is a {derivation.born_layered_base.name} "
            "vampire, so the child is a dhampir"
        ]
    if child.base_from_parent:
        # PLACEHOLDER: Apostate rewrite
        return [f"This slot has no vampire mother or father, so a {child.name} cannot claim it"]
    if born_as in derivation.allowed or derivation.chimeric_possible:
        return []
    allowed_names = ", ".join(species.name for species in derivation.allowed)
    return [f"{born_as.name} is not derivable from this slot's parents (allowed: {allowed_names})"]


def get_lineage_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Lineage stage (#3617).

    Upbringing chosen and accessible -> family path resolved -> path-specific
    completion -> every required prompt on that path answered.
    """
    from world.character_creation.holds import lost_pick_errors  # noqa: PLC0415

    errors: list[str] = []
    if (
        draft.second_parent_species is not None
        and not str(draft.draft_data.get("other_parent_name", "")).strip()
    ):
        errors.append("Name the parent whose species you selected")
    errors.extend(_layered_parent_errors(draft))
    errors.extend(_get_heredity_species_errors(draft))

    template = draft.selected_origin_template
    if template is None and draft.selected_beginnings_id is None:
        # No beginning yet, so no route to be missing (#5199): say what comes first.
        # PLACEHOLDER: Apostate rewrite
        errors.append("Choose a beginning on Heritage first")
        return errors
    if template is None:
        # The route is the beginning's own, assigned with it (#4395); none authored yet
        # is a staff gap the player cannot close.
        errors.append("The family paths for this beginning are not set up yet")
        return errors
    wrong_beginning = (
        draft.selected_beginnings_id is not None
        and template.beginning_id != draft.selected_beginnings_id
    )
    if wrong_beginning:
        errors.append("Your upbringing does not belong to your beginning")
        return errors
    if not template.is_active:
        errors.append("That upbringing is not available to you")
    path = draft.resolve_family_path()
    if not path:
        errors.append("Choose how your family fits your upbringing")
        return errors
    path_errors = _get_family_path_errors(draft, path)
    errors.extend(path_errors)
    errors.extend(_get_vacancy_errors(draft, path))
    if not path_errors:
        # A family the draft may not join has no seat worth asking for.
        errors.extend(error for error in _get_seat_errors(draft, path) if error not in errors)
    # A pick another live application holds, or one that is plainly gone, is asked again
    # here, which also blocks submit and resubmit (#6162).
    errors.extend(error for error in lost_pick_errors(draft) if error not in errors)
    errors.extend(_get_prompt_errors(draft, template))
    return errors


def _get_seat_errors(draft: CharacterDraft, path: str) -> list[str]:
    """An established family is joined through a seat staff opened (#5130).

    Owner ruling 2026-11-15: a named seat or one of a counted pool of openings,
    with no free entry. The seat is the claimed kin slot, the claimed pool, or
    the kin Vacancy that supplies one (ADR-0273); each has to be of the family
    being joined. Whether the seat is still open, or held by another live
    application, is ``holds.lost_pick_errors``'s question (#6162), which
    ``get_lineage_errors`` asks beside this one; finalize keeps its own check as
    the last guard.
    """
    from world.societies.constants import VACANCY_BASIS_KIN  # noqa: PLC0415

    if path != FamilyPath.CLAIMED or draft.family_id is None:
        return []
    seats = [seat for seat in (draft.claimed_kin_slot, draft.claimed_kin_pool) if seat is not None]
    if any(seat.family_id != draft.family_id for seat in seats):
        return ["That place belongs to a family you are not joining"]
    if seats:
        return []
    vacancy = draft.selected_vacancy
    if (
        vacancy is not None
        and vacancy.basis == VACANCY_BASIS_KIN
        and vacancy.organization.family_id == draft.family_id
    ):
        return []
    return ["Choose your place in the family"]


def _get_family_path_errors(draft: CharacterDraft, path: str) -> list[str]:
    template = draft.selected_origin_template
    if path == FamilyPath.NONE:
        if draft.draft_data.get("tarot_card_name"):
            return []
        return ["Select a tarot card for your surname"]
    if path == FamilyPath.NAMED:
        return _get_named_path_errors(draft)
    family = draft.family
    if family is None:
        return _get_defined_house_errors(draft)
    if not family.is_playable:
        return ["That family is not open to this upbringing"]
    kinds = list(template.claimable_kinds.all())
    if kinds and family.kind not in kinds:
        return ["That family is not open to this upbringing"]
    area_realm = draft.selected_area.realm if draft.selected_area else None
    realm_mismatch = (
        family.origin_realm is not None
        and area_realm is not None
        and family.origin_realm != area_realm
    )
    if realm_mismatch:
        return ["That family is not from your starting area"]
    return []


def _get_defined_house_errors(draft: CharacterDraft) -> list[str]:
    """A house the player defines is their family while staff have not refused it (#5773).

    The house itself is made at approval, so what the claim was checked for when it was
    filed is asked again: the name or the seat may be taken by now, and the player may
    have changed the beginning.
    """
    from world.character_creation.services import family_name_is_taken  # noqa: PLC0415
    from world.societies.houses.creator import validate_claim_fits_draft  # noqa: PLC0415
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    claim = draft.house_claim_in_use()
    if claim is None:
        return ["Select a family"]
    if draft.defined_house() is None:
        return [f"House {claim.house_name} was refused; select another family"]
    if family_name_is_taken(claim.house_name):
        return ["A family by that name already exists"]
    try:
        validate_claim_fits_draft(draft=draft, title=claim.title, template=claim.template)
    except HousesServiceError as exc:
        return [exc.user_message]
    return []


def _draft_crew_slot(draft: CharacterDraft) -> CrewSlot | None:
    """The open CrewSlot the draft picked (``draft_data["crew_slot_id"]``), or None (#4061)."""
    from world.societies.models import CrewSlot  # noqa: PLC0415

    slot_id = draft.draft_data.get("crew_slot_id")
    if slot_id is None:
        return None
    return CrewSlot.objects.filter(pk=slot_id, is_active=True, claimed_by__isnull=True).first()


def _get_named_path_errors(draft: CharacterDraft) -> list[str]:
    """Family Template pick, its naming pattern/aspect fence, and the served house (#3648)."""
    from world.character_creation.services import family_name_is_taken  # noqa: PLC0415

    errors: list[str] = []
    family_template = draft.resolve_family_template()
    if family_template is None:
        return ["Choose a family template"]
    name = str(draft.draft_data.get("new_family_name", "")).strip()
    if not name:
        errors.append("Name your family")
    else:
        try:
            fits_pattern = re.fullmatch(family_template.name_pattern, name)
        except re.error:
            errors.append("This family template's naming rule is misconfigured; tell staff")
        else:
            if not fits_pattern:
                errors.append("That name does not fit this family's naming conventions")
            elif family_name_is_taken(name):
                errors.append("A family by that name already exists")
    errors.extend(_get_aspect_pick_errors(draft, family_template))
    if family_template.founds_a_crew and _draft_crew_slot(draft) is None:
        errors.append("Choose the corner your crew holds")
    if (
        draft.served_house_id is not None
        and not family_template.served_house_choices.filter(pk=draft.served_house_id).exists()
    ):
        errors.append("That house is not one your family could have served")
    return errors


def _slot_prompt_error(
    slot: OriginTemplateSlot,
    draft: CharacterDraft,
    answers: DraftAnswers,
    choices_by_slot: dict[int, dict[int, OriginTemplateSlotChoice]],
    choice_ids_by_slot: dict[int, set[int]],
) -> str | None:
    """The single blocking error for one shown question, or ``None`` (#3617, #3660)."""
    from world.character_creation.questionnaire import (  # noqa: PLC0415
        is_answered,
        resolve_groups,
    )

    picked_id = answers.picks.get(slot.id)
    if picked_id is not None and choices_by_slot.get(slot.id, {}).get(picked_id) is None:
        return f"Invalid choice for {slot.name}"
    offered_sources = (AnchorSource.POOL, AnchorSource.LISTED, AnchorSource.SAME_AS)
    if (
        slot.kind == QuestionKind.GROUP
        and slot.anchor_source in offered_sources
        and slot.id in answers.anchors
    ):
        offered = {org.pk for org in resolve_groups(slot, draft, answers)}
        if answers.anchors[slot.id] not in offered:
            return f"That group is not offered for {slot.name}"
    if slot.is_required and not is_answered(slot, draft, answers, choice_ids_by_slot):
        return f"{slot.name} is required"
    return None


def _get_prompt_errors(draft: CharacterDraft, template: OriginTemplate) -> list[str]:
    """Every shown question answered as its kind requires (#3617, #3660).

    ``visible_slot_ids`` resolves the draft's family path itself, so this needs no
    ``path`` argument the way ``_get_family_path_errors``/``_get_vacancy_errors`` do.
    """
    from world.character_creation.models import OriginTemplateSlotChoice  # noqa: PLC0415
    from world.character_creation.questionnaire import (  # noqa: PLC0415
        DraftAnswers,
        visible_slot_ids,
    )

    answers = DraftAnswers.from_draft(draft)
    shown = visible_slot_ids(draft)
    slots = [s for s in template.questions if s.id in shown]
    choices_by_slot: dict[int, dict[int, OriginTemplateSlotChoice]] = {}
    for choice in OriginTemplateSlotChoice.objects.filter(slot__template=template, is_active=True):
        choices_by_slot.setdefault(choice.slot_id, {})[choice.id] = choice
    choice_ids_by_slot = {sid: set(cs) for sid, cs in choices_by_slot.items()}
    return [
        error
        for slot in slots
        if (error := _slot_prompt_error(slot, draft, answers, choices_by_slot, choice_ids_by_slot))
        is not None
    ]


def get_purse_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Final Touches stage.

    Distinctions are offered by CG chapter now (#3675), not picked as their own
    stage, so completion here is purely the purse: every prior stage already
    checks its own CG-point cost as it is spent, and this is the final check
    that the running total is still in balance.
    """
    remaining = draft.calculate_cg_points_remaining()
    if remaining < 0:
        return [f"CG points over budget by {abs(remaining)}"]
    return []


def draft_goal_point_rules(draft: CharacterDraft) -> GoalPointRules:
    """The total of goal points and the limit for one goal the draft's cards give (#5381).

    The same two numbers ``world.goals.services.get_goal_point_rules`` reads from a sheet,
    read here from the cards approval will write, since a draft has no sheet yet.
    """
    from world.character_creation.sheet_preview import draft_lever_totals  # noqa: PLC0415
    from world.goals.services import goal_point_limit_for, total_goal_points_for  # noqa: PLC0415
    from world.goals.types import GoalPointRules  # noqa: PLC0415
    from world.mechanics.constants import (  # noqa: PLC0415
        GOAL_POINTS_CATEGORY_NAME,
        GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
        GOAL_POINTS_TOTAL_TARGET_NAME,
    )

    levers = draft_lever_totals(draft, GOAL_POINTS_CATEGORY_NAME)
    return GoalPointRules(
        total=total_goal_points_for(levers.get(GOAL_POINTS_TOTAL_TARGET_NAME, 0)),
        limit=goal_point_limit_for(levers.get(GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, 0)),
    )


def get_goal_point_errors(draft: CharacterDraft) -> list[str]:
    """Return the Final Touches error for goals whose points no longer pass the check.

    The draft's save already refuses such goals (``_validate_goals``). This catches the
    draft whose cards changed afterwards: goals saved under a card that raised the total
    or the limit, and the card then dropped. A draft with no goals asks nothing.
    """
    from world.character_creation.services import draft_goal_rows  # noqa: PLC0415
    from world.goals.services import validate_goal_points  # noqa: PLC0415
    from world.goals.types import GoalError  # noqa: PLC0415

    rows = draft_goal_rows(draft)
    if not rows:
        return []
    rules = draft_goal_point_rules(draft)
    try:
        validate_goal_points([row.points for row in rows], total=rules.total, limit=rules.limit)
    except GoalError as exc:
        return [exc.user_message]
    return []


def get_path_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Path stage.

    Skill point allocation used to be validated here too (Stage was "Path &
    Skills"); it now lives under the Attributes & Skills stage — see
    ``get_skill_allocation_errors`` (#2426).
    """
    if not draft.selected_path:
        return ["Select a path"]
    return []


def get_skill_allocation_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for skill point allocation.

    Moved from the Path stage into the Attributes & Skills stage (#2426) —
    skills are now allocated alongside primary attributes, not path selection.
    """
    errors: list[str] = []
    try:
        draft.validate_path_skills()
    except serializers.ValidationError as exc:
        # Extract message(s) from DRF ValidationError
        if isinstance(exc.detail, list):
            errors.extend(str(d) for d in exc.detail)
        elif isinstance(exc.detail, str):
            errors.append(exc.detail)
        else:
            errors.append(str(exc.detail))
    return errors


def stat_value_error(stat_name: str, value: int) -> str | None:
    """Why ``value`` is not an allocatable stat, or None when it is (#5091).

    Stats allocate in stored units: STAT_MIN_VALUE to STAT_MAX_VALUE in steps of
    STAT_ALLOCATION_STEP (one stat point).
    """
    if not STAT_MIN_VALUE <= value <= STAT_MAX_VALUE or value % STAT_ALLOCATION_STEP:
        return (
            f"{stat_name} must be between {STAT_MIN_VALUE} and {STAT_MAX_VALUE}, "
            f"in steps of {STAT_ALLOCATION_STEP}."
        )
    return None


def get_attributes_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Attributes & Skills stage."""
    errors: list[str] = [*get_skill_allocation_errors(draft)]
    # `or {}`: a client that clears the key leaves it holding None (#5199).
    stats = draft.draft_data.get("stats") or {}

    # All 12 stats must exist
    missing = [s for s in REQUIRED_STATS if s not in stats]
    if missing:
        # Plain words, never the list of field names (#5199).
        # PLACEHOLDER: Apostate rewrite
        errors.append("Set your statistics")
        return errors  # Can't validate values if stats are missing

    # Validate each stat value
    for stat_name, value in stats.items():
        if stat_name not in REQUIRED_STATS:
            continue
        if not isinstance(value, int):
            errors.append(f"{stat_name} has invalid value")
        elif error := stat_value_error(stat_name, value):
            errors.append(error)

    # The stage list prints this line as written, so the noun agrees with its number (#5331).
    remaining = draft.calculate_points_remaining()
    points = "point" if abs(remaining) == 1 else "points"
    if remaining > 0:
        errors.append(f"{remaining} {points} remaining to allocate")
    elif remaining < 0:
        errors.append(f"{abs(remaining)} {points} over budget")

    return errors


def _get_form_trait_errors(draft: CharacterDraft) -> list[str]:
    """Required traits, and whether each form-trait pick is allowed (#2815, #5605).

    Every ``is_required`` trait for the species needs a selection, and every
    selected option must be one ``allowed_trait_options`` gives the draft: its
    species list or a color its parents add. A striking feature opens no colors
    (#5605, reversing the widened palette of ADR-0287). A striking feature left on a
    trait whose option was cleared is named, because a feature with no value cannot
    be striking.
    """
    from world.forms.models import SpeciesFormTrait  # noqa: PLC0415
    from world.roster.services.heredity import allowed_trait_options  # noqa: PLC0415

    species = draft.selected_species
    if species is None:
        return []
    errors: list[str] = []
    selections = draft.draft_data.get("form_traits") or {}

    # A vampire must fill what its Life Before Undeath requires too (#5612).
    layers = [layer.pk for layer in (species, draft.layered_base_species) if layer is not None]
    required_links = SpeciesFormTrait.objects.filter(
        species_id__in=layers, is_available_in_cg=True, is_required=True
    ).select_related("trait")
    errors.extend(
        f"Pick your character's {link.trait.display_name.lower()}"
        for link in required_links
        if not selections.get(link.trait.name)
    )

    # A striking feature's trait needs a value (#5283). The page offers only traits
    # that have one, so this is a row left behind when the option was cleared.
    striking_traits = {
        row.trait.name: row.trait.display_name
        for row in draft.striking_feature_rows()
        if row.trait_id is not None
    }
    errors.extend(
        f"Pick your character's {display.lower()}, or remove the striking feature"
        for name, display in sorted(striking_traits.items())
        if not selections.get(name)
    )

    if not selections:
        return errors

    # Legality is scoped per offered trait: a trait neither the species nor a
    # parent offers was never shown, and finalize skips it, so it is not checked.
    allowed = allowed_trait_options(
        species, get_draft_parent_lines(draft), draft.layered_base_species
    )
    legal_by_trait = allowed.legal_option_ids()
    traits = {trait.name: trait for trait in allowed.own}
    traits.update((entry.trait.name, entry.trait) for entry in allowed.inherited)
    for trait_name, option_id in selections.items():
        trait = traits.get(trait_name)
        if trait is None:
            continue
        if isinstance(option_id, int) and option_id not in legal_by_trait.get(trait.pk, set()):
            errors.append(
                f"{trait.display_name} selection is not available to your species or lineage"
            )
    # A second color and its pattern are checked against the same rule (#5611).
    from world.character_creation.coloring import coloring_errors  # noqa: PLC0415

    errors.extend(coloring_errors(draft, legal_by_trait, traits))
    return errors


def _get_height_errors(draft: CharacterDraft) -> list[str]:
    """What the height band and the exact height still need."""
    errors: list[str] = []
    if draft.height_band is None:
        errors.append("Select a height band")
    elif not draft.offered_height_bands().filter(pk=draft.height_band_id).exists():
        # A band a card opened, and the card has since been dropped (#5315).
        errors.append(f"{draft.height_band.display_name} is not open to you; pick another height")
    if draft.height_inches is None:
        errors.append("Set exact height")
    elif draft.height_band is not None:
        # The gender or the band's own range changed after the height was set.
        shortest, tallest = draft.height_band.inches_for(draft.selected_gender)
        if not shortest <= draft.height_inches <= tallest:
            errors.append(
                f"Height must be between {shortest} and {tallest} inches "
                f"for {draft.height_band.display_name}"
            )
    return errors


def get_appearance_errors(draft: CharacterDraft) -> list[str]:
    """Return validation errors for the Appearance stage."""
    from world.character_creation.offers import (  # noqa: PLC0415
        career_minimum_age,
        draft_max_age,
    )

    errors: list[str] = []
    youngest, oldest = career_minimum_age(draft), draft_max_age(draft)
    if draft.age is None:
        errors.append("Set your character's age")
    elif youngest > oldest:
        # The careers of the life need more years than the kind has lived (#5773).
        errors.append(f"Unpick a career or a rank: age can be at most {oldest} years")
    elif not youngest <= draft.age <= oldest:
        # The species, the beginning or a career changed after the age was set (#5773).
        errors.append(f"Age must be between {youngest} and {oldest} years")
    if draft.birthday_month is None or draft.birthday_day is None:
        errors.append("Pick your character's birthday")
    errors.extend(_get_height_errors(draft))
    if draft.build is None:
        errors.append("Select a build")
    errors.extend(_get_form_trait_errors(draft))
    return errors


def get_identity_errors(draft: CharacterDraft) -> list[str]:  # noqa: ARG001
    """Return validation errors for the Identity stage.

    Nothing here is required: the first name moved to the Origin stage (#4872) and
    concept, quote and description are the player's to leave blank. The draft stays
    in the parameter list so the stage table calls every validator the same way.
    """
    return []


# ---------------------------------------------------------------------------
# Magic stage validators
# ---------------------------------------------------------------------------


def _technique_personalization_errors(
    draft: CharacterDraft,
    *,
    technique_ids: list[int],
    available_techniques: list,
    selected_ids: set[int],
    resonance_id: int,
) -> list[str]:
    """Any creation-time personalization pick that's no longer on offer (#4099)."""
    from world.magic.services.creation_personalization import (  # noqa: PLC0415
        parse_personalization_picks,
        personalization_pick_errors,
    )

    personalization_picks = parse_personalization_picks(
        draft.draft_data.get(TECHNIQUE_PERSONALIZATIONS_KEY), technique_ids=technique_ids
    )
    if not personalization_picks:
        return []
    selected = [t for t in available_techniques if t.id in selected_ids]
    return personalization_pick_errors(
        personalization_picks,
        techniques=selected,
        resonance_id=resonance_id,
    )


def _affinity_picks_error(affinities: list[str], *, require_full_spread: bool) -> str | None:
    """Why these picks' affinity names are not one Primal feeling plus at most one other (#5231).

    The other pick is for what the character does to others and must be Celestial or Abyssal.
    A draft being saved partway (``require_full_spread`` false) may hold no Primal pick yet.
    """
    from world.magic.constants import (  # noqa: PLC0415
        AFFINITY_ABYSSAL,
        AFFINITY_CELESTIAL,
        AFFINITY_PRIMAL,
    )

    primal_count = affinities.count(AFFINITY_PRIMAL)
    if primal_count > 1:
        return "Pick one feeling."
    others = [name for name in affinities if name != AFFINITY_PRIMAL]
    outward = (AFFINITY_CELESTIAL, AFFINITY_ABYSSAL)
    if len(others) > 1 or any(name not in outward for name in others):
        return "Pick one resonance for what you do to others, or none."
    if primal_count == 0 and require_full_spread:
        return "Pick the feeling that gives you strength."
    return None


def resonance_weights_error(
    raw: object, weights: list[ResonanceWeight], *, require_full_spread: bool = True
) -> str | None:
    """Why the weighted resonance picks are not a valid spread of the creation points.

    ``require_full_spread=False`` lets a draft that is still being spread through (fewer
    than all the points placed) pass; spending more than the points is refused either way.
    It also lets a draft hold no Primal pick yet, since a second pick may be made first.

    A character draws strength from one Primal feeling, and may add one Celestial or
    Abyssal resonance for what she does to others (#5231).
    """
    from world.magic.models import Resonance  # noqa: PLC0415
    from world.magic.services.drift import get_drift_config  # noqa: PLC0415

    if not raw:
        return "Pick the feeling that gives you strength."
    if not isinstance(raw, list) or len(weights) != len(raw):
        return "Your resonance picks are not readable"
    ids = [pick.resonance_id for pick in weights]
    if len(set(ids)) != len(ids):
        return "Pick each resonance once"
    picked = list(Resonance.objects.filter(pk__in=ids).select_related("affinity"))
    if len(picked) != len(ids):
        return "Pick the feeling that gives you strength."
    affinity_error = _affinity_picks_error(
        [resonance.affinity.name for resonance in picked],
        require_full_spread=require_full_spread,
    )
    if affinity_error:
        return affinity_error
    if any(pick.weight < 1 for pick in weights):
        return "Give every resonance you pick at least 1 point"
    points = get_drift_config().creation_points
    spent = sum(pick.weight for pick in weights)
    if spent > points:
        return f"You have only {points} points to spread across your resonances"
    if require_full_spread and spent != points:
        return f"Spread exactly {points} points across your resonances"
    return None


def compute_magic_errors(draft: CharacterDraft) -> list[str]:  # noqa: C901
    """Compute validation errors for the Magic stage (Gift/technique picks, #2426).

    Gift-stage validation, in order (return-first style):
    1. Must have selected_tradition, one the draft's beginning offers (#5773).
    2. Must have selected_gift_id, and it must be one of the gifts available for
       the draft's (tradition, path) per ``cg_catalog.get_gift_options``.
    3. Must have >=1 selected_technique_ids, each drawn from the chosen gift's
       ready pool ∪ tradition-granted set ∪ the selected species' gift
       techniques, and no more than ``draft.starting_technique_picks``. An
       available technique without an action template is rejected as unfinished.
    4. Must have ``gift_resonance_weights`` (anchors the latent GIFT thread, #1620): distinct
       resonances that exist, each weighted at least 1, the weights summing to
       ``DriftConfig.creation_points`` (#5123), exactly one of them Primal and at most
       one more, Celestial or Abyssal (#5231). A draft saved under the old rule reads
       incomplete with that reason.
    5. A Tradition that teaches a combat style needs one of its styles chosen (#4921).

    The stage asks for no stat and no skill (#5394): "the anima check that is in CG is
    dated and is no longer used" (owner, 2026-12-01). The character's magic check rolls
    her Path's stats and skill, and her anima ritual is defined after creation.
    """
    from world.character_creation.magic_training import tradition_is_offered  # noqa: PLC0415
    from world.magic.services.cg_catalog import (  # noqa: PLC0415
        get_gift_options,
        get_species_technique_options,
        get_technique_options,
    )

    if not draft.selected_tradition:
        return ["Select a tradition"]
    if draft.selected_beginnings_id is not None and not tradition_is_offered(draft):
        return ["This tradition is not available for the selected beginning."]

    gift_id = draft.draft_data.get("selected_gift_id")
    if not gift_id:
        return ["Select a gift"]

    gift_options = get_gift_options(draft.selected_tradition, draft.selected_path)
    gift = next((g for g in gift_options if g.id == gift_id), None)
    if gift is None:
        return ["Select a valid gift for your tradition"]

    technique_ids = draft.draft_data.get("selected_technique_ids") or []
    if not technique_ids:
        return ["Select at least one technique"]

    technique_options = get_technique_options(
        draft.selected_path,
        gift,
        draft.selected_tradition,
        include_unready=True,
        exclude_gated=True,
    )
    available_techniques = [
        *technique_options.pool,
        *technique_options.tradition,
        *get_species_technique_options(
            draft.selected_species, draft.layered_base_species, include_unready=True
        ),
    ]
    available_ids = {technique.id for technique in available_techniques}
    selected_ids = set(technique_ids)
    if selected_ids - available_ids:
        return ["Selected technique is not available"]
    unfinished_ids = {
        technique.id for technique in available_techniques if not technique.action_template_id
    }
    if selected_ids & unfinished_ids:
        return ["Selected technique is unfinished (no action template)"]

    picks = draft.starting_technique_picks
    if len(technique_ids) > picks:
        return [f"You may select at most {picks} techniques"]

    # Resonances are required: they anchor the latent GIFT thread (#1620) and seed the
    # aura. Each pick must still RESOLVE: a stale id (pointing at a since-deleted
    # Resonance) is worthless to the grant-time resolver at finalize (#2971), so it
    # fails validation here rather than raising GiftResonanceUnresolvable at submit.
    raw_weights = draft.draft_data.get(GIFT_RESONANCE_WEIGHTS_KEY)
    weights = parse_resonance_weights(raw_weights)
    weights_error = resonance_weights_error(raw_weights, weights)
    if weights_error:
        return [weights_error]
    resonance_id = weights[0].resonance_id

    style_error = _combat_style_error(draft)
    if style_error:
        return [style_error]

    errors = _technique_personalization_errors(
        draft,
        technique_ids=technique_ids,
        available_techniques=available_techniques,
        selected_ids=selected_ids,
        resonance_id=resonance_id,
    )
    if errors:
        return errors[:1]

    return _magic_skill_allocation_errors(draft)


def _combat_style_error(draft: CharacterDraft) -> str | None:
    """A Tradition that teaches a style needs one of its styles chosen (#4921).

    A Tradition that teaches none skips the step.
    """
    from world.character_creation.magic_training import taught_styles  # noqa: PLC0415

    styles = taught_styles(draft)
    if draft.selected_combat_style_id is None:
        return "Choose a combat style" if styles.exists() else None
    if not styles.filter(pk=draft.selected_combat_style_id).exists():
        return "Choose a combat style your tradition teaches"
    return None


def _parse_magic_allocation(raw: object) -> dict[int, int] | None:
    """``draft_data["magic_skills"]`` as {skill id: value}, or None when malformed."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        return None
    parsed: dict[int, int] = {}
    for key, value in raw.items():
        if (
            not isinstance(key, str)
            or not key.isdecimal()
            or isinstance(value, bool)
            or not isinstance(value, int)
        ):
            return None
        parsed[int(key)] = value
    return parsed


def _magic_skill_allocation_errors(draft: CharacterDraft) -> list[str]:
    """The Magic skill allocation spends exactly the training pool, in tiers (#4659)."""
    from world.character_creation.magic_training import (  # noqa: PLC0415
        path_skill,
        training_skills,
    )
    from world.skills.models import SkillPointBudget  # noqa: PLC0415

    allocation = _parse_magic_allocation(draft.draft_data.get("magic_skills"))
    pool = draft.magic_training_pool
    if allocation is None:
        return ["Magic skills only"]
    if pool.required_spend <= 0 and not allocation:
        return []
    budget = SkillPointBudget.get_active_budget()
    step = budget.points_per_tier
    maximum = budget.max_skill_value
    # Another style's skill is not on the list: only the chosen style's is (#4921).
    if set(allocation) - set(training_skills(draft).values_list("pk", flat=True)):
        return ["Magic skills only"]
    if any(v < 0 or v > maximum or v % step for v in allocation.values()):
        return [f"Magic skill values go in steps of {step} up to {maximum}"]
    # The allocation is points spent. The Path's skill starts at PATH_SKILL_START, so
    # it takes that much less before it reaches the most a skill can hold (#5394).
    start = path_skill(draft)
    if start is not None:
        room = skill_headroom(maximum, PATH_SKILL_START)
        if allocation.get(start.pk, 0) > room:
            return [
                f"{start.name} starts at {PATH_SKILL_START} and goes up to {maximum}: "
                f"spend at most {room} on it"
            ]
    spent = sum(allocation.values())
    if spent > pool.total:
        return [f"Your magical training is over by {spent - pool.total}"]
    if spent < pool.required_spend:
        return [f"Spend all of your magical training: {pool.required_spend - spent} left"]
    return []


def _get_aspect_pick_errors(draft: CharacterDraft, family_template: HouseTemplate) -> list[str]:
    from world.societies.houses.creator import (  # noqa: PLC0415
        _validate_facet_picks,
        validate_patron_pick,
    )
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    raw = draft.draft_data.get("family_facet_picks") or {}
    if not isinstance(raw, dict) or any(not isinstance(values, list) for values in raw.values()):
        return ["Your family's choices could not be read"]
    try:
        picks = {int(key): [int(value) for value in values] for key, values in raw.items()}
    except (TypeError, ValueError):
        return ["Your family's choices could not be read"]
    try:
        _validate_facet_picks(template=family_template, facet_picks=picks)
        # the patron question is answered with a god, not an option (#5110)
        validate_patron_pick(
            template=family_template,
            patron_being_id=draft.draft_data.get(FAMILY_PATRON_BEING_ID),
        )
    except HousesServiceError as exc:
        return [exc.user_message]
    return []


def _own_family_organization_id(draft: CharacterDraft, path: str) -> int | None:
    if path != FamilyPath.CLAIMED or draft.family_id is None:
        return None
    from world.societies.houses.services import house_for_family  # noqa: PLC0415

    own_org = house_for_family(draft.family)
    return own_org.pk if own_org is not None else None


def _kin_vacancy_error(
    draft: CharacterDraft,
    reachable: object,
    own_org_id: int | None,
) -> str | None:
    from world.societies.constants import VACANCY_BASIS_KIN  # noqa: PLC0415

    if own_org_id is None:
        return None
    kin_offered = (
        reachable.filter(organization_id=own_org_id)
        .exclude(kin_pool__isnull=True, kin_node__isnull=True)
        .exists()
    )
    vacancy = draft.selected_vacancy
    if kin_offered and (
        vacancy is None
        or vacancy.organization_id != own_org_id
        or vacancy.basis != VACANCY_BASIS_KIN
    ):
        return "Choose your place in the family"
    return None


def _vacancy_gate_errors(
    draft: CharacterDraft,
    path: str,
    vacancy: object,
    reachable_any_state: object,
    own_org_id: int | None,
) -> list[str]:
    from world.societies.constants import (  # noqa: PLC0415
        VACANCY_BASIS_KIN,
        VACANCY_BASIS_RETAINER,
    )

    errors: list[str] = []
    if not reachable_any_state.filter(pk=vacancy.pk).exists():
        errors.append("That opening is not available to you")
    if vacancy.basis == VACANCY_BASIS_KIN and (
        path != FamilyPath.CLAIMED or vacancy.organization.family_id != draft.family_id
    ):
        errors.append("That place belongs to a family you are not joining")
    if (
        vacancy.basis == VACANCY_BASIS_RETAINER
        and own_org_id is not None
        and vacancy.organization_id == own_org_id
    ):
        errors.append("Choose your place in the family")
    if vacancy.basis == VACANCY_BASIS_KIN and (
        draft.claimed_kin_slot_id or draft.claimed_kin_pool_id
    ):
        errors.append("Your place in the family already covers your kin slot")
    return errors


def _get_vacancy_errors(draft: CharacterDraft, path: str) -> list[str]:
    from world.societies.vacancy_services import (  # noqa: PLC0415
        _open_filter,
        reachable_vacancies,
    )

    reachable_any_state = reachable_vacancies(draft, require_open=False)
    reachable = reachable_any_state.filter(_open_filter())
    own_org_id = _own_family_organization_id(draft, path)
    kin_error = _kin_vacancy_error(draft, reachable, own_org_id)
    if kin_error is not None:
        return [kin_error]
    vacancy = draft.selected_vacancy
    if vacancy is None:
        return []
    return _vacancy_gate_errors(draft, path, vacancy, reachable_any_state, own_org_id)
