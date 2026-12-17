"""The crown's actions (#4061 slice 2): see the crown, call the underworld vote, cast your vote.

Thin over ``world.societies.crown``: the service owns the arithmetic and the
refusals (a majority of the city's criminal wards to call, a seat to vote);
these resolve the actor's persona, gate calling on organization leadership,
and turn a ``CrownError`` into the player-facing line.

The city and the open bid are inputs. Typed, each is the one the actor's room stands in; the
web names them by number, and a client may name another city's.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import REASON_TEMPLATES, RefusalReason
from actions.inputs.kinds import Choice, InputKind, Record, Target
from actions.inputs.shapes import NamedRow, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.societies.models import Organization

if TYPE_CHECKING:
    from actions.types import ActionContext
    from world.areas.models import Area


def _persona_for(actor: ObjectDB):
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = actor.character_sheet
    return sheet, (active_persona_for_sheet(sheet) if sheet is not None else None)


def city_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Area | None:
    """The city (the barony) the actor's room stands in, or None."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.areas.constants import AreaLevel  # noqa: PLC0415

    room = actor.location
    try:
        node = room.room_profile.area
    except (AttributeError, ObjectDoesNotExist):
        return None
    seen = 0
    while node is not None and seen < 10:  # noqa: PLR2004 - defensive walk cap
        if node.level == AreaLevel.BARONY:
            return node
        node = node.parent
        seen += 1
    return None


@dataclass(frozen=True)
class CityShape(Shape):
    """A city: any area at the barony level, by its name. Left out, it is the one the actor's
    room stands in. The value is the ``Area``; the web sends its number under ``city_id``."""

    @staticmethod
    def _cities() -> list[Area]:
        from world.areas.constants import AreaLevel  # noqa: PLC0415
        from world.areas.models import Area  # noqa: PLC0415

        return list(Area.objects.filter(level=AreaLevel.BARONY))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.areas.constants import AreaLevel  # noqa: PLC0415
        from world.areas.models import Area  # noqa: PLC0415

        return isinstance(value, Area) and value.level == AreaLevel.BARONY

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._cities(), lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        here = city_of(actor)
        return [] if here is None else [here]

    def empty_reason(self, actor: ObjectDB, bound: dict[str, Any]) -> RefusalReason | None:
        return RefusalReason.NO_CITY

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.areas.models import Area  # noqa: PLC0415

        city_id = id_kwarg(raw_id)
        return None if city_id is None else Area.objects.filter(pk=city_id).first()


@dataclass(frozen=True)
class OpenCrownBid(Shape):
    """A crown bid whose vote is still open. Left out, it is the open bid of the actor's city.
    Never named in a line; the web sends its number under ``bid_id``."""

    @staticmethod
    def _open() -> Any:
        from world.societies.constants import CrownBidStatus  # noqa: PLC0415
        from world.societies.models import CrownBid  # noqa: PLC0415

        return CrownBid.objects.filter(status=CrownBidStatus.OPEN).select_related("bidder")

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.societies.models import CrownBid  # noqa: PLC0415

        return isinstance(value, CrownBid) and self._open().filter(pk=value.pk).exists()

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, self._open(), lambda each: [each.bidder.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        here = city_of(actor)
        if here is None:
            return []
        return list(self._open().filter(city=here))

    def empty_reason(self, actor: ObjectDB, bound: dict[str, Any]) -> RefusalReason | None:
        return RefusalReason.NO_CROWN_VOTE if city_of(actor) is not None else RefusalReason.NO_CITY

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        bid_id = id_kwarg(raw_id)
        return None if bid_id is None else self._open().filter(pk=bid_id).first()


def _organizations(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    del actor
    return Organization.objects.all()


class CrownSide(StrEnum):
    """How a vote on the open bid is cast."""

    FOR = "for"
    AGAINST = "against"


@dataclass
class ShowCrownAction(Action):
    """Who wears the crown of the city the actor stands in, the open bid and her vote."""

    key: str = "show_crown"
    name: str = "The Crown"
    icon: str = "crown"
    category: str = "crime"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.constants import CrownBidStatus  # noqa: PLC0415
        from world.societies.crown import current_crown, vote_weight  # noqa: PLC0415
        from world.societies.models import CrownBid, CrownVote  # noqa: PLC0415

        city = city_of(actor)
        if city is None:
            return cannot_now(RefusalReason.NO_CITY)
        lines = []
        crown = current_crown(city)
        if crown is None:
            lines.append(f"Nobody wears the crown of |w{city.name}|n.")
        else:
            lines.append(
                f"|c{crown.organization.name}|n wears the crown of |w{city.name}|n "
                f"(since {crown.recognized_at:%Y-%m-%d}, term to {crown.term_ends_at:%Y-%m-%d})."
            )
        bid = (
            CrownBid.objects.filter(city=city, status=CrownBidStatus.OPEN)
            .select_related("bidder")
            .first()
        )
        if bid is None:
            lines.append(REASON_TEMPLATES[RefusalReason.NO_CROWN_VOTE])
            return ActionResult(success=True, message="\n".join(lines))
        lines.append(
            f"|c{bid.bidder.name}|n bids for the crown; the vote closes {bid.closes_at:%Y-%m-%d}."
        )
        sheet = actor.character_sheet
        if sheet is not None:
            vote = CrownVote.objects.filter(bid=bid, character_sheet=sheet).first()
            weight = vote_weight(sheet)
            if vote is not None:
                side = "for" if vote.in_favor else "against"
                lines.append(f"You have voted {side} ({vote.weight}).")
            elif weight > 0:
                lines.append(
                    f"Your word would carry {weight}. 'crown vote for' or 'crown vote against'."
                )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class CallCrownVoteAction(Action):
    """Call the city's crown vote for your organization (#4061).

    Kwargs: ``organization`` (``organization_id`` on the web), ``city`` (``city_id``; the
    city the actor stands in when left out). Leadership-gated: only a leader-rank member of
    the organization may call in its name.
    """

    key: str = "call_crown_vote"
    name: str = "Call the Crown Vote"
    icon: str = "crown"
    category: str = "crime"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "organization": Record(NamedRow(Organization, _organizations)),
        "city": Target(CityShape(), default=CityShape()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.crown import CrownError, call_crown_vote  # noqa: PLC0415
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415

        _sheet, persona = _persona_for(actor)
        if persona is None:
            return ActionResult(success=False, message="You need a persona to call a vote.")
        organization = kwargs["organization"]
        city = kwargs["city"]
        if not is_org_leader(persona, organization):
            return ActionResult(success=False, message=f"You do not speak for {organization.name}.")
        try:
            bid = call_crown_vote(organization, city, persona)
        except CrownError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"{organization.name} bids for the crown of {city.name}. The vote closes "
                f"{bid.closes_at:%Y-%m-%d}."
            ),
            data={"bid_id": bid.pk},
        )


@dataclass
class CastCrownVoteAction(Action):
    """Vote for or against the open bid, at the weight of your highest seat (#4061).

    Kwargs: ``bid`` (``bid_id`` on the web; the open bid of the city the actor stands in when
    left out), ``side`` (``for`` or ``against``). Re-casting before the close
    replaces your vote. A staffer puppeting an NPC casts the NPC's vote.
    """

    key: str = "cast_crown_vote"
    name: str = "Cast Crown Vote"
    icon: str = "crown"
    category: str = "crime"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "bid": Target(OpenCrownBid(), default=OpenCrownBid()),
        "side": Choice(CrownSide),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.crown import CrownError, cast_crown_vote  # noqa: PLC0415

        sheet, persona = _persona_for(actor)
        if sheet is None:
            return ActionResult(success=False, message="You need a character to vote.")
        bid = kwargs["bid"]
        try:
            vote = cast_crown_vote(bid, sheet, persona, in_favor=kwargs["side"] == CrownSide.FOR)
        except CrownError as exc:
            return ActionResult(success=False, message=exc.user_message)
        side = "for" if vote.in_favor else "against"
        return ActionResult(
            success=True,
            message=f"You vote {side} {bid.bidder.name}, and your word carries {vote.weight}.",
            data={"vote_id": vote.pk, "weight": vote.weight},
        )
