"""Pact actions: pacts with beings (#4341), diplomacy between organizations and promised unions.

``RenouncePactAction`` ends a pact with a being. The listing, the proposal, ratification and
dissolution of an organization pact, and the betrothal and its breaking are thin actions over
``world.pacts.services`` and ``world.societies.houses.pact_services``; the services re-check
leadership and everything else. ``CmdPact`` types them as ``pact`` sub-verbs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.definitions.organizations import ORGANIZATION
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow, Shape
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionContext, ActionResult, TargetType
from world.roster.models import Kinsperson
from world.societies.houses.models import Betrothal, OrgPact, PactKind
from world.societies.houses.services import HousesServiceError
from world.worship.models import WorshippedBeing

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.pacts.types import PactCard
    from world.scenes.models import Persona

MSG_NO_SUCH_PACT = "You hold no pact with that being."
_MSG_NO_SHEET = "You have no character sheet."
_MSG_DISSOLVE_LEADERS_ONLY = "Only a party's leadership may dissolve a pact."
_MSG_BREAK_LEADERS_ONLY = "Only your house's leadership may break its word."
_MSG_NOT_A_PARTY = "That house is no party to this vow."
_SECONDS_PER_HOUR = 3600
_HOURS_PER_DAY = 24


def _sheet_of(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _active_persona(actor: ObjectDB) -> Persona | None:  # noqa: OBJECTDB_PARAM - the actor
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = _sheet_of(actor)
    return None if sheet is None else active_persona_for_sheet(sheet)


def _beings_with_pacts(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The beings of the actor's own pacts, those easing out included. Only her own pacts are
    searched, so a refusal never confirms that some other being exists."""
    from world.pacts.services import carded_pacts  # noqa: PLC0415

    sheet = _sheet_of(actor)
    if sheet is None:
        return WorshippedBeing.objects.none()
    being_ids = carded_pacts().filter(character_sheet=sheet).values("offer__being_id")
    return WorshippedBeing.objects.filter(pk__in=being_ids).order_by("pk")


PACT_BEING = NamedRow(WorshippedBeing, _beings_with_pacts)
PACT_KIND = NamedRow(PactKind, lambda _actor: PactKind.objects.all())
KINSPERSON = NamedRow(Kinsperson, lambda _actor: Kinsperson.objects.all())


@dataclass(frozen=True)
class RowByNumber(Shape):
    """A row of one model named by its number alone: a pact, a vow, a union is told apart by
    its number in ``pact list``, so no typed name finds one. ``scope`` reads the rows this actor
    may name. The value is the row; the web sends its number under ``<name>_id``."""

    model: type[Any]
    scope: Any

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return (
            isinstance(value, self.model)
            and value.pk is not None
            and self.scope(actor).filter(pk=value.pk).exists()
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if not (typed.isascii() and typed.isdigit()):
            return []
        row = self.scope(actor).filter(pk=int(typed)).first()
        return [] if row is None else [row]

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return list(self.scope(actor))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else self.scope(actor).filter(pk=row_id).first()


def _standing_org_pacts(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return OrgPact.objects.filter(dissolved_at__isnull=True).select_related(
        "kind", "party_a", "party_b"
    )


def _unratified_org_pacts(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return _standing_org_pacts(actor).filter(ratified_at__isnull=True)


def _unbroken_vows(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return Betrothal.objects.filter(broken_at__isnull=True)


ORG_PACT = RowByNumber(OrgPact, _standing_org_pacts)
PACT_AWAITING_RATIFICATION = RowByNumber(OrgPact, _unratified_org_pacts)
VOW = RowByNumber(Betrothal, _unbroken_vows)


@dataclass
class _PactAction(Action):
    """Shared metadata of the pact actions: the actor's own act, on no one in the room."""

    category: str = "houses"
    target_type: TargetType = TargetType.SELF

    def _failure(self, exc: HousesServiceError) -> ActionResult:
        return ActionResult(success=False, message=exc.user_message)


def _time_left(time_limit: datetime) -> str:
    """ "4 days left", "5 hours left" or "span ended": the same rule as the web card
    (``frontend/src/worship/pledgeText.ts`` ``timeLeft``), so both read alike."""
    from django.utils import timezone  # noqa: PLC0415

    seconds = (time_limit - timezone.now()).total_seconds()
    if seconds <= 0:
        return "span ended"
    days = int(seconds // (_SECONDS_PER_HOUR * _HOURS_PER_DAY))
    if days >= 1:
        return f"{days} day{'' if days == 1 else 's'} left"
    hours = max(1, int(seconds // _SECONDS_PER_HOUR))
    return f"{hours} hour{'' if hours == 1 else 's'} left"


def _card_lines(card: PactCard) -> list[str]:
    """One pact with a being as text: the period, the stage, the promises."""

    being = card.being_name
    stage = card.stage_name or "no stage"
    if not card.is_active:
        return [
            f"|wPact|n: {being} (ended). {stage} eases by "
            f"{card.pact.offer.severity_per_miss} each period until it is gone."
        ]
    head = f"|wPact|n: {being} - {card.earned} of {card.required} favor this period"
    if card.time_limit is not None:
        head += f", {_time_left(card.time_limit)}"
    head += f". Stage: {stage} (severity {card.severity}"
    if card.next_stage_threshold is not None:
        head += f"; next at {card.next_stage_threshold}"
    head += ")."
    return [head, *(f"  You promised: {promise}" for promise in card.promises)]


@dataclass
class ListPactsAction(_PactAction):
    """List the actor's pacts with beings, then the pacts and promises that stand."""

    key: str = "list_pacts"
    name: str = "List Pacts"
    icon: str = "scroll"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.pacts.services import pact_cards_for  # noqa: PLC0415
        from world.societies.houses.pact_services import vows_read_as_standing  # noqa: PLC0415

        sheet = _sheet_of(actor)
        being_lines: list[str] = []
        if sheet is not None:
            for card in pact_cards_for(sheet):
                being_lines.extend(_card_lines(card))
        blocks = ["\n".join(being_lines)] if being_lines else []
        lines = []
        for pact in _standing_org_pacts(actor)[:20]:
            state = "standing" if pact.ratified_at else "awaiting ratification"
            lines.append(
                f"  #{pact.pk} {pact.kind.name}: {pact.party_a.name} & "
                f"{pact.party_b.name} ({state})"
            )
        unbroken = _unbroken_vows(actor).select_related("kinsperson_a", "kinsperson_b")
        vows = vows_read_as_standing(unbroken, sheet)[:20]
        lines.extend(
            f"  vow #{vow.pk}: {vow.kinsperson_a.display_name} to {vow.kinsperson_b.display_name}"
            for vow in vows
        )
        if lines:
            blocks.append("Pacts and promises:\n" + "\n".join(lines))
        return ActionResult(success=True, message="\n".join(blocks) or "No pacts stand.")


@dataclass
class RenouncePactAction(_PactAction):
    """Renounce your pact with a being (#4341).

    The pact ends (RENOUNCED), a patronage gained by the pact is released, and the
    pact's condition eases each period until it is gone.

    Input: ``being``, one of the beings of her own pacts (the web sends ``being_id``).
    """

    key: str = "pact_renounce"
    name: str = "Renounce Pact"
    icon: str = "scroll"
    category: str = "worship"

    inputs: ClassVar[dict[str, InputKind]] = {"being": Record(PACT_BEING)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.pacts.exceptions import NoActivePact, PactError  # noqa: PLC0415
        from world.pacts.services import renounce_pact  # noqa: PLC0415

        sheet = _sheet_of(actor)
        if sheet is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        try:
            renounced = renounce_pact(sheet, kwargs["being"])
        except NoActivePact:
            return ActionResult(success=False, message=MSG_NO_SUCH_PACT)
        except PactError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=renounced.message, data={"pact_id": renounced.pact.pk}
        )


@dataclass
class ProposeOrgPactAction(_PactAction):
    """One organization's leadership offers another a pact; the other must ratify."""

    key: str = "propose_org_pact"
    name: str = "Propose Pact"
    icon: str = "handshake"

    inputs: ClassVar[dict[str, InputKind]] = {
        "mine": Record(ORGANIZATION),
        "theirs": Record(ORGANIZATION),
        "kind": Record(PACT_KIND),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.pact_services import propose_org_pact  # noqa: PLC0415

        proposer = _active_persona(actor)
        if proposer is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        kind, theirs = kwargs["kind"], kwargs["theirs"]
        try:
            pact = propose_org_pact(
                kind=kind, proposer=proposer, party_a=kwargs["mine"], party_b=theirs
            )
        except HousesServiceError as exc:
            return self._failure(exc)
        return ActionResult(
            success=True,
            message=f"Proposed: #{pact.pk} {kind.name} to {theirs.name}. They must ratify.",
            data={"pact_id": pact.pk},
        )


@dataclass
class RatifyOrgPactAction(_PactAction):
    """The counterparty's leadership signs a proposed pact."""

    key: str = "ratify_org_pact"
    name: str = "Ratify Pact"
    icon: str = "handshake"

    inputs: ClassVar[dict[str, InputKind]] = {"pact": Record(PACT_AWAITING_RATIFICATION)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.pact_services import ratify_org_pact  # noqa: PLC0415

        ratifier = _active_persona(actor)
        if ratifier is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        pact = kwargs["pact"]
        try:
            ratify_org_pact(pact, ratifier=ratifier)
        except HousesServiceError as exc:
            return self._failure(exc)
        return ActionResult(
            success=True,
            message=f"Ratified: {pact}. The alliance is news.",
            data={"pact_id": pact.pk},
        )


@dataclass
class DissolveOrgPactAction(_PactAction):
    """A party's leadership ends a standing pact."""

    key: str = "dissolve_org_pact"
    name: str = "Dissolve Pact"
    icon: str = "handshake"

    inputs: ClassVar[dict[str, InputKind]] = {"pact": Record(ORG_PACT)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.constants import OrgPactDissolutionReason  # noqa: PLC0415
        from world.societies.houses.pact_services import dissolve_org_pact  # noqa: PLC0415
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        pact = kwargs["pact"]
        if not (is_org_leader(persona, pact.party_a) or is_org_leader(persona, pact.party_b)):
            return ActionResult(success=False, message=_MSG_DISSOLVE_LEADERS_ONLY)
        try:
            dissolve_org_pact(pact, reason=OrgPactDissolutionReason.DISSOLVED)
        except HousesServiceError as exc:
            return self._failure(exc)
        return ActionResult(success=True, message=f"Dissolved: {pact}.")


@dataclass
class BetrothAction(_PactAction):
    """Promise two people to each other on behalf of two houses; a wedding solemnizes it."""

    key: str = "propose_betrothal"
    name: str = "Betroth"
    icon: str = "heart"

    inputs: ClassVar[dict[str, InputKind]] = {
        "first": Record(KINSPERSON),
        "second": Record(KINSPERSON),
        "senior": Record(ORGANIZATION),
        "junior": Record(ORGANIZATION),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.pact_services import propose_betrothal  # noqa: PLC0415

        proposer = _active_persona(actor)
        if proposer is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        try:
            betrothal = propose_betrothal(
                proposer=proposer,
                kinsperson_a=kwargs["first"],
                kinsperson_b=kwargs["second"],
                senior_house=kwargs["senior"],
                junior_house=kwargs["junior"],
            )
        except HousesServiceError as exc:
            return self._failure(exc)
        return ActionResult(
            success=True,
            message=f"Promised: vow #{betrothal.pk}. A wedding rite will solemnize it.",
            data={"betrothal_id": betrothal.pk},
        )


@dataclass
class BreakVowAction(_PactAction):
    """A house's leadership breaks its promise of a union, at a cost to its standing."""

    key: str = "break_betrothal"
    name: str = "Break Vow"
    icon: str = "heart-crack"

    inputs: ClassVar[dict[str, InputKind]] = {
        "vow": Record(VOW),
        "house": Record(ORGANIZATION),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.pact_services import break_betrothal  # noqa: PLC0415
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415

        persona = _active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_SHEET)
        vow, house = kwargs["vow"], kwargs["house"]
        if not is_org_leader(persona, house):
            return ActionResult(success=False, message=_MSG_BREAK_LEADERS_ONLY)
        if house.pk not in (vow.senior_house_id, vow.junior_house_id):
            return ActionResult(success=False, message=_MSG_NOT_A_PARTY)
        try:
            break_betrothal(vow, breaking_house=house)
        except HousesServiceError as exc:
            return self._failure(exc)
        return ActionResult(
            success=True, message="The promise is broken. The realm will hear of it."
        )
