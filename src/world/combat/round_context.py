"""Combat implementation of the RoundContext seam.

Provides ``CombatRoundContext`` (wrapping a ``CombatParticipant`` and its
``CombatEncounter``) and ``resolve_combat_round_context`` (the resolver
consulted by ``actions.round_context.get_active_round_context``).

Character → participant resolution mirrors the canonical path already used
in ``world.combat.views.CombatEncounterViewSet._get_participant``:

    participant.character_sheet  →  CharacterSheet (the FK on CombatParticipant)

The resolver goes the reverse direction:

    CharacterSheet  →  CombatParticipant.objects.filter(
        character_sheet=sheet,
        status=ParticipantStatus.ACTIVE,
        encounter__status__in=<non-completed statuses>,
    )

The ``encounter__status`` exclusion of COMPLETED matches the project intent
that a COMPLETED encounter is no longer "active" — participants in it should
not be declaration-gated.

If somehow a character is an ACTIVE participant in multiple non-completed
encounters (should not happen with current service logic but is possible if
two encounters are created manually), the resolver picks the most recently
created encounter (``encounter__created_at`` descending) to be deterministic
rather than silently picking the first arbitrary DB row.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db import transaction

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.round_context import RoundContext
from core.identity_map import CacheGuard
from world.character_sheets.models import CharacterSheet
from world.combat.constants import CombatManeuver, ParticipantStatus, PullBurnAction
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatPull,
    CombatRoundAction,
    CombatRoundActionTarget,
    RoundChallengeDeclaration,
)
from world.scenes.constants import RoundStatus
from world.vitals.models import Wound

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.models import FuryTier, Resonance, Technique
    from world.magic.types.pull import CastPullDeclaration
    from world.quirks.types import CheckContext

# Encounter statuses that represent an ongoing (non-completed) combat.
_ACTIVE_ENCOUNTER_STATUSES: frozenset[str] = frozenset(
    {
        RoundStatus.DECLARING,
        RoundStatus.RESOLVING,
        RoundStatus.BETWEEN_ROUNDS,
    }
)


def _clear_colliding_passive(
    technique: Any,
    physical: Any,
    social: Any,
    mental: Any,
) -> tuple[Any, Any, Any]:
    """Clear the passive slot that collides with the focused action's category.

    The focused action WINS over any previously-declared passive in the same
    category (the XOR authority), regardless of dispatch arrival order.
    """
    from world.combat.constants import ActionCategory  # noqa: PLC0415

    category = technique.action_category
    if category == ActionCategory.PHYSICAL:
        physical = None
    elif category == ActionCategory.SOCIAL:
        social = None
    elif category == ActionCategory.MENTAL:
        mental = None
    return physical, social, mental


def resolve_focused_target_objectdb(
    encounter: CombatEncounter,
    kwargs: dict[str, Any],
) -> ObjectDB | None:
    """Resolve the live focused-target ``ObjectDB`` from raw declaration kwargs (#1831).

    Reads ``focused_opponent_target_id`` / ``focused_ally_target_id`` straight off
    *kwargs* (the same keys ``_resolve_focused_targets`` reads once the declaration
    itself is recorded), scoped to *encounter* so a forged/stale id from another
    encounter cannot resolve. The focused OPPONENT wins over the focused ALLY when
    both are somehow present — this only decides *which* live target feeds pull
    modulation; ``court_regard_modulation`` reads directionality off the effect
    row's ``RegardPolarity``, not off which kwarg fired.

    Shared by both combat-pull commit seams (``CastTechniqueAction._commit_combat_pull``
    and ``_dispatch_clash_contribution``'s cast-pull leg) so the resolution logic is
    not duplicated. Unlike ``_resolve_focused_targets``, an unresolvable id here
    silently returns ``None`` rather than raising — this call happens at pull-commit
    time, before the declaration's own id validation runs, and feeds a bonus
    modulation input rather than gating anything.

    Args:
        encounter: The encounter to scope target lookups to.
        kwargs: Raw declaration kwargs; only the two focused-target id keys are read.

    Returns:
        The resolved target's ``ObjectDB``, or ``None`` when neither kwarg is
        present, or the id does not resolve within *encounter*.
    """
    opponent_id = kwargs.get("focused_opponent_target_id")
    if opponent_id is not None:
        opponent = CombatOpponent.objects.filter(pk=opponent_id, encounter=encounter).first()
        if opponent is not None and opponent.objectdb is not None:
            return opponent.objectdb

    ally_id = kwargs.get("focused_ally_target_id")
    if ally_id is not None:
        ally = CombatParticipant.objects.filter(pk=ally_id, encounter=encounter).first()
        if ally is not None:
            return ally.character_sheet.character

    return None


# kwargs key for effort level — used as a guard and a lookup in _record_combat_declaration.
_EFFORT_LEVEL_KEY: str = "effort_level"


def _refuse_weapon_technique(technique: Technique) -> None:
    """A weapon technique is cast into a Strike, from its "Enchant with" row, and nowhere
    else (#5026): there is no second way to cast one."""
    if technique.enchants_strike:
        raise ActionDispatchError(ActionDispatchError.CAST_INTO_STRIKE)


def _keep_pull_rows(participant: CombatParticipant, kwargs: dict[str, Any]) -> CacheGuard | None:
    """Keep the cached rows a declaration's pull would write, or ``None`` when it has no pull.

    The pull debits the sheet's resonances and anima, may move max health on its vitals row
    and creates its own pull rows, all identity-mapped; a ``CacheGuard`` can put them back
    if the declaration is then refused and the transaction rolls back.
    """
    if kwargs.get("pull_tier") is None and kwargs.get("cast_pull") is None:
        return None
    from world.combat.models import CombatPullResolvedEffect, CombatPullThread  # noqa: PLC0415
    from world.magic.models import CharacterResonance  # noqa: PLC0415

    sheet = participant.character_sheet
    guard = CacheGuard()
    guard.keep(*CharacterResonance.objects.filter(character_sheet=sheet))
    guard.keep(sheet.anima_or_none)
    guard.keep(sheet.vitals_or_none)
    guard.watch_created(CombatPull, CombatPullThread, CombatPullResolvedEffect)
    return guard


def _resist_paid_pull(participant: CombatParticipant, kwargs: dict[str, Any]) -> None:
    """Test the pull the cast's own door paid, now the declaration is accepted (#3771)."""
    from world.combat.pull_helpers import (  # noqa: PLC0415
        PAID_PULL_KEY,
        resist_declared_pull,
    )
    from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

    paid_pull = kwargs.get(PAID_PULL_KEY)
    if isinstance(paid_pull, CastPullDeclaration):
        resist_declared_pull(paid_pull, participant.character_sheet)


def _named_fury(kwargs: dict[str, Any]) -> tuple[FuryTier | None, Resonance | None]:
    """The fury tier and resonance a declaration names by id, each None when it names none."""
    fury_commitment = None
    fury_commitment_id = kwargs.get("fury_commitment_id")
    if fury_commitment_id is not None:
        from world.magic.models import FuryTier  # noqa: PLC0415

        fury_commitment = FuryTier.objects.filter(pk=fury_commitment_id).first()

    fury_resonance = None
    fury_resonance_id = kwargs.get("fury_resonance_id")
    if fury_resonance_id is not None:
        from world.magic.models import Resonance  # noqa: PLC0415

        fury_resonance = Resonance.objects.filter(pk=fury_resonance_id).first()
    return fury_commitment, fury_resonance


def _declared_effort(kwargs: dict[str, Any], existing: CombatRoundAction | None) -> str:
    """The effort level named, else the existing row's, else Medium."""
    from world.fatigue.constants import EffortLevel  # noqa: PLC0415

    return (
        kwargs.get(_EFFORT_LEVEL_KEY)
        or (existing.effort_level if existing else None)
        or EffortLevel.MEDIUM
    )


def _named_cast_resonance(resonance_id: Any) -> Resonance | None:
    """The Resonance a cast names by id, None when it names none (#5231).

    An id that is not a number or matches no resonance reads "Resonance not found.", the
    same line telnet gives for a resonance name it cannot find, never a server error.
    """
    if resonance_id is None:
        return None
    from world.magic.models import Resonance  # noqa: PLC0415

    try:
        return Resonance.objects.get(pk=int(resonance_id))
    except (TypeError, ValueError, Resonance.DoesNotExist) as exc:
        raise ActionDispatchError(ActionDispatchError.RESONANCE_NOT_FOUND) from exc


def _named_check_context(
    participant: CombatParticipant, kwargs: dict[str, Any]
) -> CheckContext | None:
    """The check context a focused declaration names (#5381), or None when it names none.

    ``tag_goal_id`` and ``tag_quirk_id`` name the goal and the like or struggle the action's
    roll is about, and ``spend_reverie`` asks to spend a reverie on it: the three fields
    every roll path names the same way. Nothing is drawn or taken here; the roll does that.

    Raises:
        ActionDispatchError: ``CHECK_CONTEXT_REFUSED`` with the refusal's own line when an
            entry is not this character's own, or is not active.
    """
    from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
    from world.quirks.check_context import (  # noqa: PLC0415
        SPEND_REVERIE_FIELD,
        TAG_GOAL_FIELD,
        TAG_QUIRK_FIELD,
        check_context_from_ids,
    )
    from world.quirks.types import QuirkError  # noqa: PLC0415

    try:
        return check_context_from_ids(
            participant.character_sheet,
            goal_id=kwargs.get(TAG_GOAL_FIELD),
            quirk_id=kwargs.get(TAG_QUIRK_FIELD),
            spend_reverie=truthy_kwarg(kwargs.get(SPEND_REVERIE_FIELD)),
        )
    except QuirkError as exc:
        raise ActionDispatchError(
            ActionDispatchError.CHECK_CONTEXT_REFUSED, user_message=exc.user_message
        ) from exc


def _carried_group(focused: Any, existing: CombatRoundAction | None) -> list[CombatOpponent]:
    """The group the focused cast picked, in order, read before the upsert drops its rows."""
    if focused is None or existing is None:
        return []
    return [
        row.opponent for row in existing.extra_targets.select_related("opponent").order_by("pk")
    ]


def _carried_check_context(existing: CombatRoundAction | None) -> CheckContext | None:
    """The check context the round's row already carries, for a passive call to keep (#5381).

    The focused action and each passive arrive as separate calls that each rewrite the row,
    and a rewrite drops the row's context (``upsert_round_action``). A passive call names
    none of its own, so it reads the focused action's here and stores it again.
    """
    if existing is None:
        return None
    from world.quirks.check_context import read_stored_check_context  # noqa: PLC0415

    return read_stored_check_context(combat_round_action=existing)


def _carried_fury_and_risk(
    focused: Technique | None, existing: CombatRoundAction | None
) -> tuple[FuryTier | None, Resonance | None, bool]:
    """The fury tier, its resonance and the accepted Soulfray risk the round's cast carries.

    A passive call rewrites the whole row and names none of the three, so it keeps the
    focused cast's (#5838). A row with no focused cast, or one holding a maneuver, gives
    nothing: what was chosen there was not chosen for a cast.
    """
    if focused is None or existing is None or existing.maneuver is not None:
        return None, None, False
    return existing.fury_commitment, existing.fury_resonance, existing.confirm_soulfray_risk


def _keep_check_context(action: CombatRoundAction, check_context: CheckContext | None) -> None:
    """Store ``check_context`` with the declared action until its roll (#5381).

    Only a declared focused technique carries one: a row with no focused technique rolls
    nothing the context could ride. The rewrite that produced ``action`` already dropped
    whatever the row carried, so no context means nothing to do.
    """
    if check_context is None or action.focused_action_id is None:
        return
    from world.quirks.check_context import store_check_context  # noqa: PLC0415

    store_check_context(check_context, combat_round_action=action)


class CombatRoundContext(RoundContext):
    """``RoundContext`` backed by a live ``CombatParticipant`` + ``CombatEncounter``.

    Wraps the participant (which carries the encounter FK) so that
    ``round_id`` and ``is_declaration_open`` can be read without additional
    queries when the participant is already identity-mapped.
    """

    def __init__(self, participant: CombatParticipant) -> None:
        self._participant = participant
        # Cache the encounter on first access via the SharedMemoryModel
        # identity map — no second query if the encounter is already loaded.
        self._encounter = participant.encounter

    @property
    def participant(self) -> CombatParticipant:
        """Return the resolved ``CombatParticipant`` for this context."""
        return self._participant

    @property
    def round_id(self) -> tuple[int, int]:
        """Return ``(encounter_id, round_number)`` for this active round."""
        return (self._encounter.pk, self._encounter.round_number)

    @property
    def is_declaration_open(self) -> bool:
        """True when the encounter is in the DECLARING phase."""
        return self._encounter.status == RoundStatus.DECLARING

    def is_repeat_blocked(
        self,
        actor: CharacterSheet,  # noqa: ARG002
        action_ref: Any,  # noqa: ARG002
        target_persona: Any,  # noqa: ARG002
    ) -> bool:
        # STRICT: declaration window governs; immediate repeats are never allowed mid-round.
        return not self.is_declaration_open

    def record_declaration(
        self,
        character: CharacterSheet,  # noqa: ARG002
        # player_action: PlayerAction from actions.types
        player_action: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Record a participant's declared action for the current round.

        Enforces mutual exclusion: COMBAT declarations delete any existing
        RoundChallengeDeclaration; CHALLENGE declarations delete any existing
        CombatRoundAction. Only one declared action type is permitted per
        (encounter, round, participant).

        Args:
            character: The CharacterSheet of the acting character (unused for
                lookup — ``self._participant`` is already resolved).
            player_action: A ``PlayerAction`` carrying backend + ref.
            kwargs: Extra dispatch kwargs forwarded to the backend handler
                (e.g. ``effort_level`` for COMBAT).

        Raises:
            ActionDispatchError: With ``ROUND_DECLARATION_CLOSED`` if the
                encounter is not in DECLARING status.
            ActionDispatchError: With ``UNKNOWN_ACTION_REF`` if backend is
                REGISTRY (registry actions are not round-declared).
        """
        if not self.is_declaration_open:
            raise ActionDispatchError(ActionDispatchError.ROUND_DECLARATION_CLOSED)

        participant = self._participant
        backend: str = player_action.backend

        if backend == ActionBackend.COMBAT:
            self._record_combat_declaration(participant, player_action, kwargs)
        elif backend == ActionBackend.CHALLENGE:
            self._record_challenge_declaration(participant, player_action)
        else:
            # REGISTRY actions are immediate utility; they are never round-declared.
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

    def _merge_slot_into_existing(
        self,
        slot: str,
        technique: Any,
        existing: CombatRoundAction | None,
        kwargs: dict[str, Any],
    ) -> tuple[
        Any, Any, Any, Any, CombatOpponent | None, CombatParticipant | None, list, dict[str, Any]
    ]:
        """Apply the named slot's technique onto the existing CombatRoundAction's slots.

        Reads the existing row's slot values, overwrites only the slot this
        dispatch names, and returns the merged
        ``(focused, physical, social, mental, opponent_target, ally_target,
        aoe_opponents, cast_positions)``.

        ``aoe_opponents`` is the full ordered opponent list for AoE/FILTERED_GROUP
        dispatches (empty for SINGLE/SELF).  The caller writes
        ``CombatRoundActionTarget`` join rows from this list.

        ``cast_positions`` is the ``resolve_cast_position_params`` result dict
        (``cast_destination``/``cast_position_a``/``cast_position_b``). Like the
        opponent/ally targets, declared positions belong to the focused slot only
        and are preserved across passive-only merges.
        """
        from actions.constants import CombatActionSlot  # noqa: PLC0415

        focused = existing.focused_action if existing else None
        if existing is not None and existing.maneuver == CombatManeuver.STRIKE:
            # A Strike's technique is its enchantment (#5026), never a focused cast of its
            # own: a passive dispatch replaces the Strike, as it did before it carried one.
            focused = None
        physical = existing.physical_passive if existing else None
        social = existing.social_passive if existing else None
        mental = existing.mental_passive if existing else None
        # Targets belong to the focused slot only. Preserve them across passive
        # merges; a FOCUSED dispatch re-supplies them from its own kwargs.
        opponent_target = existing.focused_opponent_target if existing else None
        ally_target = existing.focused_ally_target if existing else None
        aoe_opponents: list[CombatOpponent] = []
        cast_positions: dict[str, Any] = {
            "cast_destination": existing.cast_destination if existing else None,
            "cast_position_a": existing.cast_position_a if existing else None,
            "cast_position_b": existing.cast_position_b if existing else None,
        }

        if slot == CombatActionSlot.FOCUSED:
            focused = technique
            opponent_target, ally_target, aoe_opponents = self._resolve_focused_targets(kwargs)
            cast_positions = self._resolve_cast_positions(technique, kwargs)
            # XOR authority lives on the backend: the just-declared focused action
            # WINS over any previously-declared passive in the same category, so we
            # clear that colliding passive before declare_action validates. This
            # enforces the XOR regardless of dispatch arrival order (focused-first
            # OR passive-first).
            physical, social, mental = _clear_colliding_passive(technique, physical, social, mental)
        elif slot == CombatActionSlot.PASSIVE_PHYSICAL:
            physical = technique
        elif slot == CombatActionSlot.PASSIVE_SOCIAL:
            social = technique
        elif slot == CombatActionSlot.PASSIVE_MENTAL:
            mental = technique

        return (
            focused,
            physical,
            social,
            mental,
            opponent_target,
            ally_target,
            aoe_opponents,
            cast_positions,
        )

    @staticmethod
    def _merge_volatile_target(
        slot: str,
        focused: Any,
        existing: CombatRoundAction | None,
        kwargs: dict[str, Any],
    ) -> ObjectDB | None:
        """The volatile object the merged declaration is aimed at (#4154), if any.

        Like the opponent and ally targets it belongs to the focused slot: a FOCUSED
        dispatch re-supplies it from ``volatile_object_target_id`` (absent means none, so
        re-aiming the cast at an opponent forgets the object), and a passive dispatch keeps
        the row's own while a focused technique is still declared.

        Raises:
            ActionDispatchError: ``VOLATILE_TARGET_INVALID`` if the id names no object.
        """
        from actions.constants import CombatActionSlot  # noqa: PLC0415
        from world.combat.services.detonation import volatile_target_of  # noqa: PLC0415

        if slot != CombatActionSlot.FOCUSED:
            # A deleted object leaves a stale id on a resident row: read it by id.
            return volatile_target_of(existing) if existing and focused is not None else None
        object_id = kwargs.get("volatile_object_target_id")
        if object_id is None:
            return None
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        try:
            return ObjectDB.objects.get(pk=int(object_id))
        # OverflowError: a websocket JSON ``Infinity`` reaches int() as a float.
        except (TypeError, ValueError, OverflowError, ObjectDB.DoesNotExist) as exc:
            raise ActionDispatchError(ActionDispatchError.VOLATILE_TARGET_INVALID) from exc

    @staticmethod
    def _merge_focused_wound(
        slot: str,
        focused: Any,
        existing: CombatRoundAction | None,
        kwargs: dict[str, Any],
    ) -> Wound | None:
        """The wound the merged declaration's heal names (#5436), if any.

        Like the ally target it belongs to the focused slot: a FOCUSED dispatch re-supplies it
        from ``focused_wound_id`` (absent means none, so re-aiming the cast forgets the wound),
        and a passive dispatch keeps the row's own while a focused technique is still declared.
        Whether the wound is the ally's and open is ``declare_action``'s to refuse.

        Raises:
            ActionDispatchError: ``TARGET_INVALID`` if the id names no wound. A missing
                wound answers as another person's wound, so an id probes nothing.
        """
        from actions.constants import CombatActionSlot  # noqa: PLC0415

        if slot != CombatActionSlot.FOCUSED:
            return existing.focused_wound if existing and focused is not None else None
        wound_id = kwargs.get("focused_wound_id")
        if wound_id is None:
            return None
        try:
            return Wound.objects.get(pk=int(wound_id))
        # OverflowError: a websocket JSON ``Infinity`` reaches int() as a float.
        except (TypeError, ValueError, OverflowError, Wound.DoesNotExist) as exc:
            raise ActionDispatchError(ActionDispatchError.TARGET_INVALID) from exc

    def _resolve_cast_positions(
        self,
        technique: Any,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate+resolve ``kwargs["position_params"]`` into cast position FKs.

        Empty/absent ``position_params`` resolves to all-None (no positions
        declared). Raises ``ActionDispatchError`` on invalid input — same error
        path as ``_resolve_focused_targets`` for an unresolvable ally id (#2206).
        """
        position_params = kwargs.get("position_params")
        if not position_params:
            return {"cast_destination": None, "cast_position_a": None, "cast_position_b": None}

        from world.combat.services import resolve_cast_position_params  # noqa: PLC0415

        return resolve_cast_position_params(self._participant, technique, position_params)

    def _commit_focused_pull(
        self,
        participant: CombatParticipant,
        technique: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Commit the web form's thread pull (and any burn) with a focused cast (#4736).

        The web declaration card sends ``pull_tier`` / ``pull_thread_ids`` (and
        ``pull_burn``) on the COMBAT backend, which records the
        declaration here rather than through ``CastTechniqueAction.round_declaration``;
        without this the pull was dropped. Same commit as the telnet seam.
        """
        from world.combat.pull_helpers import (  # noqa: PLC0415
            commit_combat_pull,
            resolve_pull_from_kwargs,
        )
        from world.magic.exceptions import MagicError  # noqa: PLC0415
        from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

        sheet = participant.character_sheet
        try:
            cast_pull = resolve_pull_from_kwargs(sheet, kwargs)
        except MagicError as exc:
            raise ActionDispatchError(ActionDispatchError.PULL_INVALID) from exc
        if cast_pull is None:
            return
        if self._focused_pull_already_committed(participant, cast_pull):
            # A resubmit of the declaration whose pull already committed (a later job
            # in the same submit failed): the pull stands, nothing is charged again.
            return
        # The Soulfray gate, as on telnet (``CastTechniqueAction._combat_soulfray_gate``):
        # no resonance or anima is charged for a cast whose Soulfray risk she has not
        # accepted. Telnet holds the whole declaration for ``accept soulfray``; the web
        # sends ``confirm_soulfray_risk`` with it, so an unconfirmed pull is refused.
        if not kwargs.get("confirm_soulfray_risk"):
            from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415

            if get_soulfray_warning(sheet.character) is not None:
                raise ActionDispatchError(ActionDispatchError.PULL_NEEDS_SOULFRAY_CONSENT)
        commit_combat_pull(
            cast_pull=cast_pull,
            participant=participant,
            encounter=self._encounter,
            technique_id=technique.pk,
            burned_for=PullBurnAction.CAST,
            target=resolve_focused_target_objectdb(self._encounter, kwargs),
            cast_check=resolve_cast_check(sheet.character, technique),
        )

    def _focused_pull_already_committed(
        self,
        participant: CombatParticipant,
        cast_pull: CastPullDeclaration,
    ) -> bool:
        """True when this round's committed pull is the one ``cast_pull`` declares (#4736).

        A pull is one per participant per round. When the web resubmits a focused cast
        whose pull already committed, the same payers, tier, threads and burn are a
        no-op. Any other pull already committed this round is refused.

        The burn matches when one was asked for both times (``burned_for`` is the focused
        cast) and each committed part names the same resonance with the same points
        requested; the stored ``reached`` is what the strain check let her burn, so it can
        be less than what was asked.

        Raises:
            ActionDispatchError(PULL_ALREADY_COMMITTED): A different pull is committed.
        """
        existing = CombatPull.objects.filter(
            participant=participant,
            encounter=self._encounter,
            round_number=self._encounter.round_number,
        ).first()
        if existing is None:
            return False
        # A part a Compulsion forced (#5347) was not asked for, and it may have raised a part
        # she did ask for: a forced part matches its resonance and any request at or below it.
        stored = list(existing.burn_parts.values_list("resonance_id", "requested", "forced"))
        asked = {part.resonance.pk: part.points for part in cast_pull.burn_parts}
        forced_up_to = {resonance_id: points for resonance_id, points, forced in stored if forced}
        exact = {(resonance_id, points) for resonance_id, points, forced in stored if not forced}
        burn_matches = all(
            resonance_id in forced_up_to or (resonance_id, points) in exact
            for resonance_id, points in asked.items()
        ) and all(resonance_id in asked or forced for resonance_id, _p, forced in stored)
        expected_burned_for = (
            PullBurnAction.CAST if cast_pull.burn_total > 0 or forced_up_to else ""
        )
        same = (
            existing.tier == cast_pull.tier
            and set(existing.pull_threads.values_list("thread_id", "paying_resonance_id"))
            == {(thread.pk, cast_pull.payer_for(thread).pk) for thread in cast_pull.threads}
            and existing.burned_for == expected_burned_for
            and burn_matches
        )
        if not same:
            raise ActionDispatchError(ActionDispatchError.PULL_ALREADY_COMMITTED)
        return True

    def _record_combat_declaration(
        self,
        participant: CombatParticipant,
        player_action: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Record a combat declaration; a refusal puts what its pull spent back in memory.

        The focused cast's pull is committed first and the declaration can still be refused
        after it (a strain over budget, a target conflict). The transaction rolls the
        tables back, but the identity-mapped resonance, anima and vitals rows keep the
        debit until a restart (django_notes "Idmapper Rollback Staleness"), so the rows the
        pull writes are kept before it commits and restored from here, outside the
        transaction, once it has rolled back (ADR-4626).
        """
        guard = _keep_pull_rows(participant, kwargs)
        try:
            self._record_combat_declaration_in_transaction(participant, player_action, kwargs)
        except BaseException:
            if guard is not None:
                guard.restore()
                character = participant.character_sheet.character
                character.resonances.invalidate()
                character.combat_pulls.invalidate()
            raise

    @staticmethod
    def _refuse_unreachable_fury(
        participant: CombatParticipant,
        fury_commitment: FuryTier | None,
        fury_resonance: Resonance | None,
    ) -> None:
        """Refuse giving in to an unkindled resonance, or deeper than its strength reaches."""
        if fury_commitment is None:
            return
        from world.magic.services.fury import (  # noqa: PLC0415
            give_in_strength,
            provocation_cap,
        )

        strength = give_in_strength(participant.character_sheet, fury_resonance)
        if strength is None:
            raise ActionDispatchError(ActionDispatchError.FURY_NOT_KINDLED)
        if provocation_cap(strength) < fury_commitment.depth:
            raise ActionDispatchError(ActionDispatchError.FURY_OVER_CAP)

    @transaction.atomic
    def _record_combat_declaration_in_transaction(
        self,
        participant: CombatParticipant,
        player_action: Any,
        kwargs: dict[str, Any],
    ) -> None:
        """Upsert a CombatRoundAction and clear any competing challenge declaration."""
        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.specialization.services import resonance_on_gift_thread  # noqa: PLC0415

        if _EFFORT_LEVEL_KEY not in kwargs:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)

        # Clear any prior challenge declaration for this (encounter, round, participant).
        RoundChallengeDeclaration.objects.filter(
            encounter=self._encounter,
            round_number=self._encounter.round_number,
            participant=participant,
        ).delete()

        try:
            technique = Technique.objects.get(pk=player_action.ref.technique_id)
        except Technique.DoesNotExist as exc:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

        from actions.constants import CombatActionSlot  # noqa: PLC0415
        from world.combat.services import declare_action  # noqa: PLC0415
        from world.combat.services.declarations.declaration_validation import (  # noqa: PLC0415
            DeclarationRefusedError,
        )

        fury_commitment, fury_resonance = _named_fury(kwargs)

        # The resonance the cast is to be worked in (#5231): the web body key and telnet's
        # variant= both arrive as preferred_resonance_id. declare_action refuses one the
        # Gift's thread does not hold, before anything is recorded or charged.
        cast_resonance = _named_cast_resonance(kwargs.get("preferred_resonance_id"))

        # The web dispatch reaches here without the cast's round_declaration hook, so the
        # strength's depth cap is enforced again before anything is charged (#4738).
        self._refuse_unreachable_fury(participant, fury_commitment, fury_resonance)

        slot = player_action.ref.action_slot or CombatActionSlot.FOCUSED
        # #5381: what the player says the focused action's roll is about. Read and checked
        # before the pull is committed, so a refused entry charges nothing.
        check_context = None
        if slot == CombatActionSlot.FOCUSED:
            check_context = _named_check_context(participant, kwargs)
            self._validate_and_commit_focused_pull(participant, technique, cast_resonance, kwargs)

        # The frontend dispatches the focused action and each passive as SEPARATE
        # /dispatch/ calls, every one routing through here. To land them all on a
        # single CombatRoundAction row we read the existing row, apply only the
        # slot this call names, and write the merged full row back through
        # declare_action (which itself does a full-row update_or_create).
        existing = CombatRoundAction.objects.filter(
            participant=participant,
            round_number=self._encounter.round_number,
        ).first()

        (
            focused,
            physical,
            social,
            mental,
            opponent_target,
            ally_target,
            aoe_opponents,
            cast_positions,
        ) = self._merge_slot_into_existing(slot, technique, existing, kwargs)
        volatile_object_target = self._merge_volatile_target(slot, focused, existing, kwargs)
        focused_wound = self._merge_focused_wound(slot, focused, existing, kwargs)
        # #5381: a passive call names no check context and no opponents; it keeps the
        # focused action's.
        if slot != CombatActionSlot.FOCUSED:
            check_context = _carried_check_context(existing)
            aoe_opponents = _carried_group(focused, existing)

        # The focused cast and each passive arrive as separate calls; a passive call names
        # no resonance and must not wipe the one the focused cast chose. The Gift's thread may
        # have lost it since, and a passive call is never refused over a resonance it did not
        # name: a carried pick the thread no longer holds is dropped, and the cast then runs in
        # the default (#5231).
        if cast_resonance is None and slot != CombatActionSlot.FOCUSED and existing:
            cast_resonance = (
                resonance_on_gift_thread(
                    participant.character_sheet.character, focused, existing.cast_resonance
                )
                if focused is not None
                else None
            )

        effort = _declared_effort(kwargs, existing)

        confirm_soulfray_risk: bool = bool(kwargs.get("confirm_soulfray_risk", False))
        # #5838: the focused cast's Fury step and accepted risk outlive a passive call too.
        if slot != CombatActionSlot.FOCUSED:
            tier, resonance, accepted = _carried_fury_and_risk(focused, existing)
            if fury_commitment is None:
                fury_commitment, fury_resonance = tier, resonance
            confirm_soulfray_risk = confirm_soulfray_risk or accepted

        try:
            action = declare_action(
                participant,
                focused_action=focused,
                focused_category=None,
                effort_level=effort,
                focused_opponent_target=opponent_target,
                focused_ally_target=ally_target,
                physical_passive=physical,
                social_passive=social,
                mental_passive=mental,
                confirm_soulfray_risk=confirm_soulfray_risk,
                fury_commitment=fury_commitment,
                fury_resonance=fury_resonance,
                cast_destination=cast_positions["cast_destination"],
                cast_position_a=cast_positions["cast_position_a"],
                cast_position_b=cast_positions["cast_position_b"],
                cast_resonance=cast_resonance,
                volatile_object_target=volatile_object_target,
                focused_wound=focused_wound,
            )
        except DeclarationRefusedError as exc:
            # A refusal the player can meet comes back as a 400 with its reason (#4796).
            raise ActionDispatchError(exc.code, user_message=exc.user_message) from exc

        # #3771: a pull the cast's own door paid before this declaration is tested now that
        # the declaration is accepted. A client cannot send the instance the check asks for.
        _resist_paid_pull(participant, kwargs)
        _keep_check_context(action, check_context)

        # AoE / FILTERED_GROUP: persist the full target set as join rows so the
        # resolver can iterate them without a round-trip to the declaration kwargs.
        # ``upsert_round_action`` has already dropped the rows of the declaration this one
        # replaces, so a re-declaration that names no group leaves none behind.
        if aoe_opponents:
            CombatRoundActionTarget.objects.bulk_create(
                [CombatRoundActionTarget(action=action, opponent=opp) for opp in aoe_opponents]
            )

    def _validate_and_commit_focused_pull(
        self,
        participant: CombatParticipant,
        technique: Technique,
        cast_resonance: Resonance | None,
        kwargs: dict[str, Any],
    ) -> None:
        """Refuse invalid focused casts before changing the caster's pull balance."""
        from actions.constants import CombatActionSlot  # noqa: PLC0415
        from world.combat.services.declarations.declaration_validation import (  # noqa: PLC0415
            DeclarationRefusedError,
        )
        from world.combat.services.declarations.declare_action import (  # noqa: PLC0415
            refuse_resonance_off_thread,
        )
        from world.combat.services.detonation import (  # noqa: PLC0415
            refuse_unsettable_volatile_target,
        )

        _refuse_weapon_technique(technique)
        # Refused before the pull is committed, as telnet does: declare_action would
        # refuse it too, but only after the pull had changed an identity-mapped balance.
        # A volatile object the technique cannot set off is refused here for the same
        # reason (#4154).
        volatile_target = self._merge_volatile_target(
            CombatActionSlot.FOCUSED, technique, None, kwargs
        )
        try:
            refuse_resonance_off_thread(participant, technique, cast_resonance)
            if volatile_target is not None:
                refuse_unsettable_volatile_target(participant, technique, volatile_target)
        except DeclarationRefusedError as exc:
            raise ActionDispatchError(exc.code, user_message=exc.user_message) from exc
        self._commit_focused_pull(participant, technique, kwargs)

    def _resolve_aoe_opponents(
        self,
        opponent_ids: list[int],
    ) -> list[CombatOpponent]:
        """Validate and order the AoE opponent id list against this encounter.

        An id the list repeats is one target: it is kept once, where it first appears, so
        one cast cannot strike the same opponent several times. The order is kept (a ``set``
        would lose it) because the first opponent becomes the cast's focused target.

        Raises ActionDispatchError(UNKNOWN_ACTION_REF) if any id is not in this encounter.
        """
        resolved = list(
            CombatOpponent.objects.filter(pk__in=opponent_ids, encounter=self._encounter)
        )
        resolved_map = {o.pk: o for o in resolved}
        ordered: list[CombatOpponent] = []
        for oid in dict.fromkeys(opponent_ids):
            if oid not in resolved_map:
                raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF)
            ordered.append(resolved_map[oid])
        return ordered

    def _resolve_single_opponent(self, opponent_id: int) -> CombatOpponent:
        """Resolve a single CombatOpponent PK scoped to this encounter.

        Raises ActionDispatchError(UNKNOWN_ACTION_REF) if the id is not found.
        """
        try:
            return CombatOpponent.objects.get(pk=opponent_id, encounter=self._encounter)
        except CombatOpponent.DoesNotExist as exc:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

    def _resolve_focused_targets(
        self,
        kwargs: dict[str, Any],
    ) -> tuple[CombatOpponent | None, CombatParticipant | None, list[CombatOpponent]]:
        """Resolve the focused target ids supplied by the player dispatch.

        The frontend sends ``focused_opponent_target_id`` (a ``CombatOpponent`` PK)
        or ``focused_ally_target_id`` (a ``CombatParticipant`` PK) in the COMBAT
        dispatch kwargs.  Both are resolved **scoped to this context's encounter**
        so a forged/stale id from another encounter cannot be targeted.  Already-
        resolved instance kwargs (``focused_opponent_target`` /
        ``focused_ally_target``) take precedence when present, so direct callers
        can pass instances.

        For AoE / FILTERED_GROUP techniques the caller may supply
        ``focused_opponent_target_ids`` (a list of ``CombatOpponent`` PKs).  All
        ids are validated against this encounter.  The **first** resolved opponent
        is returned as the primary ``opponent`` (set on
        ``CombatRoundAction.focused_opponent_target``) for backward-compat; the
        full list is returned as the third element so the caller can persist join
        rows via ``CombatRoundActionTarget``.

        Returns:
            ``(primary_opponent, ally, extra_opponents)`` where ``extra_opponents``
            is the full ordered list for AoE (may be empty for SINGLE / SELF).

        Raises:
            ActionDispatchError: ``UNKNOWN_ACTION_REF`` if a supplied id does not
                resolve to an entity in this encounter.
        """
        opponent: CombatOpponent | None = kwargs.get("focused_opponent_target")
        opponent_ids: list[int] | None = kwargs.get("focused_opponent_target_ids")
        aoe_opponents: list[CombatOpponent] = []

        if opponent_ids:
            aoe_opponents = self._resolve_aoe_opponents(opponent_ids)
            if aoe_opponents and opponent is None:
                opponent = aoe_opponents[0]
        else:
            opponent_id = kwargs.get("focused_opponent_target_id")
            if opponent is None and opponent_id is not None:
                opponent = self._resolve_single_opponent(opponent_id)

        ally: CombatParticipant | None = kwargs.get("focused_ally_target")
        ally_id = kwargs.get("focused_ally_target_id")
        if ally is None and ally_id is not None:
            try:
                ally = CombatParticipant.objects.get(
                    pk=ally_id,
                    encounter=self._encounter,
                )
            except CombatParticipant.DoesNotExist as exc:
                raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

        return opponent, ally, aoe_opponents

    @transaction.atomic
    def _record_challenge_declaration(
        self,
        participant: CombatParticipant,
        player_action: Any,
    ) -> None:
        """Upsert a RoundChallengeDeclaration and clear any competing round action."""
        from world.mechanics.models import ChallengeApproach, ChallengeInstance  # noqa: PLC0415

        # Clear any prior combat round action for this (participant, round).
        CombatRoundAction.objects.filter(
            participant=participant,
            round_number=self._encounter.round_number,
        ).delete()

        try:
            challenge_instance = ChallengeInstance.objects.get(
                pk=player_action.ref.challenge_instance_id
            )
        except ChallengeInstance.DoesNotExist as exc:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

        try:
            challenge_approach = ChallengeApproach.objects.get(pk=player_action.ref.approach_id)
        except ChallengeApproach.DoesNotExist as exc:
            raise ActionDispatchError(ActionDispatchError.UNKNOWN_ACTION_REF) from exc

        RoundChallengeDeclaration.objects.update_or_create(
            encounter=self._encounter,
            round_number=self._encounter.round_number,
            participant=participant,
            defaults={
                "challenge_instance": challenge_instance,
                "challenge_approach": challenge_approach,
            },
        )

    def get_cover_for(
        self,
        target: CharacterSheet,
        damage_type: Any,  # noqa: ARG002
        amount: int = 0,
    ) -> float:
        """Resolve (and cache) this round's Succor cover for *target* (#1744).

        The shelter rolls against the level of the hazard it answers (#5424, call 74): the level
        whose damage range holds ``amount``, one tick of the hazard. The first tick of the round
        sets it, since the one cached roll then covers the round's other ticks.

        Looks up the ``CombatRoundAction`` declaring ``SUCCOR`` for *target* this
        round. Resolves the succorer's capability challenge via ``dispatch_succor``
        on first call and caches the graded multiplier on
        ``CombatRoundAction.succor_resolution`` — subsequent calls for additional
        hazard rows the same round return the cached value without re-rolling or
        re-charging fatigue, per the approved spec's Decision 8.

        Returns ``1.0`` (no cover) whenever the encounter is not RESOLVING, the
        target has no ACTIVE participant, or no armed SUCCOR declaration names
        them this round. A succorer who cannot act (``can_act``: knocked
        unconscious since she declared, so still ACTIVE) shelters no one.
        """
        from world.combat.constants import (  # noqa: PLC0415
            SUCCOR_BASE_FATIGUE_COST,
            ActionCategory,
            CombatManeuver,
        )
        from world.combat.services import dispatch_succor  # noqa: PLC0415
        from world.combat.services.damage.interception import (  # noqa: PLC0415
            hazard_difficulty_points,
            reaction_style_fit,
        )
        from world.fatigue.services import apply_fatigue  # noqa: PLC0415
        from world.vitals.services import can_act  # noqa: PLC0415

        if self._encounter.status != RoundStatus.RESOLVING:
            return 1.0

        target_participant = CombatParticipant.objects.filter(
            character_sheet=target,
            encounter=self._encounter,
            status=ParticipantStatus.ACTIVE,
        ).first()
        if target_participant is None:
            return 1.0

        actions = (
            CombatRoundAction.objects.filter(
                participant__encounter=self._encounter,
                round_number=self._encounter.round_number,
                maneuver=CombatManeuver.SUCCOR,
                focused_ally_target=target_participant,
                participant__status=ParticipantStatus.ACTIVE,
            )
            .select_related("participant__character_sheet__character")
            .order_by("pk")
        )
        action = next((a for a in actions if can_act(a.participant.character_sheet)), None)
        if action is None:
            return 1.0

        if action.succor_resolution is not None:
            return action.succor_resolution

        succorer = action.participant.character_sheet.character
        protected = target_participant.character_sheet.character

        # Bond combat bonus (#2021): relationship-scaled protection.
        from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
        from world.mechanics.effect_targets import effect_value  # noqa: PLC0415
        from world.relationships.services import bond_bonus  # noqa: PLC0415

        multiplier = dispatch_succor(
            succorer,
            protected,
            approach=None,
            partial_protection=effect_value(
                action.participant.character_sheet, ManeuverEffectKey.SUCCOR_PARTIAL_PROTECTION
            ),
            # A strained compulsion resist (#4802) lands its penalty on the succor roll.
            extra_modifiers=bond_bonus(succorer, protected) - action.compulsion_penalty,
            target_difficulty=hazard_difficulty_points(amount) or None,
            style_fit=reaction_style_fit(action.participant.character_sheet),
        )

        action.succor_resolution = multiplier
        action.save(update_fields=["succor_resolution"])

        if multiplier < 1.0:
            # Only charge fatigue when Succor actually produced some cover (clean
            # block or partial) — mirrors _try_interpose's "charge fatigue to the
            # interposer ONLY on fire" contract. The 1.0 sentinel means no active
            # challenge/approach was found, i.e. Succor accomplished nothing.
            fatigue_category = action.focused_category or ActionCategory.PHYSICAL
            apply_fatigue(
                action.participant.character_sheet,
                fatigue_category,
                SUCCOR_BASE_FATIGUE_COST,
                action.effort_level,
            )
        return multiplier


def idle_participant_character_ids(
    encounter: CombatEncounter, participants: Iterable[CombatParticipant]
) -> frozenset[int]:
    """Character ids among ``participants`` who could act and took no action this round.

    "Took no action" means no ``CombatRoundAction`` and no ``RoundChallengeDeclaration`` (an
    action on an object) for the encounter's current round. A fall that lands on such a
    character stops at 1 health (#5664). Call it before the round's blows: it asks who can
    act now.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    declared = set(
        CombatRoundAction.objects.filter(
            participant__encounter=encounter, round_number=encounter.round_number
        ).values_list("participant_id", flat=True)
    )
    declared.update(
        RoundChallengeDeclaration.objects.filter(
            encounter=encounter, round_number=encounter.round_number
        ).values_list("participant_id", flat=True)
    )
    return frozenset(
        p.character_sheet.character_id
        for p in participants
        if p.pk not in declared and can_act(p.character_sheet)
    )


def resolve_combat_round_context(character: CharacterSheet) -> CombatRoundContext | None:
    """Find the character's current active ``CombatParticipant`` and return a context.

    Resolution path (canonical — mirrors ``views._get_participant`` in reverse):
        ``CharacterSheet`` → ``CombatParticipant`` (via ``character_sheet`` FK)

    Only ACTIVE participants in non-COMPLETED encounters are considered.  If
    multiple matches exist (edge case), the most recently started encounter is
    chosen deterministically.

    Args:
        character: The ``CharacterSheet`` for the acting character.

    Returns:
        A ``CombatRoundContext`` wrapping the active participant, or ``None``
        if the character has no active combat participation.
    """
    # The sheet's cached ACTIVE enlistments, filtered by the encounter's own state, so a
    # repeat read costs nothing (#5403).
    running = [
        row
        for row in character.cached_combat_participations
        if row.encounter.status in _ACTIVE_ENCOUNTER_STATUSES
    ]
    participant = max(running, key=lambda row: row.encounter.created_at, default=None)
    if participant is None:
        return None
    return CombatRoundContext(participant)
