"""Which forms of a technique a specific caster can work (#2901).

#2898 gave every technique surface a shared ``effect_summary``, derived per
``Technique`` and cached on the row. That is right for the two catalog surfaces
(character creation, the magic API), which describe the authored technique with
no caster in scope. The two per-character surfaces need something else: **a
variant does not replace the technique, it makes an alternate version
available**, so a per-caster view that collapsed to one form would misreport
what the character can actually do.

Three rules hold this module together:

**One resolver, never a second selection rule.** Which variant applies is
answered by ``resolve_specialized_variant`` (ADR-0055/ADR-0016), called once per
candidate resonance. Re-deriving ``matching_variant``'s predicate here would
drift from the cast the first time either side changed.

**The default marker comes from the resolver too.** A bare ``cast <tech>``
resolves with ``preferred_resonance=None``, a path that folds in the active
alt-self resonance override. Assuming "default = the thread's own resonance"
mislabels a shifted character, so the marker is read off that call and no other.

**No per-caster cache is needed.** A resolved form is fully determined by
``(parent_technique, variant)``, so its summary caches on the ``TechniqueVariant``
row (``cached_effect_summary``) exactly as the base one caches on the
``Technique`` row. The only per-caster work is deciding *which* forms are
reachable, and that reads two already-cached lists: ``character.threads`` (a
cached handler) and ``technique.cached_variants``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.magic.constants import TargetKind
from world.magic.types.technique_effects import (
    TechniqueFormPayload,
    TechniqueNextPerkPayload,
    TechniquePerkPayload,
    TechniquePricePayload,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.magic.models.perks import ThreadPerk, ThreadPerkHolding
    from world.magic.models.techniques import (
        CharacterTechnique,
        PriceComponentRequirement,
        Technique,
    )
    from world.magic.models.threads import Thread
    from world.magic.specialization.models import TechniqueVariant


def _candidate_threads(character, technique: Technique, character_technique) -> list[Thread]:
    """The threads whose resonance and level decide this technique's forms.

    Mirrors the branch in ``_resolve_technique_variant`` so enumeration and
    resolution agree about which thread is in play:

    - A role-granted technique (``CharacterTechnique.role_source`` set, #2022)
      specializes by the vow's depth, so the COVENANT_ROLE thread is the only
      candidate.
    - Otherwise the active GIFT thread on the technique's gift is the candidate; every
      resonance it holds is a form (#1619, #5123).

    Read through the cached ``character.threads`` handler with a list-comp, never
    a fresh ``Thread.objects.filter()`` (project cached-property rule).
    """
    if character_technique is not None and character_technique.role_source_id is not None:
        role_source = character_technique.role_source
        return [
            t
            for t in character.threads.all()
            if t.target_kind == TargetKind.COVENANT_ROLE
            and t.target_covenant_role_id == role_source.covenant_role_id
            and t.retired_at is None
        ]
    return [
        t
        for t in character.threads.all()
        if t.target_kind == TargetKind.GIFT
        and t.target_gift_id == technique.gift_id
        and t.retired_at is None
    ]


def _base_form(technique: Technique, *, is_default: bool) -> TechniqueFormPayload:
    """The always-available unspecialized form (``cast <tech> base``)."""
    return TechniqueFormPayload(
        variant_id=None,
        name=technique.name,
        resonance_id=None,
        resonance_name="",
        intensity=technique.intensity,
        control=technique.control,
        is_default=is_default,
        is_locked=False,
        unlock_thread_level=0,
        thread_level=0,
        is_early=False,
        effect_summary=technique.cached_effect_summary,
    )


def base_technique_form(technique: Technique) -> list[TechniqueFormPayload]:
    """The form list for a reader with no caster in scope.

    A one-entry list holding the base form, marked default. Used by the schema
    -generation path and any surface that describes a technique rather than a
    character's reach into it, so ``forms`` is never an absent field.
    """
    return [_base_form(technique, is_default=True)]


def _variant_form(  # noqa: PLR0913
    technique: Technique,
    variant,
    *,
    thread_level: int,
    is_default: bool,
    is_locked: bool,
    is_early: bool = False,
) -> TechniqueFormPayload:
    """One specialized form, unlocked or not.

    ``effect_summary`` is read off ``variant.cached_effect_summary`` rather than
    re-summarised here: the resolved form takes no caster input, so the build is
    shared by every character who reaches this variant.
    """
    return TechniqueFormPayload(
        variant_id=variant.pk,
        name=variant.name_override or technique.name,
        resonance_id=variant.resonance_id,
        resonance_name=variant.resonance.name if variant.resonance_id else "",
        intensity=technique.intensity + variant.intensity_delta,
        control=technique.control + variant.control_delta,
        is_default=is_default,
        is_locked=is_locked,
        unlock_thread_level=variant.unlock_thread_level,
        thread_level=thread_level,
        is_early=is_early,
        effect_summary=variant.cached_effect_summary,
    )


def creation_technique_forms(
    technique: Technique,
    resonance_ids: Sequence[int],
    *,
    early_form: TechniqueVariant | None = None,
) -> list[TechniqueFormPayload]:
    """The forms a new character can work of a technique, before the character exists.

    What ``available_technique_forms`` gives a caster whose only thread on the gift is the
    latent level-0 GIFT thread creation provisions, holding ``resonance_ids`` in its row
    order (the first leads): the base form, an early form bought in creation unlocked on
    its resonance (``_prefer_early_form``; the default form when that resonance leads),
    then one locked form ahead per resonance. Read by the character-creation waiting sheet
    (#5206).

    A copy of ``available_technique_forms``'s rules for that one case, not a call to it, on
    purpose: it cannot run on an unsaved stand-in. It resolves every form through
    ``resolve_specialized_variant``, which reads the caster's cached handlers (the GIFT
    thread through ``gift_threads_for`` and ``character.threads``, the early form through
    ``character.techniques.hold_for``) and the sheet's worn alternate self, all of them
    queries on rows a draft does not have. Faking those handlers would put a test double in
    the read path. The parity test (``character_creation/tests/test_waiting_sheet_parity``)
    compares the two outputs for a draft with an early form and a locked form ahead.
    """
    early = (
        early_form
        if early_form is not None and early_form.parent_technique_id == technique.pk
        else None
    )
    default_id = (
        early.pk
        if early is not None and resonance_ids and early.resonance_id == resonance_ids[0]
        else None
    )
    forms = [_base_form(technique, is_default=default_id is None)]
    seen: set[int] = set()
    locked: list[TechniqueFormPayload] = []
    for resonance_id in resonance_ids:
        if early is not None and early.resonance_id == resonance_id and early.pk not in seen:
            seen.add(early.pk)
            forms.append(
                _variant_form(
                    technique,
                    early,
                    thread_level=0,
                    is_default=early.pk == default_id,
                    is_locked=False,
                    is_early=early.unlock_thread_level > 0,
                )
            )
        ahead = _next_locked_variant(technique, resonance_id=resonance_id, thread_level=0)
        if ahead is not None and ahead.pk not in seen:
            seen.add(ahead.pk)
            locked.append(
                _variant_form(technique, ahead, thread_level=0, is_default=False, is_locked=True)
            )
    return forms + locked


def creation_next_perk(resonance_id: int, thread_level: int) -> TechniqueNextPerkPayload | None:
    """The next perk a TECHNIQUE thread creation weaves will unlock, or None (#5206).

    The thread a perk bought in creation weaves (``weave_creation_technique_thread``)
    holds the lead resonance at the perk's own level; this is what
    ``next_perks_by_technique`` reads off it, for a character that does not exist yet.
    """
    from world.magic.models import Thread, ThreadPerk  # noqa: PLC0415

    catalog = list(
        ThreadPerk.objects.filter(
            _perks_for_technique_threads(), resonance_id=resonance_id, required_facet__isnull=True
        )
    )
    thread = Thread(resonance_id=resonance_id, level=thread_level)
    perk = _next_perk(thread, catalog)
    return _next_perk_payload(perk, thread_level) if perk is not None else None


def _perks_for_technique_threads():
    """A filter for the perks a TECHNIQUE thread can be offered: its kind, or every kind."""
    from django.db.models import Q  # noqa: PLC0415

    return Q(target_kind=TargetKind.TECHNIQUE) | Q(target_kind__isnull=True)


def _next_perk(thread: Thread, catalog: Sequence[ThreadPerk]) -> ThreadPerk | None:
    """The nearest perk in ``catalog`` this thread has not reached, or ``None`` (#4099).

    Pure over ``catalog`` (a caller-fetched list), so a sheet build fetches the catalog once.
    Considers perks made for the thread's resonance only: a facet-gated perk depends on
    Motif facets the sheet does not walk here.
    """
    ahead = [
        perk
        for perk in catalog
        if perk.resonance_id == thread.resonance_id
        and perk.target_technique_id in (None, thread.target_technique_id)
        and perk.min_thread_level > thread.level
    ]
    return min(ahead, key=lambda p: (p.min_thread_level, p.name)) if ahead else None


def _next_perk_payload(perk: ThreadPerk, thread_level: int) -> TechniqueNextPerkPayload:
    return TechniqueNextPerkPayload(
        name=perk.name, min_level=perk.min_thread_level, thread_level=thread_level
    )


def _next_locked_variant(technique: Technique, *, resonance_id: int, thread_level: int):
    """The nearest form this thread has not reached yet, or ``None``.

    One step ahead per resonance, not the whole ladder: the lowest
    ``unlock_thread_level`` strictly above the thread's current level. Filters
    the already-cached ``technique.cached_variants`` list rather than querying.
    """
    ahead = [
        v
        for v in technique.cached_variants
        if v.resonance_id == resonance_id and v.unlock_thread_level > thread_level
    ]
    if not ahead:
        return None
    return min(ahead, key=lambda v: v.unlock_thread_level)


def available_technique_forms(
    character,
    technique: Technique,
    *,
    character_technique: CharacterTechnique | None = None,
    sheet: CharacterSheet | None = None,
) -> list[TechniqueFormPayload]:
    """Every form of ``technique`` that ``character`` can work, plus the next locked one.

    The base form always leads. Each specialized form the caster has unlocked
    follows, at most one per resonance a thread holds (#5123; ``matching_variant`` picks the
    highest qualifying variant per resonance, so lower tiers are shadowed rather
    than listed alongside). Locked entries come last and carry ``is_locked=True``.

    A caster with no thread on the technique's gift gets the base form alone,
    marked default. So does a sheetless character (an NPC), which has no threads
    at all.

    ``sheet`` lets a caller that already holds the ``CharacterSheet`` — the two
    display surfaces both do, and both call this once per known technique — hand
    it in rather than have every call re-``SELECT`` the row it is standing on.
    """
    from world.magic.services.techniques import _get_character_sheet  # noqa: PLC0415
    from world.magic.specialization.services import (  # noqa: PLC0415
        _ResolvedTechnique,
        resolve_specialized_variant,
    )

    if sheet is None:
        sheet = _get_character_sheet(character)
    if sheet is None:
        return [_base_form(technique, is_default=True)]

    # What a bare ``cast <tech>`` works right now — the alt-self override lives
    # on this path, so the default marker must come from here.
    default = resolve_specialized_variant(
        entity=technique,
        character=character,
        character_technique=character_technique,
        _sheet=sheet,
    )
    default_variant_id = (
        default.variant.pk if isinstance(default, _ResolvedTechnique) else None  # type: ignore[union-attr]
    )

    early_form_id = character_technique.early_form_id if character_technique is not None else None

    threads = _candidate_threads(character, technique, character_technique)
    forms: list[TechniqueFormPayload] = [
        _base_form(technique, is_default=default_variant_id is None)
    ]

    seen_variant_ids: set[int] = set()
    locked: list[TechniqueFormPayload] = []
    candidates = [
        (thread, resonance)
        for thread in threads
        for resonance in character.threads.resonances_of(thread) or [thread.resonance]
    ]
    for thread, resonance in candidates:
        resolved = resolve_specialized_variant(
            entity=technique,
            character=character,
            character_technique=character_technique,
            preferred_resonance=resonance,
            _sheet=sheet,
        )
        if isinstance(resolved, _ResolvedTechnique) and resolved.variant.pk not in seen_variant_ids:
            seen_variant_ids.add(resolved.variant.pk)
            forms.append(
                _variant_form(
                    technique,
                    resolved.variant,
                    thread_level=thread.level,
                    is_default=resolved.variant.pk == default_variant_id,
                    is_locked=False,
                    is_early=(
                        resolved.variant.pk == early_form_id
                        and resolved.variant.unlock_thread_level > thread.level
                    ),
                )
            )

        ahead = _next_locked_variant(
            technique, resonance_id=resonance.pk, thread_level=thread.level
        )
        if ahead is not None and ahead.pk not in seen_variant_ids:
            seen_variant_ids.add(ahead.pk)
            locked.append(
                _variant_form(
                    technique,
                    ahead,
                    thread_level=thread.level,
                    is_default=False,
                    is_locked=True,
                )
            )

    return forms + locked


def technique_perk_payload(
    holding: ThreadPerkHolding, *, shown_name: str, shown_description: str
) -> TechniquePerkPayload:
    """One held perk as the spellbook shows it: the staff text and the player's own beside it.

    ``shown_name`` and ``shown_description`` are the text she sees for the holding (her own,
    else the perk it requires, else staff's), so a blank custom field here means she has
    written nothing and no earlier perk's text stands in.
    """
    perk = holding.perk
    return TechniquePerkPayload(
        name=perk.name,
        description=perk.description,
        custom_name=shown_name if shown_name != perk.name else "",
        custom_description=shown_description if shown_description != perk.description else "",
        narrative_snippet=perk.narrative_snippet,
        intensity_delta=perk.flat_intensity_delta,
    )


def technique_perks_by_technique(
    sheet: CharacterSheet,
) -> dict[int, list[TechniquePerkPayload]]:
    """Per technique pk, every active perk held on the sheet's thread for it (#4458).

    A technique thread can hold several perks, so each technique carries a list: staff name
    and description with the player's custom name and description, in the order the cast
    line reads them (costliest first, then name). Perks are additive, never a sibling form
    (ADR-0072), so this sits beside the form list.

    A constant number of queries however many techniques have a thread: none when the
    character has no live TECHNIQUE thread (the cached ``character.threads`` handler names
    them), otherwise one read of the held rows for all those threads, grouped here, plus the
    queries of ``active_perk_ids_by_sheet`` (the one rule for which held perks work, shared
    with the vow rows and the situational engine).
    """
    from world.magic.models import ThreadPerkHolding  # noqa: PLC0415
    from world.magic.services.perks import active_perk_ids_by_sheet  # noqa: PLC0415

    thread_technique = {
        t.pk: t.target_technique_id
        for t in sheet.character.threads.all()
        if t.target_kind == TargetKind.TECHNIQUE
    }
    if not thread_technique:
        return {}
    holdings = list(
        ThreadPerkHolding.objects.filter(thread_id__in=thread_technique)
        .held()
        .select_related("perk")
    )
    if not holdings:
        return {}
    active = active_perk_ids_by_sheet([sheet.pk]).get(sheet.pk, set())
    held_by_thread_perk = {(h.thread_id, h.perk_id): h for h in holdings}
    working = sorted(
        (h for h in holdings if h.perk_id in active),
        key=lambda h: (-h.points_spent, h.perk.name, h.perk_id),
    )
    result: dict[int, list[TechniquePerkPayload]] = {}
    for holding in working:
        name, description = _shown_text(holding, held_by_thread_perk)
        result.setdefault(thread_technique[holding.thread_id], []).append(
            technique_perk_payload(holding, shown_name=name, shown_description=description)
        )
    return result


def _shown_text(
    holding: ThreadPerkHolding, held: Mapping[tuple[int, int], ThreadPerkHolding]
) -> tuple[str, str]:
    """The name and description she sees for ``holding``, read from rows already loaded.

    The same rule as ``perks.display_text`` (her text, else the perk it requires, else
    staff's, each field on its own), without its query per upgrade: ``held`` is every held
    row of the sheet's technique threads, so the required perk's row is already in hand.
    """
    perk = holding.perk
    name, description = holding.custom_name, holding.custom_description
    if (not name or not description) and perk.requires_id is not None:
        required = held.get((holding.thread_id, perk.requires_id))
        if required is not None:
            name = name or required.custom_name
            description = description or required.custom_description
    return name or perk.name, description or perk.description


def technique_price_payload(
    hold: CharacterTechnique | None,
    *,
    components: Mapping[int, list[PriceComponentRequirement]],
) -> TechniquePricePayload | None:
    """The hold's price for the sheet, or ``None``. Reads the select_related price.

    ``components`` is ``price_components_by_price`` over the sheet's held prices (one
    bulk read for the whole sheet), so the real cost shows without a query per hold.
    """
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        price_consumes_payload,
        price_inflicts_name,
    )

    if hold is None or hold.price_id is None:
        return None
    price = hold.price
    return TechniquePricePayload(
        name=price.name,
        description=price.description,
        power_bonus=price.power_bonus,
        consumes=price_consumes_payload(components.get(price.pk, [])),
        inflicts=price_inflicts_name(price),
    )


def next_perks_by_technique(
    character: Character,
) -> dict[int, TechniqueNextPerkPayload]:
    """Per technique pk, the next perk its TECHNIQUE thread will unlock (#4099).

    One catalog query per sheet build, and none when the character holds no active
    TECHNIQUE thread. A technique has one thread per owner (``uniq_thread_technique``, #5123),
    so the perks in play are the ones made for that thread's leading resonance; the
    nearest wins, by ``min_thread_level``, then name, then pk, so the pick never depends
    on catalog order.
    """
    from world.magic.models import ThreadPerk  # noqa: PLC0415

    # ``character.threads.all()`` (the cached handler) already filters
    # ``retired_at__isnull=True`` at the query level — no second filter needed here.
    threads = [t for t in character.threads.all() if t.target_kind == TargetKind.TECHNIQUE]
    if not threads:
        return {}
    catalog = list(
        ThreadPerk.objects.filter(
            _perks_for_technique_threads(),
            resonance_id__in={t.resonance_id for t in threads},
            required_facet__isnull=True,
        )
    )
    candidates: dict[int, list[tuple[ThreadPerk, Thread]]] = {}
    for thread in threads:
        perk = _next_perk(thread, catalog)
        if perk is not None:
            candidates.setdefault(thread.target_technique_id, []).append((perk, thread))

    result: dict[int, TechniqueNextPerkPayload] = {}
    for technique_id, pairs in candidates.items():
        perk, thread = min(
            pairs, key=lambda pair: (pair[0].min_thread_level, pair[0].name, pair[0].pk)
        )
        result[technique_id] = _next_perk_payload(perk, thread.level)
    return result
