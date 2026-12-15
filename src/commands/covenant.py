"""Telnet covenant lifecycle namespace command (#1346).

One ``covenant`` command routes a leading subverb to the covenant lifecycle
Actions — engage/disengage/leave/kick/rank/transfer/standdown/deposit/
withdraw (deposit/withdraw added #2992, the covenant treasury).
Bare ``covenant`` or ``covenant list`` renders the caller's memberships.
No business logic lives here: parse, resolve model instances, call Action.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from actions.errors import not_found
from commands.command import ArxCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from world.covenants.models import CharacterCovenantRole, Covenant, CovenantRank

_MIN_RANK_ARGS = 2  # covenant rank <char> <rank> requires at least two tokens


class CmdCovenant(ArxCommand):  # noqa: COMMAND_FORMS - needs membership shapes
    """Manage your covenant membership.

    Syntax:
        covenant [list]
        covenant engage [<covenant>]
        covenant disengage [<covenant>]
        covenant leave [<covenant>]
        covenant kick <char> [in <covenant>]
        covenant rank <char> <rank> [in <covenant>]
        covenant transfer <char> [in <covenant>]
        covenant standdown [<covenant>]
        covenant deposit <amount> [in <covenant>]
        covenant withdraw <amount> [in <covenant>]
        covenant request-gm <message> [in <covenant>]
        covenant withdraw-gm-request [in <covenant>]

    Bare ``covenant`` shows your current memberships. Supply the covenant
    name when you belong to more than one.
    """

    key = "covenant"
    locks = "cmd:all()"
    action = None  # routes to multiple actions

    def func(self) -> None:
        try:
            self._dispatch()
        except CommandError as err:
            self.msg(str(err))

    # ------------------------------------------------------------------
    # Dispatch

    def _dispatch(self) -> None:
        args = (self.args or "").strip()
        if not args:
            self._list()
            return
        tokens: list[str] = list(args.split())
        first = tokens[0].lower()
        rest = tokens[1:]

        if first == "list":  # noqa: STRING_LITERAL
            self._list()
            return

        handlers: dict[str, Callable[[list[str]], None]] = {
            "engage": self._engage,
            "disengage": self._disengage,
            "leave": self._leave,
            "kick": self._kick,
            "rank": self._rank,
            "transfer": self._transfer,
            "standdown": self._standdown,
            "deposit": self._deposit,
            "withdraw": self._withdraw,
            "request-gm": self._request_gm,
            "withdraw-gm-request": self._withdraw_gm_request,
        }
        handler = handlers.get(first)
        if handler is None:
            msg = (
                "Usage: covenant [list|engage|disengage|leave|kick|rank|transfer|standdown|"
                "deposit|withdraw|request-gm|withdraw-gm-request] ..."
            )
            raise CommandError(msg)
        handler(rest)

    # ------------------------------------------------------------------
    # Resolution helpers

    def _actor_sheet(self) -> Any:
        sheet = self.caller.character_sheet
        if sheet is None:
            msg = "You have no character sheet."
            raise CommandError(msg)
        return sheet

    def _resolve_covenant(self, name: str | None) -> CharacterCovenantRole:
        """Caller's active membership in the named covenant (or sole active one).

        If *name* is None and the caller has exactly one active membership,
        that membership is returned. If None and the caller is in multiple
        covenants, a ``CommandError`` listing the covenant names is raised.
        """
        from world.covenants.selectors import get_active_memberships  # noqa: PLC0415

        sheet = self._actor_sheet()
        memberships = get_active_memberships(character_sheet=sheet)
        if not memberships:
            msg = "You are not a member of any covenant."
            raise CommandError(msg)
        if name is None:
            if len(memberships) == 1:
                return memberships[0]
            names = ", ".join(m.covenant.name for m in memberships)
            msg = f"Which covenant? You are in: {names}"
            raise CommandError(msg)
        for m in memberships:
            if m.covenant.name.lower() == name.lower():
                return m
        msg = f"You are not a member of a covenant named '{name}'."
        raise CommandError(msg)

    def _resolve_member(self, char_name: str, covenant: Covenant) -> CharacterCovenantRole:
        """The vow the face ``char_name`` names swore in ``covenant`` (#5403).

        A member sworn under another face is answered as someone who is not a member.
        """
        from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415
        from world.scenes.name_search import face_called  # noqa: PLC0415

        target = self.caller.search(char_name)
        if not target:
            raise CommandError(not_found(char_name).user_message)
        target_sheet = target.character_sheet
        if target_sheet is None:
            msg = f"'{char_name}' has no character sheet."
            raise CommandError(msg)
        membership = CharacterCovenantRole.objects.filter(
            character_sheet=target_sheet,
            sworn_as=face_called(self.caller, target, char_name),
            covenant=covenant,
            left_at__isnull=True,
        ).first()
        if membership is None:
            msg = f"'{char_name}' is not a member of that covenant."
            raise CommandError(msg)
        return membership

    def _resolve_rank(self, rank_name: str, covenant: Covenant) -> CovenantRank:
        """Resolve a covenant rank by name (case-insensitive)."""
        from world.covenants.models import CovenantRank  # noqa: PLC0415

        rank = CovenantRank.objects.filter(covenant=covenant, name__iexact=rank_name).first()
        if rank is None:
            msg = f"No rank called '{rank_name}' in that covenant."
            raise CommandError(msg)
        return rank

    @staticmethod
    def _parse_in_covenant(tokens: list[str]) -> tuple[list[str], str | None]:
        """Pop a trailing ``… in <covenant>`` phrase from *tokens*.

        Returns ``(remaining_tokens, covenant_name | None)``.
        """
        lower = [t.lower() for t in tokens]
        try:
            in_idx = lower.index("in")
        except ValueError:
            return tokens, None
        covenant_name = " ".join(tokens[in_idx + 1 :]).strip() or None
        return tokens[:in_idx], covenant_name

    def _send(self, result: Any) -> None:
        self.msg(result.message)

    @staticmethod
    def _parse_amount(token: str | None, usage: str) -> int:
        """A positive integer coppers amount, or a ``CommandError`` with *usage*."""
        if token is None or not token.lstrip("-").isdigit():
            raise CommandError(usage)
        amount = int(token)
        if amount <= 0:
            raise CommandError(usage)
        return amount

    # ------------------------------------------------------------------
    # Subverb handlers

    def _list(self) -> None:
        from world.covenants.selectors import get_active_memberships  # noqa: PLC0415

        sheet = self._actor_sheet()
        memberships = get_active_memberships(character_sheet=sheet)
        if not memberships:
            self.msg("You are not a member of any covenant.")
            return
        lines = ["Your covenant memberships:"]
        for m in memberships:
            status = "engaged" if m.engaged else "disengaged"
            rank_name = m.rank.name if m.rank else "No rank"
            lines.append(
                f"  {m.covenant.name}  ({m.covenant_role.name})  [Rank: {rank_name}]  [{status}]"
            )
        self.msg("\n".join(lines))

    def _engage(self, rest: list[str]) -> None:
        from actions.definitions.covenants import EngageCovenantMembershipAction  # noqa: PLC0415

        name = " ".join(rest).strip() or None
        membership = self._resolve_covenant(name)
        result = EngageCovenantMembershipAction().run(actor=self.caller, membership=membership)
        self._send(result)

    def _disengage(self, rest: list[str]) -> None:
        from actions.definitions.covenants import (  # noqa: PLC0415
            DisengageCovenantMembershipAction,
        )

        name = " ".join(rest).strip() or None
        membership = self._resolve_covenant(name)
        result = DisengageCovenantMembershipAction().run(actor=self.caller, membership=membership)
        self._send(result)

    def _leave(self, rest: list[str]) -> None:
        from actions.definitions.covenants import LeaveCovenantAction  # noqa: PLC0415

        name = " ".join(rest).strip() or None
        membership = self._resolve_covenant(name)
        result = LeaveCovenantAction().run(actor=self.caller, membership=membership)
        self._send(result)

    def _kick(self, rest: list[str]) -> None:
        from actions.definitions.covenants import KickCovenantMemberAction  # noqa: PLC0415
        from world.covenants.selectors import resolve_actor_membership  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        char_name = " ".join(rest).strip()
        if not char_name:
            msg = "Kick whom? (covenant kick <char> [in <covenant>])"
            raise CommandError(msg)
        actor_self = self._resolve_covenant(covenant_name)
        actor_membership = resolve_actor_membership(
            covenant=actor_self.covenant,
            character_sheets=[self._actor_sheet()],
            capability="can_kick",
        )
        if actor_membership is None:
            msg = "You lack the authority to remove members from that covenant."
            raise CommandError(msg)
        target = self._resolve_member(char_name, actor_self.covenant)
        result = KickCovenantMemberAction().run(
            actor=self.caller, target=target, actor_membership=actor_membership
        )
        self._send(result)

    def _rank(self, rest: list[str]) -> None:
        from actions.definitions.covenants import AssignCovenantRankAction  # noqa: PLC0415
        from world.covenants.selectors import resolve_actor_membership  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        if len(rest) < _MIN_RANK_ARGS:
            msg = "Usage: covenant rank <char> <rank> [in <covenant>]"
            raise CommandError(msg)
        rank_name = rest[-1]
        char_name = " ".join(rest[:-1]).strip()
        actor_self = self._resolve_covenant(covenant_name)
        actor_membership = resolve_actor_membership(
            covenant=actor_self.covenant,
            character_sheets=[self._actor_sheet()],
            capability="can_manage_ranks",
        )
        if actor_membership is None:
            msg = "You lack the authority to assign ranks in that covenant."
            raise CommandError(msg)
        target = self._resolve_member(char_name, actor_self.covenant)
        rank = self._resolve_rank(rank_name, actor_self.covenant)
        result = AssignCovenantRankAction().run(
            actor=self.caller,
            membership=target,
            actor_membership=actor_membership,
            rank=rank,
        )
        self._send(result)

    def _transfer(self, rest: list[str]) -> None:
        from actions.definitions.covenants import TransferTopRankAction  # noqa: PLC0415
        from world.covenants.selectors import resolve_actor_membership  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        char_name = " ".join(rest).strip()
        if not char_name:
            msg = "Transfer to whom? (covenant transfer <char> [in <covenant>])"
            raise CommandError(msg)
        actor_self = self._resolve_covenant(covenant_name)
        actor_membership = resolve_actor_membership(
            covenant=actor_self.covenant,
            character_sheets=[self._actor_sheet()],
            capability="can_manage_ranks",
        )
        if actor_membership is None:
            msg = "You lack the authority to transfer ranks in that covenant."
            raise CommandError(msg)
        new_top = self._resolve_member(char_name, actor_self.covenant)
        result = TransferTopRankAction().run(
            actor=self.caller,
            covenant=actor_self.covenant,
            actor_membership=actor_membership,
            new_top_membership=new_top,
        )
        self._send(result)

    def _standdown(self, rest: list[str]) -> None:
        from actions.definitions.covenants import StandDownBattleCovenantAction  # noqa: PLC0415

        name = " ".join(rest).strip() or None
        membership = self._resolve_covenant(name)
        result = StandDownBattleCovenantAction().run(
            actor=self.caller, covenant=membership.covenant
        )
        self._send(result)

    def _deposit(self, rest: list[str]) -> None:
        from actions.definitions.covenants import DepositCovenantFundsAction  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        usage = "Usage: covenant deposit <amount> [in <covenant>]"
        amount = self._parse_amount(rest[0] if rest else None, usage)
        membership = self._resolve_covenant(covenant_name)
        result = DepositCovenantFundsAction().run(
            actor=self.caller, membership=membership, amount=amount
        )
        self._send(result)

    def _withdraw(self, rest: list[str]) -> None:
        from actions.definitions.covenants import WithdrawCovenantFundsAction  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        usage = "Usage: covenant withdraw <amount> [in <covenant>]"
        amount = self._parse_amount(rest[0] if rest else None, usage)
        membership = self._resolve_covenant(covenant_name)
        result = WithdrawCovenantFundsAction().run(
            actor=self.caller, membership=membership, amount=amount
        )
        self._send(result)

    def _request_gm(self, rest: list[str]) -> None:
        """``covenant request-gm <message> [in <covenant>]`` (#2119)."""
        from actions.definitions.gm_stories import RequestGMForCovenantAction  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        message = " ".join(rest).strip()
        membership = self._resolve_covenant(covenant_name)
        result = RequestGMForCovenantAction().run(
            actor=self.caller, covenant_id=membership.covenant_id, message=message
        )
        self._send(result)

    def _withdraw_gm_request(self, rest: list[str]) -> None:
        """``covenant withdraw-gm-request [in <covenant>]`` (#2119)."""
        from actions.definitions.gm_stories import WithdrawGroupStoryRequestAction  # noqa: PLC0415
        from world.stories.constants import GroupStoryRequestStatus  # noqa: PLC0415
        from world.stories.models import GroupStoryRequest  # noqa: PLC0415

        rest, covenant_name = self._parse_in_covenant(rest)
        membership = self._resolve_covenant(covenant_name)
        pending = GroupStoryRequest.objects.filter(
            covenant=membership.covenant, status=GroupStoryRequestStatus.PENDING
        ).first()
        if pending is None:
            msg = "That covenant has no open request for a GM."
            raise CommandError(msg)
        result = WithdrawGroupStoryRequestAction().run(actor=self.caller, request_id=pending.pk)
        self._send(result)
