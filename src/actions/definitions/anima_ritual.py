"""The anima ritual's two actions (#5280): ``endorse_anima_ritual`` and ``attune_anima_ritual``.

A partner's answer to a ritual that reached for them: telnet (``ritual endorse|withhold
<performer>``) and the web (the answer route of ``AnimaRitualEndorsementViewSet``) both converge
on ``EndorseAnimaRitualAction``, which calls
``world.magic.services.anima_ritual_endorsement.answer_anima_ritual``.

Changing the ritual's picks after the free first setup: telnet (``ritual attune``) and the web
(``POST /api/magic/anima-ritual/attune/``) converge on ``AttuneAnimaRitualAction``, which calls
``world.magic.services.anima_ritual_attunement.attune_anima_ritual``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.ritual_inputs import ResonanceOrNone, WaitingRitual
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Record, Target
from actions.inputs.shapes import PersonSeen
from actions.types import ActionResult, TargetType, character_of

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class EndorseAnimaRitualAction(Action):
    """Say whether a ritual that reached for the actor took hold of them.

    kwargs:
        performance_id: The ``AnimaRitualPerformance`` pk the answer is for.
        endorse: True to endorse (the performer's outward resonance grows), False to withhold.
    """

    key: str = "endorse_anima_ritual"
    name: str = "Answer an anima ritual"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        performance_id: object = None,
        endorse: bool = False,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import AnimaRitualAnswerError  # noqa: PLC0415
        from world.magic.models import AnimaRitualPerformance  # noqa: PLC0415
        from world.magic.services.anima_ritual_endorsement import (  # noqa: PLC0415
            NOT_WAITING,
            answer_anima_ritual,
        )

        performance = (
            AnimaRitualPerformance.objects.filter(pk=int(str(performance_id))).first()
            if str(performance_id).isdigit()
            else None
        )
        if performance is None:
            return ActionResult(success=False, message=NOT_WAITING)
        try:
            line = answer_anima_ritual(actor.sheet_data, performance, endorse=bool(endorse))
        except AnimaRitualAnswerError as err:
            return ActionResult(success=False, message=err.user_message)
        return ActionResult(success=True, message=line, data={"endorsed": bool(endorse)})


@dataclass
class AttuneAnimaRitualAction(Action):
    """Pay to change the resonances the actor's anima ritual grows.

    kwargs:
        primal_resonance_id: The Primal resonance the ritual should grow, or None for no pick.
        outward_resonance_id: The Celestial or Abyssal resonance it should reach for, or None.

    ``ap_cost`` stays 0 on purpose: the action points are staff-set on ``AnimaConfig`` and an
    attunement she cannot pay for in action points must be refused before anything else is
    spent, so the service spends them itself rather than ``Action._charge_costs``.
    """

    key: str = "attune_anima_ritual"
    name: str = "Attune your anima ritual"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        primal_resonance_id: object = None,
        outward_resonance_id: object = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import (  # noqa: PLC0415
            AnimaRitualPickError,
            ResonanceInsufficient,
        )
        from world.magic.models import Resonance  # noqa: PLC0415
        from world.magic.services.anima_ritual_attunement import (  # noqa: PLC0415
            attune_anima_ritual,
        )

        picks: list[Resonance | None] = []
        for resonance_id in (primal_resonance_id, outward_resonance_id):
            if resonance_id is None:
                picks.append(None)
                continue
            pick = (
                Resonance.objects.select_related("affinity")
                .filter(pk=int(str(resonance_id)))
                .first()
                if str(resonance_id).isdigit()
                else None
            )
            if pick is None:
                return ActionResult(success=False, message="That is not a resonance.")
            picks.append(pick)
        try:
            result = attune_anima_ritual(actor.sheet_data, picks[0], picks[1])
        except (AnimaRitualPickError, ResonanceInsufficient) as err:
            return ActionResult(success=False, message=err.user_message)
        return ActionResult(success=True, message=result.message, data={"changed": result.changed})


# -- the telnet verbs of ``ritual`` that belong to the anima ritual (#5350) ---------------------

_NEEDS_IDENTITY = "You and your partner both need a character identity."
_NEEDS_ANOTHER = "Name someone else to take part in your ritual."


@dataclass
class AskAnimaPartnerAction(Action):
    """Ask someone in the scene to take part in your personal anima ritual, which is never done
    alone (#5181, #5280).

    Opens the same consent request the web scene-action menu opens, then tells the partner what
    is asked, what it will do to their fatigue, and how to answer. A partner who is an NPC
    answers at once, so is not asked.
    """

    key: str = "ask_anima_partner"
    name: str = "Ask for a partner"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {"partner": Target(PersonSeen())}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist, ValidationError  # noqa: PLC0415

        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ritual_consent_sentence,
            start_partner_ritual,
        )
        from world.magic.services.soul_tether import send_stored_notice  # noqa: PLC0415
        from world.scenes.action_constants import ActionRequestStatus  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        scene = get_active_scene(actor.location)
        if scene is None:
            return cannot_now(RefusalReason.NO_SCENE)
        partner = character_of(kwargs["partner"])
        if partner == actor:
            return ActionResult(success=False, message=_NEEDS_ANOTHER)
        sheets = (actor.character_sheet, partner.character_sheet)
        if None in sheets:
            return ActionResult(success=False, message=_NEEDS_IDENTITY)
        try:
            initiator_persona = active_persona_for_sheet(sheets[0])
            target_persona = active_persona_for_sheet(sheets[1])
        except ObjectDoesNotExist:
            return ActionResult(success=False, message=_NEEDS_IDENTITY)
        try:
            request = start_partner_ritual(
                scene=scene, initiator_persona=initiator_persona, target_persona=target_persona
            )
        except ValidationError as err:
            return ActionResult(success=False, message="; ".join(err.messages))
        if request.status != ActionRequestStatus.PENDING:
            return ActionResult(success=True, message="")
        sentence = ritual_consent_sentence(request)
        asked = f"{initiator_persona.name} asks you to take part in their ritual."
        how = f"Type |waccept {request.pk}|n to agree or |wdeny {request.pk}|n to refuse."
        # Stored, as the ritual's result lines are: a partner who is offline reads it at login.
        send_stored_notice(
            sheets[1],
            " ".join(part for part in (asked, sentence, how) if part),
            ooc_note="Anima ritual request",
        )
        return ActionResult(
            success=True,
            message=(
                f"You ask {target_persona.name} to take part in your ritual. "
                f"Awaiting their response (request #{request.pk})."
            ),
        )


@dataclass
class AttuneRitualPicksAction(AttuneAnimaRitualAction):
    """Pay to change the two resonances your anima ritual grows: a name or number for each, or
    ``none`` for an empty slot."""

    key: str = "attune_ritual_picks"

    inputs: ClassVar[dict[str, InputKind]] = {
        "primal": Record(ResonanceOrNone()),
        "outward": Record(ResonanceOrNone()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return AttuneAnimaRitualAction.execute(
            self,
            actor,
            context,
            primal_resonance_id=kwargs["primal"].pk,
            outward_resonance_id=kwargs["outward"].pk,
        )


@dataclass
class _AnswerWaitingRitualAction(EndorseAnimaRitualAction):
    """Answer the newest ritual of a performer that waits for your answer."""

    inputs: ClassVar[dict[str, InputKind]] = {"performer": Record(WaitingRitual())}
    endorsing: ClassVar[bool] = False

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return EndorseAnimaRitualAction.execute(
            self,
            actor,
            context,
            performance_id=kwargs["performer"].pk,
            endorse=self.endorsing,
        )


@dataclass
class EndorseWaitingRitualAction(_AnswerWaitingRitualAction):
    """Say the ritual took hold of you: the performer's outward resonance grows."""

    key: str = "endorse_waiting_ritual"
    endorsing: ClassVar[bool] = True


@dataclass
class WithholdWaitingRitualAction(_AnswerWaitingRitualAction):
    """Say the ritual did not take hold of you."""

    key: str = "withhold_waiting_ritual"
