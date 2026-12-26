"""Ritual performance action — the action.run() seam for SERVICE/FLOW rituals.

`PerformRitualAction` composes component validation, atomic consumption, and
dual dispatch (SERVICE → service function; FLOW → FlowDefinition) into a single
`Action`. Both telnet (`commands.ritual.CmdRitual`) and the web
(`world.magic.views.RitualPerformView`) converge on this action's `run()`, so
ritual performance no longer bypasses the action layer (G3 closure, #1331).

The dispatch switch itself (SERVICE/FLOW/CEREMONY) lives in
`world.magic.services.ritual_dispatch.dispatch_ritual` (#2705 Task 5) — split
out so a ritual conducted across combat rounds can consume its components at
declaration and dispatch later at maturation without a second copy of the
switch. `world.combat.services.try_declare_sustained_ritual` is the deferral
gate this action calls between component consumption and dispatch.

All `world.magic` / `world.items` / `world.combat` imports are done lazily
inside `execute()` to avoid import cycles (the action registry is imported
very early; magic/combat models pull in much of the world graph).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.magic_shapes import OwnThread
from actions.definitions.ritual_inputs import (
    AFFINITY,
    ANY_RESONANCE,
    PERFORMABLE_RITUAL,
    TRADITION,
    HonoredFace,
)
from actions.definitions.row_inputs import RowByNumber
from actions.definitions.soul_tether import RescueSinnerAction
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Number, Record, Text, sent_as
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class PerformRitualAction(Action):
    """Validate components, consume them, and dispatch a ritual.

    Dispatch kinds in scope: SERVICE (imports + calls a service function with
    ``character_sheet=`` + the ritual kwargs) and FLOW (runs the ritual's
    ``FlowDefinition``). Known ritual-surface exceptions are caught and returned
    as a failure ``ActionResult`` so both telnet (prints ``message``) and web
    (maps ``message`` → HTTP 400) get a uniform, user-safe failure.

    kwargs:
        ritual: The ``Ritual`` to perform (required).
        components_provided: ``ItemInstance`` rows the actor contributes;
            pruned to the minimum the ritual needs. Default ``[]``.
        **kwargs: Forwarded to the service function / flow (e.g. ``thread``).
    """

    key: str = "perform_ritual"
    name: str = "Perform Ritual"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Perform the ritual, returning a structured result."""
        from django.db import transaction  # noqa: PLC0415

        from world.combat.services import try_declare_sustained_ritual  # noqa: PLC0415
        from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            AnchorCapExceeded,
            FallRedemptionError,
            GhostTutorError,
            InvalidImbueAmount,
            ResonanceInsufficient,
            RitualComponentError,
            RitualPoolError,
            TechniqueGrantRefused,
            ThreadResonanceChangeError,
            XPInsufficient,
        )
        from world.magic.services.perks import perk_lines_after_imbue  # noqa: PLC0415
        from world.magic.services.ritual_dispatch import dispatch_ritual  # noqa: PLC0415
        from world.magic.types.threads import ThreadImbueResult  # noqa: PLC0415
        from world.societies.honors import HonorRefused  # noqa: PLC0415

        ritual = kwargs.pop("ritual", None)
        if ritual is None:
            return ActionResult(success=False, message="Perform which ritual?")

        components = kwargs.pop("components_provided", [])
        sheet = actor.sheet_data

        # #3001: visibility IS eligibility — a non-hedge rite is closed to a
        # character with no magical profile, at browse and perform alike.
        from world.magic.exceptions import HedgeInaccessibleError  # noqa: PLC0415
        from world.magic.services.ritual_pool import ritual_visible_to  # noqa: PLC0415

        if not ritual_visible_to(sheet, ritual):
            return ActionResult(success=False, message=HedgeInaccessibleError.user_message)

        answered = self._answered_elsewhere(actor, context, ritual, kwargs)
        if answered is not None:
            return answered

        try:
            # Refusals that need no roll run before anything is spent. A service can still
            # refuse after the components and anima are spent; the rollback restores the
            # tables, and _spend_restored_on_raise puts the cached rows back to match.
            channelled = sheet.anima_or_none if ritual.anima_requirement > 0 else None
            with _spend_restored_on_raise(components, channelled), transaction.atomic():
                self._precheck(ritual, sheet, kwargs)
                self._validate_components(
                    ritual, components, sheet, resonance_context=kwargs.get("target_resonance")
                )

                # #3001: a solo perform auto-channels the performer's own anima
                # toward the requirement, then gates. Spent like components —
                # a fizzle still consumed the pool (return inside the atomic
                # block commits). Deliberately NOT threaded through ``kwargs``:
                # any kwarg blocks sustained-ritual declaration below.
                pool_gate = self._resolve_anima_pool(ritual, sheet)
                if pool_gate is not None and not pool_gate.proceeded:
                    return ActionResult(success=False, message=pool_gate.message)

                # Components are consumed above — that is what makes a broken
                # sustained ritual genuinely spent (#2705, D2/Task 5). Must run
                # AFTER consumption and BEFORE dispatch.
                sustained = try_declare_sustained_ritual(sheet=sheet, ritual=ritual, kwargs=kwargs)
                if sustained is not None:
                    return ActionResult(
                        success=True,
                        message=f"You begin {ritual.player_name}, holding it together.",
                        data={
                            "execution_kind": ritual.execution_kind,
                            "sustained_rounds": (
                                sustained.resolves_round - sustained.declared_round
                            ),
                        },
                    )

                result = dispatch_ritual(ritual=ritual, performer_sheet=sheet, **kwargs)
        except (
            RitualComponentError,
            ResonanceInsufficient,
            AnchorCapExceeded,
            InvalidImbueAmount,
            XPInsufficient,
            GhostTutorError,
            RitualPoolError,
            FallRedemptionError,
            HonorRefused,
            TechniqueGrantRefused,
            ThreadResonanceChangeError,
        ) as exc:
            return ActionResult(success=False, message=exc.user_message)

        msg = (
            f"You begin {ritual.player_name}."
            if ritual.execution_kind == RitualExecutionKind.CEREMONY
            else f"You perform {ritual.player_name}."
        )
        result_line = _service_result_line(result)
        if result_line:
            msg = f"{msg} {result_line}"
        data = {
            "execution_kind": ritual.execution_kind,
            "result": result,
            "spectacular": bool(pool_gate is not None and pool_gate.spectacular),
        }
        if isinstance(result, ThreadImbueResult) and kwargs.get("thread") is not None:
            # An imbuing rite: name the perk points the climb earned, and say so when the
            # thread's new level opens a perk (#4458).
            opened, perk_text = perk_lines_after_imbue(
                kwargs["thread"], result.new_level - result.levels_gained
            )
            data["new_perks_open"] = opened
            if perk_text:
                msg = f"{msg} {perk_text}"
        return ActionResult(success=True, message=msg, data=data)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _perform_anima_ritual(self, sheet: Any, ritual: Any) -> ActionResult:
        """Refuse the actor's personal anima ritual performed on their own (#5280).

        The ritual is never done alone: it is a scene with a partner, asked for through
        ``start_partner_ritual`` (the persona menu, or ``ritual anima <partner>``). Every
        door that reaches this action alone is told so. A ritual that is not the actor's
        own is refused as no ritual of theirs rather than as one waiting for a partner.
        """
        from world.magic.exceptions import NoRitualConfigured  # noqa: PLC0415
        from world.magic.services.anima import get_character_anima_ritual  # noqa: PLC0415
        from world.magic.services.anima_ritual_action import _NEEDS_PARTNER  # noqa: PLC0415

        own = get_character_anima_ritual(sheet.character)
        if own is None or own.pk != ritual.pk:
            return ActionResult(success=False, message=NoRitualConfigured.user_message)
        return ActionResult(success=False, message=_NEEDS_PARTNER)

    def _answered_elsewhere(
        self,
        actor: ObjectDB,
        context: ActionContext | None,
        ritual: Any,
        kwargs: dict[str, Any],
    ) -> ActionResult | None:
        """The answer for a ritual this action does not dispatch itself, or None."""
        from world.magic.constants import RitualExecutionKind  # noqa: PLC0415
        from world.magic.services.ritual_form import (  # noqa: PLC0415
            SOUL_TETHER_RESCUE_SERVICE_PATH,
        )

        if ritual.execution_kind == RitualExecutionKind.SCENE_ACTION:
            return self._perform_anima_ritual(actor.sheet_data, ritual)
        refusal = self._refused_alone(ritual, kwargs)
        if refusal is not None:
            return refusal
        if ritual.service_function_path == SOUL_TETHER_RESCUE_SERVICE_PATH:
            # The rescue has its own action, which finds the scene and the bond's resonance.
            return RescueSinnerAction().execute(actor, context, sinner=kwargs["sinner"])
        return None

    @staticmethod
    def _refused_alone(ritual: Any, kwargs: dict[str, Any]) -> ActionResult | None:
        """The refusal of ``ritual`` performed by one person with these kwargs, or None (#5765).

        Its rule asks for others, or its service cannot do without a pick that was not made.
        """
        from world.magic.constants import ParticipationRule  # noqa: PLC0415
        from world.magic.exceptions import RequiredReferenceMissingError  # noqa: PLC0415
        from world.magic.services.ritual_form import ritual_choice  # noqa: PLC0415

        if ritual.participation_rule != ParticipationRule.SINGLE_ACTOR:
            return cannot_now(RefusalReason.NEEDS_OTHERS)
        choice = ritual_choice(ritual)
        if choice is not None and kwargs.get(choice.kwarg) is None:
            return ActionResult(success=False, message=RequiredReferenceMissingError.user_message)
        return None

    def _precheck(self, ritual: Any, performer_sheet: Any, kwargs: dict[str, Any]) -> None:
        """Refuse a ritual whose service would refuse, before components or anima are spent.

        The thread retune (slice 6 of #4672) and a rite that teaches a technique have such a
        check; each is found by its service path, the way the Rite of Honors is. Raises
        ``ThreadResonanceChangeError`` or ``TechniqueGrantRefused``.
        """
        from world.magic.models import TechniqueGrant  # noqa: PLC0415
        from world.magic.services.technique_acquisition import (  # noqa: PLC0415
            LEARN_FROM_RITUAL_SERVICE_PATH,
            enforce_grant_teaches,
        )
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            THREAD_RESONANCE_SERVICE_PATH,
            check_thread_resonance_change,
        )

        if ritual.service_function_path == THREAD_RESONANCE_SERVICE_PATH:
            check_thread_resonance_change(
                performer_sheet,
                thread=kwargs.get("thread"),
                target_resonance=kwargs.get("target_resonance"),
                from_resonance=kwargs.get("from_resonance"),
                amount=kwargs.get("amount"),
            )
        elif ritual.service_function_path == LEARN_FROM_RITUAL_SERVICE_PATH:
            enforce_grant_teaches(performer_sheet, TechniqueGrant.objects.get(ritual=ritual))

    def _validate_components(
        self,
        ritual: Any,
        components: list[Any],
        performer_sheet: Any,
        *,
        resonance_context: Any = None,
    ) -> None:
        """Validate and consume ``ritual``'s components via the shared helper.

        ``resonance_context`` is the ``target_resonance`` the performer named, if any. It is
        passed on only for a ritual that carries a target-resonance requirement (the offering
        is paid toward it, and a touchstone must tie to it); on any other ritual a stray
        ``resonance=`` changes nothing about its components.
        """
        from world.magic.services.ritual_components import (  # noqa: PLC0415
            has_target_resonance_requirement,
            resolve_and_consume_ritual_components,
        )

        if resonance_context is not None and not has_target_resonance_requirement(ritual):
            resonance_context = None
        resolve_and_consume_ritual_components(
            ritual=ritual,
            components=components,
            performer_sheet=performer_sheet,
            resonance_context=resonance_context,
        )

    def _resolve_anima_pool(self, ritual: Any, performer_sheet: Any) -> Any:
        """Auto-channel the performer's anima and gate the rite on it (#3001).

        Returns ``None`` for folk rites (``anima_requirement == 0``), else a
        ``PoolGateResult``. Raises ``RitualPoolError`` when the performer has
        no anima at all to channel.
        """
        from world.magic.services.ritual_pool import (  # noqa: PLC0415
            contribute_channel,
            resolve_pool_gate,
        )

        if ritual.anima_requirement <= 0:
            return None
        contribution = contribute_channel(
            ritual=ritual,
            contributor_sheet=performer_sheet,
            amount=ritual.anima_requirement,
        )
        return resolve_pool_gate(
            ritual=ritual, performer_sheet=performer_sheet, pool=contribution.amount
        )


class _FinisherRefused(Exception):
    """Carries a refusal out of the transaction so the rite before it is undone."""

    def __init__(self, result: ActionResult) -> None:
        super().__init__(result.message)
        self.result = result


def perform_rite_and_finish(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ritual: Any,
    finisher: Callable[[], ActionResult],
    *,
    components: list[Any],
    **rite_kwargs: Any,
) -> ActionResult:
    """Perform a ceremony and its finisher as one act, for a web request that sends one POST.

    The rite runs with its own checks and costs, and a rite that refuses is answered as it
    would be alone. A finisher that refuses undoes the rite, so nothing is left pending and
    nothing is spent. The finisher runs alone when ``ritual`` is None or was performed
    earlier and still waits.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.magic.models import PendingRitualEffect  # noqa: PLC0415

    sheet = actor.sheet_data
    waiting = PendingRitualEffect.objects.filter(character=sheet, ritual=ritual)
    if ritual is None or waiting.exists():
        return finisher()
    channelled = sheet.anima_or_none if ritual.anima_requirement > 0 else None
    try:
        with _spend_restored_on_raise(components, channelled), transaction.atomic():
            rite = PerformRitualAction().run(
                actor=actor, ritual=ritual, components_provided=components, **rite_kwargs
            )
            if not rite.success:
                return rite
            result = finisher()
            if not result.success:
                raise _FinisherRefused(result)
    except _FinisherRefused as refused:
        return refused.result
    return result


def carried_components(actor: ObjectDB) -> list[Any]:  # noqa: OBJECTDB_PARAM - the actor
    """The items ``actor`` carries: what a rite performed alone may take its components from."""
    return [
        instance for obj in actor.contents if (instance := obj.item_instance_or_none) is not None
    ]


@contextmanager
def _spend_restored_on_raise(components: list[Any], anima: Any) -> Iterator[None]:
    """Put what a perform spends back in memory when the perform raises after spending it.

    The perform consumes its components and channels the performer's anima inside its
    transaction, then dispatches; a service that refuses after that (any caught ritual
    exception) rolls the tables back, but the identity-mapped items, their game objects and
    the anima row keep the spend (#4735). Entered outside ``transaction.atomic()`` so it runs
    after the rollback, for every ritual alike.
    ``anima`` is the performer's ``CharacterAnima`` when the rite channels it, else None.
    """
    from core.identity_map import CacheGuard  # noqa: PLC0415
    from world.items.services.materials import consumption_restored_on_raise  # noqa: PLC0415

    anima_guard = CacheGuard()
    anima_guard.keep(anima)
    try:
        with consumption_restored_on_raise(components):
            yield
    except BaseException:
        anima_guard.restore()
        raise


def _service_result_line(result: Any) -> str:
    """The line a SERVICE ritual's result adds to "You perform X.", or "" when it adds none.

    The thread retune (slice 6 of #4672) carries one; the web response returns the same
    message, so telnet and web read the same words.
    """
    from world.magic.types.threads import (  # noqa: PLC0415
        ThreadImbueResult,
        ThreadResonanceChangeResult,
    )

    if isinstance(result, ThreadResonanceChangeResult):
        return result.message
    if isinstance(result, ThreadImbueResult):
        return result.bonus_line
    return ""


# -- the telnet verb of ``ritual``: perform one by name (#5350) ----------------------------------

_TARGET_RESONANCE = "target_resonance"
_HONORS_BOTH_GIVEN_MSG = (
    "Give either deed=<deed> (to amplify an existing deed) or event=<event> "
    "(to establish a new one), not both."
)
_HONORS_NEITHER_GIVEN_MSG = (
    "Give either deed=<deed> (to amplify an existing deed) or event=<event> "
    "(to establish a new one)."
)
_HONORS_DEED_TITLE_WITHOUT_EVENT_MSG = (
    "name=<text> only makes sense together with event=<event> (establishing)."
)
_HONORS_AMPLIFY_USAGE = "Usage: ritual {rite} honoree=<name> deed=<deed> title=<text> body=<text>"
_HONORS_ESTABLISH_USAGE = (
    "Usage: ritual {rite} honoree=<name> event=<event> name=<text> title=<text> body=<text>"
)


def _honors_inputs() -> dict[str, InputKind]:
    from world.societies.models import LegendEntry, LegendEvent  # noqa: PLC0415

    return {
        "honoree": Record(HonoredFace(), optional=True),
        "deed": Record(
            RowByNumber(LegendEntry, lambda _actor: LegendEntry.objects.all()), optional=True
        ),
        "event": Record(
            RowByNumber(LegendEvent, lambda _actor: LegendEvent.objects.all()), optional=True
        ),
        "name": sent_as("deed_title", Text(optional=True)),
        "title": Text(optional=True),
        "body": Text(optional=True),
    }


@dataclass
class PerformNamedRitualAction(PerformRitualAction):
    """Perform a ritual alone, by name, with what that ritual asks: a thread, a tradition, an
    affinity, the resonances and amount of a retune, or the Rite of Honors' honoree and words."""

    key: str = "perform_named_ritual"

    inputs: ClassVar[dict[str, InputKind]] = {
        "ritual": Record(PERFORMABLE_RITUAL),
        "thread": Record(OwnThread(), optional=True),
        "tradition": Record(TRADITION, optional=True),
        "affinity": Record(AFFINITY, optional=True),
        "resonance": Record(ANY_RESONANCE, optional=True),
        "from": Record(ANY_RESONANCE, optional=True),
        "amount": Number(minimum=1, optional=True),
        **_honors_inputs(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.honors import HONORS_SERVICE_PATH  # noqa: PLC0415

        ritual = kwargs["ritual"]
        if ritual.service_function_path == HONORS_SERVICE_PATH:
            fields = self._honors_fields(ritual, kwargs)
        else:
            fields = self._service_fields(ritual, kwargs)
        if isinstance(fields, ActionResult):
            return fields
        return PerformRitualAction.execute(
            self,
            actor,
            context,
            ritual=ritual,
            components_provided=carried_components(actor),
            **fields,
        )

    # -- the Rite of Honors ----------------------------------------------------------------

    @staticmethod
    def _honors_fields(ritual: Any, kwargs: dict[str, Any]) -> dict[str, Any] | ActionResult:
        """The honors service's fields, refusing every mix of the rite's two forms.

        Exactly one of ``deed`` (amplify an existing deed) or ``event`` (establish a new deed)
        selects the form; giving both or neither is refused here, by name, before ``honor_deed``
        runs (that service raises a plain ``ValueError`` for the same shape mistake).
        """
        deed, event = kwargs.get("deed"), kwargs.get("event")
        if deed is not None and event is not None:
            return ActionResult(success=False, message=_HONORS_BOTH_GIVEN_MSG)
        if deed is None and event is None:
            return ActionResult(success=False, message=_HONORS_NEITHER_GIVEN_MSG)
        deed_title = (kwargs.get("name") or "").strip()
        if deed_title and event is None:
            return ActionResult(success=False, message=_HONORS_DEED_TITLE_WITHOUT_EVENT_MSG)
        establishing = event is not None
        usage = _HONORS_ESTABLISH_USAGE if establishing else _HONORS_AMPLIFY_USAGE
        title = (kwargs.get("title") or "").strip()
        body = (kwargs.get("body") or "").strip()
        honoree = kwargs.get("honoree")
        if honoree is None or not title or not body or (establishing and not deed_title):
            return ActionResult(success=False, message=usage.format(rite=ritual.name))
        fields: dict[str, Any] = {
            "honoree_persona": honoree,
            "journal_title": title,
            "journal_body": body,
        }
        if establishing:
            return {**fields, "event": event, "deed_title": deed_title}
        # The amplify call ignores ``honoree_persona`` (it honors whoever the deed belongs to),
        # so a mismatched honoree would silently honor someone other than who was named.
        if deed.persona_id != honoree.pk:
            return ActionResult(
                success=False,
                message=(
                    f"Deed #{deed.pk} belongs to {deed.persona.name}, not {honoree.name}. "
                    "honoree= must name the deed's own persona."
                ),
            )
        return {**fields, "deed": deed}

    # -- every other ritual ----------------------------------------------------------------

    @classmethod
    def _service_fields(cls, ritual: Any, kwargs: dict[str, Any]) -> dict[str, Any] | ActionResult:
        """The service's keyword arguments from what the line named."""
        from world.magic.constants import is_imbuing_ritual  # noqa: PLC0415
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            THREAD_RESONANCE_SERVICE_PATH,
        )

        thread = kwargs.get("thread")
        fields: dict[str, Any] = {}
        for word, key in (
            ("thread", "thread"),
            ("tradition", "tradition"),
            ("affinity", "target_affinity"),
            ("amount", "amount"),
            ("resonance", _TARGET_RESONANCE),
        ):
            if kwargs.get(word) is not None:
                fields[key] = kwargs[word]
        if ritual.service_function_path == THREAD_RESONANCE_SERVICE_PATH:
            return cls._retune_fields(thread, kwargs, fields)
        if thread is not None and is_imbuing_ritual(
            name=ritual.name, service_function_path=ritual.service_function_path
        ):
            # The imbuing service takes ``resonance=``: the resonance that pays, the thread's
            # leading one when none is named, as the web does.
            fields["resonance"] = fields.pop(_TARGET_RESONANCE, None) or thread.resonance
        return fields

    @staticmethod
    def _retune_fields(
        thread: Any, kwargs: dict[str, Any], fields: dict[str, Any]
    ) -> dict[str, Any] | ActionResult:
        """The thread retune's fields, giving its syntax before dispatch when a thread or a
        target is missing and listing where a thread can go when none is named."""
        from world.magic.exceptions import ThreadResonanceChangeError  # noqa: PLC0415
        from world.magic.services.thread_resonance import (  # noqa: PLC0415
            options_sentence,
            resolve_retune_amount,
            thread_resonance_options,
            thread_resonance_refusal,
        )

        if kwargs.get("from") is not None:
            fields["from_resonance"] = kwargs["from"]
        try:
            amount = resolve_retune_amount(kwargs.get("amount"))
        except ThreadResonanceChangeError as err:
            return ActionResult(success=False, message=err.user_message)
        if amount is not None:
            fields["amount"] = amount
        if thread is None:
            msg = "Name the thread to move: thread=<thread>."
            return ActionResult(success=False, message=msg)
        if _TARGET_RESONANCE in fields:
            return fields
        refusal = thread_resonance_refusal(thread)
        if refusal:
            return ActionResult(success=False, message=refusal)
        options = thread_resonance_options(
            thread, fields.get("from_resonance"), fields.get("amount")
        )
        return ActionResult(
            success=False,
            message=(
                "Name the resonance to move it to: resonance=<resonance>. "
                f"{options_sentence(options, with_ids=True)}"
            ),
        )
