"""Distinction-specific actions: GM award + sheet-update requests (#2037, #2628)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.prerequisites import MinimumGMLevelPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from world.distinctions.models import SheetUpdateRequest


#: The one non-default sub-verb; anything else (including the empty string) means add.
_REMOVE_ACTION = "remove"


def _usage_message(action_str: str) -> str:
    """The usage line for whichever sub-verb the GM was reaching for."""
    if action_str == _REMOVE_ACTION:
        return "Usage: grant_distinction/remove <character>=<distinction slug>"
    return "Usage: grant_distinction <character>=<distinction slug>[,rank]"


def _validate_rank(rank_raw: Any, distinction: Any) -> ActionResult | None:
    """A refusal for a bad explicit rank, or None when the request may proceed.

    An absent rank is fine — the add path treats it as "first rank / rank up by
    one". A garbage or over-max rank is rejected outright rather than clamped.
    Validation only: ``_execute_add`` routes through the sheet-update request
    framework, which takes no rank, so an accepted value is not applied here.
    """
    if rank_raw is None:
        return None
    rank = _coerce_positive_int(rank_raw)
    if rank is None:
        return ActionResult(success=False, message="rank must be a positive whole number.")
    if rank > distinction.max_rank:
        return ActionResult(
            success=False,
            message=f"{distinction.name} has a maximum rank of {distinction.max_rank}.",
        )
    return None


def _coerce_positive_int(value: Any) -> int | None:
    """Return ``value`` as a positive int, or ``None`` if it isn't one.

    Fails loud (returns None -> caller refuses) rather than silently coercing a
    non-positive/garbage rank to something valid.
    """
    try:
        coerced = int(value)
    except (TypeError, ValueError):
        return None
    return coerced if coerced > 0 else None


def _reviewer_has_table_access(reviewer_account: Any, req: Any) -> bool:
    """The #2631 review-pool rule: staff, or a GM with table access.

    A GM may review a request iff the requesting character has an ACTIVE
    membership at one of that GM's tables. Shopping among known GMs is fine;
    a GM the player has never sat with must not see their sheet.

    Delegates to ``world.gm.services.account_is_table_gm_for_sheet``, shared
    with prepared-text authoring (#4101) — do not reimplement this check here.
    """
    if reviewer_account is None or reviewer_account.is_staff:
        return True

    from world.gm.services import account_is_table_gm_for_sheet  # noqa: PLC0415

    return account_is_table_gm_for_sheet(reviewer_account, req.character_sheet)


@dataclass
class GMAwardDistinctionAction(Action):
    """JUNIOR-tier GM action: add or remove a distinction via the request framework (#2628).

    Creates an auto-approved ``SheetUpdateRequest`` and immediately processes it.
    XP is charged on the sign-based model: beneficial distinctions cost XP to
    add (free to remove); detrimental distinctions are free to add (cost XP to
    remove). This ensures XP consistency — the same cost whether the player
    requested it or the GM set it directly.

    Wraps ``create_sheet_update_request`` + ``approve_sheet_update_request``.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="gm_award_distinction"``,
    ``target_name=<str>``, ``distinction_slug=<str>``,
    optional ``action="remove"`` (default is add),
    optional ``rank=<int>`` (for add).

    Gated on ``MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`` (staff bypass
    preserved).
    """

    key: str = "gm_award_distinction"
    name: str = "Award Distinction"
    icon: str = "medal"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.distinctions.exceptions import (  # noqa: PLC0415
            DistinctionExclusionError,
            SheetUpdateRequestError,
        )
        from world.distinctions.models import CharacterDistinction, Distinction  # noqa: PLC0415
        from world.distinctions.services import (  # noqa: PLC0415
            approve_sheet_update_request,
            create_sheet_update_request,
        )
        from world.distinctions.types import (  # noqa: PLC0415
            DistinctionOrigin,
            SheetUpdateRequestType,
        )
        from world.scenes.name_search import gm_tool_lookup  # noqa: PLC0415

        target_name = (kwargs.get("target_name") or "").strip()
        distinction_slug = (kwargs.get("distinction_slug") or "").strip()
        action_str = (kwargs.get("action") or "add").strip().lower()

        if not target_name or not distinction_slug:
            return ActionResult(success=False, message=_usage_message(action_str))

        # Quiet: the loud search had told the actor "Could not find" as a bare untyped
        # line and the action then said nothing (#3657 tranche 15; mirrors GrantItemAction).
        with gm_tool_lookup():
            matches = actor.search(target_name, global_search=True, quiet=True)
        if not matches:
            return ActionResult(success=False, message=f"Could not find '{target_name}'.")
        if len(matches) > 1:
            return ActionResult(
                success=False,
                message=f"More than one match for '{target_name}'; be more specific.",
            )
        target = matches[0]

        sheet = target.character_sheet
        if sheet is None:
            return ActionResult(success=False, message="That is not a character.")

        distinction = Distinction.objects.filter(
            slug__iexact=distinction_slug, is_active=True
        ).first()
        if distinction is None:
            return ActionResult(
                success=False,
                message=f"No active distinction found with slug '{distinction_slug}'.",
            )

        gm_account = actor.account

        if action_str == _REMOVE_ACTION:
            return self._execute_remove(
                sheet=sheet,
                target=target,
                distinction=distinction,
                gm_account=gm_account,
                actor_key=actor.key,
                _create_req=create_sheet_update_request,
                _approve_req=approve_sheet_update_request,
                _distinction_origin_cls=DistinctionOrigin,
                _request_type_cls=SheetUpdateRequestType,
                _character_distinction_cls=CharacterDistinction,
                _exclusion_error_cls=DistinctionExclusionError,
                _request_error_cls=SheetUpdateRequestError,
            )

        # ADD (default)
        rank_refusal = _validate_rank(kwargs.get("rank"), distinction)
        if rank_refusal is not None:
            return rank_refusal

        return self._execute_add(
            sheet=sheet,
            target=target,
            distinction=distinction,
            gm_account=gm_account,
            actor_key=actor.key,
            _create_req=create_sheet_update_request,
            _approve_req=approve_sheet_update_request,
            _distinction_origin_cls=DistinctionOrigin,
            _request_type_cls=SheetUpdateRequestType,
            _character_distinction_cls=CharacterDistinction,
            _exclusion_error_cls=DistinctionExclusionError,
            _request_error_cls=SheetUpdateRequestError,
        )

    def _execute_remove(
        self,
        *,
        sheet: Any,
        target: Any,
        distinction: Any,
        gm_account: Any,
        actor_key: str,
        _create_req: Any,
        _approve_req: Any,
        _distinction_origin_cls: Any,
        _request_type_cls: Any,
        _character_distinction_cls: Any,
        _exclusion_error_cls: Any,
        _request_error_cls: Any,
    ) -> ActionResult:
        """Execute the GM-direct distinction removal path.

        Args:
            sheet: The target character's ``CharacterSheet``.
            target: The target ``ObjectDB``.
            distinction: The ``Distinction`` to remove.
            gm_account: The GM's ``AccountDB``.
            actor_key: The GM character's key (for the justification string).
            _create_req: Injected ``create_sheet_update_request`` callable.
            _approve_req: Injected ``approve_sheet_update_request`` callable.
            _distinction_origin_cls: ``DistinctionOrigin`` enum.
            _request_type_cls: ``SheetUpdateRequestType`` enum.
            _character_distinction_cls: ``CharacterDistinction`` model class.
            _exclusion_error_cls: ``DistinctionExclusionError`` exception class.
            _request_error_cls: ``SheetUpdateRequestError`` exception class.

        Returns:
            ``ActionResult`` indicating success or failure.
        """
        char_distinction = _character_distinction_cls.objects.filter(
            character=sheet, distinction=distinction
        ).first()
        if char_distinction is None:
            return ActionResult(
                success=False,
                message=f"{target.key} does not have {distinction.name}.",
            )
        try:
            req = _create_req(
                sheet,
                _request_type_cls.DISTINCTION_REMOVE,
                justification=f"GM-direct removal by {actor_key}.",
                target_character_distinction=char_distinction,
                submitted_by=gm_account,
                origin=_distinction_origin_cls.GM_AWARD,
            )
            _approve_req(req, gm_account)
        except _request_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)
        except _exclusion_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"Removed {distinction.name} from {target.key}.",
        )

    def _execute_add(
        self,
        *,
        sheet: Any,
        target: Any,
        distinction: Any,
        gm_account: Any,
        actor_key: str,
        _create_req: Any,
        _approve_req: Any,
        _distinction_origin_cls: Any,
        _request_type_cls: Any,
        _character_distinction_cls: Any,
        _exclusion_error_cls: Any,
        _request_error_cls: Any,
    ) -> ActionResult:
        """Execute the GM-direct distinction award (add) path.

        Args:
            sheet: The target character's ``CharacterSheet``.
            target: The target ``ObjectDB``.
            distinction: The ``Distinction`` to award.
            gm_account: The GM's ``AccountDB``.
            actor_key: The GM character's key (for the justification string).
            _create_req: Injected ``create_sheet_update_request`` callable.
            _approve_req: Injected ``approve_sheet_update_request`` callable.
            _distinction_origin_cls: ``DistinctionOrigin`` enum.
            _request_type_cls: ``SheetUpdateRequestType`` enum.
            _character_distinction_cls: ``CharacterDistinction`` model class.
            _exclusion_error_cls: ``DistinctionExclusionError`` exception class.
            _request_error_cls: ``SheetUpdateRequestError`` exception class.

        Returns:
            ``ActionResult`` indicating success or failure.
        """
        # At the ceiling the grant is a no-op, but the request would still charge
        # the character XP and report an award (#3657 tranche 15): refuse first.
        held = _character_distinction_cls.objects.filter(
            character=sheet, distinction=distinction
        ).first()
        if held is not None and held.rank >= distinction.max_rank:
            return ActionResult(
                success=False,
                message=(
                    f"{target.key} already holds {distinction.name} at its highest rank "
                    f"({distinction.max_rank})."
                ),
            )
        try:
            req = _create_req(
                sheet,
                _request_type_cls.DISTINCTION_ADD,
                justification=f"GM-direct grant by {actor_key}.",
                target_distinction=distinction,
                submitted_by=gm_account,
                origin=_distinction_origin_cls.GM_AWARD,
            )
            _approve_req(req, gm_account)
        except _request_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)
        except _exclusion_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)

        cd = _character_distinction_cls.objects.filter(
            character=sheet, distinction=distinction
        ).first()
        actual_rank = cd.rank if cd else 1
        return ActionResult(
            success=True,
            message=f"Awarded '{distinction.name}' (rank {actual_rank}) to {target.key}.",
        )


@dataclass
class SubmitSheetUpdateRequestAction(Action):
    """Player action: submit a request to add or remove a distinction.

    Creates a PENDING ``SheetUpdateRequest``. The XP cost is computed and
    stamped at submission time. The player sees the cost in the result message.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="submit_sheet_update"``,
    ``request_type=<"distinction_add"|"distinction_remove">``,
    ``distinction_slug=<str>`` (for add) or
    ``character_distinction_id=<int>`` (for remove),
    optional ``rank=<int>`` (for add),
    ``justification=<str>``.
    """

    key: str = "submit_sheet_update"
    name: str = "Submit Sheet Update Request"
    icon: str = "scroll"
    category: str = "distinctions"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.distinctions.exceptions import (  # noqa: PLC0415
            DistinctionExclusionError,
            SheetUpdateRequestError,
        )
        from world.distinctions.models import CharacterDistinction, Distinction  # noqa: PLC0415
        from world.distinctions.services import create_sheet_update_request  # noqa: PLC0415
        from world.distinctions.types import (  # noqa: PLC0415
            DistinctionOrigin,
            SheetUpdateRequestType,
        )

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message="You have no character sheet.")

        request_type_str = (kwargs.get("request_type") or "").strip().lower()
        justification = (kwargs.get("justification") or "").strip()

        if not request_type_str or not justification:
            return ActionResult(
                success=False,
                message=(
                    "Usage: submit_sheet_update "
                    "request_type=<distinction_add|distinction_remove>,justification=<text>"
                ),
            )

        type_map = {
            "distinction_add": SheetUpdateRequestType.DISTINCTION_ADD,
            "distinction_remove": SheetUpdateRequestType.DISTINCTION_REMOVE,
        }
        request_type = type_map.get(request_type_str)
        if request_type is None:
            return ActionResult(
                success=False,
                message="request_type must be 'distinction_add' or 'distinction_remove'.",
            )

        account = actor.account

        if request_type == SheetUpdateRequestType.DISTINCTION_ADD:
            req = self._submit_add_request(
                sheet=sheet,
                kwargs=kwargs,
                justification=justification,
                account=account,
                _distinction_cls=Distinction,
                _create_req=create_sheet_update_request,
                _distinction_origin_cls=DistinctionOrigin,
                _exclusion_error_cls=DistinctionExclusionError,
                _request_error_cls=SheetUpdateRequestError,
            )
        else:
            req = self._submit_remove_request(
                sheet=sheet,
                kwargs=kwargs,
                justification=justification,
                account=account,
                _character_distinction_cls=CharacterDistinction,
                _create_req=create_sheet_update_request,
                _distinction_origin_cls=DistinctionOrigin,
                _request_error_cls=SheetUpdateRequestError,
            )

        if isinstance(req, ActionResult):
            return req

        return ActionResult(
            success=True,
            message=(
                f"Request #{req.pk} submitted ({req.get_request_type_display()}). "
                f"XP cost: {req.xp_cost}."
            ),
        )

    def _submit_add_request(
        self,
        *,
        sheet: Any,
        kwargs: dict,
        justification: str,
        account: Any,
        _distinction_cls: Any,
        _create_req: Any,
        _distinction_origin_cls: Any,
        _exclusion_error_cls: Any,
        _request_error_cls: Any,
    ) -> SheetUpdateRequest | ActionResult:
        """Validate and submit an add-distinction sheet update request.

        Args:
            sheet: The submitting character's ``CharacterSheet``.
            kwargs: The raw action kwargs (read for ``distinction_slug``).
            justification: The player-provided justification text.
            account: The submitting player's ``AccountDB``.
            _distinction_cls: ``Distinction`` model class.
            _create_req: ``create_sheet_update_request`` callable.
            _distinction_origin_cls: ``DistinctionOrigin`` enum.
            _exclusion_error_cls: ``DistinctionExclusionError`` exception class.
            _request_error_cls: ``SheetUpdateRequestError`` exception class.

        Returns:
            The created ``SheetUpdateRequest`` on success, or an ``ActionResult``
            (failure) if validation or creation fails.
        """
        from world.distinctions.types import SheetUpdateRequestType  # noqa: PLC0415

        distinction_slug = (kwargs.get("distinction_slug") or "").strip()
        if not distinction_slug:
            return ActionResult(success=False, message="distinction_slug required for add.")
        distinction = _distinction_cls.objects.filter(
            slug__iexact=distinction_slug, is_active=True
        ).first()
        if distinction is None:
            return ActionResult(
                success=False,
                message=f"No active distinction found with slug '{distinction_slug}'.",
            )
        try:
            return _create_req(
                sheet,
                SheetUpdateRequestType.DISTINCTION_ADD,
                justification=justification,
                target_distinction=distinction,
                submitted_by=account,
                origin=_distinction_origin_cls.UNLOCK_PURCHASE,
            )
        except _exclusion_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)
        except _request_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)

    def _submit_remove_request(
        self,
        *,
        sheet: Any,
        kwargs: dict,
        justification: str,
        account: Any,
        _character_distinction_cls: Any,
        _create_req: Any,
        _distinction_origin_cls: Any,
        _request_error_cls: Any,
    ) -> SheetUpdateRequest | ActionResult:
        """Validate and submit a remove-distinction sheet update request.

        Args:
            sheet: The submitting character's ``CharacterSheet``.
            kwargs: The raw action kwargs (read for ``character_distinction_id``).
            justification: The player-provided justification text.
            account: The submitting player's ``AccountDB``.
            _character_distinction_cls: ``CharacterDistinction`` model class.
            _create_req: ``create_sheet_update_request`` callable.
            _distinction_origin_cls: ``DistinctionOrigin`` enum.
            _request_error_cls: ``SheetUpdateRequestError`` exception class.

        Returns:
            The created ``SheetUpdateRequest`` on success, or an ``ActionResult``
            (failure) if validation or creation fails.
        """
        from world.distinctions.types import SheetUpdateRequestType  # noqa: PLC0415

        cd_id = kwargs.get("character_distinction_id")
        if cd_id is None:
            return ActionResult(
                success=False,
                message="character_distinction_id required for remove.",
            )
        try:
            cd_id_int = int(cd_id)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="character_distinction_id must be a number.")
        char_distinction = _character_distinction_cls.objects.filter(
            pk=cd_id_int, character=sheet
        ).first()
        if char_distinction is None:
            return ActionResult(
                success=False,
                message=f"CharacterDistinction #{cd_id_int} not found for your character.",
            )
        try:
            return _create_req(
                sheet,
                SheetUpdateRequestType.DISTINCTION_REMOVE,
                justification=justification,
                target_character_distinction=char_distinction,
                submitted_by=account,
                origin=_distinction_origin_cls.UNLOCK_PURCHASE,
            )
        except _request_error_cls as exc:
            return ActionResult(success=False, message=exc.user_message)


@dataclass
class ReviewSheetUpdateRequestAction(Action):
    """GM action: approve or deny a pending SheetUpdateRequest.

    On approval: XP is auto-debited and the change fires immediately
    (atomic). On denial: request closes, no change.

    Gated on ``MinimumGMLevelPrerequisite(GMLevel.JUNIOR)``.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="review_sheet_update"``,
    ``request_id=<int>``, ``decision=<"approve"|"deny">``.
    """

    key: str = "review_sheet_update"
    name: str = "Review Sheet Update Request"
    icon: str = "check"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.distinctions.exceptions import SheetUpdateRequestError  # noqa: PLC0415
        from world.distinctions.models import SheetUpdateRequest  # noqa: PLC0415
        from world.distinctions.services import (  # noqa: PLC0415
            approve_sheet_update_request,
            deny_sheet_update_request,
        )
        from world.distinctions.types import SheetUpdateRequestStatus  # noqa: PLC0415

        request_id = kwargs.get("request_id")
        decision = (kwargs.get("decision") or "").strip().lower()

        if request_id is None or not decision:
            return ActionResult(
                success=False,
                message="Usage: review_sheet_update request_id=<int>,decision=<approve|deny>",
            )

        try:
            request_id_int = int(request_id)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="request_id must be a number.")

        if decision not in ("approve", "deny"):
            return ActionResult(success=False, message="decision must be 'approve' or 'deny'.")

        req = SheetUpdateRequest.objects.filter(pk=request_id_int).first()
        if req is None:
            return ActionResult(success=False, message=f"Request #{request_id_int} not found.")

        if not _reviewer_has_table_access(actor.account, req):
            return ActionResult(
                success=False,
                message="You may only review requests from characters at your own tables.",
            )

        if req.status != SheetUpdateRequestStatus.PENDING:
            return ActionResult(
                success=False,
                message=f"Request #{request_id_int} has already been processed.",
            )

        gm_account = actor.account

        if decision == "approve":  # noqa: STRING_LITERAL
            try:
                approve_sheet_update_request(req, gm_account)
            except SheetUpdateRequestError as exc:
                return ActionResult(success=False, message=exc.user_message)
            return ActionResult(
                success=True,
                message=f"Approved request #{request_id_int}. Change applied.",
            )
        try:
            deny_sheet_update_request(req, gm_account)
        except SheetUpdateRequestError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Denied request #{request_id_int}.",
        )
