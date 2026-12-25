"""``sheet/request`` — player + GM sheet-update request section (#2628, #5406).

Thin telnet face of ``SubmitSheetUpdateRequestAction`` /
``ReviewSheetUpdateRequestAction``. It is the ``request`` section of the ``sheet``
command (``commands/account/sheet_sections.py`` calls ``run_sheet_request``); the
subverbs are ``add``, ``remove``, ``cancel``, ``approve``, ``deny`` and ``list``.
"""

from __future__ import annotations

import re
from typing import Any

from actions.definitions.distinctions import (
    ReviewSheetUpdateRequestAction,
    SubmitSheetUpdateRequestAction,
)
from world.distinctions.exceptions import SheetUpdateRequestError

_USAGE = "Usage: sheet/request <add|remove|cancel|approve|deny|list> ..."

_ADD = "add"
_REMOVE = "remove"
_CANCEL = "cancel"
_APPROVE = "approve"
_DENY = "deny"
_LIST = "list"

#: ``<slug>[,rank] justification=<text>``: what is asked about, then why.
_SUBMIT_LINE = re.compile(
    r"^(?P<target>[^=]+?)\s+justification\s*=\s*(?P<why>.+)$", re.IGNORECASE | re.DOTALL
)


class SheetRequestDesk:
    """Runs one ``sheet/request`` line for a character and collects the lines it answers.

    Submit or review sheet-update requests. Players submit add/remove requests with a
    justification and cancel pending ones; GMs approve or deny pending requests from
    players at their table.

    Usage:
      sheet/request                          - list your requests
      sheet/request add <slug>[,rank] justification=<text>
      sheet/request remove <slug> justification=<text>
      sheet/request cancel <id>
      sheet/request approve <id>
      sheet/request deny <id>
    """

    def __init__(self, caller: Any, args: str) -> None:
        self.caller = caller
        self.args = args
        self.lines: list[str] = []

    def msg(self, text: str | None) -> None:
        if text:
            self.lines.append(text)

    def run(self) -> list[str]:
        raw = (self.args or "").strip()
        if not raw:
            self._list_requests()
            return self.lines

        parts = raw.split(None, 1)
        subverb = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

        if subverb in (_ADD, _REMOVE):
            self._submit(subverb, rest)
        elif subverb == _CANCEL:
            self._cancel(rest)
        elif subverb == _APPROVE:
            self._review(rest, _APPROVE)
        elif subverb == _DENY:
            self._review(rest, _DENY)
        elif subverb == _LIST:
            self._list_requests()
        else:
            self.msg(_USAGE)
        return self.lines

    def _submit(self, kind: str, rest: str) -> None:
        wanted = "<slug>[,rank]" if kind == _ADD else "<slug>"
        line = _SUBMIT_LINE.match(rest.strip())
        if line is None:
            self.msg(f"Usage: sheet/request {kind} {wanted} justification=<text>")
            return

        slug = line["target"].strip()
        justification = line["why"].strip()
        rank = None
        if kind == _ADD and "," in slug:
            slug, rank_raw = (p.strip() for p in slug.rsplit(",", 1))
            try:
                rank = int(rank_raw)
            except ValueError:
                self.msg("rank must be a whole number.")
                return

        kwargs: dict[str, Any] = {
            "request_type": f"distinction_{kind}",
            "justification": justification,
            "distinction_slug": slug,
        }
        if rank is not None:
            kwargs["rank"] = rank

        result = SubmitSheetUpdateRequestAction().run(self.caller, **kwargs)
        self.msg(result.message)

    def _cancel(self, rest: str) -> None:
        from world.distinctions.models import SheetUpdateRequest  # noqa: PLC0415
        from world.distinctions.services import cancel_sheet_update_request  # noqa: PLC0415

        try:
            req_id = int(rest.strip())
        except ValueError:
            self.msg("Usage: sheet/request cancel <id>")
            return

        sheet = self.caller.character_sheet
        if sheet is None:
            self.msg("You have no character sheet.")
            return

        req = SheetUpdateRequest.objects.filter(pk=req_id, character_sheet=sheet).first()
        if req is None:
            self.msg(f"Request #{req_id} not found.")
            return

        account = self.caller.account
        try:
            cancel_sheet_update_request(req, account)
        except SheetUpdateRequestError as exc:
            self.msg(exc.user_message)
            return
        self.msg(f"Cancelled request #{req_id}.")

    def _review(self, rest: str, decision: str) -> None:
        try:
            req_id = int(rest.strip())
        except ValueError:
            self.msg(f"Usage: sheet/request {decision} <id>")
            return

        result = ReviewSheetUpdateRequestAction().run(
            self.caller, request_id=req_id, decision=decision
        )
        self.msg(result.message)

    def _list_requests(self) -> None:
        from world.distinctions.models import SheetUpdateRequest  # noqa: PLC0415

        sheet = self.caller.character_sheet
        if sheet is None:
            self.msg("You have no character sheet.")
            return

        requests = SheetUpdateRequest.objects.filter(character_sheet=sheet).order_by("-created_at")[
            :20
        ]

        if not requests:
            self.msg("You have no sheet update requests.")
            return

        lines = ["Your sheet update requests:"]
        for req in requests:
            status = req.get_status_display()
            desc = req.get_request_type_display()
            if req.target_distinction:
                desc += f" ({req.target_distinction.name})"
            elif req.target_character_distinction:
                desc += f" ({req.target_character_distinction.distinction.name})"
            lines.append(f"  #{req.pk} [{status}] {desc} - {req.xp_cost} XP")
        self.msg("\n".join(lines))
