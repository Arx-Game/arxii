"""Perk resolution service for per-vow situational perks (#2536, Task 3).

``applicable_perks`` decides WHICH perks fire for one acting character's
resolution (a cast or a check) — the piece every seam (Tasks 4-6: the
``POWER_BONUS``/``CHECK_BONUS`` providers, the announce path) calls into.
Nothing in this module writes; it is a pure read that returns the fired set
for the caller to apply.

## What counts as a covenant-mate

Two different modules answer "who is a covenant-mate" for two different
questions, deliberately differently:

- **Group membership for perk beneficiaries** (this module's
  ``applicable_perks``, and ``evaluators.ally_low_health``, which this module
  matches on purpose): a covenant-mate is a character who BOTH (a) holds a
  non-departed role (``CharacterCovenantRole.left_at__isnull=True``) in a
  covenant the ACTING character is actively engaged in, AND (b) is co-present
  with the acting character for this resolution — the same combat encounter's
  active roster in combat, the same active Scene otherwise (see
  ``_group_sheet_ids``). The MATE's own ``engaged`` flag is irrelevant
  (Tehom's 2026-07-20 reversal of the slice-1 rule): a KO'd or disengaged
  covenant-mate who is still in the encounter keeps contributing their group
  perks, so losing allies mid-fight never weakens the survivors — no
  death-spiral. The SUBJECT's own engagement is still required (stark-power
  ruling, untouched): receiving group perks is a benefit of the ACTING
  character's own active vow, not of the mate's. Leaving the encounter
  (FLED/REMOVED, or absent from the scene) still drops a mate from the group
  — co-presence is unaffected by this reversal.
- **Provenance situations** (``evaluators.target_swayed_by_ally``)
  legitimately read HISTORY instead of live group membership: who applied a
  condition is a past fact about the moment it landed, not a claim about
  right-now presence or engagement. The applier's current engagement state
  does not retroactively un-charm the target — a covenant-mate who has since
  disengaged their vow (or wandered off to another scene) still "swayed for
  the team" for a condition they already applied. ``target_swayed_by_ally``
  therefore uses ``Character.shares_covenant_with`` (ACTIVE membership only,
  no engagement or co-presence requirement), not the rule above.

Both halves are deliberate — see the one-line cross-reference comment at
``evaluators.target_swayed_by_ally``.

## Beneficiary evaluation point (spec §2)

Perks are evaluated at the ACTING character's (the ``subject``'s) resolution
moment, never on the perk-holder's own timer. The candidate set is:

- ``SELF``/``WHOLE_GROUP`` perks on the subject's own engaged roles (anchor
  AND resolved sub-role both apply — sub-role perks ADD, never replace).
- ``COVENANT_ALLIES``/``WHOLE_GROUP`` perks on a co-present covenant-mate's
  (see above — the mate's own engagement is irrelevant) role — anchor AND
  the mate's own resolved sub-role both apply, same ADD semantics as the
  subject's own roles (a mate's level-3+ sub-role vow perk must be able to
  fire for the group, not just their base vow — see
  ``_ally_sub_role_candidates``).

``COVENANT_ALLIES`` never fires for the holder's own action because the
subject is structurally excluded from being counted as their own covenant-
mate; ``WHOLE_GROUP`` fires for both cases (the holder's own action via the
first bullet, a mate's action via the second) — "includes the holder."

## Query discipline

Every step below is a small, FIXED number of queries independent of how many
perks/situations/rungs/mates are authored: one query for the subject's own
active memberships (cached per-character by the covenant-roles handler), a
bounded number of resolve calls for the subject's own engaged roles (scales
with the subject's OWN role count, not perk count), one query for the
co-presence roster, one query for the batched ally ``CharacterCovenantRole``
fetch (with ``select_related("covenant_role")`` so the anchor role rides the
same query — no per-mate follow-up), one query for the batched ally
COVENANT_ROLE ``Thread`` fetch across every mate at once (see
``_ally_sub_role_candidates``), a bounded number of ``CovenantRole
.matching_variant`` resolve calls — one per DISTINCT anchor role held among
the group's mates (SharedMemoryModel's identity map de-dupes mates sharing
the same role to one Python instance, so this scales with role DIVERSITY in
the group, never with mate COUNT), and ONE query (plus 2 prefetch queries —
``situations``, ``rungs``, only issued when at least one candidate perk
matches) for the candidate-perk fetch regardless of how many perks match.
The candidate-perk fetch group is fixed at UP TO 3 queries (base + 2
prefetches) in every shape; the documented CEILING for the full
``applicable_perks`` pipeline in the worst common shape (allies present, a
matching perk, one shared anchor role among the mates) is **6** — see
``test_perk_resolution.PerkResolutionQueryBudgetTests`` (perk-count
invariance, self-only shape, ceiling 3) and
``test_perk_resolution.AllyMateCountQueryBudgetTests`` (mate-count
invariance, 2 vs 5 mates on one shared role, ceiling 6).

A perk whose ``focus_pick`` is set fires only for a holder who holds that thread perk
while it is active (#4759 slice 2, #4458). The active perks are read in a constant number of
queries, issued only when a fetched candidate perk carries a pick, so a vow with no picks
keeps the ceilings above. This applies to the live and the dormant firings alike (both go
through ``_resolve_candidate_perks``).

A perk with NO vow role belongs to its thread perk alone (#4458): it fires for the holder of
that perk on her own rolls, scaled by the level of the thread that holds the perk. The same
candidate-perk query reads those rows (its filter gains an OR), so a subject with a vow pays
nothing more; a subject with no vow pays that one query where she paid none. Only when such a
row exists does ``_resolve_perk_only`` read the subject's active perks (see
``active_perk_levels_by_sheet``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Prefetch, Q
from django.utils import timezone

from core.message_text import as_written
from world.covenants.perks.constants import PerkBeneficiary
from world.covenants.perks.context import SituationContext, SituationParams
from world.covenants.perks.evaluators import SITUATION_ALLY_FINDERS, SITUATION_EVALUATORS
from world.scenes.name_search import worn_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.covenants.models import CharacterCovenantRole, VowSituationalPerk
    from world.magic.models import Technique
    from world.magic.types.kindling import KindlingAct
    from world.missions.models import MissionInstance

#: Beneficiaries that fire on the perk-owning holder's OWN action.
_SELF_BENEFICIARIES = frozenset({PerkBeneficiary.SELF, PerkBeneficiary.WHOLE_GROUP})

#: Beneficiaries that fire on a co-present covenant-mate's action (never the
#: holder's own — the mate query structurally excludes the subject).
_ALLY_BENEFICIARIES = frozenset({PerkBeneficiary.COVENANT_ALLIES, PerkBeneficiary.WHOLE_GROUP})


@dataclass(frozen=True)
class VowHolderCandidate:
    """One (role, holder) pair whose vow can answer for a subject's resolution (#4581).

    ``role_id`` is the role whose authored rows apply (an anchor role or a
    resolved sub-role). ``anchor_role_id`` is that role's anchor: the parent's
    pk for a sub-role, the role's own pk otherwise. COVENANT_ROLE threads key
    on the anchor, so ``(holder.pk, anchor_role_id)`` is the key into
    ``vow_holder_thread_levels``. ``beneficiaries`` is the set of
    ``PerkBeneficiary`` values that count for this candidate (the holder's own
    action, or a mate's). ``is_secondary`` is True when the candidate came from
    a SECONDARY membership (#2641).
    """

    role_id: int
    anchor_role_id: int
    holder: CharacterSheet
    beneficiaries: frozenset[str]
    is_secondary: bool


@dataclass(frozen=True)
class FiredPerk:
    """One ``VowSituationalPerk`` that fired for a single resolution (#2536).

    ``magnitude_tenths`` is the WINNING magnitude — the base if no rung
    qualified, or the highest qualifying rung's magnitude (rungs REPLACE the
    base, never sum with it). ``rung_number`` is ``None`` at base level, else
    the highest qualifying rung's number. Callers (Tasks 4-6) scale
    ``magnitude_tenths`` by the acting character's thread level and attribute
    the contribution to ``perk.name`` under ``holder``.

    ``is_secondary`` (#2641, default False) — True when this firing was
    sourced from a SECONDARY membership (the candidate's own, for a SELF/
    WHOLE_GROUP-on-own-action firing; the beneficiary-granting MATE's, for a
    COVENANT_ALLIES/WHOLE_GROUP-on-a-mate's-action firing). The two magnitude
    seams (``vow_situational_power_term``, ``checks.services
    ._situational_perk_check_bonus``) scale a secondary-sourced firing's
    contribution by ``SecondaryVowConfig.potency_tenths / 10``; outcome
    guarantees (``checks.services._apply_outcome_guarantees``) weaken a
    secondary-sourced TIER_FLOOR by one tier.

    ``ally_name`` / ``target_name`` (#5092) fill the announce line's ``{ally}`` and
    ``{target}``: the covenant-mate whose action made a held situation true, and the foe
    the firing is about. Each is worked out only when the perk's line uses it; ``None``
    renders as the fallback words in ``ANNOUNCE_FALLBACKS``.

    ``perk_thread_level`` (#4458) is set only on a firing of a row with no vow role: the level
    of the thread that holds the thread perk the row belongs to. A row with a role scales by
    the holder's vow thread instead, so it leaves this ``None``.
    """

    perk: VowSituationalPerk
    holder: CharacterSheet
    magnitude_tenths: int
    rung_number: int | None
    is_secondary: bool = False
    ally_name: str | None = None
    target_name: str | None = None
    perk_thread_level: int | None = None


def applicable_perks(
    subject: CharacterSheet,
    *,
    effect_kind: str | tuple[str, ...],
    resolution: object | None,
    target: CharacterSheet | None,
    attacker: object | None = None,
) -> list[FiredPerk]:
    """Return every ``VowSituationalPerk`` of ``effect_kind`` that fires for
    ``subject``'s resolution right now (#2536 spec §2, Task 3).

    ``effect_kind`` accepts a single kind (unchanged behavior) or a tuple of
    kinds — a tuple fetches every listed kind in ONE call (added for the
    outcome-guarantee seam, #2536 slice 2, which needs ``TIER_FLOOR`` +
    ``BOTCH_IMMUNITY`` together without doubling queries; same 3-query
    candidate-perk ceiling either way).

    ``resolution`` is the SUBJECT's live resolution context (a
    ``CombatRoundContext`` in combat, a check-pipeline context otherwise, or
    ``None``) — see ``SituationContext``'s docstring; it is reused unchanged
    across every candidate holder evaluated here. ``target`` is the subject's
    action target, or ``None``. ``attacker`` (#2536 slice 3, Task 6) is the
    SUBJECT's defense-side attacking entity, or ``None`` (the default, and
    every offense-side caller) — threaded through to every candidate
    holder's ``SituationContext`` so the ``ATTACKER_AFFINITY`` evaluator can
    read it.
    """
    candidates = vow_holder_candidates(subject, resolution)

    kinds = (effect_kind,) if isinstance(effect_kind, str) else tuple(effect_kind)
    perks_by_role = _fetch_candidate_perks(
        {c.role_id for c in candidates}, kinds, with_perk_only=True
    )
    if not perks_by_role:
        return []

    resolver = _PerkResolver(
        subject=subject, target=target, resolution=resolution, attacker=attacker
    )
    fired = _resolve_candidate_perks(candidates, perks_by_role, resolver) if candidates else []
    return fired + _resolve_perk_only(subject, perks_by_role.get(None, ()), resolver)


def vow_holder_candidates(
    subject: CharacterSheet, resolution: object | None
) -> list[VowHolderCandidate]:
    """Every (role, holder) pair whose vow can answer for ``subject``'s resolution (#4581).

    The subject's own engaged roles (anchor and resolved sub-role, see
    ``_self_candidates``) followed by every co-present covenant-mate's roles
    (``_ally_candidates``); the same set ``applicable_perks`` walks, with the
    same queries (the module docstring's query-discipline section). Thread
    levels are NOT read here; call ``vow_holder_thread_levels`` for those, so
    the perk pipeline's query ceilings stay as they are.
    """
    return _self_candidates(subject) + _ally_candidates(subject, resolution)


def vow_holder_thread_levels(candidates: list[VowHolderCandidate]) -> dict[tuple[int, int], int]:
    """Each candidate holder's live COVENANT_ROLE thread level on its anchor role (#4581).

    Keyed ``(holder.pk, anchor_role_id)``; a pair with no active thread is
    omitted, so callers read ``.get(key, 0)``. ONE ``Thread`` query across every
    candidate (none when ``candidates`` is empty). The DB's one-active-thread
    per (owner, role) constraint means each key has at most one level.
    """
    if not candidates:
        return {}

    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415

    rows = Thread.objects.filter(
        owner_id__in={c.holder.pk for c in candidates},
        target_kind=TargetKind.COVENANT_ROLE,
        target_covenant_role_id__in={c.anchor_role_id for c in candidates},
        retired_at__isnull=True,
    ).values_list("owner_id", "target_covenant_role_id", "level")
    return {(owner_id, role_id): level for owner_id, role_id, level in rows}


def _resolve_candidate_perks(
    candidates: list[VowHolderCandidate],
    perks_by_role: dict[int | None, list[VowSituationalPerk]],
    resolver: _PerkResolver,
) -> list[FiredPerk]:
    """Resolve every fetched perk against each candidate whose beneficiaries allow it.

    The ``None`` key holds perks that belong to no vow; no candidate has that role, so
    this function never reads it.

    A perk with a ``focus_pick`` is skipped for a holder who did not choose it.
    """
    from world.covenants.focus_picks import (  # noqa: PLC0415
        chosen_pick_ids_by_holder,
        holder_has_pick,
    )

    has_pick = any(
        perk.focus_pick_id is not None
        for role_id, perks in perks_by_role.items()
        if role_id is not None
        for perk in perks
    )
    chosen = chosen_pick_ids_by_holder({c.holder.pk for c in candidates}) if has_pick else {}
    fired: list[FiredPerk] = []
    for candidate in candidates:
        for perk in perks_by_role.get(candidate.role_id, ()):
            if perk.beneficiary not in candidate.beneficiaries:
                continue
            if not holder_has_pick(perk.focus_pick_id, candidate.holder.pk, chosen):
                continue
            result = resolver.resolve(
                perk, holder=candidate.holder, is_secondary=candidate.is_secondary
            )
            if result is not None:
                fired.append(result)
    return fired


def _resolve_perk_only(
    subject: CharacterSheet,
    perks: Sequence[VowSituationalPerk],
    resolver: _PerkResolver,
) -> list[FiredPerk]:
    """Resolve the rows that belong to a thread perk alone, for the subject who holds it (#4458).

    A row with no vow role fires on its holder's own rolls and never for a covenant-mate, so its
    beneficiary does not widen it. It fires only while the thread perk it names is held and
    active, and it scales by the level of the thread that holds that perk (carried on the firing
    as ``perk_thread_level``). Two queries only when such a row was fetched: the active
    holdings, and the resonance rows of the threads whose perks need them.
    """
    if not perks:
        return []
    from world.magic.services.perks import active_perk_levels_by_sheet  # noqa: PLC0415

    levels = active_perk_levels_by_sheet({subject.pk}).get(subject.pk, {})
    fired: list[FiredPerk] = []
    for perk in perks:
        level = levels.get(perk.focus_pick_id)
        if level is None:
            continue
        result = resolver.resolve(perk, holder=subject)
        if result is not None:
            fired.append(replace(result, perk_thread_level=level))
    return fired


def mission_category_ids_for(ctx: SituationContext) -> frozenset[int]:
    """``ctx.mission.template``'s authored category ids, as a hoistable set (#2536
    slice 3 review fix).

    Callers checking more than one mission-category-scoped perk against the SAME
    ``ctx`` in one resolution (``checks.services._situational_perk_check_bonus``,
    ``magic.services.power_terms.vow_situational_power_term``) MUST call this ONCE
    before their per-perk filter loop and pass the result through
    ``perk_scope_matches``'s ``mission_category_ids`` kwarg — that keeps the
    categories query at exactly one per resolution regardless of how many perks
    fire. Empty (no query) when ``ctx.mission`` is ``None``.
    """
    if ctx.mission is None:
        return frozenset()
    return frozenset(ctx.mission.template.categories.values_list("pk", flat=True))


def perk_scope_matches(
    perk: VowSituationalPerk,
    ctx: SituationContext,
    *,
    mission_category_ids: frozenset[int] | None = None,
) -> bool:
    """Every authored scope column on ``perk`` must match ``ctx`` (AND); empty scopes
    always match.

    ``mission_category_ids`` is the caller-hoisted result of
    ``mission_category_ids_for(ctx)``. Pass it through when checking more than one
    perk against the same ``ctx`` in a single resolution — see that function's
    docstring for the hoist contract. ``None`` (the default) means the caller didn't
    hoist: this function falls back to computing it itself via
    ``mission_category_ids_for``, one query, which keeps single-perk call sites
    simple at the cost of a fresh query per call.

    Shared by both fired-perk seams (#2536 slice 3): ``checks.services
    ._situational_perk_check_bonus`` (CHECK_BONUS) and ``magic.services.power_terms
    .vow_situational_power_term`` (POWER_BONUS) — one rule, one place.

    ``roll_kind`` ("Applies to", #5092) matches ``ctx.roll_kind`` exactly when set; with
    ``ctx.roll_kind_perks_only`` an unscoped perk does not match at all.
    """
    if perk.battle_action_kind and perk.battle_action_kind != (ctx.battle_action_kind or ""):
        return False
    # "Applies to" (#5092): a scoped perk reaches only its kind of roll, and a roll that
    # takes only scoped perks (an enchanted Strike's technique roll) refuses the rest.
    if perk.roll_kind and perk.roll_kind != ctx.roll_kind:
        return False
    if ctx.roll_kind_perks_only and not perk.roll_kind:
        return False
    if perk.mission_template_id is not None and (
        ctx.mission is None or ctx.mission.template_id != perk.mission_template_id
    ):
        return False
    return _mission_category_matches(perk, ctx, mission_category_ids)


def _mission_category_matches(
    perk: VowSituationalPerk, ctx: SituationContext, mission_category_ids: frozenset[int] | None
) -> bool:
    """Match an optional mission category using the caller's hoisted ids."""
    if perk.mission_category_id is not None:
        if ctx.mission is None:
            return False
        if mission_category_ids is None:
            mission_category_ids = mission_category_ids_for(ctx)
        if perk.mission_category_id not in mission_category_ids:
            return False
    return True


def dormant_perk_firings(  # noqa: PLR0913 - applicable_perks' resolution/target/attacker
    # triple plus the Task-1 scope columns (mission/battle_action_kind) baked in here, unlike
    # applicable_perks, which leaves scope filtering to the caller.
    subject: CharacterSheet,
    *,
    effect_kind: str | tuple[str, ...],
    resolution: object | None,
    target: CharacterSheet | None,
    mission: MissionInstance | None = None,
    battle_action_kind: str | None = None,
    attacker: object | None = None,
    roll_kind: str = "",
    roll_kind_perks_only: bool = False,
) -> list[FiredPerk]:
    """Every ``VowSituationalPerk`` of ``effect_kind`` that would have fired for
    ``subject``'s resolution if their vow were still engaged (#2536 slice 3,
    Task 7 — ruling 2's "loud OFF state").

    Candidates are the SUBJECT'S OWN active-but-DISENGAGED memberships ONLY
    (``_dormant_self_candidates`` — the inverted mirror of ``_self_candidates``'s
    engaged-only filter); a co-present ally's perk is never dormant — ally
    beneficiaries key on the MATE's role, not the subject's, so a mate's own
    disengagement is simply invisible here (the slice-2 reversal already made
    a mate's engagement irrelevant to whether their perk reaches the subject
    at all). Runs the SAME ``_PerkResolver`` situation evaluation
    ``applicable_perks`` runs, **plus** the Task-1 scope filter
    (``perk_scope_matches``, hoisted mission-category ids) inline — unlike
    ``applicable_perks``, which leaves scope filtering to each call site, this
    function returns an already-scope-filtered set so every wiring seam can
    hand its result straight to ``announce_dormant_perks`` (a CHECK_BONUS
    caller still applies its OWN ``check_type`` filter on top, same as it does
    for the live set).

    **Zero queries when the subject has no disengaged active membership** —
    ``_dormant_self_candidates`` reads the SAME cached
    ``character.covenant_roles.active_memberships`` list the live
    ``applicable_perks`` call (made immediately before this one at every
    wiring seam) has already warmed; this is the every-check fast path.
    """
    candidates = _dormant_self_candidates(subject)
    if not candidates:
        return []

    kinds = (effect_kind,) if isinstance(effect_kind, str) else tuple(effect_kind)
    perks_by_role = _fetch_candidate_perks({c.role_id for c in candidates}, kinds)
    if not perks_by_role:
        return []

    resolver = _PerkResolver(
        subject=subject, target=target, resolution=resolution, attacker=attacker
    )
    fired = _resolve_candidate_perks(candidates, perks_by_role, resolver)
    if not fired:
        return []

    scope_ctx = SituationContext(
        holder=subject,
        subject=subject,
        target=target,
        resolution=resolution,
        mission=mission,
        battle_action_kind=battle_action_kind,
        attacker=attacker,
        roll_kind=roll_kind,
        roll_kind_perks_only=roll_kind_perks_only,
    )
    mission_category_ids = mission_category_ids_for(scope_ctx)
    return [
        firing
        for firing in fired
        if perk_scope_matches(firing.perk, scope_ctx, mission_category_ids=mission_category_ids)
    ]


def announce_dormant_perks(dormant: list[FiredPerk], *, subject: CharacterSheet) -> None:
    """Announce every dormant firing as the "loud OFF state" (#2536 slice 3,
    Task 7, ruling 2): a disengaged vow says so out loud, at the exact moment
    it would have answered, instead of silently doing nothing.

    Exact line: ``"Your vow is not engaged, so {perk.name} did nothing
    here"``. Delivered to the HOLDER only through
    ``world.scenes.interaction_services.narrate_privately``, never the room.

    No-op (no query, no dispatch) when ``dormant`` is empty, ``subject`` has
    no character, or the character has no primary persona.
    """
    if not dormant:
        return

    subject_character = subject.character
    if subject_character is None:
        return

    from world.scenes.interaction_services import narrate_privately  # noqa: PLC0415

    for firing in dormant:
        narrate_privately(
            subject_character,
            f"Your vow is not engaged, so {firing.perk.name} did nothing here.",
        )


def _self_candidates(subject: CharacterSheet) -> list[VowHolderCandidate]:
    """Subject's own engaged roles — anchor AND resolved sub-role both apply.

    One query (the covenant-roles handler's cached ``active_memberships``) +
    a resolve call per subject's own engaged PRIMARY membership (bounded by
    the subject's own role count, not by perk count or mate count).

    **Secondary memberships (#2641):** contribute their ANCHOR role ONLY — no
    resolved-sub-role candidate (depth stays primary-only; deep rungs/
    graduation never apply to a secondary vow). Tagged ``is_secondary=True``
    so the resolver can potency-scale the firing.
    """
    return _own_candidates(subject, engaged=True)


def _own_candidates(subject: CharacterSheet, *, engaged: bool) -> list[VowHolderCandidate]:
    """The subject's own active memberships whose ``engaged`` flag equals ``engaged``. An
    engaged vow that does not list her fighting style is in neither set (#5967).

    Shared body of ``_self_candidates`` (engaged) and ``_dormant_self_candidates``
    (disengaged). A primary membership yields its stored role and its resolved
    sub-role (one candidate when they are the same row); a secondary yields its
    stored role only. Each candidate's anchor is the stored role's parent when
    the stored role is itself a sub-role, else the stored role.
    """
    character = subject.character
    if character is None:
        return []

    from world.covenants.services import resolve_effective_role  # noqa: PLC0415

    # role_id -> anchor_role_id; dicts keep the set semantics (one candidate per
    # role per lane) the earlier set-based gatherer had.
    primary_roles: dict[int, int] = {}
    secondary_roles: dict[int, int] = {}
    held = character.covenant_roles
    memberships = (
        held.working_memberships
        if engaged
        else [row for row in held.active_memberships if not row.engaged]
    )
    for membership in memberships:
        stored_role = membership.covenant_role
        anchor_role_id = (
            stored_role.parent_role_id if stored_role.parent_role_id is not None else stored_role.pk
        )
        if membership.is_secondary:
            secondary_roles[membership.covenant_role_id] = anchor_role_id
            continue
        primary_roles[membership.covenant_role_id] = anchor_role_id
        resolved_role = resolve_effective_role(character=character, role=stored_role)
        primary_roles[resolved_role.pk] = anchor_role_id

    candidates = [
        VowHolderCandidate(
            role_id=role_id,
            anchor_role_id=anchor_role_id,
            holder=subject,
            beneficiaries=_SELF_BENEFICIARIES,
            is_secondary=False,
        )
        for role_id, anchor_role_id in primary_roles.items()
    ]
    candidates.extend(
        VowHolderCandidate(
            role_id=role_id,
            anchor_role_id=anchor_role_id,
            holder=subject,
            beneficiaries=_SELF_BENEFICIARIES,
            is_secondary=True,
        )
        for role_id, anchor_role_id in secondary_roles.items()
    )
    return candidates


def _dormant_self_candidates(subject: CharacterSheet) -> list[VowHolderCandidate]:
    """Subject's own DISENGAGED (but still active) roles — the dormant-vow
    mirror of ``_self_candidates`` (#2536 slice 3, Task 7, ruling 2's "loud
    OFF state"). Same anchor + resolved sub-role ADD semantics, same
    ``_SELF_BENEFICIARIES`` set — a disengaged vow never buffs allies (dormant
    perks are never ``COVENANT_ALLIES``/``WHOLE_GROUP``-for-a-mate; the
    slice-2 reversal documented at the top of this module only concerns a
    co-present MATE's own engagement, never the SUBJECT's). Same
    secondary-anchor-only rule as ``_self_candidates`` (#2641).

    Zero queries beyond the cached handler list: ``character.covenant_roles
    .active_memberships`` is the SAME cached ``_rows`` list ``_self_candidates``
    already reads — every wiring seam calls this function right after its own
    live ``applicable_perks`` call, which has already warmed the cache, so
    this never issues a query of its own (the every-check fast path the
    module docstring's query-discipline section documents for the live path).
    """
    return _own_candidates(subject, engaged=False)


def _ally_candidates(
    subject: CharacterSheet, resolution: object | None
) -> list[VowHolderCandidate]:
    """Covenant-mates grouped with ``subject`` for this resolution.

    See the module docstring's "What counts as a covenant-mate" — a
    non-departed role in a covenant the SUBJECT is actively engaged in AND
    co-present per ``_group_sheet_ids``. The mate's OWN ``engaged`` flag is
    irrelevant (Tehom's 2026-07-20 reversal — a KO'd mate still in the fight
    keeps buffing; no death-spiral). Ally roles use BOTH the mate's STORED
    (anchor) ``covenant_role`` AND their resolved sub-role (ADD semantics,
    mirroring ``_self_candidates``) — see ``_ally_sub_role_candidates`` for
    the batched (not per-mate) resolution. Each candidate carries the MATE
    ROW's ``is_secondary`` flag (#2641) — a mate's secondary vow shares group
    perks scaled by the potency dial, same as it scales for the mate's own
    action.
    """
    character = subject.character
    if character is None:
        return []

    engaged_covenant_ids = {
        m.covenant_id for m in character.covenant_roles.active_memberships if m.engaged
    }
    if not engaged_covenant_ids:
        return []

    group_ids = _group_sheet_ids(subject, resolution)
    if not group_ids:
        return []

    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    mate_rows = list(
        CharacterCovenantRole.objects.filter(
            character_sheet_id__in=group_ids,
            covenant_id__in=engaged_covenant_ids,
            left_at__isnull=True,
        ).select_related("character_sheet", "covenant_role")
    )
    if not mate_rows:
        return []

    candidates = [
        VowHolderCandidate(
            role_id=row.covenant_role_id,
            anchor_role_id=(
                row.covenant_role.parent_role_id
                if row.covenant_role.parent_role_id is not None
                else row.covenant_role_id
            ),
            holder=row.character_sheet,
            beneficiaries=_ALLY_BENEFICIARIES,
            is_secondary=row.is_secondary,
        )
        for row in mate_rows
    ]
    candidates.extend(_ally_sub_role_candidates(mate_rows))
    return candidates


def _ally_sub_role_candidates(
    mate_rows: list[CharacterCovenantRole],
) -> list[VowHolderCandidate]:
    """Resolved sub-role candidates for ``mate_rows`` — the ally-side mirror
    of ``_self_candidates``' anchor+sub-role ADD semantics (#2536 review: a
    perk authored on a mate's sub-role — e.g. a level-3 resonance vow — must
    be able to fire for the group, not just the mate's base/anchor perks).

    Batched, not per-mate: ONE query fetches every relevant mate's active
    COVENANT_ROLE ``Thread`` row in a single shot (keyed by
    ``(owner, target_covenant_role)`` — the same pair the DB's
    ``one active thread per (owner, role)`` constraint enforces, so at most
    one thread per mate per role). ``CovenantRole.matching_variant`` is then
    called in Python per row; because ``CovenantRole`` is a SharedMemoryModel,
    mates who share the same anchor role resolve against the SAME identity-
    mapped Python instance, so ``matching_variant``'s underlying
    ``cached_sub_roles`` query fires once per DISTINCT role held among the
    mates, never once per mate (see the module docstring's query-discipline
    section).

    **Secondary memberships (#2641) contribute NO sub-role candidate** — depth
    stays primary-only, so a mate's SECONDARY row is excluded before the
    anchor filter below (its anchor-level candidate already came from
    ``_ally_candidates``'s own loop).
    """
    from world.covenants.models import CovenantRole  # noqa: PLC0415
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models import Thread  # noqa: PLC0415

    # Threads anchor COVENANT_ROLE resonance investment on the PRIMARY role
    # only (mirrors `_resolve_covenant_role_variant`'s single-depth guard) --
    # a mate whose stored membership already points at a sub-role has no
    # further sub-role to resolve. Secondary memberships never graduate
    # either (#2641).
    anchor_rows = [
        row
        for row in mate_rows
        if row.covenant_role.parent_role_id is None and not row.is_secondary
    ]
    if not anchor_rows:
        return []

    sheet_ids = {row.character_sheet_id for row in anchor_rows}
    role_ids = {row.covenant_role_id for row in anchor_rows}

    threads_by_owner_role = {
        (thread.owner_id, thread.target_covenant_role_id): thread
        for thread in Thread.objects.filter(
            owner_id__in=sheet_ids,
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role_id__in=role_ids,
            retired_at__isnull=True,
        ).select_related("resonance")
    }
    if not threads_by_owner_role:
        return []

    candidates: list[VowHolderCandidate] = []
    for row in anchor_rows:
        thread = threads_by_owner_role.get((row.character_sheet_id, row.covenant_role_id))
        if thread is None:
            continue
        variant = CovenantRole.matching_variant(
            row.covenant_role, resonance=thread.resonance, thread_level=thread.level
        )
        if variant is not None:
            candidates.append(
                VowHolderCandidate(
                    role_id=variant.pk,
                    anchor_role_id=row.covenant_role_id,
                    holder=row.character_sheet,
                    beneficiaries=_ALLY_BENEFICIARIES,
                    is_secondary=False,
                )
            )
    return candidates


def _group_sheet_ids(subject: CharacterSheet, resolution: object | None) -> list[int]:
    """``CharacterSheet`` PKs grouped with ``subject`` for this resolution
    (never includes ``subject``).

    Combat: every other ACTIVE ``CombatParticipant`` in the same encounter as
    ``evaluators._resolution_participant(resolution)`` (the single shared
    duck-read helper every combat-positioning evaluator also uses) — one
    query, the same co-presence roster ``evaluators.ally_low_health`` reads
    off ``resolution``. Non-combat
    (the honest documented choice, spec §2's "document what 'same group'
    means for non-combat"): co-present in ``subject``'s location's active
    Scene — room contents are an in-memory Evennia list (no query, same
    pattern ``handlers.can_engage_membership`` already uses for DURANCE
    co-presence); confirming an active Scene exists there is one query (the
    same ``get_active_scene`` lookup ``evaluators.during_negotiation`` uses).
    Empty when neither context is resolvable — a solo, ungrouped resolution
    has no allies.
    """
    from world.covenants.perks.evaluators import _resolution_participant  # noqa: PLC0415

    participant = _resolution_participant(resolution)
    if participant is not None:
        from world.combat.constants import ParticipantStatus  # noqa: PLC0415
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        return list(
            CombatParticipant.objects.filter(
                encounter_id=participant.encounter_id,
                status=ParticipantStatus.ACTIVE,
            )
            .exclude(character_sheet=subject)
            .values_list("character_sheet_id", flat=True)
        )

    character = subject.character
    if character is None:
        return []
    location = character.location
    if location is None:
        return []

    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    if get_active_scene(location) is None:
        return []

    return [
        obj.character_sheet.pk
        for obj in location.contents
        if obj.character_sheet is not None and obj.character_sheet.pk != subject.pk
    ]


def _fetch_candidate_perks(
    role_ids: set[int], effect_kinds: tuple[str, ...], *, with_perk_only: bool = False
) -> dict[int | None, list[VowSituationalPerk]]:
    """Every candidate perk of the requested kinds on ``role_ids``, keyed by role.

    ONE query + 2 prefetch queries (``situations``, ``rungs``) — 3 total,
    independent of how many perks/situations/rungs match, and independent of
    how many kinds are requested (the module docstring's query-discipline
    contract; ``effect_kind__in`` costs the same one query as a single
    ``effect_kind=`` would). With ``with_perk_only`` the same query also reads the rows
    that have no vow role (#4458), under the key ``None``; the caller decides whom they
    fire for.
    """
    from world.covenants.models import (  # noqa: PLC0415
        VowSituationalPerk,
        VowSituationalPerkRung,
        VowSituationalPerkSituation,
    )

    role_filter = Q(covenant_role_id__in=role_ids)
    if with_perk_only:
        role_filter |= Q(covenant_role__isnull=True)
    perks = VowSituationalPerk.objects.filter(role_filter, effect_kind__in=effect_kinds)
    # Each list fills a cached list on the row, which a situation's or rung's save or
    # delete clears (ADR-0298). A plain prefetch would park the first list read for good.
    perks = perks.prefetch_related(
        Prefetch(
            "situations",
            queryset=VowSituationalPerkSituation.objects.all(),
            to_attr="cached_situations",
        ),
        Prefetch("rungs", queryset=VowSituationalPerkRung.objects.all(), to_attr="cached_rungs"),
    )

    by_role: dict[int | None, list[VowSituationalPerk]] = {}
    for perk in perks:
        by_role.setdefault(perk.covenant_role_id, []).append(perk)
    return by_role


class SituationCheck:
    """Evaluates situations against the ONE (subject, target, resolution,
    attacker) tuple shared by every candidate holder in a single resolution
    (#4581, lifted out of ``_PerkResolver`` so vow added effects reuse it).

    Holds a per-instance evaluation cache keyed on ``(situation, params,
    holder_pk)`` (#2623 spec §2: two rows authoring the SAME situation with
    DIFFERENT params are distinct cache entries, since ``SituationParams`` is a
    hashable frozen dataclass), so a (situation, params) pair shared by several
    rows or holders is evaluated at most once. A blank ``situation`` means "no
    situation authored" and holds without evaluating anything.
    """

    def __init__(  # noqa: PLR0913 - one keyword per field of the shared evaluation tuple
        self,
        *,
        subject: CharacterSheet,
        target: CharacterSheet | None,
        resolution: object | None,
        attacker: object | None = None,
        mission: MissionInstance | None = None,
        act: KindlingAct | None = None,
    ) -> None:
        self.subject = subject
        self.target = target
        self.resolution = resolution
        self.attacker = attacker
        self.mission = mission
        self.act = act
        self._eval_cache: dict[tuple[str, SituationParams, int], bool] = {}

    def holds(self, situation: str, params: SituationParams, holder: CharacterSheet) -> bool:
        """True when ``situation`` (with ``params``) holds for ``holder`` right now."""
        if not situation:
            return True
        key = (situation, params, holder.pk)
        if key not in self._eval_cache:
            ctx = SituationContext(
                holder=holder,
                subject=self.subject,
                target=self.target,
                resolution=self.resolution,
                attacker=self.attacker,
                mission=self.mission,
                act=self.act,
            )
            self._eval_cache[key] = SITUATION_EVALUATORS[situation](ctx, params)
        return self._eval_cache[key]


class _PerkResolver:
    """Evaluates candidate perks against the ONE (subject, target, resolution,
    attacker) tuple shared by every candidate holder in a single
    ``applicable_perks`` call. Situation evaluation (and its per-call cache)
    is one ``SituationCheck``, so a (situation, params) pair shared by multiple
    candidate perks/holders is evaluated at most once. Zero new queries:
    params ride the prefetched ``situations``/``rungs`` rows (each row's
    ``.params`` property reads its own already-fetched columns) alongside the
    situation string that was already there.
    """

    def __init__(
        self,
        *,
        subject: CharacterSheet,
        target: CharacterSheet | None,
        resolution: object | None,
        attacker: object | None = None,
    ) -> None:
        self.subject = subject
        self.target = target
        self.resolution = resolution
        self.attacker = attacker
        self._situations = SituationCheck(
            subject=subject, target=target, resolution=resolution, attacker=attacker
        )
        self._target_name: str | None = None
        self._target_name_read = False

    def _target_name_for_announce(self) -> str | None:
        """The foe this resolution is about, by name (#5092): the subject's declared
        opponent this round in combat, else the action's target. Read once."""
        if not self._target_name_read:
            self._target_name_read = True
            self._target_name = _target_name(self.target, self.resolution)
        return self._target_name

    def _ally_name_for_announce(
        self, requirements: list[tuple[str, SituationParams]], holder: CharacterSheet
    ) -> str | None:
        """The ally a held situation names (#5092): the first held situation with an ally
        finder that answers, by name."""
        for situation, params in requirements:
            finder = SITUATION_ALLY_FINDERS.get(situation)
            if finder is None:
                continue
            ctx = SituationContext(
                holder=holder,
                subject=self.subject,
                target=self.target,
                resolution=self.resolution,
                attacker=self.attacker,
            )
            ally_id = finder(ctx, params)
            if ally_id is not None:
                return _character_name(ally_id)
        return None

    def _holds(self, situation: str, params: SituationParams, holder: CharacterSheet) -> bool:
        return self._situations.holds(situation, params, holder)

    def resolve(
        self, perk: VowSituationalPerk, *, holder: CharacterSheet, is_secondary: bool = False
    ) -> FiredPerk | None:
        """``None`` if the perk's base situations don't all hold; else a
        ``FiredPerk`` at base or the highest qualifying rung (spec §2's
        cumulative rung-resolution rule — each rung requires every lower
        rung's extra situation to also hold, each with its OWN authored
        params).

        ``is_secondary`` (#2641) is carried straight onto the returned
        ``FiredPerk`` — this resolver doesn't scale magnitude itself, it just
        tags provenance for the caller's magnitude/guarantee seam to read.
        """
        base_requirements = [(row.situation, row.params) for row in perk.cached_situations]
        if not all(
            self._holds(situation, params, holder) for situation, params in base_requirements
        ):
            return None

        magnitude_tenths = perk.magnitude_tenths
        rung_number: int | None = None
        cumulative_requirements = list(base_requirements)
        held_requirements = list(base_requirements)
        for rung in perk.cached_rungs:  # Meta.ordering = ["perk", "rung_number"]
            cumulative_requirements.append((rung.extra_situation, rung.params))
            if not all(
                self._holds(situation, params, holder)
                for situation, params in cumulative_requirements
            ):
                break
            magnitude_tenths = rung.magnitude_tenths
            rung_number = rung.rung_number
            held_requirements = list(cumulative_requirements)

        template = perk.announce_template
        return FiredPerk(
            perk=perk,
            holder=holder,
            magnitude_tenths=magnitude_tenths,
            rung_number=rung_number,
            is_secondary=is_secondary,
            ally_name=(
                self._ally_name_for_announce(held_requirements, holder)
                if "{ally}" in template
                else None
            ),
            target_name=self._target_name_for_announce() if "{target}" in template else None,
        )


def _character_name(character_id: int) -> str | None:
    """A character's key for an announce line (#5092), by id: the same name {holder} uses."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.filter(pk=character_id).values_list("db_key", flat=True).first()


def _target_name(target: CharacterSheet | None, resolution: object | None) -> str | None:
    """The foe a resolution is about, by name (#5092): in combat the opponent the subject
    declared this round (the same read the target situations use), else the action's
    target character."""
    from world.covenants.perks.evaluators import (  # noqa: PLC0415
        _resolution_participant,
        _subject_focused_opponent,
    )

    participant = _resolution_participant(resolution)
    if participant is not None:
        opponent = _subject_focused_opponent(participant)
        if opponent is not None:
            return opponent.name
    if target is not None and target.character is not None:
        return worn_name(target)
    return None


#: What an announce placeholder says when nothing fills it (#5092): a rung or situation
#: edited after the line was written, or a resolution with no foe in it.
ANNOUNCE_FALLBACKS = {"ally": "an ally", "target": "the foe"}


class _AnnounceValues(dict):
    """Placeholder values for ``str.format_map`` that never raise: a known placeholder
    with no value falls back to plain words, an unknown one renders as nothing."""

    def __missing__(self, key: str) -> str:
        return ANNOUNCE_FALLBACKS.get(key, "")


def render_announce(firing: FiredPerk, *, holder_name: str, subject_name: str) -> str:
    """The perk's announce line with ``{holder}``, ``{subject}``, ``{target}`` and
    ``{ally}`` filled in (#5092); never raises, never leaves a raw placeholder."""
    values = _AnnounceValues(holder=holder_name, subject=subject_name)
    if firing.ally_name:
        values["ally"] = firing.ally_name
    if firing.target_name:
        values["target"] = firing.target_name
    try:
        return firing.perk.announce_template.format_map(values)
    except (ValueError, IndexError, AttributeError, KeyError):
        # A malformed line ("{", "{0}", "{holder.x}") says its words without placeholders.
        return firing.perk.announce_template.replace("{", "").replace("}", "")


def sum_potency_scaled_magnitudes(fired: list[FiredPerk]) -> int:
    """Σ over ``fired`` of ``magnitude_tenths / 10 × one level's width`` (#2536, #5093),
    int-truncated, with each SECONDARY-sourced firing's contribution additionally scaled
    by ``SecondaryVowConfig.potency_tenths / 10`` (#2641) first.

    A perk is sized like a buff: its authored tenths are a share of one CHECK level's
    width, at the rung of the HOLDER's vow thread (``vow_thread_level`` on the perk's
    role), so a covenant mate's perk helping someone else is sized by the mate's thread,
    never the helped character's. Only that one thread counts; a holder's other threads
    add nothing, and a holder with no vow thread (or one under rung 1) adds 0. Shared by
    every magnitude seam that sums ``FiredPerk`` rows, ``vow_situational_power_term``
    (``world.magic.services.power_terms``) and ``_situational_perk_check_bonus``
    (``world.checks.services``): one rule, one place. The baseline rows load once, only
    when a firing's holder has a vow thread, and the potency config at most once, lazily
    (only when a secondary firing is actually present), so the common all-primary case
    costs no extra query. A database with no CHECK baseline rows sizes every perk at 0.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.modifier_values import load_baselines  # noqa: PLC0415
    from world.magic.services.threads import (  # noqa: PLC0415
        vow_thread_level,
        vow_thread_width,
    )

    baselines = None
    potency_tenths: int | None = None
    total = Decimal(0)
    for firing in fired:
        if firing.perk_thread_level is not None:
            thread_level = firing.perk_thread_level
        else:
            thread_level = vow_thread_level(firing.holder, firing.perk.covenant_role)
        if thread_level <= 0:
            continue
        if baselines is None:
            baselines = load_baselines()
        width = vow_thread_width(thread_level, baselines)
        contribution = Decimal(width) * firing.magnitude_tenths / 10
        if firing.is_secondary:
            if potency_tenths is None:
                from world.covenants.services import secondary_vow_config  # noqa: PLC0415

                potency_tenths = secondary_vow_config().potency_tenths
            contribution = contribution * Decimal(potency_tenths) / 10
        total += contribution
    return int(total)


def announce_fired_perks(
    fired: list[FiredPerk],
    *,
    subject: CharacterSheet,
    location: ObjectDB | None,
) -> None:
    """Announce every fired perk as a loud, visible moment in BOTH clients
    (#2536 spec §5, ruling 1 — HARD telnet parity; Task 6).

    **Dual dispatch per firing:** a persisted, Narrator-authored OUTCOME
    ``Interaction`` broadcast over the interaction WebSocket payload — the
    same machinery ``combat.interaction_services.broadcast_action_outcome``
    uses (``create_interaction`` + ``_build_interaction_payload`` +
    ``_broadcast_to_location``) — PLUS a direct ``location.msg_contents(text)``
    text companion so bare telnet clients render the identical line. This is
    the verified gap the spec calls out: ``broadcast_action_outcome`` alone is
    WS-only (no text companion), so it must NOT be reused as-is for this path.

    **The telnet primitive is ``location.msg_contents``, called directly on
    the caller-supplied ``location`` — NOT ``flows.service_functions
    .communication.message_location``.** ``message_location`` resolves its
    broadcast room internally from ``caller.obj.location`` (an object it is
    handed), ignoring the ``location`` this function actually received; every
    existing production caller of it (e.g. ``world.scenes.interaction_views``'
    pose-create view) supplies a caller who is genuinely standing where the
    text should land, so that resolution is invisible there. This function has
    no single "acting character" that is reliably co-located with ``location``
    (a mate's fired perk, an ally-benefit firing, etc. can legitimately name a
    ``holder`` elsewhere) — the one value this function is actually handed
    that is guaranteed to be the right room is ``location`` itself. Calling
    ``location.msg_contents(text)`` directly (mirroring
    ``world.combat.escalation``'s room-wide surge narration, the other
    precedent in the codebase for a caller-less room broadcast) reaches every
    telnet session physically present in ``location`` — the honest primitive
    for "broadcast to this room," independent of who or what triggered it.

    ``announce_template`` is rendered by ``render_announce`` with the firing's
    ``holder`` name, ``subject``'s name, and (#5092) the ``{target}`` foe and the
    ``{ally}`` whose action made the situation true, each with a plain-words
    fallback (the template's documented placeholders — NOT the funcparser actor-
    stance syntax ``message_location``'s own ``mapping`` machinery
    understands), then prefixed with ``perk.name`` — the "announced label"
    per the model's own help_text (e.g. "Scout's Instinct") — mirroring
    spec §5's presentation example ("Scout's Instinct: you have revealed a
    trap!") so two different perks firing for one character stay
    distinguishable in the announce line itself, not only in the ledger. By
    the time either dispatch sees the text it is fully resolved — mirrors
    how ``interaction_views.py`` hands an already-authored player pose
    straight to ``message_location``.

    **A hidden cast stays hidden (#5659).** While a cast resolves, a line about its caster
    goes only to those who noticed who cast it, and is stored for them alone
    (``cast_observation.audience_for_line_about``). Every other line goes to the room.

    **Call once per resolution — dedup is a CALL-SITE discipline, not a
    loop-internal one.** Call this from the provider/seam that computed
    ``fired`` (``vow_situational_power_term`` for POWER_BONUS,
    ``_situational_perk_check_bonus`` for CHECK_BONUS), never from
    ``applicable_perks`` itself: ``applicable_perks`` may legitimately be
    called more than once for a single player action (e.g. a combat
    action's offense check and its separate penetration check are two
    distinct resolutions, each entitled to its own announce). Both wired
    seams are verified to invoke ``applicable_perks`` exactly once per real
    resolution: ``_derive_power`` is called exactly once inside
    ``use_technique``'s orchestration (the single production entry point
    for a cast — combat, clash, and non-combat casts all converge there
    before any power derivation happens), and a production
    ``perform_check`` call computes its breakdown exactly once (the test-
    rig forced-outcome branch is mutually exclusive with the normal-roll
    branch — never both run for one call). Calling from inside each
    provider therefore cannot double-announce a single firing. A perk's
    ``effect_kind`` is a single value, so the SAME perk row can never fire
    from both seams for one resolution either — no cross-seam duplicate is
    possible.

    No-ops (no query, no dispatch) when ``fired`` is empty or ``location``
    is ``None`` (nowhere to broadcast — mirrors ``message_location``'s and
    ``push_interaction``'s own "no location, no message" guards; this
    function's own guard covers ``location.msg_contents`` needing a real
    room too).
    """
    if not fired or location is None:
        return

    from world.magic.services.cast_observation import audience_for_line_about  # noqa: PLC0415
    from world.scenes.constants import InteractionMode, InteractionVisibility  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        _broadcast_to_location,
        _build_interaction_payload,
        _send_to_objects,
        create_interaction,
        get_active_scene,
        outcome_recipients,
        send_outcome_text_to_non_web,
    )
    from world.scenes.narrator import get_or_create_narrator_persona  # noqa: PLC0415

    subject_character = subject.character
    subject_name = worn_name(subject) if subject_character is not None else str(subject)

    narrator = get_or_create_narrator_persona()
    # Scene link (Minor review fix, mirrors broadcast_action_outcome's
    # scene=encounter.scene): resolved from location the same way every other
    # room-scoped active-scene lookup does, so a perk-announce OUTCOME row
    # participates in scene-log replay like the precedent it's modeled on.
    scene = get_active_scene(location)

    for firing in fired:
        holder_character = firing.holder.character
        holder_name = (
            worn_name(firing.holder) if holder_character is not None else str(firing.holder)
        )
        rendered = render_announce(firing, holder_name=holder_name, subject_name=subject_name)
        # perk.name is the "announced label" (its help_text's own words, e.g.
        # "Scout's Instinct") — spec §5's presentation example prefixes it
        # onto the templated line ("Scout's Instinct: you have revealed a
        # trap!") so two different perks firing for one character stay
        # distinguishable in BOTH the WS payload and the telnet line, not
        # only in the (separately labeled) power/check ledger.
        text = f"{firing.perk.name}: {rendered}"
        audience = audience_for_line_about({subject.pk, firing.holder.pk}, text)

        interaction = create_interaction(
            persona=narrator,
            content=text,
            mode=InteractionMode.OUTCOME,
            scene=scene,
            receivers=audience.full if audience is not None else None,
            visibility=(
                InteractionVisibility.PERCEIVED_ONLY
                if audience is not None
                else InteractionVisibility.DEFAULT
            ),
        )
        payload = _build_interaction_payload(
            interaction_id=interaction.pk,
            persona=narrator,
            content=interaction.content,
            mode=interaction.mode,
            timestamp=interaction.timestamp.isoformat(),
            scene_id=interaction.scene_id,
            interaction=interaction,
        )
        if audience is not None:
            _send_to_objects(outcome_recipients(interaction, location=location), payload)
            send_outcome_text_to_non_web(interaction, location=location)
            continue
        _broadcast_to_location(location, payload)
        # Telnet companion (CRITICAL review fix — ruling 1, HARD): deliver
        # directly to `location` via Evennia's own room-broadcast primitive
        # rather than `message_location` (which would resolve the broadcast
        # room from an unrelated caller's own location — see docstring).
        location.msg_contents(as_written(text))


def record_ground_preparation_from_cast(
    character_sheet: CharacterSheet,
    technique: Technique,
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> bool:
    """Record (or refresh) a ``PreparedGround`` off an out-of-combat PERCEPTION cast.

    The riding rule (#2646): "the vow never hands you a new verb." This is not a
    new player action — it is a side effect that answers to an EXISTING one (an
    out-of-combat standalone cast of a perception technique), called from
    ``world.scenes.cast_services._resolve_and_pose_cast`` after the cast request
    resolves. Returns True iff a ``PreparedGround`` row was created or moved; a
    pure no-op (no writes) on any unmet condition below.

    ALL of the following must hold:

    - ``technique`` counts as ``TechniqueFunction.PERCEPTION``: staff tagged it, or it
      puts up a magical sight (``world.magic.services.technique_functions``).
    - ``character_sheet`` holds a working vow (the ``covenant_roles`` handler's
      ``working_memberships``) whose
      ``covenant_role.prepares_ground`` is True — a data-authored flag, not
      every role prepares ground.
    - ``character_sheet`` is NOT currently a participant in an active
      ``CombatEncounter`` (``world.combat.round_context.
      resolve_combat_round_context`` returns ``None``) — ground preparation is
      an out-of-combat act only; a cast mid-fight never rides this.
    - ``room`` resolves to a ``RoomProfile`` (``evennia_extensions.RoomProfile``)
      — ``None`` (no location) or a room with no game-world extension row cannot
      be prepared.

    On success: ``PreparedGround.objects.update_or_create(prepared_by=
    character_sheet, defaults={"room_profile": profile, "prepared_at":
    timezone.now()})`` — the model's ``prepared_by`` OneToOne means a second call
    in a DIFFERENT room MOVES the character's one active prepared ground rather
    than stacking a second row (re-preparing elsewhere abandons the old spot).
    Query budget: one function-exists check, the cached memberships, the (cached)
    round-context resolution, then the update_or_create itself — never more than
    a small fixed number of queries, no query in a loop.
    """
    if room is None:
        return False

    from world.magic.constants import TechniqueFunction  # noqa: PLC0415
    from world.magic.models import Technique as TechniqueModel  # noqa: PLC0415
    from world.magic.services.technique_functions import carries_function_q  # noqa: PLC0415

    perception = carries_function_q(TechniqueFunction.PERCEPTION)
    if not TechniqueModel.objects.filter(perception, pk=technique.pk).exists():
        return False

    has_flagged_engaged_role = any(
        membership.covenant_role.prepares_ground
        for membership in character_sheet.character.covenant_roles.working_memberships
    )
    if not has_flagged_engaged_role:
        return False

    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    if resolve_combat_round_context(character_sheet) is not None:
        return False

    try:
        profile = room.room_profile
    except ObjectDoesNotExist:
        return False

    from world.room_features.models import PreparedGround  # noqa: PLC0415

    PreparedGround.objects.update_or_create(
        prepared_by=character_sheet,
        defaults={"room_profile": profile, "prepared_at": timezone.now()},
    )
    return True
