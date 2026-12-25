"""Distinction-specific actions: GM award + sheet-update requests (#2037, #2628)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.errors import TARGET_INVALID_MESSAGE, TARGET_MISSING_MESSAGE
from actions.inputs.kinds import Flag, InputKind, Number, Record, Target
from actions.inputs.shapes import NamedRow, RealPerson
from actions.prerequisites import MinimumGMLevelPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, PersonInput, TargetType
from world.distinctions.models import Distinction
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from world.distinctions.models import SheetUpdateRequest


def _active_distinctions(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting GM
    return Distinction.objects.filter(is_active=True)


@dataclass(frozen=True)
class DistinctionBySlug(NamedRow):
    """An active distinction, by its slug or its name (any case, else the start of one) or its
    number. The web sends its number under ``<name>_id``."""

    def _names(self, row: Any) -> list[str]:
        return [row.slug, row.name]


def _validate_rank(rank: int | None, distinction: Any) -> ActionResult | None:
    """A refusal for an explicit rank above the distinction's ceiling, or None.

    An absent rank is fine: the add path treats it as "first rank / rank up by one". A rank
    above the maximum is rejected outright rather than clamped. Validation only:
    ``_execute_add`` routes through the sheet-update request framework, which takes no rank,
    so an accepted value is not applied here.
    """
    if rank is not None and rank > distinction.max_rank:
        return ActionResult(
            success=False,
            message=f"{distinction.name} has a maximum rank of {distinction.max_rank}.",
        )
    return None


def _acting_account(actor: ObjectDB) -> Any:
    """The account the character acts for, also when it is not in the game (#5034).

    The web acts for a character that nobody has puppeted, whose ``account`` is empty; the
    account that holds the character is the one the GM rules ask about.
    """
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415

    return actor.account or resolve_account_or_none(actor)


def _reviewer_has_table_access(reviewer_account: Any, req: Any) -> bool:
    """The #2631 review-pool rule: staff, or a GM with table access.

    A GM may review a request iff the requesting character has an ACTIVE
    membership at one of that GM's tables. Shopping among known GMs is fine;
    a GM the player has never sat with must not see their sheet.

    Delegates to ``world.gm.services.account_is_table_gm_for_sheet``, shared
    with prepared-text authoring (#4101) — do not reimplement this check here.
    """
    if reviewer_account is None:
        return False
    if reviewer_account.is_staff:
        return True

    from world.gm.services import account_is_table_gm_for_sheet  # noqa: PLC0415

    return account_is_table_gm_for_sheet(reviewer_account, req.character_sheet)


def _review_refusal(reviewer_account: Any, req: Any) -> str | None:
    """Why this account may not judge this request, or None when it may.

    The table rule above, and never a GM's own character, as at a table's sign-off (#5034).
    """
    from world.gm.services import (  # noqa: PLC0415
        OWN_CHARACTER_REQUEST_MESSAGE,
        is_own_character_request,
    )

    if not _reviewer_has_table_access(reviewer_account, req):
        return "You may only review requests from characters at your own tables."
    if is_own_character_request(reviewer_account, req.character_sheet_id):
        return OWN_CHARACTER_REQUEST_MESSAGE
    return None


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
    REGISTRY ActionRef: ``registry_key="gm_award_distinction"`` with ``target`` (the
    character, found game-wide as a GM tool finds one) and ``distinction`` (an active
    distinction), found through ``inputs`` on both clients; ``remove`` takes the distinction
    off instead of adding it, and ``rank`` is checked against the distinction's ceiling.

    Gated on ``MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`` (staff bypass
    preserved), and never for a character the GM plays, staff apart (#5034).
    """

    key: str = "gm_award_distinction"
    name: str = "Award Distinction"
    icon: str = "medal"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(RealPerson(GMLevel.JUNIOR)),
        "distinction": Record(DistinctionBySlug(Distinction, _active_distinctions)),
        "remove": Flag(),
        "rank": Number(minimum=1, optional=True),
    }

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
        from world.distinctions.models import CharacterDistinction  # noqa: PLC0415
        from world.distinctions.services import (  # noqa: PLC0415
            approve_sheet_update_request,
            create_sheet_update_request,
        )
        from world.distinctions.types import (  # noqa: PLC0415
            DistinctionOrigin,
            SheetUpdateRequestType,
        )
        from world.gm.services import (  # noqa: PLC0415
            OWN_CHARACTER_REQUEST_MESSAGE,
            is_own_character_request,
        )

        person = kwargs.get("target")
        distinction = kwargs.get("distinction")
        if not isinstance(person, PersonInput) or distinction is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        target = person.character
        sheet = target.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)

        gm_account = _acting_account(actor)
        if gm_account is None:
            return ActionResult(success=False, message="No account is playing this character.")
        if is_own_character_request(gm_account, sheet.pk):
            return ActionResult(success=False, message=OWN_CHARACTER_REQUEST_MESSAGE)

        if kwargs.get("remove"):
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
            kwargs: The raw action kwargs: ``character_distinction_id`` (web), or
                ``distinction_slug`` (telnet), naming a distinction the character has.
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
        slug = (kwargs.get("distinction_slug") or "").strip()
        held = _character_distinction_cls.objects.filter(character=sheet)
        if cd_id is not None:
            try:
                cd_id_int = int(cd_id)
            except (TypeError, ValueError):
                return ActionResult(
                    success=False, message="character_distinction_id must be a number."
                )
            char_distinction = held.filter(pk=cd_id_int).first()
            missing = f"CharacterDistinction #{cd_id_int} not found for your character."
        elif slug:
            char_distinction = held.filter(distinction__slug__iexact=slug).first()
            missing = (
                f"You have no distinction with the slug '{slug}'. "
                "You can ask to remove one that you have."
            )
        else:
            return ActionResult(
                success=False,
                message="character_distinction_id required for remove.",
            )
        if char_distinction is None:
            return ActionResult(success=False, message=missing)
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

        gm_account = _acting_account(actor)
        refusal = _review_refusal(gm_account, req)
        if refusal is not None:
            return ActionResult(success=False, message=refusal)

        if req.status != SheetUpdateRequestStatus.PENDING:
            return ActionResult(
                success=False,
                message=f"Request #{request_id_int} has already been processed.",
            )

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
