"""Shared helpers for committing a thread pull as a ``CombatPull`` row.

This module is intentionally thin — it exists so that both the cast-declaration
path (``CastTechniqueAction._commit_combat_pull``) and the clash-contribution
path (``_dispatch_clash_contribution`` in ``actions.player_interface``) can
commit a pull via the same logic without duplicating the error-mapping.

The function is designed to be called at **declaration time** (before the round
resolves) so that the combat read-path — ``_sum_active_flat_bonuses`` and
``compute_intensity_for_clash`` in ``world.combat.services`` — sees the committed
``CombatPull`` row during resolution.

``build_cast_pull_declaration`` is the single ID→declaration resolver for the web
path: given the caster's sheet PK plus ``tier`` / ``thread_ids``
IDs (as sent by the frontend over JSON), it resolves ORM instances and builds a
``CastPullDeclaration``.  Accepting an ``int`` instead of a ``CharacterSheet``
instance avoids a superfluous SELECT when the caller holds only a cached FK id
(e.g. ``persona.character_sheet_id``).  The non-combat cast serializer
(``world.scenes.action_serializers._validate_cast_pull``) delegates its core
resolution to this helper so the logic lives in exactly one place.

``resolve_pull_from_kwargs`` normalises the two entry points — a pre-built
``CastPullDeclaration`` object (telnet) and raw pull IDs (web) — into a single
``CastPullDeclaration | None``.  Both combat seams
(``CastTechniqueAction.round_declaration`` and
``_dispatch_clash_contribution``) call this helper instead of reading
``kwargs["cast_pull"]`` directly so both transports converge transparently.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from world.checks.services import difficulty_points

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.combat.models import (
        CombatEncounter,
        CombatParticipant,
        CombatPull,
        CombatPullResolvedEffect,
    )
    from world.covenants.perks.context import SituationContext
    from world.magic.models import Technique
    from world.magic.types.burn import BurnResult
    from world.magic.types.magic_skills import CastCheck
    from world.magic.types.pull import (
        CastPullDeclaration,
        PullActionContext,
        ResonancePullResult,
    )


#: The declaration kwarg carrying a pull already paid for a declaration still to be accepted
#: (#3771). Only server code can fill it: the reader accepts a ``CastPullDeclaration``.
PAID_PULL_KEY = "paid_pull"


def build_cast_pull_declaration(
    owner_sheet_id: int,
    *,
    tier: int,
    thread_ids: list[int],
    burn: Sequence[tuple[int, int]] = (),
    payer_ids: Mapping[Any, Any] | None = None,
) -> CastPullDeclaration:
    """Resolve raw pull IDs into a ``CastPullDeclaration`` scoped to *owner_sheet_id*.

    This is the single ID→declaration resolver shared between the web combat
    dispatch path (which sends JSON IDs) and the non-combat cast serializer
    (``world.scenes.action_serializers._validate_cast_pull``).  Telnet passes
    pre-built ``CastPullDeclaration`` objects and does not use this function.

    The threads may be of different resonances; each is paid by the resonance named for
    it in ``payer_ids``, else its leading one (#5066, #5123, maintainer ruling 2026-11-11).

    Args:
        owner_sheet_id: PK of the caster's ``CharacterSheet``; threads must be owned
            by this sheet.  Accepting an ``int`` instead of the ORM instance avoids an
            extra SELECT when the caller already holds the cached FK id (e.g.
            ``persona.character_sheet_id`` or ``sheet.pk`` on a loaded instance).
        tier: Pull tier (1–3).
        thread_ids: Ordered list of ``Thread`` PKs to include in the pull.
        burn: The ``(resonance id, points)`` pairs the caster asks to burn with the pull
            for strain (#4736, #5347): any resonance she holds, each named once.
        payer_ids: Thread id -> the id of the resonance paying for that thread (#5123).
            Each key must be a pulled thread and each value a resonance the character
            holds.

    Returns:
        A ``CastPullDeclaration`` carrying the resolved ``Thread`` rows (as a tuple)
        and, for a burn, one ``BurnPartRequest`` per resonance named.

    Raises:
        ``world.magic.exceptions.InvalidImbueAmount``: When any thread id is unknown,
            retired, belongs to a different sheet or repeats.  A single
            ``InvalidImbueAmount`` is raised rather than distinct per-field errors so
            that callers can catch at the ``MagicError`` boundary; the DRF serializer
            maps it to a ``ValidationError`` at the serializer boundary.
    """
    from world.magic.constants import MAX_RESONANCE_BURN  # noqa: PLC0415
    from world.magic.exceptions import (  # noqa: PLC0415
        InvalidImbueAmount,
        ResonanceBurnInvalid,
    )
    from world.magic.models import Resonance, Thread  # noqa: PLC0415
    from world.magic.services.pull_payers import resolve_pull_payers  # noqa: PLC0415
    from world.magic.services.threads import get_pull_cost  # noqa: PLC0415
    from world.magic.types.burn import BurnPartRequest  # noqa: PLC0415
    from world.magic.types.pull import CastPullDeclaration as _CastPullDeclaration  # noqa: PLC0415

    if sum(points for _resonance_id, points in burn) > MAX_RESONANCE_BURN:
        raise ResonanceBurnInvalid
    # Refuse a tier with no authored cost row here, before the cast or commit reads it.
    get_pull_cost(tier, None)
    threads = list(
        Thread.objects.filter(
            pk__in=thread_ids,
            owner_id=owner_sheet_id,
            retired_at__isnull=True,
        ).select_related("resonance")
    )
    if len(threads) != len(thread_ids):
        msg = "Each pulled thread must exist, be active, be yours, and appear only once."
        raise InvalidImbueAmount(msg)
    by_id = {thread.pk: thread for thread in threads}
    burn_resonances = Resonance.objects.in_bulk([resonance_id for resonance_id, _points in burn])
    if len(burn_resonances) != len(burn):
        raise ResonanceBurnInvalid
    return _CastPullDeclaration(
        tier=tier,
        threads=tuple(by_id[pk] for pk in thread_ids),
        burn_parts=tuple(
            BurnPartRequest(resonance=burn_resonances[resonance_id], points=points)
            for resonance_id, points in burn
        ),
        payers=resolve_pull_payers(owner_sheet_id, thread_ids, payer_ids),
    )


def resolve_pull_from_kwargs(
    sheet: CharacterSheet,
    kwargs: dict[str, Any],
) -> CastPullDeclaration | None:
    """Normalise telnet-object and web-ID pull kwargs into a ``CastPullDeclaration``.

    Two transports reach the combat pull seams:

    - **Telnet** passes ``cast_pull`` as a pre-built ``CastPullDeclaration``
      (ORM instances already resolved by the command parser).
    - **Web** passes raw IDs: ``pull_tier`` (int), ``pull_thread_ids`` (list[int], of
      any resonances, #5066), and optionally ``pull_burn`` (#4736, #5347): a list of
      ``{"resonance_id": int, "points": int}``, the resonances to burn with the pull for
      strain, any she holds, each named once, and ``pull_payers``
      (``{thread_id: resonance_id}``, #5123) naming the resonance that pays for each thread it
      lists (the others are paid by their leading resonance).

    This helper normalises both into a single ``CastPullDeclaration | None`` so
    both combat seams (``CastTechniqueAction.round_declaration`` and
    ``_dispatch_clash_contribution``) can call it instead of reading
    ``kwargs["cast_pull"]`` directly.

    Args:
        sheet: The caster's ``CharacterSheet``; used only for the ID path (web).
        kwargs: The raw dispatch kwargs dict.

    Returns:
        - The pre-built ``CastPullDeclaration`` from ``kwargs["cast_pull"]`` when
          present (telnet path — no DB queries needed).
        - A newly-built ``CastPullDeclaration`` from ``pull_tier`` /
          ``pull_thread_ids`` when those keys are present (web path).
        - ``None`` when neither form is present (no pull declared).

    Raises:
        ``world.magic.exceptions.InvalidImbueAmount``: Propagated from
            ``build_cast_pull_declaration`` when any web-form ID is invalid.
        ``actions.errors.ActionDispatchError``: With ``PULL_INVALID`` wrapping an
            ``InvalidImbueAmount`` at the combat-seam call sites (the helpers above
            this layer map the MagicError; this function does not). With
            ``BURN_NEEDS_PULL`` when ``pull_burn`` is set and no pull is declared
            (no pull, no burn).
    """
    from world.magic.types.pull import CastPullDeclaration as _CastPullDeclaration  # noqa: PLC0415

    # Telnet path: pre-built CastPullDeclaration object already in kwargs.
    cast_pull = kwargs.get("cast_pull")
    if isinstance(cast_pull, _CastPullDeclaration):
        return cast_pull

    # Web path: raw IDs passed via JSON kwargs.
    tier = kwargs.get("pull_tier")
    thread_ids = kwargs.get("pull_thread_ids")
    burn = _parse_pull_burn(kwargs.get("pull_burn"))
    raw_payers = kwargs.get("pull_payers")
    if tier is not None and thread_ids is not None:
        return build_cast_pull_declaration(
            sheet.pk,
            tier=int(tier),
            thread_ids=[int(t) for t in thread_ids],
            burn=burn,
            payer_ids=raw_payers or None,
        )
    if any(points > 0 for _resonance_id, points in burn):
        from actions.errors import ActionDispatchError  # noqa: PLC0415

        raise ActionDispatchError(ActionDispatchError.BURN_NEEDS_PULL)

    return None


def _parse_pull_burn(raw: object) -> tuple[tuple[int, int], ...]:
    """The web ``pull_burn`` kwarg as ``(resonance id, points)`` pairs, strictly (#5347).

    Absent or ``None`` is no burn. Anything but a list of
    ``{"resonance_id": int, "points": int}`` is refused, never coerced or clamped: a
    non-list, an entry that is not a mapping with those two whole numbers (a string, a
    float, a bool), a negative number of points, a resonance named twice, or points that
    add up to more than ``MAX_RESONANCE_BURN``.

    Raises:
        ActionDispatchError(BURN_INVALID): The value is not such a list.
    """
    from actions.errors import ActionDispatchError  # noqa: PLC0415
    from world.magic.constants import MAX_RESONANCE_BURN  # noqa: PLC0415

    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ActionDispatchError(ActionDispatchError.BURN_INVALID)
    pairs: list[tuple[int, int]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ActionDispatchError(ActionDispatchError.BURN_INVALID)
        fields = cast("dict[str, object]", entry)
        resonance_id = fields.get("resonance_id")
        points = fields.get("points")
        if (
            not isinstance(resonance_id, int)
            or not isinstance(points, int)
            or isinstance(resonance_id, bool)
            or isinstance(points, bool)
        ):
            raise ActionDispatchError(ActionDispatchError.BURN_INVALID)
        pairs.append((resonance_id, points))
    if (
        any(points < 0 for _resonance_id, points in pairs)
        or len({resonance_id for resonance_id, _points in pairs}) != len(pairs)
        or sum(points for _resonance_id, points in pairs) > MAX_RESONANCE_BURN
    ):
        raise ActionDispatchError(ActionDispatchError.BURN_INVALID)
    return tuple(pairs)


def pull_action_context(
    participant: CombatParticipant,
    *,
    encounter: CombatEncounter,
    technique_id: int,
    cast_check: CastCheck | None,
    target: ObjectDB | None = None,
) -> PullActionContext:
    """The action one combat use of a technique is, for matching threads to it (#5066).

    The traits the use rolls (#4450) are in its action, so a TRAIT thread on the
    caster's stat, a skill or the technique skill relates to it; so does the combat
    style's skill while it counts on the hit roll (#4884); and so does a TECHNIQUE
    thread on the technique (or a prerequisite of it). ``commit_combat_pull`` decides
    which threads may be pulled with this context, and ``round_pull_bonus`` decides
    which committed pull effects reach a use with the same one, so a pull is matched
    by one test at both ends. The roll's terms go with it, so a pull's worth check can
    borrow the Path's stat (#5394).
    """
    from world.magic.services.magic_skills import cast_involved_trait_ids  # noqa: PLC0415
    from world.magic.types.pull import (  # noqa: PLC0415
        PullActionContext as _PullActionContext,
        involved_rooms,
    )

    return _PullActionContext(
        combat_encounter=encounter,
        participant=participant,
        involved_techniques=(technique_id,),
        involved_objects=involved_rooms(participant.character_sheet.character.db_location_id),
        involved_traits=with_style_skill(
            participant.character_sheet, cast_involved_trait_ids(cast_check)
        ),
        target=target,
        check_type=cast_check.check_type if cast_check is not None else None,
        extra_traits=cast_check.extra_traits if cast_check is not None else (),
    )


def pull_alone_context(participant: CombatParticipant) -> PullActionContext:
    """The action a pull declared on its own is matched against (#5066).

    No one use: every technique she knows and every trait those techniques roll (and her
    combat style's skill while it counts). A thread that relates to any of her uses may
    be pulled; each use it then boosts is still matched on its own
    (``round_pull_bonus``).
    """
    from world.magic.models import CharacterTechnique  # noqa: PLC0415
    from world.magic.services.magic_skills import (  # noqa: PLC0415
        cast_involved_trait_ids,
        resolve_cast_check_for_path,
    )
    from world.magic.types.pull import (  # noqa: PLC0415
        PullActionContext as _PullActionContext,
        involved_rooms,
    )
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    sheet = participant.character_sheet
    character = sheet.character
    # Her Path is the same for every technique: read it once (#5394).
    path = current_path_for_character(character)
    technique_ids: list[int] = []
    trait_ids: set[int] = set()
    for hold in CharacterTechnique.objects.filter(character=sheet).select_related("technique"):
        technique_ids.append(hold.technique_id)
        trait_ids.update(cast_involved_trait_ids(resolve_cast_check_for_path(hold.technique, path)))
    return _PullActionContext(
        combat_encounter=participant.encounter,
        participant=participant,
        involved_techniques=tuple(technique_ids),
        involved_objects=involved_rooms(character.db_location_id),
        involved_traits=with_style_skill(sheet, tuple(sorted(trait_ids))),
    )


def round_pull_bonus(
    participant: CombatParticipant,
    *,
    kind: str,
    technique_id: int,
    cast_check: CastCheck | None,
) -> int:
    """What this round's committed pulls add of ``kind`` to one use of a technique (#5066).

    A pull lasts the round, but it boosts only the uses its threads relate to: an
    effect counts when its source thread is in this use's action
    (``_anchor_in_action`` over ``pull_action_context``, the test the pull passed when
    it was committed). A pull committed with a clash contribution on one technique
    adds nothing to a cast of an unrelated technique that round, and the reverse.

    A distinction's resonance bonus folded into the pull (``_fold_distinction_pull_bonus``,
    stored with no ``authored_value``) belongs to the pull as a whole, not to the thread
    it is filed under, so it counts when any of the pull's threads (``CombatPull.threads``,
    read only for such a row) relates to the use.

    Reads the prefetched active-pull list, and builds the use's context only when an
    effect of ``kind`` is there to match.
    """
    return _committed_pull_bonus(
        participant,
        kind=kind,
        use_context=lambda: pull_action_context(
            participant,
            encounter=participant.encounter,
            technique_id=technique_id,
            cast_check=cast_check,
        ),
    )


def strike_pull_use(participant: CombatParticipant, *, check_type: CheckType) -> PullActionContext:
    """The use a Strike is, for a pull to match against (#5424).

    A Strike names no technique, so its use is what it rolls: the traits of ``check_type``
    and the combat style's skill while it counts, in her room. A pull reaches it by the same
    test as a cast's: the effect's source thread is in that action, and a vow thread is in
    every action while the vow is engaged.
    """
    from world.magic.services.magic_skills import involved_trait_ids  # noqa: PLC0415
    from world.magic.types.pull import (  # noqa: PLC0415
        PullActionContext as _PullActionContext,
        involved_rooms,
    )

    sheet = participant.character_sheet
    return _PullActionContext(
        combat_encounter=participant.encounter,
        participant=participant,
        involved_objects=involved_rooms(sheet.character.db_location_id),
        involved_traits=with_style_skill(sheet, involved_trait_ids(check_type, ())),
        check_type=check_type,
    )


def strike_pull_bonus(participant: CombatParticipant, *, check_type: CheckType) -> int:
    """What this round's committed pulls add to a Strike's hit roll, as points (#5424).

    The pulls are level terms (``pull_roll_points``) matched against the Strike's use
    (``strike_pull_use``).
    """
    return pull_roll_points(participant, use=strike_pull_use(participant, check_type=check_type))


def pull_roll_points(
    participant: CombatParticipant,
    *,
    use: PullActionContext | None = None,
    technique: Technique | None = None,
    cast_check: CastCheck | None = None,
) -> int:
    """What this round's committed pulls add to one roll, as points at the holder's width.

    A pull is a level term on the roll's own target (#5424, ruling 25): the terms are read
    once (``pull_level_terms``: one boost per pulled thread, never the sum of its tiers) and
    become points here, where the roll counts them, so the roll never adds a second flat bonus.
    The use is ``use`` when given, else the cast of ``technique`` (``cast_check``).
    """
    from world.checks.levels import levels_to_points  # noqa: PLC0415
    from world.mechanics.level_terms import (  # noqa: PLC0415
        LevelTermContext,
        holder_level_of,
        pull_level_terms,
    )

    sheet = participant.character_sheet
    if not sheet.character.combat_pulls.active_for_encounter(participant.encounter):
        return 0
    terms = pull_level_terms(
        sheet,
        context=LevelTermContext(
            encounter=participant.encounter,
            technique=technique,
            cast_check=cast_check,
            pull_use=use,
        ),
    )
    if not terms:
        return 0
    return levels_to_points(
        sum((term.levels for term in terms), Decimal(0)), holder_level=holder_level_of(sheet)
    )


def _committed_pull_bonus(
    participant: CombatParticipant,
    *,
    kind: str,
    use_context: Callable[[], PullActionContext],
) -> int:
    """The sum of this round's committed ``kind`` effects that reach the use ``use_context``
    builds. The context is built only when an effect of ``kind`` is there to match."""
    character = participant.character_sheet.character
    pulls = [
        pull
        for pull in character.combat_pulls.active_for_encounter(participant.encounter)
        if any(eff.kind == kind and eff.scaled_value for eff in pull.resolved_effects_cached)
    ]
    if not pulls:
        return 0
    use = use_context()
    return sum(
        eff.scaled_value
        for pull in pulls
        for eff in pull.resolved_effects_cached
        if eff.kind == kind and eff.scaled_value and _effect_reaches(eff, pull, use)
    )


def _effect_reaches(
    effect: CombatPullResolvedEffect, pull: CombatPull, use: PullActionContext
) -> bool:
    """Whether one committed pull effect reaches the use ``use`` describes (#5067).

    A per-thread effect reaches it when its own thread is in the use's action; a
    pull-wide one (no ``authored_value``: a folded distinction bonus) when any thread
    the pull names is.
    """
    from world.magic.services.resonance import _anchor_in_action  # noqa: PLC0415

    if effect.authored_value is None:
        return any(_anchor_in_action(thread, use) for thread in pull.threads.all())
    return _anchor_in_action(effect.source_thread, use)


def commit_combat_pull(  # noqa: PLR0913 - one declaration plus the cast it belongs to
    cast_pull: CastPullDeclaration,
    participant: CombatParticipant,
    encounter: CombatEncounter,
    technique_id: int,
    target: ObjectDB | None = None,
    cast_check: CastCheck | None = None,
    burned_for: str = "",
    action_context: PullActionContext | None = None,
    deliberate: bool = True,
    resist_now: bool = True,
) -> ResonancePullResult:
    """Commit *cast_pull* as a ``CombatPull`` row for the current round.

    Returns the ``ResonancePullResult``; ``worth_by_affinity`` on it is what each paying
    affinity's check made the pull worth (#5308), for a caller that tells the player.

    ``action_context`` overrides the action the threads are matched against: a pull
    declared on its own (``pull_alone_context``) or an automatic defensive pull
    (``auto_pull_for_defense``) has no one technique use (#5066).

    Calls ``spend_resonance_for_pull`` with a ``PullActionContext`` so:

    1. A ``CombatPull`` row is persisted (unique per ``(participant, round_number)``).
    2. Resonance and anima are debited atomically.
    3. ``CombatPullResolvedEffect`` snapshots are written for the read-path
       (``_sum_active_flat_bonuses`` / ``compute_intensity_for_clash``).

    This helper is shared between the cast-declaration path
    (``CastTechniqueAction``) and the clash-contribution path
    (``_dispatch_clash_contribution``) so the commit logic is not duplicated.

    When ``cast_pull.beseech_bonus > 0``, rolls the shared Court-grant petition
    check (#1718) before committing: success applies the bonus to this pull's
    resolution (via ``resolve_pull_effects``'s per-thread override) and, if the
    bonus exceeds the servant's current ``court_grant_ceiling`` for the thread's
    covenant, calls ``incur_npc_debt`` for the excess; failure commits the pull
    with NO bonus (the base pull still resolves normally). Either way,
    ``record_court_grant_petition_outcome`` fires (recording the streak and,
    on threshold-crossing, the master's escalation ConsequencePool).

    Args:
        cast_pull: The ``CastPullDeclaration`` carrying tier and threads (of any
            resonances) and any burn.
        participant: The ``CombatParticipant`` making the pull.
        encounter: The ``CombatEncounter`` the participant belongs to.
        technique_id: PK of the technique involved (used for anchor validation).
        target: The live focused target this pull's action is directed at (#1831);
            ``None`` when the action has no resolvable target. Threaded through to
            ``PullActionContext.target``, which feeds ``court_regard_modulation``
            for COVENANT_ROLE pulls via ``resolve_pull_effects``.
        cast_check: What the cast rolls, from ``resolve_cast_check`` (#4450). Its stat and
            skill traits are the ``involved_traits`` a TRAIT thread is matched against;
            without it no TRAIT thread is in the action.
        burned_for: The declared action a burn on this pull strains (``PullBurnAction``,
            #4736). The burn is only recorded here; it resolves, is paid and strains once,
            with that action (#5347).
        deliberate: False for a reflexive pull (the automatic defensive one), which a
            place that tests casts does not test (#3771). A deliberate pull is tested by
            ``resist_declared_pull``.
        resist_now: False when the pull rides a declaration that can still be refused; the
            caller then calls ``resist_declared_pull`` once the declaration is accepted.

    Raises:
        ActionDispatchError(PULL_ALREADY_COMMITTED): When the
            ``(participant, round_number)`` unique constraint fires (duplicate
            pull in the same round).
        ActionDispatchError(PULL_INVALID): When ``spend_resonance_for_pull``
            raises a ``MagicError`` (invalid pull declaration — e.g. thread not
            in action, insufficient resonance balance).
    """
    from django.db import IntegrityError  # noqa: PLC0415

    from actions.errors import ActionDispatchError  # noqa: PLC0415
    from world.magic.exceptions import MagicError  # noqa: PLC0415
    from world.magic.services.resonance import spend_resonance_for_pull  # noqa: PLC0415

    sheet = participant.character_sheet
    if action_context is None:
        action_context = pull_action_context(
            participant,
            encounter=encounter,
            technique_id=technique_id,
            cast_check=cast_check,
            target=target,
        )

    beseech_bonus_thread_id = None
    applied_bonus = 0
    if cast_pull.beseech_bonus > 0:
        # #2536 Task 5 review fix: this combat call site has `participant` +
        # `encounter` on hand — the same ingredients every other combat check
        # threads — so hand the petition check a live round context. A future
        # CHECK_BONUS situational perk scoped to the Court petition CheckType
        # (spec §4's named use case) must not silently never fire just because
        # this sibling roll skipped the seam. `target` is None: the petition is
        # a Court-favor roll about the servant↔master bond, not directed at the
        # pull's combat target.
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
        from world.covenants.perks.context import SituationContext  # noqa: PLC0415

        situation_ctx = SituationContext(
            holder=sheet,
            subject=sheet,
            target=None,
            resolution=CombatRoundContext(participant),
        )
        beseech_bonus_thread_id, applied_bonus = _resolve_emergency_draw(
            sheet, cast_pull, situation_ctx=situation_ctx
        )

    burn_result = _resolve_combat_burn(cast_pull, sheet=sheet)
    try:
        result = spend_resonance_for_pull(
            character_sheet=sheet,
            tier=cast_pull.tier,
            threads=list(cast_pull.threads),
            action_context=action_context,
            beseech_bonus_thread_id=beseech_bonus_thread_id,
            beseech_bonus=applied_bonus,
            burn=burn_result,
            payers=cast_pull.payers,
            # Recorded whenever a burn was asked for (even one that reached nothing),
            # so a resubmitted declaration can be matched against it.
            burned_for=burned_for if burn_result is not None else "",
        )
    except IntegrityError as exc:
        # Only the one-pull-per-round unique key means "already pulled". The transaction
        # has rolled back by now, so a pull row for this round is there only when it was
        # committed before; any other integrity failure is a real fault and propagates.
        if not _pull_committed_this_round(participant, encounter):
            raise
        raise ActionDispatchError(ActionDispatchError.PULL_ALREADY_COMMITTED) from exc
    except MagicError as exc:
        raise ActionDispatchError(ActionDispatchError.PULL_INVALID) from exc
    if deliberate and resist_now:
        resist_declared_pull(cast_pull, sheet)
    return result


def resist_declared_pull(cast_pull: CastPullDeclaration, sheet: CharacterSheet) -> None:
    """Roll the resist of a place that tests casts for a pull that was declared (#3771).

    One roll for each paying affinity the place tests, once the transaction the pull and its
    declaration are written in has committed (at once outside one), so a refused declaration
    rolls nothing, says nothing, charges no fatigue and does no harm. A failed second-stage
    roll against a place that does not corrupt harms then, never killing: a pull paid at
    declaration has no cast of its own to wait for. A pull's own roll adds nothing to any
    cast.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.magic.services.place_conditions import finish_place_resists  # noqa: PLC0415
    from world.magic.services.techniques import resist_place_for_affinities  # noqa: PLC0415
    from world.magic.types.pull import pull_payer  # noqa: PLC0415

    affinity_ids = {
        pull_payer(thread, cast_pull.payers).affinity_id for thread in cast_pull.threads
    }

    def _roll() -> None:
        rolled = resist_place_for_affinities(sheet.character, affinity_ids, pull_only=True)
        finish_place_resists(sheet.character, rolled)

    transaction.on_commit(_roll)


def _pull_committed_this_round(participant: CombatParticipant, encounter: CombatEncounter) -> bool:
    """Whether ``participant`` already has a ``CombatPull`` row for the encounter's round."""
    from world.combat.models import CombatPull  # noqa: PLC0415

    return CombatPull.objects.filter(
        participant=participant, round_number=encounter.round_number
    ).exists()


def with_style_skill(sheet: CharacterSheet, trait_ids: tuple[int, ...]) -> tuple[int, ...]:
    """``trait_ids`` plus the combat style skill's trait when it counts on this cast (#4884).

    The hit roll adds the style skill while the weapon in hand (none: no weapon test) and
    every held vow are on the style, so a TRAIT thread on it is in the cast's action then.
    """
    if not trait_ids:
        return trait_ids
    from world.combat.services.equipment.equipped_weapon import (  # noqa: PLC0415
        _equipped_weapon_archetype,
    )
    from world.covenants.style_fit import style_fit_for_attack  # noqa: PLC0415

    character = sheet.character
    fit = style_fit_for_attack(character, _equipped_weapon_archetype(character))
    if not fit.counts:
        return trait_ids
    return tuple(dict.fromkeys([*trait_ids, fit.style.skill.pk]))


def _resolve_combat_burn(
    cast_pull: CastPullDeclaration, *, sheet: CharacterSheet
) -> BurnResult | None:
    """Record what a combat pull asks to stoke, at declaration, rolling nothing (#4736, #5347).

    A fight's burn resolves with the cast it was declared for, once, at resolution
    (``techniques._fight_cast_burn``): one ceiling and one strain roll over the parts she
    asked for and every part a failed resist forces, as a scene cast's does. Declaration only
    refuses a burn that could never resolve and records the request: each part's ``requested``
    with nothing reached, so nothing is debited beside the pull now.

    Raises:
        ActionDispatchError(BURN_UNAVAILABLE): No strain check type is designated.
        ActionDispatchError(BURN_NO_FALL_RATE): A hasty fall with no Fall pair authored.
    """
    if cast_pull.burn_total <= 0:
        return None
    from actions.errors import ActionDispatchError  # noqa: PLC0415
    from world.magic.exceptions import (  # noqa: PLC0415
        ConversionMappingError,
        ResonanceBurnUnavailable,
    )
    from world.magic.services.burn import declared_burn  # noqa: PLC0415

    try:
        return declared_burn(sheet=sheet, parts=cast_pull.burn_parts)
    except ResonanceBurnUnavailable as exc:
        raise ActionDispatchError(ActionDispatchError.BURN_UNAVAILABLE) from exc
    except ConversionMappingError as exc:
        raise ActionDispatchError(ActionDispatchError.BURN_NO_FALL_RATE) from exc


def _resolve_emergency_draw(
    sheet: CharacterSheet,
    cast_pull: CastPullDeclaration,
    *,
    situation_ctx: SituationContext | None = None,
) -> tuple[int | None, int]:
    """Roll the Court-grant petition check for an emergency thread-bond draw (#1718).

    Takes only ``sheet`` + ``cast_pull`` — no ``CombatEncounter``/``CombatParticipant`` —
    so it is combat-agnostic and reused directly by the non-combat cast path
    (``world.magic.services.techniques._charge_cast_pull``) as well as
    ``commit_combat_pull`` below. Do not add a combat-only parameter here.

    ``situation_ctx`` is the ONE exception — and it is not combat-only. It is the
    general per-vow situational-perk seam (#2536): the combat caller
    (``commit_combat_pull``) builds one from its live ``CombatRoundContext`` so a
    ``CHECK_BONUS`` perk scoped to the Court petition CheckType (spec §4) can fire
    on this roll; the non-combat caller (``_charge_cast_pull``) passes ``None``
    because a petition outside combat has no combat positioning to evaluate
    (combat-positioning situations simply never hold — the evaluators return
    ``False`` on a ``None`` resolution). Threaded straight into ``perform_check``.

    Returns ``(thread_id, applied_bonus)`` — ``(None, 0)`` on failure or when the
    pulled thread isn't a COURT-covenant COVENANT_ROLE thread (nothing to
    beseech), or when the covenant has no configured petition check type. On
    success, the requested bonus is clamped so it may exceed the servant's
    current ``court_grant_ceiling`` by at most
    ``CourtGrantConfig.emergency_draw_max_bonus`` (per that field's authored
    meaning — see ``world/covenants/models.py::CourtGrantConfig``); any amount
    past the ceiling incurs debt via ``incur_npc_debt``.
    """
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.covenants.constants import CovenantType  # noqa: PLC0415
    from world.covenants.court_grant import (  # noqa: PLC0415
        completed_court_mission_count,
        court_grant_ceiling,
        court_grant_petition_ease,
        record_court_grant_petition_outcome,
    )
    from world.covenants.models import Covenant  # noqa: PLC0415
    from world.covenants.services import get_court_grant_config  # noqa: PLC0415
    from world.magic.constants import MagicActivity, TargetKind  # noqa: PLC0415
    from world.magic.services.magic_skills import activity_skill_terms  # noqa: PLC0415
    from world.npc_services.models import NPCStanding  # noqa: PLC0415
    from world.npc_services.services import incur_npc_debt  # noqa: PLC0415

    court_thread = next(
        (
            t
            for t in cast_pull.threads
            if t.target_kind == TargetKind.COVENANT_ROLE
            and t.target_covenant_role.covenant_type == CovenantType.COURT
        ),
        None,
    )
    if court_thread is None:
        return None, 0

    covenant = Covenant.objects.filter(
        covenant_type=CovenantType.COURT,
        leader__isnull=False,
        memberships__character_sheet=sheet,
        memberships__covenant_role=court_thread.target_covenant_role,
        memberships__left_at__isnull=True,
    ).first()
    if covenant is None or covenant.leader_id is None:
        return None, 0

    config = get_court_grant_config()
    if config.petition_check_type_id is None:
        return None, 0

    master_persona = covenant.leader.primary_persona
    servant_persona = sheet.primary_persona
    standing, _ = NPCStanding.objects.get_or_create(
        persona=servant_persona, npc_persona=master_persona
    )
    ease = court_grant_petition_ease(standing=standing, config=config)
    check_result = perform_check(
        sheet.character,
        config.petition_check_type,
        target_difficulty=difficulty_points(config.petition_base_difficulty_level),
        extra_modifiers=ease,
        situation_ctx=situation_ctx,
        extra_traits=activity_skill_terms(MagicActivity.COURT_PETITION),
    )
    # CheckResult.success_level (world.checks.types) safely returns 0 when
    # outcome is None — no separate None-check needed.
    succeeded = check_result.success_level > 0
    # record_court_grant_petition_outcome (not the bare record_petition_outcome)
    # so this channel fires the master's escalation ConsequencePool on
    # threshold-crossing too (#1718 final-review Finding 2) — previously this
    # channel recorded the streak but never fired escalation, so a servant who
    # only ever used emergency draws could never trigger the master's wrath.
    record_court_grant_petition_outcome(
        standing,
        succeeded=succeeded,
        check_result=check_result,
        character=sheet.character,
        config=config,
    )
    if not succeeded:
        return None, 0

    # emergency_draw_max_bonus bounds how far the draw may exceed the ceiling
    # (its authored meaning), not the raw requested bonus — so clamp against
    # ceiling + max_bonus, not max_bonus alone.
    ceiling = court_grant_ceiling(covenant=covenant, servant_sheet=sheet)
    bonus = min(cast_pull.beseech_bonus, ceiling + config.emergency_draw_max_bonus)
    if bonus > ceiling:
        completed_missions = completed_court_mission_count(character_sheet=sheet, covenant=covenant)
        incur_npc_debt(
            standing,
            bonus - ceiling,
            current_affection=standing.affection,
            current_missions_completed=completed_missions,
        )
    return court_thread.pk, bonus
