"""Duel actions — PC-vs-PC challenge dispatch (#568) + GM-initiated lethal (#3068).

Exposes:
- ``ChallengeAction``: issues a duel challenge to another character in the same room.
- ``AcceptChallengeAction``: challenged PC accepts a PENDING challenge.
- ``DeclineChallengeAction``: challenged PC declines a PENDING challenge.
- ``WithdrawChallengeAction``: challenger rescinds a PENDING challenge.
- ``ProposeLethalDuelAction``: GM proposes a lethal duel against a named PC (#3068)
  — accept/decline reuse the same three actions above; ``accept_challenge``
  (world.combat.duels) branches on ``DuelChallenge.is_lethal``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.definitions.encounter_inputs import CharacterHere
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import Choice, IdUnder, InputKind, Number, Target, Text, sent_as
from actions.inputs.shapes import PersonSeen
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import Prerequisite
from actions.target_resolution import resolve_persona_pk_to_character
from actions.types import (
    ActionContext,
    ActionResult,
    TargetType,
    character_of,
)
from world.combat.constants import OpponentTier

# A pending challenge by its number, left out when there is only one.
_CHALLENGE_NUMBER = sent_as("challenge_id", Number(minimum=1, optional=True))

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import DuelChallenge


_CHALLENGE_WHOM = "Challenge whom?"
_NOT_SAME_ROOM = "You can only challenge someone in the same room."


def _sheet(actor: ObjectDB) -> CharacterSheet | None:
    """Return *actor*'s CharacterSheet, or None if absent."""
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _resolve_challenge_target(target: object) -> ObjectDB | None:
    """Resolve the ``target`` challenge kwarg to a character ObjectDB.

    Telnet/test callers pass an ObjectDB directly. The web dispatch path passes a
    Persona pk (the scene UI works in persona ids, consistent with social actions);
    resolve it to that persona's character ObjectDB. Returns None when unresolvable.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    target = character_of(target)
    if target is None or isinstance(target, ObjectDB):
        return target
    return resolve_persona_pk_to_character(target)


def _active_tenure(sheet: CharacterSheet) -> object | None:
    """Return the current (active) RosterTenure for *sheet*, or None."""
    try:
        entry = sheet.roster_entry  # OneToOne reverse — may raise RelatedObjectDoesNotExist
    except ObjectDoesNotExist:
        return None
    return entry.current_tenure


def _consent_blocked(target_sheet: CharacterSheet, actor_sheet: CharacterSheet) -> bool:
    """Return True if *target_sheet*'s consent preference blocks *actor_sheet*.

    Delegates to ``_tenure_blocks_actor`` from ``actions.player_interface``,
    which already owns the SocialConsentPreference / whitelist logic (#544).

    Returns False when the target has no active tenure — no preference means
    allow (consistent with how ``_tenure_blocks_actor`` treats a missing pref).
    """
    from actions.player_interface import _tenure_blocks_actor  # noqa: PLC0415

    target_tenure = _active_tenure(target_sheet)
    if target_tenure is None:
        return False  # No active tenure → no consent preference → allow
    actor_tenure = _active_tenure(actor_sheet)
    return _tenure_blocks_actor(target_tenure, actor_tenure, category=None)


def presented_name(actor: ObjectDB, target: ObjectDB) -> str:
    """The face ``actor`` sees on ``target``: a mask's sdesc, never the real key (#4030)."""
    from flows.scene_data_manager import SceneDataManager  # noqa: PLC0415

    sdm = SceneDataManager()
    looker = sdm.initialize_state_for_object(actor)
    return sdm.initialize_state_for_object(target).get_display_name(looker=looker)


def _not_closed_refusal(actor: ObjectDB, target: ObjectDB | None) -> str | None:
    """The reason ``actor`` can't challenge ``target`` that has nothing to do with consent.

    These are the checks that come before the target's settings: who and where the two
    are. Each reason is shown to the sender in the persona menu and on a refusal.
    """
    if _sheet(actor) is None:
        return "You must be a real character to issue a duel challenge."
    if target is None:
        return _CHALLENGE_WHOM
    if target.pk == actor.pk:
        return "You cannot challenge yourself to a duel."
    actor_room = actor.db_location
    target_room = target.db_location
    if actor_room is None or target_room is None or actor_room.pk != target_room.pk:
        return _NOT_SAME_ROOM
    if _sheet(target) is None:
        return "You can only challenge a real character to a duel."
    return None


def _challenge_closed(actor: ObjectDB, target: ObjectDB) -> bool:
    """True when the target's master switch or a block between the two closes a challenge.

    Both causes are read together so that nothing the sender sees can tell them apart
    (#5412). Call it only after ``_not_closed_refusal`` found nothing.
    """
    from world.scenes.block_services import sheet_blocked_for_viewer  # noqa: PLC0415

    actor_sheet = _sheet(actor)
    target_sheet = _sheet(target)
    if actor_sheet is None or target_sheet is None:
        return False
    if _consent_blocked(target_sheet, actor_sheet):
        return True
    actor_account = actor.account
    return actor_account is not None and sheet_blocked_for_viewer(
        viewer_account=actor_account, sheet=target_sheet
    )


def challenge_is_closed(actor: ObjectDB, target: ObjectDB | None) -> bool:
    """True when the master switch or a block closes the challenge, so the menu omits it.

    The persona menu has no Challenge row for such a target, so a sender who sees every
    social action missing cannot read from this row which cause it was (#5412, replacing
    the two reasons #4030 chose). A challenge that fails for any other reason is not closed
    and keeps its row and its reason.
    """
    if target is None or _not_closed_refusal(actor, target) is not None:
        return False
    return _challenge_closed(actor, target)


def challenge_refusal(actor: ObjectDB, target: ObjectDB | None) -> str | None:
    """Why ``actor`` can't challenge ``target`` right now, or ``None`` if they can.

    One check for two callers (#4030): ``ChallengeTargetPrerequisite`` (so ``run()`` and
    the persona menu agree) and nothing else. A challenge the master switch or a block
    closes reads the one sentence every closed social action reads, with the name the
    sender is shown for the target (#5412). It never names the target's real key.
    """
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415

    refusal = _not_closed_refusal(actor, target)
    if refusal is not None:
        return refusal
    if target is not None and _challenge_closed(actor, target):
        return NOT_RECEPTIVE_REFUSAL.format(target=presented_name(actor, target))
    return None


@dataclass
class ChallengeTargetPrerequisite(Prerequisite):
    """The challenge target must be a consenting, unblocked PC in the actor's room."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        del target  # the raw kwarg may be a persona pk; resolve it the dispatch way
        kwargs = (context or {}).get("kwargs", {})
        named = kwargs.get("target")
        if named is None:
            # The persona menu names the face under ``target_persona_id``.
            named = kwargs.get("target_persona_id")
        refusal = challenge_refusal(actor, _resolve_challenge_target(named))
        return refusal is None, refusal or ""


def create_challenge(
    challenger_sheet: CharacterSheet,
    challenged_sheet: CharacterSheet,
    room: ObjectDB,
) -> object:
    """Create and return a PENDING DuelChallenge.

    Thin service wrapper — all validation is done by the action before this
    is called.  Kept here (rather than inlined in execute) so future callers
    (e.g. a telnet command) can reuse the creation seam.
    """
    from world.combat.models import DuelChallenge  # noqa: PLC0415
    from world.relationships.faces import presented_face  # noqa: PLC0415

    return DuelChallenge.objects.create(
        challenger_sheet=challenger_sheet,
        challenged_sheet=challenged_sheet,
        challenger_persona=presented_face(challenger_sheet),
        challenged_persona=presented_face(challenged_sheet),
        room=room,
    )


@dataclass
class ChallengeAction(Action):
    """Issue a PC-vs-PC duel challenge to a character in the same room.

    Social-consent gate: if the target's SocialConsentPreference blocks the
    challenger (or requires whitelist inclusion), the action fails before
    creating any DuelChallenge row.

    Both participants must have a PRIMARY persona (ensured by CharacterSheet)
    and be in the same room.  Self-challenge is rejected.
    """

    # Someone in the room by the face worn here, as a name or ``target_persona_id``. Reaching a
    # face not worn now is refused by the input itself, as for any person (#5403).
    inputs: ClassVar[dict[str, InputKind]] = {
        # A bare number as ``target`` is a persona's number: what a tab opened before the move
        # to the shared syntax still sends.
        "target": Target(PersonSeen(not_self=True), id_keys=("target",))
    }

    key: str = "challenge"
    name: str = "Challenge"
    icon: str = "swords"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind = TargetKind.CHARACTER

    def get_prerequisites(self) -> list[Prerequisite]:
        return [ChallengeTargetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        # ``run()`` has already enforced ChallengeTargetPrerequisite — this only resolves
        # and creates. The re-check below is a defensive fallback for a direct
        # ``.execute()`` call (bypassing ``run()``, as some tests do).
        target = _resolve_challenge_target(kwargs.get("target"))
        actor_sheet = _sheet(actor)
        target_sheet = _sheet(target) if target is not None else None
        if actor_sheet is None or target is None or target_sheet is None:
            refusal = challenge_refusal(actor, target) or "Challenge whom?"
            return ActionResult(success=False, message=refusal)
        challenge = create_challenge(actor_sheet, target_sheet, actor.db_location)
        return ActionResult(
            success=True,
            message=f"You issue a duel challenge to {presented_name(actor, target)}.",
            data={"challenge_id": challenge.pk},
        )


# Module-level singleton — registered in actions/registry.py
challenge = ChallengeAction()


def _pending_challenge_for_challenged(
    actor: ObjectDB, challenge_id: int | str | None = None
) -> DuelChallenge | None:
    """Return the PENDING DuelChallenge where *actor* is the challenged PC, or None.

    When *challenge_id* is given (threaded from the inbox UI), scope to that
    specific challenge — but still require it to be PENDING and directed at the
    actor, so a stale or foreign id resolves to None rather than the wrong row.
    Without an id, fall back to the actor's single pending incoming challenge (#1180).
    """
    from world.combat.constants import DuelChallengeStatus  # noqa: PLC0415
    from world.combat.models import DuelChallenge  # noqa: PLC0415

    actor_sheet = _sheet(actor)
    if actor_sheet is None:
        return None
    qs = DuelChallenge.objects.filter(
        challenged_sheet=actor_sheet,
        status=DuelChallengeStatus.PENDING,
    )
    if challenge_id is not None:
        qs = qs.filter(pk=challenge_id)
    return qs.first()


def _pending_challenge_for_challenger(
    actor: ObjectDB, challenge_id: int | str | None = None
) -> DuelChallenge | None:
    """Return the PENDING DuelChallenge where *actor* is the challenger PC, or None.

    When *challenge_id* is given, scope to that specific challenge (still requiring
    PENDING + issued by the actor); otherwise fall back to the actor's single
    pending outgoing challenge (#1180).
    """
    from world.combat.constants import DuelChallengeStatus  # noqa: PLC0415
    from world.combat.models import DuelChallenge  # noqa: PLC0415

    actor_sheet = _sheet(actor)
    if actor_sheet is None:
        return None
    qs = DuelChallenge.objects.filter(
        challenger_sheet=actor_sheet,
        status=DuelChallengeStatus.PENDING,
    )
    if challenge_id is not None:
        qs = qs.filter(pk=challenge_id)
    return qs.first()


@dataclass
class AcceptChallengeAction(Action):
    """Accept a PENDING duel challenge directed at this PC.

    Only the *challenged* PC may accept.  Resolves the actor's PENDING incoming
    challenge, creates a CombatEncounter, and returns the encounter ID.
    """

    inputs: ClassVar[dict[str, InputKind]] = {"challenge": _CHALLENGE_NUMBER}

    key: str = "accept"
    name: str = "Accept Duel"
    icon: str = "check"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_sheet = _sheet(actor)
        if actor_sheet is None:
            return ActionResult(
                success=False,
                message="You must be a real character to accept a duel challenge.",
            )

        challenge = _pending_challenge_for_challenged(actor, kwargs.get("challenge_id"))
        if challenge is None:
            return ActionResult(
                success=False,
                message="You have no pending duel challenge to accept.",
            )

        from world.combat.duels import accept_challenge  # noqa: PLC0415

        try:
            encounter = accept_challenge(challenge)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        return ActionResult(
            success=True,
            message="You accept the duel challenge.",
            data={"challenge_id": challenge.pk, "encounter_id": encounter.pk},
        )


@dataclass
class DeclineChallengeAction(Action):
    """Decline a PENDING duel challenge directed at this PC.

    Only the *challenged* PC may decline.  No encounter is created.
    """

    inputs: ClassVar[dict[str, InputKind]] = {"challenge": _CHALLENGE_NUMBER}

    key: str = "decline"
    name: str = "Decline Duel"
    icon: str = "x"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_sheet = _sheet(actor)
        if actor_sheet is None:
            return ActionResult(
                success=False,
                message="You must be a real character to decline a duel challenge.",
            )

        challenge = _pending_challenge_for_challenged(actor, kwargs.get("challenge_id"))
        if challenge is None:
            return ActionResult(
                success=False,
                message="You have no pending duel challenge to decline.",
            )

        from world.combat.duels import decline_challenge  # noqa: PLC0415

        try:
            decline_challenge(challenge)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        return ActionResult(
            success=True,
            message="You decline the duel challenge.",
            data={"challenge_id": challenge.pk},
        )


@dataclass
class WithdrawChallengeAction(Action):
    """Withdraw a PENDING duel challenge this PC issued.

    Only the *challenger* may withdraw.  No encounter is created.
    """

    inputs: ClassVar[dict[str, InputKind]] = {"challenge": _CHALLENGE_NUMBER}

    key: str = "withdraw"
    name: str = "Withdraw Challenge"
    icon: str = "undo"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_sheet = _sheet(actor)
        if actor_sheet is None:
            return ActionResult(
                success=False,
                message="You must be a real character to withdraw a duel challenge.",
            )

        challenge = _pending_challenge_for_challenger(actor, kwargs.get("challenge_id"))
        if challenge is None:
            return ActionResult(
                success=False,
                message="You have no pending duel challenge to withdraw.",
            )

        from world.combat.duels import withdraw_challenge  # noqa: PLC0415

        try:
            withdraw_challenge(challenge)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        return ActionResult(
            success=True,
            message="You withdraw your duel challenge.",
            data={"challenge_id": challenge.pk},
        )


# Module-level singletons — registered in actions/registry.py
accept = AcceptChallengeAction()
decline = DeclineChallengeAction()
withdraw = WithdrawChallengeAction()


def _active_duel_participant(actor: ObjectDB) -> object | None:
    """Return the ACTIVE CombatParticipant for *actor* in an active DUEL, or None.

    "Active DUEL" means an encounter with encounter_type==DUEL and status not COMPLETED.
    """
    from world.combat.constants import EncounterType  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    actor_sheet = _sheet(actor)
    if actor_sheet is None:
        return None
    return (
        CombatParticipant.objects.filter(
            character_sheet=actor_sheet,
            encounter__encounter_type=EncounterType.DUEL,
        )
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related("encounter")
        .first()
    )


_STATUS_HEADER = (
    "|wDuel actions|n: challenge <name>, accept [id], decline [id], withdraw [id], risk"
)
_NO_CHALLENGES = "You have no pending duel challenges."


def _duellist_name(actor: ObjectDB, sheet: CharacterSheet, face: object | None) -> str:
    """The face a challenge was made with, as the actor sees it (#5403).

    A row with no stored face reads the face worn now.
    """
    if face is None:
        return sheet.character.get_display_name(actor)
    from world.scenes.persona_display import resolve_display_for_viewer  # noqa: PLC0415

    name, _ = resolve_display_for_viewer(face, viewer_sheet=actor.character_sheet)
    return name


def _opponent_is_away(participant: object) -> bool:
    from world.combat.duels import duelist_is_away, other_duelist  # noqa: PLC0415

    other = other_duelist(participant)
    return other is not None and duelist_is_away(other)


def duel_status_lines(actor: ObjectDB) -> list[str]:
    """The actor's pending challenges and current duel state, one line each."""
    lines = [_STATUS_HEADER]
    incoming = _pending_challenge_for_challenged(actor)
    outgoing = _pending_challenge_for_challenger(actor)
    participant = _active_duel_participant(actor)
    if incoming is not None:
        # A GM's lethal challenge has no PC challenger.
        challenger = (
            incoming.opponent_name
            if incoming.challenger_sheet is None
            else _duellist_name(actor, incoming.challenger_sheet, incoming.challenger_persona)
        )
        lines.append(
            f"{challenger} has challenged you (#{incoming.pk}). "
            "Type 'duel accept' or 'duel decline'."
        )
    if outgoing is not None:
        challenged = _duellist_name(actor, outgoing.challenged_sheet, outgoing.challenged_persona)
        lines.append(
            f"You have challenged {challenged} (#{outgoing.pk}). "
            "Type 'duel withdraw' to take it back."
        )
    if participant is not None:
        if participant.encounter.is_lethal:
            lines.append(
                "You are in a lethal duel. Type 'duel risk' to acknowledge the risk "
                "or 'combat yield' to concede."
            )
        elif _opponent_is_away(participant):
            lines.append("You are in a duel. Type 'combat yield' to end it. Nobody wins it.")
        else:
            lines.append("You are in a duel. Type 'combat yield' to concede.")
    if incoming is None and outgoing is None and participant is None:
        lines.append(_NO_CHALLENGES)
    return lines


@dataclass
class DuelStatusAction(Action):
    """List the actor's pending duel challenges and current duel state."""

    key: str = "duel_status"
    name: str = "Duel status"
    icon: str = "swords"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return ActionResult(success=True, message="\n".join(duel_status_lines(actor)))


@dataclass
class YieldAction(Action):
    """Concede an active DUEL, or end it when the other player is away (#5840).

    With the other duelist present, ``yield_duel`` records them as winner. With their player
    away (``duelist_is_away``), the duel ends ``ABANDONED`` and nobody wins it. The web sends
    ``end_without_winner`` when its button read "End the duel"; if the other player is back by
    then, the press is refused and nothing changes. Telnet sends nothing and gets whichever
    applies.
    """

    key: str = "yield"
    name: str = "Yield"
    icon: str = "flag"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_sheet = _sheet(actor)
        if actor_sheet is None:
            return ActionResult(
                success=False,
                message="You must be a real character to yield a duel.",
            )

        participant = _active_duel_participant(actor)
        if participant is None:
            return ActionResult(
                success=False,
                message="You are not in a duel.",
            )

        from world.combat.duels import (  # noqa: PLC0415
            duelist_is_away,
            end_duel_without_winner,
            lock_unfinished_duel,
            other_duelist,
            yield_duel,
        )

        with transaction.atomic():
            if not lock_unfinished_duel(participant.encounter):
                return ActionResult(success=False, message="The duel is already over.")
            other = other_duelist(participant)
            if other is not None and duelist_is_away(other):
                encounter = end_duel_without_winner(participant.encounter)
                message = "You end the duel. Nobody wins it."
            elif truthy_kwarg(kwargs.get("end_without_winner")) and other is not None:
                name = _duellist_name(actor, other.character_sheet, None)
                return ActionResult(
                    success=False, message=f"The duel goes on because {name} is back."
                )
            else:
                encounter = yield_duel(participant)
                message = "You yield the duel."

        return ActionResult(
            success=True,
            message=message,
            data={"encounter_id": encounter.pk},
        )


@dataclass
class AcknowledgeRiskAction(Action):
    """Acknowledge the lethal risk of an active duel before acting (#568 Task 12b).

    A PC placed into a lethal DUEL by ``create_lethal_duel`` is not auto-acknowledged,
    and ``declare_action`` blocks them until an ``EncounterRiskAcknowledgement`` exists.
    This self-action records that acknowledgement via ``acknowledge_encounter_risk``.

    Finds the actor's active DUEL participant; fails cleanly when there is none or the
    duel is not lethal (a non-lethal duel needs no acknowledgement).
    """

    key: str = "acknowledge_risk"
    name: str = "Acknowledge Risk"
    icon: str = "alert-triangle"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_sheet = _sheet(actor)
        if actor_sheet is None:
            return ActionResult(
                success=False,
                message="You must be a real character to acknowledge a duel's risk.",
            )

        participant = _active_duel_participant(actor)
        if participant is None:
            return ActionResult(
                success=False,
                message="You are not in a duel.",
            )

        encounter = participant.encounter
        if not encounter.is_lethal:
            return ActionResult(
                success=False,
                message="This duel is not lethal, so there is no risk to acknowledge.",
            )

        from world.combat.services import acknowledge_encounter_risk  # noqa: PLC0415

        acknowledge_encounter_risk(encounter, actor_sheet)

        return ActionResult(
            success=True,
            message="You acknowledge the lethal risk of this duel.",
            data={"encounter_id": encounter.pk},
        )


# Module-level singletons — registered in actions/registry.py
yield_action = YieldAction()
acknowledge_risk = AcknowledgeRiskAction()


# ---------------------------------------------------------------------------
# GM-initiated lethal duel proposal (#3068)
# ---------------------------------------------------------------------------


def _actor_may_gm_scene(actor: ObjectDB, scene: object) -> bool:
    """True when *actor* is staff or the GM/owner of *scene* (mirrors the web create-gate)."""
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415

    account = resolve_account_or_none(actor)
    if account is None:
        return False
    if account.is_staff:
        return True
    return scene.is_gm(account) or scene.is_owner(account)


@dataclass
class ProposeLethalDuelAction(Action):
    """GM proposes a climactic lethal duel against a named PC (#3068).

    Creates a PENDING, ``is_lethal=True`` DuelChallenge targeting a PC present
    in the actor's (the GM's) room — no CombatEncounter exists yet. The
    targeted PC must accept via the normal duel-challenge inbox (``accept``/
    ``decline``, the same machinery a PvP challenge uses) before
    ``create_lethal_duel`` ever runs. A GM can never force this open.

    Gated to the current scene's GM/owner or staff — mirrors the web
    ``propose_lethal_duel`` endpoint's ``IsEncounterGMOrStaff`` gate - and to the GM's
    danger limit (``lethal_duel_problem``, #5729).
    """

    key: str = "propose_lethal_duel"
    name: str = "Propose Lethal Duel"
    icon: str = "skull"
    category: str = "combat"
    target_type: TargetType = TargetType.AREA
    costs_turn: bool = False

    # ``opponent`` and ``pool`` are what a line types; the web sends ``opponent_name`` and
    # ``threat_pool_id``, which the body reads as well.
    inputs: ClassVar[dict[str, InputKind]] = {
        "character": Target(
            CharacterHere(),
            kwarg_for_web="character_sheet_id",
            wire=IdUnder("character_sheet_id"),
        ),
        "opponent": Text(optional=True),
        "tier": Choice(OpponentTier, optional=True),
        "pool": Number(minimum=1, optional=True),
    }

    def execute(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        character_sheet_id: str | None = None,
        opponent_name: str | None = None,
        tier: str | None = None,
        threat_pool_id: str | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.exceptions import CommandError  # noqa: PLC0415
        from commands.utils.gm_resolution import (  # noqa: PLC0415
            resolve_account_or_none,
            resolve_character_sheet_in_room,
            resolve_model_by_pk_or_name,
        )
        from world.combat.duels import (  # noqa: PLC0415
            create_lethal_duel_challenge,
            lethal_duel_problem,
        )
        from world.combat.models import ThreatPool  # noqa: PLC0415
        from world.scenes.place_services import ensure_scene_for_location  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)

        scene = ensure_scene_for_location(room)
        if not _actor_may_gm_scene(actor, scene):
            return ActionResult(success=False, message="Only the scene's GM or staff can do that.")
        problem = lethal_duel_problem(resolve_account_or_none(actor))
        if problem:
            return ActionResult(success=False, message=problem)

        opponent_name = kwargs.get("opponent") or opponent_name
        threat_pool_id = kwargs.get("pool") or threat_pool_id
        if not character_sheet_id or not opponent_name or not tier or not threat_pool_id:
            return ActionResult(
                success=False,
                message="A target, opponent name, tier, and threat pool are required.",
            )

        try:
            challenged_sheet = resolve_character_sheet_in_room(
                actor, str(character_sheet_id), room=room
            )
        except CommandError as err:
            return ActionResult(success=False, message=str(err))

        try:
            pool = resolve_model_by_pk_or_name(
                ThreatPool,
                str(threat_pool_id),
                not_found_msg=f"No threat pool named {threat_pool_id!r} found.",
            )
        except CommandError as err:
            return ActionResult(success=False, message=str(err))

        try:
            create_lethal_duel_challenge(
                challenged_sheet,
                room,
                opponent_name=opponent_name,
                tier=tier,
                threat_pool=pool,
            )
        except ValueError:
            return ActionResult(
                success=False,
                message="Could not propose the lethal duel; check the opponent tier.",
            )

        return ActionResult(
            success=True,
            message=(
                f"You propose a lethal duel: {opponent_name} vs "
                f"{challenged_sheet.character.db_key}. Awaiting their response."
            ),
        )


# Module-level singleton — registered in actions/registry.py
propose_lethal_duel = ProposeLethalDuelAction()
