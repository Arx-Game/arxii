"""Species-gift + starting-language provisioning (#1580 ADR-0050; #2993 ADR-0214).

Called from CG finalize (`character_creation.services.finalize_magic_data`).
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING

from django.utils import timezone

from world.conditions.services import (
    advance_condition_severity,
    apply_condition,
    apply_condition_once,
    decay_condition_severity,
    remove_condition,
)
from world.scenes.round_services import ensure_round_for_acute_condition
from world.species.models import SpeciesGiftGrant
from world.species.sun_constants import SUN_ALLERGY_SLUG, SUN_BANE_SLUG

if TYPE_CHECKING:
    from collections.abc import Sequence

    from world.character_creation.models import Beginnings
    from world.character_sheets.models import CharacterSheet
    from world.distinctions.models import Distinction
    from world.magic.models.affinity import Resonance
    from world.magic.models.gifts import CharacterGift
    from world.species.models import Language, Species

logger = logging.getLogger(__name__)


def run_reconcile_safely(character, reconcile, label: str) -> None:
    """Best-effort celestial reconcile for hook/cron call sites (#2846/#2845).

    Skips non-characters cheaply; isolates any reconcile failure so an equip,
    position change, or cron sweep never breaks on a bad row. Log-and-continue
    is the interim policy (#1164) — never a silent suppress. Shared by the sun
    and moon wrappers so the broad guard exists exactly once.
    """
    try:
        sheet = character.character_sheet
    except AttributeError:
        return
    if sheet is None:
        return
    try:
        reconcile(character)
    except Exception:  # the ONE ratcheted broad guard shared by every hook site
        logger.exception("%s reconcile failed for character pk=%s", label, character.pk)


def reconcile_sun_exposure_safely(character) -> None:
    """Best-effort sun reconcile for hook/cron call sites (#2846)."""
    run_reconcile_safely(
        character,
        lambda c: reconcile_sunlight_exposure(c, c.location),
        "sun-exposure",
    )


def reconcile_sunlight_exposure(character, room) -> None:
    """Reconcile the Sunlight Exposure condition to the character's felt sun exposure
    (#1588, #1744, graded #2846).

    Sensitivity is distinction-anchored (``sun_sensitivity_for`` — the sun-bane /
    sun-allergy DistinctionTags), never species-probed: innate and voluntarily-taken
    tiers behave identically. The tier maps the felt-exposure breakdown
    (``felt_sun_exposure``) to a target condition severity; severity drives the
    template's stages, so low severities only impair while Burning+ carries the
    radiant DoT. Sustained exposure escalates: continuous IC hours under the
    condition add severity up to a cap.

    When the condition sits in a damaging stage, ensures a danger scene round (the
    plummet pattern) so the existing round-tick processes the DoT through the peril
    pipeline — AFK-safety (ADR-0004/ADR-0049) holds unchanged: an unconscious victim
    flows into ``abandonment_environmental``, never a raw death.

    No-op for characters without a sheet; removes any stale condition when the
    character no longer holds a sun-sensitivity distinction.

    Args:
        character: the ObjectDB character whose exposure to reconcile.
        room: the room the character is in (may be None — treated as indoor).
    """
    from world.species.factories import ensure_sunlight_exposure_content  # noqa: PLC0415
    from world.species.sun_exposure import felt_sun_exposure  # noqa: PLC0415
    from world.species.sun_sensitivity import (  # noqa: PLC0415
        SunSensitivity,
        sun_sensitivity_for,
        sun_severity,
    )

    sheet = character.character_sheet
    if sheet is None:
        return
    tier = sun_sensitivity_for(sheet)
    if tier == SunSensitivity.NONE:
        # Cheap path for the hot hooks (movement/equip): no content-ensure unless
        # a stale condition actually needs clearing.
        from world.conditions.services import condition_template_named  # noqa: PLC0415
        from world.species.factories import SUNLIGHT_EXPOSURE_NAME  # noqa: PLC0415

        template = condition_template_named(SUNLIGHT_EXPOSURE_NAME)
        if template is not None and character.conditions.has_template(template):
            remove_condition(character, template)
        return
    template = ensure_sunlight_exposure_content()
    exposure = felt_sun_exposure(character, room)
    target_severity = sun_severity(tier, exposure)
    instance = _active_sunlight_instance(character, template)
    burned_already = instance is not None and _in_damaging_stage(instance)
    if instance is not None and target_severity > 0:
        target_severity += _sun_escalation_bonus(instance)
    instance = _sync_condition_severity(character, template, instance, target_severity)
    if instance is not None and _in_damaging_stage(instance):
        ensure_round_for_acute_condition(sheet, danger_is_new=not burned_already)
        from world.conditions.hazard_prompt import ensure_hazard_prompt  # noqa: PLC0415

        ensure_hazard_prompt(instance)


def _sync_condition_severity(character, template, instance, target_severity: int):
    """Move the active instance's severity to *target_severity* (apply/advance/decay/remove).

    Returns the (possibly newly created) active instance, or None when the
    condition ended at severity 0.
    """
    if target_severity <= 0:
        if instance is not None:
            remove_condition(character, template)
        return None
    if instance is None:
        # Apply at severity 1, then advance to target: apply_condition always starts
        # at the FIRST stage regardless of severity, while advance_condition_severity
        # re-picks the stage by threshold — one code path keeps stage and severity
        # consistent.
        apply_condition(character, template, severity=1, apply_build_rate=False)
        instance = _active_sunlight_instance(character, template)
        if instance is not None and target_severity > 1:
            advance_condition_severity(instance, target_severity - 1, apply_build_rate=False)
        return instance
    if target_severity > instance.severity:
        advance_condition_severity(
            instance, target_severity - instance.severity, apply_build_rate=False
        )
    elif target_severity < instance.severity:
        decay_condition_severity(instance, instance.severity - target_severity)
    return instance


def _active_sunlight_instance(character, template):
    """The unresolved Sunlight Exposure ConditionInstance for *character*, or None."""
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        target=character, condition=template, resolved_at__isnull=True
    ).first()


def _sun_escalation_bonus(instance) -> int:
    """Extra severity from sustained exposure: +1 per ESCALATION_IC_HOURS, capped.

    Derived from the instance's ``applied_at`` age in IC time — deterministic,
    no extra state; leaving the sun resets it because the instance is removed.
    """
    from world.game_clock.services import get_ic_elapsed  # noqa: PLC0415
    from world.species.sun_constants import (  # noqa: PLC0415
        ESCALATION_CAP,
        ESCALATION_IC_HOURS,
    )

    elapsed = get_ic_elapsed(instance.applied_at, timezone.now())
    if elapsed is None:
        return 0
    return min(ESCALATION_CAP, elapsed // timedelta(hours=ESCALATION_IC_HOURS))


def _in_damaging_stage(instance) -> bool:
    """Whether the instance's current stage carries the radiant DoT (Burning+)."""
    from world.species.sun_constants import BURNING_SEVERITY_THRESHOLD  # noqa: PLC0415

    return instance.severity >= BURNING_SEVERITY_THRESHOLD


def _species_and_ancestors(species):
    """Return [species, parent, grandparent, ...] walking the parent chain.

    Assumes an acyclic parent chain (data-hygiene invariant); the while is bounded.
    """
    chain, node = [], species
    while node is not None:
        chain.append(node)
        node = node.parent
    return chain


def _own_and_inheritable_ancestor_pks(species):
    """Return (own_pk, ancestor_pks) for the species parent chain.

    own_pk is the species' own PK (all grants fetched, inheritable or not).
    ancestor_pks is the list of ancestor PKs (only inheritable=True grants fetched).
    """
    chain = _species_and_ancestors(species)
    own_pk = chain[0].pk
    ancestor_pks = [s.pk for s in chain[1:]]
    return own_pk, ancestor_pks


def _inheritable_grant_filter(species, base_species=None):
    """Build a Q filter for SpeciesGiftGrant that respects the inheritable flag.

    Own species: all grants (including non-inheritable).
    Ancestor species: only inheritable=True grants.

    A layered species with a base (#5612) gives both: a Human Vampire is given every
    Human grant and every Vampire grant, each lineage filtered the same way.
    """
    from django.db.models import Q  # noqa: PLC0415

    tops = [species]
    if base_species is not None and species.is_layered:
        tops.append(base_species)
    combined = Q()
    for top in tops:
        own_pk, ancestor_pks = _own_and_inheritable_ancestor_pks(top)
        combined |= Q(species_id=own_pk) | Q(species_id__in=ancestor_pks, inheritable=True)
    return combined


def species_innate_distinction_ids(species, base_species=None) -> set[int]:
    """Distinction pks the species (or inheritable ancestors) stamps at finalize (#2846).

    Consumed by the CG draft validator: an innately-granted distinction is
    unselectable as a choice (it would double up — and double-refund a
    reimbursing drawback like the sun tiers).
    """
    return set(
        SpeciesGiftGrant.objects.filter(
            _inheritable_grant_filter(species, base_species), drawback_distinction__isnull=False
        ).values_list("drawback_distinction_id", flat=True)
    )


def _grant_species_distinction_once(sheet, distinction) -> None:
    """Mint *distinction* on the sheet as a species-forced drawback, idempotently.

    Uses the canonical grant seam; explicit rank=1 makes a re-finalize a no-op
    (set-only, never a rank-up) so double provisioning cannot escalate the price.

    The items the distinction gives come with the first grant only, worn or held from the
    start: a vampire arrives under the parasol and hood that keep the sun off (#6272).

    Staff can change a living character's species, so the other sunlight card may be held
    already. The bane replaces the allergy and the allergy never replaces the bane. A held
    one is taken to have brought the items when it came, so the change brings none.
    """
    from world.distinctions.services import (  # noqa: PLC0415
        delete_character_distinction,
        grant_distinction,
    )
    from world.distinctions.types import DistinctionOrigin  # noqa: PLC0415
    from world.items.services.equip import equip_at_every_free_slot  # noqa: PLC0415
    from world.items.services.narrative_grants import apply_item_grants  # noqa: PLC0415

    held = {row.distinction.slug: row for row in sheet.distinctions.select_related("distinction")}
    if distinction.slug == SUN_ALLERGY_SLUG and SUN_BANE_SLUG in held:
        return
    outgrown = held.get(SUN_ALLERGY_SLUG) if distinction.slug == SUN_BANE_SLUG else None
    if outgrown is not None:
        delete_character_distinction(outgrown)
    granted = grant_distinction(sheet, distinction, origin=DistinctionOrigin.SPECIES, rank=1)
    if distinction.slug in held or outgrown is not None:
        return
    for item in apply_item_grants(granted):
        equip_at_every_free_slot(sheet, item)


def total_species_gift_cost(species, base_species=None) -> int:
    """Total CG-point cost of a species' gift grants, summed over it and its ancestors.

    Mirrors provision_species_gifts' species+ancestor walk so a subspecies is charged
    for a parent's costed grant. Returns 0 for a species with no costed grants.
    """
    from django.db.models import Sum  # noqa: PLC0415

    return (
        SpeciesGiftGrant.objects.filter(_inheritable_grant_filter(species, base_species))
        .aggregate(total=Sum("cg_point_cost"))
        .get("total")
        or 0
    )


def species_gift_grants(
    species: Species | None, base_species: Species | None = None
) -> list[SpeciesGiftGrant]:
    """The gift grants a character of ``species`` is given at creation (#1580, #5206).

    The species' own grants and its ancestors' inheritable ones, with what each grant
    gives selected: the gift (and its natural weapon template), the drawback and benefit
    conditions and the drawback card. The read half of ``provision_species_gifts``; the
    character-creation waiting sheet shows the gifts, natural weapons and drawback cards
    from it.
    """
    if species is None:
        return []
    return list(
        SpeciesGiftGrant.objects.filter(
            _inheritable_grant_filter(species, base_species)
        ).select_related(
            "gift",
            "gift__natural_weapon_template",
            "drawback_condition",
            "benefit_condition",
            "drawback_distinction",
        )
    )


def forced_distinctions(grants: Sequence[SpeciesGiftGrant]) -> list[Distinction]:
    """The cards these grants force on a character.

    No one holds the sunlight bane and the sunlight allergy together, and a character can be
    one species over another: a vampire who was Nox'alfar has the bane alone (#6272).
    """
    cards = [grant.drawback_distinction for grant in grants if grant.drawback_distinction]
    if any(card.slug == SUN_BANE_SLUG for card in cards):
        return [card for card in cards if card.slug != SUN_ALLERGY_SLUG]
    return cards


def provision_species_gifts(
    sheet: CharacterSheet, *, resonances: Sequence[Resonance] = ()
) -> list[CharacterGift]:
    """Mint the species' Minor Gift(s) + latent GIFT thread + any drawback. Idempotent.

    ``resonances`` are the player's CG-chosen gift resonances, heaviest first (the same
    list the Major-gift block resolves). When empty, ``grant_gift_to_character`` resolves
    one via the shared grant-time resolver (``_resolve_grant_resonance``) — for a Minor
    Gift this typically anchors to the Major-gift thread's resonance, since that thread
    already exists by the time this runs.

    Called from finalize_magic_data after the Major-gift block so the species
    gift thread anchors to the same resonance as the player's Major-gift thread.
    """
    from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
    from world.magic.specialization.services import grant_gift_to_character  # noqa: PLC0415

    if sheet.species_id is None:
        return []

    grants = species_gift_grants(sheet.species, sheet.base_species)
    minted: list[CharacterGift] = []
    for grant in grants:
        cg, _ = grant_gift_to_character(
            sheet, grant.gift, resonances=resonances, origin=AcquisitionOrigin.SPECIES_GRANT
        )
        minted.append(cg)
        if grant.drawback_condition_id is not None:
            apply_condition_once(sheet.character, grant.drawback_condition)
        if grant.benefit_condition_id is not None:
            apply_condition_once(sheet.character, grant.benefit_condition)
    for card in forced_distinctions(grants):
        _grant_species_distinction_once(sheet, card)
    return minted


def starting_languages(
    species: Species | None,
    beginnings: Beginnings | None,
    base_species: Species | None = None,
) -> list[Language]:
    """The languages a new character starts fluent in (#2993, #5206).

    Every ``is_universal`` language, then the Beginnings' computed starting set for the
    species (which folds the species' racial languages). The read half of
    ``provision_starting_languages``; a character-creation draft's waiting sheet lists them.
    """
    from world.species.models import Language  # noqa: PLC0415

    languages: dict[int, Language] = {
        lang.pk: lang for lang in Language.objects.filter(is_universal=True)
    }
    if beginnings is not None and species is not None:
        for lang in beginnings.get_starting_languages(species, base_species):
            languages[lang.pk] = lang
    return list(languages.values())


def provision_starting_languages(
    sheet: CharacterSheet,
    *,
    beginnings: Beginnings | None,
) -> list[Language]:
    """Grant CG starting languages as fluent CharacterTraitValue rows. Idempotent.

    Union of the Beginnings' computed starting set (which already folds species
    racial languages per ``grants_species_languages`` - the #2993 wiring of the
    previously caller-less ``get_starting_languages``) and every ``is_universal``
    language (Arvani Common). Existing rows are never modified - re-finalize and
    post-CG growth both survive a re-run.
    """
    from world.species.language_constants import FLUENT_GRANT_VALUE  # noqa: PLC0415
    from world.traits.models import (  # noqa: PLC0415
        CharacterTraitChange,
        CharacterTraitValue,
        TraitChangeSource,
    )

    granted: list[Language] = []
    for lang in starting_languages(sheet.species, beginnings, sheet.base_species):
        if lang.trait_id is None:
            continue
        _value, created = CharacterTraitValue.objects.get_or_create(
            character=sheet,
            trait_id=lang.trait_id,
            defaults={"value": FLUENT_GRANT_VALUE},
        )
        if created:
            CharacterTraitChange.objects.create(
                character_sheet=sheet,
                trait_id=lang.trait_id,
                old_value=0,
                new_value=FLUENT_GRANT_VALUE,
                source=TraitChangeSource.CHARACTER_CREATION,
            )
            granted.append(lang)
    return granted
