from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import logging
import math
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Prefetch, Q, QuerySet

from world.forms.constants import AlternateSelfRevertKind, TransformationCause
from world.forms.models import (
    ActiveAlternateSelf,
    AlternateSelf,
    AppearanceChangeLog,
    Build,
    CharacterForm,
    CharacterFormState,
    CharacterFormValue,
    ConcealmentLevel,
    DisguiseKind,
    FormCombatProfile,
    FormTrait,
    FormTraitOption,
    FormType,
    HeightBand,
    PersonaTraitDescriptor,
    SpeciesFormTrait,
)
from world.forms.services.appearance import (
    apparent_height_inches,
    body_values,
    get_height_band,
    presented_traits,
    real_traits,
)
from world.forms.services.transformation import SCALE
from world.forms.types import PresentedTrait
from world.magic.constants import AcquisitionOrigin
from world.magic.models import CharacterTechnique
from world.mechanics.models import CharacterModifier, ModifierSource
from world.species.models import Species

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.combat.types import CompulsionAttempt
    from world.scenes.models import Persona


logger = logging.getLogger(__name__)


class NonCosmeticTraitError(ValueError):
    """Raised when a player tries to cosmetically self-edit a fixed trait.

    Carries a fixed ``user_message`` (per ``feedback_codeql_exceptions``) so the edit
    endpoint can surface a safe string without leaking internals.
    """

    user_message = "That feature can't be changed cosmetically."


class TraitNotBlendableError(ValueError):
    """Raised when a blend is attempted on a trait with no composite option (#2632)."""

    user_message = "Those can't be blended together."


class StyleNotKnownError(ValueError):
    """Raised when the acting character doesn't know an exotic option (#2632)."""

    user_message = "You don't know how to produce that look."


class RevertBlockedError(ValueError):
    """Raised when a character tries to revert an alternate self while not in
    control (rage/possession/charm/mind-control — any ``alters_behavior``
    condition is active). Carries a fixed ``user_message`` so the action/view
    can surface a safe string without leaking internals.
    """

    user_message = "You can't revert while not in control of yourself."


class AlternateSelfActiveError(ValueError):
    """Raised when assuming an alternate self while a *different* one is already
    active. Assumption over an active alt-self would orphan the active one's
    stat-suite (ModifierSource/CharacterModifier) and ability-suite
    (source-tagged CharacterTechnique) grants with no revert path to clean them.
    Revert the active alt-self first. Carries a fixed ``user_message`` so the
    action/view can surface a safe string without leaking internals.
    """

    user_message = "You are already wearing another alternate self. Revert first."


class FormOwnershipError(ValueError):
    """Raised when switching a character to a ``CharacterForm`` that doesn't
    belong to them (a cross-sheet ``AlternateSelf.form`` FK — bad seed/admin
    edit; the ``form`` FK has no cross-sheet DB guard). Carries a fixed
    ``user_message`` so the action/view can surface a safe string without
    leaking internals, instead of propagating an uncaught ``ValueError`` to a
    500. Mirrors ``ActivePersonaError`` on the persona facet.
    """

    user_message = "That isn't one of this character's forms."


_NO_ACTIVE_ALT_SELF_MSG = "No active alternate self to revert"


def get_apparent_form(character: Any) -> dict[FormTrait, FormTraitOption]:
    """The body as it is now: the active form plus temporary changes, trait to option."""
    sheet = character.character_sheet
    if sheet is None:
        return {}
    return {value.trait: value.option for value in body_values(sheet).values()}


def switch_form(character: Any, target_form: CharacterForm) -> None:
    """
    Switch a character to a different form.

    Args:
        character: The character to switch
        target_form: The form to switch to

    Raises:
        FormOwnershipError: If the form doesn't belong to this character
            (a cross-sheet ``AlternateSelf.form`` FK — surfaced with a safe
            ``user_message`` rather than a bare ``ValueError``).
    """
    if target_form.character_id != character.id:
        raise FormOwnershipError

    form_state, _ = CharacterFormState.objects.get_or_create(character=character.sheet_data)
    form_state.active_form = target_form
    form_state.save()


def revert_to_true_form(character: Any) -> None:
    """
    Revert a character to their true form.

    A character with no true form on record goes back to no active form, which is what
    they had before any shift.
    """
    true_form = CharacterForm.objects.filter(
        character_id=character.pk, form_type=FormType.TRUE
    ).first()
    if true_form is not None:
        switch_form(character, true_form)
        return
    form_state = CharacterFormState.objects.filter(character_id=character.pk).first()
    if form_state is not None:
        form_state.active_form = None
        form_state.save(update_fields=["active_form"])


def _grant_stat_suite(
    sheet: CharacterSheet,
    profile: FormCombatProfile,
    source: ModifierSource,
    multiplier: float,
) -> None:
    """Write one ``CharacterModifier`` per profile effect, scaled by ``multiplier``.

    The neutral multiplier (``isclose(multiplier, 1.0)``) is the identity case:
    the granted value equals ``effect.value`` exactly, preserving prior grants.
    Float equality is avoided via ``math.isclose`` (SonarCloud S1244); any other
    multiplier scales ``effect.value`` and divides by ``SCALE``.
    """
    for effect in profile.effects.all():
        if math.isclose(multiplier, 1.0):
            granted_value = effect.value
        else:
            granted_value = round(effect.value * multiplier / SCALE)
        CharacterModifier.objects.create(
            character=sheet,
            target=effect.target,
            value=granted_value,
            source=source,
        )


def _create_assumption_grants(
    sheet: CharacterSheet, alt: AlternateSelf, instance_value: float = 1.0
) -> ModifierSource | None:
    """Create the stat-suite and ability-suite grants for an assumed alt-self.

    One ``ModifierSource`` owns both the ``CharacterModifier`` rows (CASCADE)
    and any granted ``CharacterTechnique`` rows. A persona-only/form-only
    alt-self has no granted rows, so no source is created (and revert deletes
    none). Permanently-known techniques (existing rows with ``source=None``)
    are left untouched by the stacking guard.

    Stat values are scaled by ``alt.tuning_value`` (the per-character template
    factor) and ``instance_value`` (the per-assumption multiplier), then
    divided by ``SCALE``. The neutral case is identity: when the combined
    multiplier is ``1.0`` (no scaling requested), the granted value equals
    ``effect.value`` exactly, preserving existing grants.

    Formula::

        multiplier = (alt.tuning_value or 1) * instance_value
        value = effect.value if isclose(multiplier, 1.0)
                else round(effect.value * multiplier / SCALE)

    Returns the created ``ModifierSource``, or ``None`` when nothing was
    granted (persona-only alt-self, or a techniques-only alt-self whose
    techniques were all permanently known) — so no empty source leaks for
    revert to miss.
    """
    profile = alt.combat_profile
    has_techniques = alt.techniques.exists()
    if profile is None and not has_techniques:
        return None

    source = ModifierSource.objects.create(form_combat_profile=profile)
    granted_any = profile is not None

    # Stat-suite. ``_grant_stat_suite`` writes one ``CharacterModifier`` per
    # profile effect, scaled by the combined multiplier (identity when neutral).
    if profile is not None:
        multiplier = (alt.tuning_value or 1) * instance_value
        _grant_stat_suite(sheet, profile, source, multiplier)

    # Ability-suite with stacking guard. ``get_or_create`` returns
    # ``created=False`` for a permanently-known technique (existing row with
    # ``source=None``); only a freshly-granted row points at this source. If
    # every technique was already known and there's no profile, the source is
    # empty and revert (which finds sources via ``granted_techniques``) would
    # never reclaim it — drop it now so no empty source leaks.
    if has_techniques:
        # Never grant an ultimate (#4098) — the model's limit_choices_to keeps new
        # rows from naming one, but this filters any row that slipped in before
        # the flag (or a direct .add() bypassing the admin form's constraint).
        for technique in alt.techniques.filter(is_ultimate=False):
            _ct, created = CharacterTechnique.objects.get_or_create(
                character=sheet,
                technique=technique,
                defaults={"source": source, "origin": AcquisitionOrigin.ALTERNATE_SELF_GRANT},
            )
            if created:
                granted_any = True

    if not granted_any:
        source.delete()
        return None
    return source


#: The character whose change of face is already being watched, so a change made in two
#: steps (Audere leaves one self and takes another) counts as one change (#5403).
_WATCHED_SHEET: ContextVar[int | None] = ContextVar("watched_sheet", default=None)


def _watchers_of(sheet: CharacterSheet) -> list[Any]:
    """The conscious characters in the room who can perceive this character now."""
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    character = sheet.character
    room = character.location
    if room is None:
        return []
    return [
        other
        for other in room.contents
        if other != character
        and other.character_sheet is not None
        and can_act(other.character_sheet)
        and can_perceive(other, character)
    ]


@contextmanager
def _watched_change(sheet: CharacterSheet) -> Iterator[None]:
    """Whoever watches a transformation learns that the two faces are one person (#5403).

    Wraps a change of alternate self. Each watcher who could perceive the character before
    and after gets a ``PersonaDiscovery`` linking the face shown before to the face shown
    after, so watching a mask become another face never gives away the name behind it. A
    watcher who already knew who the face before was is linked to that face too. Someone who
    arrives later learns nothing. A mask or a disguise kit does not do this.
    """
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        active_persona_for_sheet,
        faces_known_as,
        record_persona_discovery,
    )

    if _WATCHED_SHEET.get() == sheet.pk:
        yield
        return
    before = active_persona_for_sheet(sheet)
    watchers = _watchers_of(sheet)
    token = _WATCHED_SHEET.set(sheet.pk)
    try:
        yield
    finally:
        _WATCHED_SHEET.reset(token)
    after = active_persona_for_sheet(sheet)
    if after.pk == before.pk:
        return
    for watcher in watchers:
        if can_perceive(watcher, sheet.character):
            viewer = watcher.character_sheet
            for face_id in faces_known_as(viewer, before):
                record_persona_discovery(Persona.objects.get(pk=face_id), after, viewer)


@transaction.atomic
def assume_alternate_self(
    sheet: CharacterSheet, alt: AlternateSelf, instance_value: float = 1.0
) -> ActiveAlternateSelf:
    """Assume an alternate self — swap in form/persona facets, create the
    stat-suite (ModifierSource + CharacterModifier rows) and ability-suite
    (source-tagged CharacterTechnique rows), set return anchors.

    NOT gated by ``in_control`` — you can assume (or be forced into) an
    alternate self while not in control. Idempotent on re-assume of the same
    alt-self (no-op; preserves existing return anchors). Raises
    ``AlternateSelfActiveError`` if a *different* alt-self is already active
    — revert it first (strictly-one-active, so grants never orphan).

    Source granularity: exactly one ``ModifierSource`` is created per
    assumption (using ``form_combat_profile=alt.combat_profile``). It owns both
    the stat ``CharacterModifier`` rows (CASCADE on source deletion) and any
    granted ``CharacterTechnique`` rows (tagged with the same source). A
    technique the character already permanently knows (existing
    ``CharacterTechnique`` row with ``source=None``) is left untouched by the
    stacking guard.

    Args:
        sheet: the character (CharacterSheet — the service convention).
        alt: the AlternateSelf grant to assume (caller already validated the
            repertoire gate).
        instance_value: per-assumption multiplier for the granted stat-suite
            (default 1.0 = no scaling).

    Returns the ActiveAlternateSelf row.
    """
    from world.scenes.services import set_active_persona  # noqa: PLC0415

    active, _ = ActiveAlternateSelf.objects.get_or_create(character=sheet)

    # Idempotent: re-assuming the same alt-self is a no-op.
    if active.alternate_self_id == alt.pk:
        return active

    # A *different* alt-self is already active. Assumption here would overwrite
    # ``active.alternate_self`` and the return anchors and create the new
    # alt-self's grants — but never clean the active one's ModifierSource /
    # CharacterModifier / source-tagged CharacterTechnique rows, orphaning them
    # with no revert path (reverting the new one later finds no active alt-self
    # to clean the prior one). Enforce strictly-one-active: revert first.
    if active.alternate_self_id is not None:
        raise AlternateSelfActiveError

    # Capture current return anchors (active form / active persona) before
    # overwriting them. If there's no active form state, default to true form.
    try:
        form_state = sheet.character.form_state
        current_form = form_state.active_form
    except CharacterFormState.DoesNotExist:
        current_form = None

    if current_form is not None:
        active.return_form = current_form
    else:
        # Try to set return anchor to true form if an active form state is absent.
        true_form = CharacterForm.objects.filter(character=sheet, form_type=FormType.TRUE).first()
        active.return_form = true_form

    active.return_persona = sheet.active_persona

    # Form facet.
    if alt.form is not None:
        switch_form(sheet.character, alt.form)

    # Persona facet.
    if alt.persona is not None:
        with _watched_change(sheet):
            set_active_persona(sheet, alt.persona)

    source = _create_assumption_grants(sheet, alt, instance_value=instance_value)
    # ``_create_assumption_grants`` may have written/updated ``CharacterTechnique``
    # rows (the ability-suite). Invalidate the character's technique-handler cache
    # per its mutation contract (``world/magic/handlers.py``: services that grant or
    # revoke a ``CharacterTechnique`` call ``handler.invalidate()`` afterwards) so
    # the weave picker / clash-opposition matcher see the granted techniques this
    # session. The cast gate itself reads the DB fresh, so cast availability is
    # unaffected; this is for the handler-cached read paths.
    sheet.character.techniques.invalidate()

    # Collect techniques newly granted by this assumption (tagged to this source).
    # Permanently-known techniques were left untouched by the stacking guard, so
    # they do not appear in CharacterTechnique rows under this source.
    if source is not None:
        granted_techniques = [
            ct.technique
            for ct in CharacterTechnique.objects.filter(source=source).select_related("technique")
        ]
    else:
        granted_techniques = []
    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415
    from world.achievements.discovery import announce_access_change  # noqa: PLC0415

    announce_access_change(
        sheet,
        gained=granted_techniques,
        lost=[],
        source=AccessChangeSource.ASSUMED_ALTERNATE_SELF,
    )

    active.alternate_self = alt
    # A fresh assumption is her own unless the Audere reveal marks it afterwards (#4731).
    active.assumed_at_audere = False
    active.save(
        update_fields=["alternate_self", "return_form", "return_persona", "assumed_at_audere"]
    )
    return active


@transaction.atomic
def revert_alternate_self(sheet: CharacterSheet) -> None:
    """Revert the active alternate self — restore return anchors, delete the
    granted stat-suite and ability-suite rows.

    The system entry point (Audere end, TALKED_DOWN): blocked while
    ``not sheet.in_control`` (rage/possession/charm) — raises ``RevertBlockedError``.
    A player's own revert goes through ``attempt_revert_form``, which rolls against a
    compulsion, holds an Audere talked-down self until someone reaches her, and otherwise
    reverts freely. Assumption is never blocked.
    Removing an alters_behavior condition does NOT call this — it re-derives
    ``in_control=True`` and unblocks a later self-revert.

    Raises:
        ValueError: if no active alternate self exists for this sheet.
        RevertBlockedError: if the character is not in control.
    """
    active = _active_alternate_self(sheet)

    # ``in_control`` is a plain property reading the character's
    # ``CharacterConditionHandler`` cache (invalidated by every condition
    # mutation service), so it always reflects current condition state — no
    # manual cache-pop needed here. A caller holding the sheet across a
    # condition change (rage clears → revert unblocks, the decoupled flow) reads
    # the fresh value on the next access.
    if not sheet.in_control:
        raise RevertBlockedError

    _revert(sheet, active)


def attempt_revert_form(sheet: CharacterSheet) -> CompulsionAttempt:
    """The player's entry point for changing back (#4802, #4887).

    Three cases, in order:

    1. The character carries a compulsion: they roll its resist check for
       ``REVERT_FORM`` and change back only when the roll lets them (an NPC changes back
       with no roll, since NPCs never roll). The roll is committed even when it fails.
    2. No compulsion, but Audere brought out the worn ``TALKED_DOWN`` self, its
       ``emergence_condition`` still holds the character and nobody has reached her yet:
       ``RevertBlockedError``. An ally's rally landing on that condition
       (``ConditionInstance.rallied``) or her own successful break-free (which ends it)
       lifts it (ruled 2026-11-12).
    3. Otherwise they change back at once. That covers a self she put on herself or one a
       compulsion forced: once the compulsion ends she is calmed and changes back even
       while its condition still runs (ruled 2026-11-01), and Charmed, Calm or any other
       alters_behavior condition never held her.

    A revert that fails during DECLARING needs nothing here: a compelled fighter with no
    declared action is covered by ``select_compelled_actions`` at the round lock.

    The system paths (Audere end, TALKED_DOWN) call ``revert_alternate_self`` and keep its
    ``in_control`` check, so a talked-down self never drops away on its own.

    Raises:
        ValueError: if no active alternate self exists for this sheet.
        RevertBlockedError: an Audere talked-down self that nobody has reached yet.
    """
    from world.combat.compulsion import resist_compulsion_now  # noqa: PLC0415
    from world.combat.types import CompulsionAttempt  # noqa: PLC0415
    from world.conditions.constants import CompulsionForbidden  # noqa: PLC0415
    from world.conditions.control_loss import has_compulsion  # noqa: PLC0415

    active = _active_alternate_self(sheet)
    character = sheet.character
    if has_compulsion(character):
        attempt = resist_compulsion_now(character, CompulsionForbidden.REVERT_FORM)
        if attempt.allowed:
            _revert(sheet, active)
        return attempt
    if _waiting_to_be_talked_down(sheet, active):
        raise RevertBlockedError
    _revert(sheet, active)
    return CompulsionAttempt(allowed=True, line="", check_result=None)


def _waiting_to_be_talked_down(sheet: CharacterSheet, active: ActiveAlternateSelf) -> bool:
    """Whether Audere's talked-down self still holds *sheet* until someone reaches her.

    Held while an instance of its emergence condition is active and no ally's rally has
    landed on it (``ConditionInstance.rallied``). A broken-free condition is gone.
    """
    alt = active.alternate_self
    if alt.revert_kind != AlternateSelfRevertKind.TALKED_DOWN or not active.assumed_at_audere:
        return False
    return any(
        inst.condition_id == alt.emergence_condition_id and not inst.rallied
        for inst in sheet.character.conditions.active()
    )


def _active_alternate_self(sheet: CharacterSheet) -> ActiveAlternateSelf:
    """The sheet's active alternate-self row; ValueError when none is worn."""
    try:
        active = ActiveAlternateSelf.objects.select_related("return_form").get(character=sheet)
    except ActiveAlternateSelf.DoesNotExist as exc:
        raise ValueError(_NO_ACTIVE_ALT_SELF_MSG) from exc
    if active.alternate_self_id is None:
        raise ValueError(_NO_ACTIVE_ALT_SELF_MSG)
    return active


@transaction.atomic
def _revert(sheet: CharacterSheet, active: ActiveAlternateSelf) -> None:
    """Revert *active* with no control check; the callers decide whether it may happen."""
    from world.scenes.services import set_active_persona  # noqa: PLC0415

    # Restore form facet.
    if active.return_form is not None:
        switch_form(sheet.character, active.return_form)
    else:
        revert_to_true_form(sheet.character)

    # Restore persona facet. Symmetric with the form facet's ``else`` above:
    # ``return_persona`` is NULL when the character was on their implicit PRIMARY
    # (NULL ⇒ primary via ``active_persona_for_sheet``) at assume time — restore
    # explicitly to the PRIMARY persona row rather than leaving the assumed alt
    # persona stuck on. ``set_active_persona`` validates ownership, so this stays
    # within the character's own faces. (Previously this branch was skipped when
    # ``return_persona`` was NULL, so reverting an alt-self assumed from the
    # implicit-primary state left ``active_persona`` stuck on the alt persona.)
    with _watched_change(sheet):
        if active.return_persona is not None:
            set_active_persona(sheet, active.return_persona)
        else:
            set_active_persona(sheet, sheet.primary_persona)

    # Delete the assumption source(s). Because CharacterTechnique.source is
    # SET_NULL, deleting the source alone would NULL out granted techniques and
    # turn temporary grants permanent; delete granted rows first. Symmetric with
    # assume: a source exists only when profile or techniques were granted.
    alt = active.alternate_self
    if alt.combat_profile is not None:
        sources = ModifierSource.objects.filter(form_combat_profile=alt.combat_profile)
    elif alt.techniques.exists():
        sources = ModifierSource.objects.filter(
            granted_techniques__character=sheet,
            granted_techniques__technique__in=alt.techniques.all(),
        ).distinct()
    else:
        sources = ModifierSource.objects.none()

    # Collect the techniques about to be reclaimed BEFORE deletion so we can
    # announce them afterwards. Only technique rows (CharacterTechnique) are
    # collected; stat rows (CharacterModifier) are dropped via CASCADE on source.
    reclaimed_techniques = [
        ct.technique
        for ct in CharacterTechnique.objects.filter(source__in=sources).select_related("technique")
    ]

    for source in sources:
        CharacterTechnique.objects.filter(source=source).delete()
        source.delete()

    # ``CharacterTechnique`` rows for the assumption's ability-suite were just
    # deleted above. Invalidate the technique-handler cache so the weave picker /
    # clash-opposition matcher drop the reclaimed techniques this session — same
    # mutation contract as the assume path. Idempotent when no rows changed.
    sheet.character.techniques.invalidate()

    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415
    from world.achievements.discovery import announce_access_change  # noqa: PLC0415

    announce_access_change(
        sheet,
        gained=[],
        lost=reclaimed_techniques,
        source=AccessChangeSource.REVERTED_ALTERNATE_SELF,
    )

    # Clear the active alt-self placeholder.
    active.alternate_self = None
    active.return_form = None
    active.return_persona = None
    active.assumed_at_audere = False
    active.save(
        update_fields=["alternate_self", "return_form", "return_persona", "assumed_at_audere"]
    )


def get_cg_form_options(
    species: Species, base_species: Species | None = None
) -> dict[FormTrait, list[FormTraitOption]]:
    """
    Get available form trait options for character creation.

    Returns traits this species has in CG with their available options.
    Options are filtered by the SpeciesFormTrait.allowed_options field -
    if empty, all options are available; if set, only those options show.

    Walks the species + ancestor chain so a form trait authored on a parent
    species (e.g. Khati) is visible to its subspecies (e.g. Vulpi).

    A trait's ``unnatural_option`` (#3739) is never in the CG palette, whatever
    ``allowed_options`` says: it is the umbrella value for a colour no species
    carries, and a character takes it only from a parent who has it recorded
    (``world.roster.services.heredity.allowed_trait_options``, #5605).

    A layered species with a base (#5612) offers both layers' traits, and the base
    species comes first in the chain, so a trait both list (hair, eyes, skin) takes the
    base species' colors: a Human Vampire picks from the Human colors and also gets a
    trait only the Vampire row has.
    """
    from world.species.layers import species_layers  # noqa: PLC0415

    result: dict[FormTrait, list[FormTraitOption]] = {}

    # Get traits available for this species (and ancestors) in CG
    species_pks = [s.pk for s in species_layers(species, base_species)]
    species_traits = (
        SpeciesFormTrait.objects.filter(species_id__in=species_pks, is_available_in_cg=True)
        .select_related("trait")
        .prefetch_related(
            Prefetch(
                "allowed_options",
                queryset=FormTraitOption.objects.order_by("sort_order", "display_name"),
                to_attr="cached_allowed_options",
            ),
            Prefetch(
                "trait__options",
                queryset=FormTraitOption.objects.order_by("sort_order", "display_name"),
                to_attr="cached_options",
            ),
        )
    )

    # The nearest species in the chain that lists options decides a trait's palette. A
    # row with an empty list falls through to its parent, so a subspecies row that only
    # makes a trait available keeps its parent's list, and a subspecies that lists its
    # own narrows its parent's. Only a trait no species in the chain lists offers every
    # option. Before this, whichever row the query returned last won, so Sylv'alfar got
    # every Elf skin tone over its own seven.
    depth = {pk: index for index, pk in enumerate(species_pks)}
    nearest_first = sorted(species_traits, key=lambda row: depth[row.species_id])
    for species_trait in nearest_first:
        trait = species_trait.trait
        if trait in result:
            continue
        listed = next(
            (
                row
                for row in nearest_first
                if row.trait_id == trait.pk and row.cached_allowed_options
            ),
            species_trait,
        )
        result[trait] = [
            opt for opt in listed.get_available_options() if opt.pk != trait.unnatural_option_id
        ]

    return result


def create_true_form(character: Any, selections: dict[FormTrait, FormTraitOption]) -> CharacterForm:
    """
    Create the true form for a character during character creation.

    Args:
        character: The character to create the form for
        selections: Dict mapping traits to selected options

    Returns:
        The created CharacterForm

    Raises:
        ValueError: If a true form already exists for this character
    """
    if CharacterForm.objects.filter(character_id=character.pk, form_type=FormType.TRUE).exists():
        msg = "Character already has a true form"
        raise ValueError(msg)

    # Create the form
    form = CharacterForm.objects.create(
        character=character.sheet_data,
        form_type=FormType.TRUE,
        is_player_created=False,
    )

    # Create form values; the initial value is also the natural baseline.
    for trait, option in selections.items():
        CharacterFormValue.objects.create(
            form=form, trait=trait, option=option, natural_option=option
        )

    # Create/update form state
    CharacterFormState.objects.update_or_create(
        character=character.sheet_data, defaults={"active_form": form}
    )

    return form


# --- Appearance editing & presentation (slice 1) ---


def _true_form(character: Any) -> CharacterForm:
    """The character's real/true form. Raises if character creation never ran."""
    return CharacterForm.objects.get(character_id=character.pk, form_type=FormType.TRUE)


def _blend_component(
    value: CharacterFormValue, trait: FormTrait, new_option: FormTraitOption
) -> None:
    """Fold ``new_option`` into ``value`` as a blend component (#2632).

    First blend seeds the current option as the base component, then appends
    the new color; the value itself moves to the trait's composite option.
    Blending a color already in the mix is a no-op on components.
    """
    if value.option_id == new_option.id and not value.components.exists():
        return  # blending a color onto itself: nothing to mix
    _seed_base_component(value)
    _append_blend_component(value, new_option)
    if value.option_id != trait.composite_option_id:
        value.option = trait.composite_option
        value.save(update_fields=["option"])


def _seed_base_component(value: CharacterFormValue) -> None:
    """Seed the base component for a blend — the option the value held before.

    Creates a ``FormValueComponent`` with sort_order 0 pointing at the value's
    current option. No-op when components already exist (blend-in-progress).

    A value showing a natural mix (#5611: two natural colors under a pattern, the value
    on the composite option with no components) seeds one component per natural color
    instead, so a dye blended over auburn hair with blonde streaks reads
    "Auburn-Blonde-Blue" and not as the dye alone.

    Args:
        value: The ``CharacterFormValue`` being blended.
    """
    from world.forms.models import FormValueComponent  # noqa: PLC0415
    from world.forms.services.coloring import natural_colors_showing  # noqa: PLC0415

    if value.components.exists():
        return
    # Only a mix can hold a natural pattern, so only a mix is asked for its colors.
    mixed = value.option_id == value.trait.composite_option_id
    natural = natural_colors_showing(value) if mixed else []
    base_options = list(dict.fromkeys(row.option for row in natural)) or [value.option]
    for order, option in enumerate(base_options):
        FormValueComponent.objects.create(value=value, option=option, sort_order=order)


def _append_blend_component(value: CharacterFormValue, new_option: FormTraitOption) -> None:
    """Append a new option as a blend component if not already present.

    Adds a ``FormValueComponent`` at the next sort order. No-op when the option
    is already in the component mix.

    Args:
        value: The ``CharacterFormValue`` being blended.
        new_option: The ``FormTraitOption`` to append.
    """
    from world.forms.models import FormValueComponent  # noqa: PLC0415

    if not value.components.filter(option=new_option).exists():
        next_order = value.components.count()
        FormValueComponent.objects.create(value=value, option=new_option, sort_order=next_order)


def _apply_option(
    form: CharacterForm, trait: FormTrait, new_option: FormTraitOption, *, blend: bool
) -> tuple[CharacterFormValue, FormTraitOption | None]:
    """Move the trait to `new_option`, returning the value and what it was before.

    Blending onto an existing value mixes the two into the trait's composite option;
    blending onto a brand-new value has nothing to mix with, so the "blend" is just
    the colour itself and components stay empty. A non-blend change replaces the
    whole look, so stale components go.
    """
    value, created = CharacterFormValue.objects.get_or_create(
        form=form,
        trait=trait,
        defaults={"option": new_option, "natural_option": new_option},
    )
    if created:
        return value, None
    from_option = value.option
    if blend:
        _blend_component(value, trait, new_option)
        return value, from_option
    if value.option_id != new_option.id:
        value.option = new_option
        value.save(update_fields=["option"])
    value.components.all().delete()
    return value, from_option


def clear_trait_descriptor(persona: Persona, trait: FormTrait) -> None:
    """Remove a face's free text for one trait.

    A row that also has a shown option keeps the option and loses only the text (#5403).
    """
    row = PersonaTraitDescriptor.objects.filter(persona=persona, trait=trait).first()
    if row is None:
        return
    if row.option_id is None:
        row.delete()
        return
    row.text = ""
    row.save(update_fields=["text"])


def _apply_descriptor(
    persona: Persona, trait: FormTrait, descriptor: str | None
) -> tuple[str, str]:
    """Update the persona's free-text descriptor, returning (before, after).

    `descriptor=None` leaves it untouched; `descriptor=""` clears it, so the render
    falls back to the normalized value.
    """
    existing = PersonaTraitDescriptor.objects.filter(persona=persona, trait=trait).first()
    from_text = existing.text if existing else ""
    if descriptor is None:
        return from_text, from_text
    cleaned = descriptor.strip()
    if not cleaned:
        clear_trait_descriptor(persona, trait)
        return from_text, ""
    PersonaTraitDescriptor.objects.update_or_create(
        persona=persona, trait=trait, defaults={"text": cleaned}
    )
    return from_text, cleaned


def change_appearance(  # noqa: PLR0913
    character: Any,
    trait: FormTrait,
    new_option: FormTraitOption,
    *,
    persona: Persona,
    descriptor: str | None = None,
    note: str = "",
    actor_persona: Persona | None = None,
    blend: bool = False,
) -> CharacterFormValue:
    """Cosmetically edit one trait of the character's real form (hair dye, restyle).

    A real, in-place change — not a disguise. Only ``is_cosmetic`` traits are editable;
    the natural baseline is preserved, the active persona's descriptor is updated, and
    the change is logged for roster continuity. ``descriptor=None`` leaves the descriptor
    untouched; ``descriptor=""`` clears it (render falls back to the normalized value).

    ``blend=True`` (#2632) ADDS ``new_option`` to the current look instead of
    replacing it: the value moves to the trait's ``composite_option`` (multihued
    hair, mismatched eyes) and the ACTUAL components are kept as ordered
    ``FormValueComponent`` rows — so the normalized layer renders "red-green"
    (honest under descriptor concealment) rather than the umbrella word alone.
    A non-blend change clears any components (you dyed over the whole look).
    Raises ``TraitNotBlendableError`` when the trait has no composite option.
    """
    if not trait.is_cosmetic:
        raise NonCosmeticTraitError
    if new_option.trait_id != trait.id:
        msg = "Option does not belong to this trait"
        raise ValueError(msg)
    if blend and trait.composite_option_id is None:
        raise TraitNotBlendableError

    form = _true_form(character)
    value, from_option = _apply_option(form, trait, new_option, blend=blend)
    from_text, to_text = _apply_descriptor(persona, trait, descriptor)

    AppearanceChangeLog.objects.create(
        form=form,
        persona=persona,
        trait=trait,
        from_option=from_option,
        to_option=new_option,
        from_text=from_text,
        to_text=to_text,
        actor_persona=actor_persona or persona,
        note=note,
    )
    return value


def reset_trait_to_natural(
    character: Any,
    trait: FormTrait,
    *,
    persona: Persona,
    actor_persona: Persona | None = None,
    note: str = "",
) -> CharacterFormValue:
    """Restore one trait to its natural (origin) value — "wash out the dye."

    The blend components go too (#5611). They are the dyed look, and a value whose
    natural coloring is a mix sits on the composite option both before and after a dye
    is blended over it, so the components are the only sign of that dye. The natural
    colors (``NaturalColor``) are never touched, so the whole natural coloring shows
    again.
    """
    form = _true_form(character)
    value = CharacterFormValue.objects.get(form=form, trait=trait)
    if value.natural_option_id is None:
        return value
    blended = value.components.exists()
    if value.option_id == value.natural_option_id and not blended:
        return value
    from_option = value.option
    if blended:
        value.components.all().delete()
    if value.option_id != value.natural_option_id:
        value.option = value.natural_option
        value.save(update_fields=["option"])
    AppearanceChangeLog.objects.create(
        form=form,
        persona=persona,
        trait=trait,
        from_option=from_option,
        to_option=value.natural_option,
        from_text="",
        to_text="",
        actor_persona=actor_persona or persona,
        note=note or "reset to natural",
    )
    return value


class NotADisguiseError(ValueError):
    """Raised when a form offered as a disguise overlay isn't a DISGUISE form (#1110).

    Carries a fixed ``user_message`` (per ``feedback_codeql_exceptions``).
    """

    user_message = "That isn't a disguise you can put on."


def apply_disguise(
    character: Any,
    disguise_form: CharacterForm,
    *,
    kind: DisguiseKind = DisguiseKind.MUNDANE,
    concealment_level: ConcealmentLevel = ConcealmentLevel.NONE,
) -> CharacterFormState:
    """Paint a fake overlay over the character's real form (#1110).

    The real form is preserved beneath; presentation swaps in the overlay's traits for viewers
    who haven't pierced it (the pierce *contest* is the senior dev's domain). ``kind`` records how
    it's pierced (mundane → perception, magical → dispel). ``concealment_level`` controls what an
    unpierced viewer sees (#1272): NONE = full trait + descriptor, DESCRIPTOR = value only,
    FULL = nothing. Single-slot: applying a new overlay replaces any current one. The disguise
    form must belong to ``character`` and be a DISGUISE.

    The kit behind the overlay is the disguise form's own ``kit_instance`` (#5403), which
    ``identification_difficulty`` reads for the kit-quality bonus (#2249); a form with no kit
    is a narrative disguise and earns no bonus.
    """
    if disguise_form.character_id != character.id:
        msg = "Cannot wear a disguise belonging to another character"
        raise ValueError(msg)
    if disguise_form.form_type != FormType.DISGUISE:
        raise NotADisguiseError

    disguise_form.concealment_level = concealment_level
    disguise_form.save(update_fields=["concealment_level"])
    form_state, _ = CharacterFormState.objects.get_or_create(character=character.sheet_data)
    form_state.active_fake_overlay = disguise_form
    form_state.overlay_kind = kind
    form_state.save(update_fields=["active_fake_overlay", "overlay_kind"])
    return form_state


def remove_disguise(character: Any) -> None:
    """Drop the active fake overlay — the real form presents again (#1110). Idempotent."""
    try:
        form_state = character.form_state
    except CharacterFormState.DoesNotExist:
        return
    if form_state.active_fake_overlay_id is None and not form_state.overlay_kind:
        return
    form_state.active_fake_overlay = None
    form_state.overlay_kind = ""
    form_state.save(update_fields=["active_fake_overlay", "overlay_kind"])


def get_presented_appearance(character: Any, *, pierced: bool = False) -> list[PresentedTrait]:
    """The form traits a viewer reads, for telnet and web.

    A thin name over the one resolver (``world.forms.services.appearance``). ``pierced`` is the
    owner's and staff's read of the real body, with no mask, kit or cover.
    """
    sheet = character.character_sheet
    if sheet is None:
        return []
    return real_traits(sheet) if pierced else presented_traits(sheet)


# --- Height/Build Service Functions ---


def calculate_weight(height_inches: int, build: Build) -> int:
    """
    Calculate weight in pounds from height and build.

    Weight = height_inches × build.weight_factor, clamped by band bounds.
    """
    raw_weight = int(height_inches * build.weight_factor)

    # Get the height band to check for weight bounds, which are the same for every gender
    band = get_height_band(height_inches)
    if band:
        if band.weight_max is not None:
            raw_weight = min(raw_weight, band.weight_max)
        if band.weight_min is not None:
            raw_weight = max(raw_weight, band.weight_min)

    return raw_weight


def get_apparent_height(character: Any) -> tuple[int, HeightBand | None]:
    """
    Get the apparent height for a character including trait modifiers.

    A trait that is hidden, covered or replaced by a kit disguise adds nothing (#5403).

    Returns (apparent_height_inches, height_band), (0, None) when no height shows.
    """
    sheet = character.character_sheet
    apparent_height = apparent_height_inches(sheet) if sheet is not None else None
    if apparent_height is None:
        return (0, None)

    return (apparent_height, get_height_band(apparent_height, sheet.gender))


def get_apparent_build(character: Any) -> Build | None:
    """
    Get the apparent build for a character.

    Returns None if no build set or if height band hides build.
    """
    try:
        build = character.sheet_data.build
    except AttributeError:
        return None

    if build is None:
        return None

    # Check if height band hides build
    _apparent_height, band = get_apparent_height(character)
    if band and band.hide_build:
        return None

    return build


def get_cg_height_bands(extra_bands: int = 0) -> QuerySet[HeightBand]:
    """Get height bands available in character creation.

    ``extra_bands`` (#5315) opens that many more bands above the tallest band players may
    normally pick, the next ones up by height, for a character whose cards give a taller
    height band bonus. Bands below the tallest selectable one are never opened by it.
    """
    selectable = HeightBand.objects.filter(is_cg_selectable=True)
    if extra_bands <= 0:
        return selectable
    tallest = max((band.max_inches for band in selectable), default=0)
    taller_ids = list(
        HeightBand.objects.filter(is_cg_selectable=False, min_inches__gt=tallest)
        .order_by("min_inches", "sort_order")
        .values_list("pk", flat=True)[:extra_bands]
    )
    return HeightBand.objects.filter(Q(is_cg_selectable=True) | Q(pk__in=taller_ids))


def get_cg_builds() -> QuerySet[Build]:
    """Get builds available in character creation."""
    return Build.objects.filter(is_cg_selectable=True)


# --- Exotic style knowledge (#2632) ---


def knows_style(character_sheet: Any, option: FormTraitOption) -> bool:
    """True when the sheet may produce ``option`` (ungated options always may)."""
    from world.forms.models import CharacterKnownStyle  # noqa: PLC0415

    if not option.requires_teaching:
        return True
    return CharacterKnownStyle.objects.filter(
        character_sheet=character_sheet, option=option
    ).exists()


def learn_style(
    character_sheet: Any, option: FormTraitOption, *, taught_by_label: str = ""
) -> None:
    """Grant knowledge of an exotic option — 'learned by having it done' (#2632).

    Idempotent. Ungated options are a no-op (nothing to learn).
    """
    from world.forms.models import CharacterKnownStyle  # noqa: PLC0415

    if not option.requires_teaching:
        return
    CharacterKnownStyle.objects.get_or_create(
        character_sheet=character_sheet,
        option=option,
        defaults={"taught_by_label": taught_by_label},
    )


def _alternate_self_is_hers(sheet: CharacterSheet, alt: AlternateSelf) -> bool:
    """Whether the self's form and persona both belong to ``sheet``.

    Checked before taking her out of a worn self, so bad staff data never leaves her in
    her true form with a half-applied swap.
    """
    if alt.form_id is not None and alt.form.character_id != sheet.pk:
        return False
    return alt.persona_id is None or alt.persona.character_sheet_id == sheet.pk


def assume_alternate_self_for_audere(sheet: CharacterSheet, alt: AlternateSelf) -> bool:
    """Put her in the alternate self whose reveal card she chose at Audere (#4731).

    ``choose_ultimate`` registers this with ``transaction.on_commit`` (robust), so it runs
    only after the choice is durable, and nothing here undoes the choice, the readied
    ultimate or Audere. The self is marked ``assumed_at_audere`` so Audere's end reverts
    it when its ``revert_kind`` is AUTOMATIC. A TALKED_DOWN self also takes its emergence
    condition; if that does not land (immunity, stacking) a warning is logged, because
    nothing then stops her reverting at will.

    The self she already wears is left as it is, unmarked: she put it on herself. A
    different worn self is reverted first, in its own savepoint; when that revert is
    refused because she is not in control, she is told why and the chosen self does not
    come out. Any other forms refusal (bad staff data: a form or persona she does not own)
    is logged, never raised. Returns True when she assumed the chosen self.

    The room is sent one list, after the swap, never the face between the two selves
    (#5403).
    """
    from world.conditions.services import apply_condition  # noqa: PLC0415
    from world.forms.services.transformation import trigger_transformation  # noqa: PLC0415
    from world.scenes.place_services import single_room_list  # noqa: PLC0415
    from world.scenes.services import ActivePersonaError  # noqa: PLC0415

    active = (
        ActiveAlternateSelf.objects.filter(character=sheet)
        .select_related("alternate_self__persona")
        .first()
    )
    worn = None if active is None else active.alternate_self
    if worn is not None and worn.pk == alt.pk:
        return False
    if not _alternate_self_is_hers(sheet, alt):
        logger.warning(
            "Audere cannot bring out alternate self %s for %s: its form or persona is not "
            "hers (#4731).",
            alt,
            sheet.character,
        )
        return False
    with single_room_list(sheet), _watched_change(sheet):
        if worn is not None:
            try:
                with transaction.atomic():
                    revert_alternate_self(sheet)
            except RevertBlockedError:
                sheet.character.msg(
                    f"You cannot leave {worn.shown_name} while not in control of yourself, "
                    f"so {alt.shown_name} does not come out."
                )
                return False
            except (AlternateSelfActiveError, FormOwnershipError, ActivePersonaError):
                logger.warning(
                    "Audere could not take %s out of alternate self %s for %s (#4731).",
                    sheet.character,
                    worn,
                    alt,
                    exc_info=True,
                )
                return False
        try:
            with transaction.atomic():
                assumed = trigger_transformation(sheet, alt, cause=TransformationCause.AUDERE)
                assumed.assumed_at_audere = True
                assumed.save(update_fields=["assumed_at_audere"])
                if alt.revert_kind == AlternateSelfRevertKind.TALKED_DOWN:
                    applied = apply_condition(
                        target=sheet.character, condition=alt.emergence_condition
                    )
                    if not applied.success:
                        logger.warning(
                            "Audere put %s in alternate self %s but its emergence condition "
                            "%s did not apply (%s); she can revert at will (#4731).",
                            sheet.character,
                            alt,
                            alt.emergence_condition,
                            applied.message,
                        )
        except (AlternateSelfActiveError, FormOwnershipError, ActivePersonaError):
            logger.warning(
                "Audere could not put %s in alternate self %s (#4731); the choice stands.",
                sheet.character,
                alt,
                exc_info=True,
            )
            return False
    sheet.character.msg(f"You assume {alt.shown_name}.")
    return True


def _audere_selves_to_revert() -> QuerySet[ActiveAlternateSelf]:
    """Worn selves taken on through the Audere reveal that revert on their own."""
    return ActiveAlternateSelf.objects.filter(
        assumed_at_audere=True,
        alternate_self__revert_kind=AlternateSelfRevertKind.AUTOMATIC,
    ).select_related("character", "alternate_self")


def revert_audere_alternate_self(sheet: CharacterSheet) -> bool:
    """Revert the self she took on through the Audere reveal, when Audere ends (#4731).

    Called by ``end_audere``; a no-op unless the worn self is
    marked ``assumed_at_audere`` and is AUTOMATIC. A self she put on herself stays, a
    talked-down one stays, and a blocked revert (not in control) is left as it is. Runs
    in its own savepoint and never raises the forms refusals, so encounter cleanup is
    never rolled back by it. Returns True when the revert happened.
    """
    active = _audere_selves_to_revert().filter(character=sheet).first()
    if active is None:
        return False
    return _revert_audere_self(sheet, active.alternate_self)


def revert_audere_alternate_selves(sheet_ids: list[int]) -> None:
    """Revert every Audere-assumed AUTOMATIC self worn among ``sheet_ids``, in one query.

    The fight-end sibling of ``revert_audere_alternate_self`` (#4731): encounter cleanup
    calls it once for all participants, covering an Audere that ran out mid-fight on a
    round duration and a self taken on at an Audere Majora Crossing, so participants
    wearing no such self cost nothing.
    """
    for active in _audere_selves_to_revert().filter(character_id__in=sheet_ids):
        _revert_audere_self(active.character, active.alternate_self)


def _revert_audere_self(sheet: CharacterSheet, alt: AlternateSelf) -> bool:
    """Revert ``sheet`` out of ``alt``, logging any refusal."""
    from world.scenes.services import ActivePersonaError  # noqa: PLC0415

    try:
        with transaction.atomic():
            revert_alternate_self(sheet)
    except RevertBlockedError:
        logger.info(
            "Audere ended but %s is not in control; alternate self %s stays until reverted.",
            sheet.character,
            alt,
        )
        return False
    except (AlternateSelfActiveError, FormOwnershipError, ActivePersonaError):
        logger.warning(
            "Audere ended but %s could not leave alternate self %s (#4731).",
            sheet.character,
            alt,
            exc_info=True,
        )
        return False
    return True
