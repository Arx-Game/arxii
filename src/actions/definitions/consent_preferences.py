"""Consent preference management actions (#1487)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


_MSG_NO_IDENTITY = "You have no character identity to manage consent for."
_MSG_NOT_YOUR_TENURE = "You can only manage consent for your own characters."
_MSG_NO_CATEGORY = "No consent category named '{}'"
_MSG_OWNER_INACTIVE = "Your character is not currently active."
_MSG_ALLOWED_INACTIVE = "That character is not currently active."
_MSG_ADD_NOT_FOUND = "That character cannot be whitelisted."
_MSG_REMOVE_NOT_FOUND = "That character is not on the list."
_MSG_BLACKLIST_ADD_NOT_FOUND = "That character cannot be blacklisted."
_MSG_BLACKLIST_REMOVE_NOT_FOUND = "That character is not on the blacklist."

_MODE_DEFAULT = "default"
# The field prefix of a whitelist row (a blacklist row's is "blocked").
_ALLOWED_SIDE = "allowed"

# Player-facing tokens for the internal ConsentMode values (accepted on input and shown
# on output). EVERYONE is the default and shown verbatim.
_MODE_DISPLAY: dict[str, str] = {
    "allowlist": "whitelist",
    "all_but_blacklist": "all-but-blacklist",
    "friends_whitelist": "friends",
}


def _display_mode(mode: str | None) -> str | None:
    """Map internal consent-mode values to player-facing vocabulary."""
    if mode is None:
        return None
    return _MODE_DISPLAY.get(mode, mode)


def _listed_as(tenure: Any, face: Any) -> str:
    """The listed face as the list shows it (#5403): the roster label for a character's own
    face, else the face's name."""
    if face.pk == tenure.roster_entry.character_sheet.primary_persona.pk:
        return str(tenure)
    return face.name


def _resolve_owner_tenure(actor: ObjectDB, tenure_id: int | None):
    sheet = actor.character_sheet
    if sheet is None:
        return None, _MSG_NO_IDENTITY
    try:
        actor_player = actor.account.player_data
    except (AttributeError, ObjectDoesNotExist):
        return None, _MSG_NO_IDENTITY
    from world.roster.models import RosterTenure  # noqa: PLC0415

    try:
        tenure = RosterTenure.objects.select_related("player_data").get(pk=tenure_id)
    except RosterTenure.DoesNotExist:
        return None, _MSG_NOT_YOUR_TENURE
    if tenure.player_data_id != actor_player.pk:
        return None, _MSG_NOT_YOUR_TENURE
    return tenure, ""


def _resolve_category(key: str | None):
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415

    if key is None:
        return None, _MSG_NO_CATEGORY.format(key)
    try:
        return SocialConsentCategory.objects.get_by_natural_key(key), ""
    except SocialConsentCategory.DoesNotExist:
        return None, _MSG_NO_CATEGORY.format(key)


def _resolve_owner_and_category(actor: ObjectDB, kwargs: dict[str, Any]):
    """The owner tenure and category of a list op, as ``(tenure, category, error)``."""
    tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
    if tenure is None:
        return None, None, ActionResult(success=False, message=err)
    if tenure.end_date is not None:
        return None, None, ActionResult(success=False, message=_MSG_OWNER_INACTIVE)
    category, err = _resolve_category(kwargs.get("category_key"))
    if category is None:
        return None, None, ActionResult(success=False, message=err)
    return tenure, category, None


def _named_face(kwargs: dict[str, Any]):
    """The face a list op names, as ``(tenure, face)``; ``(None, None)`` for nobody.

    ``persona_id`` is a face the actor was shown; the tenure is the run of the player behind
    it. ``allowed_tenure_id`` is a pick from the public roster and names that character's own
    face.
    """
    from world.roster.models import RosterTenure  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415
    from world.scenes.real_person import player_tenure_behind  # noqa: PLC0415

    if kwargs.get("persona_id") is not None:
        face = known_persona(kwargs["persona_id"])
        tenure = player_tenure_behind(face)
        return (tenure, face) if tenure is not None else (None, None)
    try:
        tenure = RosterTenure.objects.get(pk=kwargs.get("allowed_tenure_id"))
    except RosterTenure.DoesNotExist:
        return None, None
    return tenure, tenure.roster_entry.character_sheet.primary_persona


def _resolve_consent_targets(
    actor: ObjectDB,
    kwargs: dict[str, Any],
    *,
    require_allowed_active: bool,
    not_found_message: str,
):
    """Resolve the owner tenure, category, and listed face for a whitelist/blacklist add.

    Returns ``(targets, error)``: on success ``targets`` is
    ``(tenure, category, other_tenure, face)`` and ``error`` is ``None``; on failure
    ``targets`` is ``None`` and ``error`` is a failing ``ActionResult`` the caller returns
    verbatim.
    """
    tenure, category, error = _resolve_owner_and_category(actor, kwargs)
    if error is not None:
        return None, error
    other_tenure, face = _named_face(kwargs)
    if other_tenure is None:
        return None, ActionResult(success=False, message=not_found_message)
    if require_allowed_active and other_tenure.end_date is not None:
        return None, ActionResult(success=False, message=_MSG_ALLOWED_INACTIVE)
    return (tenure, category, other_tenure, face), None


def _remove_listed_face(
    actor: ObjectDB, kwargs: dict[str, Any], *, side: str, not_found_message: str
) -> ActionResult:
    """Take a face off one of the actor's own consent lists (#5403).

    The row is picked from the list itself, by ``entry_id`` or by the face or tenure named, so
    a face that is gone or no longer worn can still be removed. ``side`` is the row's field
    prefix (``allowed`` or ``blocked``).
    """
    list_name = "whitelist" if side == _ALLOWED_SIDE else "blacklist"
    rows_attr = f"cached_consent_{list_name}"
    tenure, category, error = _resolve_owner_and_category(actor, kwargs)
    if error is not None:
        return error
    rows = [row for row in getattr(tenure, rows_attr) if row.category_id == category.pk]
    if kwargs.get("entry_id") is not None:
        rows = [row for row in rows if row.pk == kwargs["entry_id"]]
    elif kwargs.get("persona_id") is not None:
        rows = [row for row in rows if getattr(row, f"{side}_persona_id") == kwargs["persona_id"]]
    else:
        other_tenure, face = _named_face(kwargs)
        rows = [
            row
            for row in rows
            if other_tenure is not None
            and getattr(row, f"{side}_tenure_id") == other_tenure.pk
            and getattr(row, f"{side}_persona_id") == face.pk
        ]
    if not rows:
        return ActionResult(success=False, message=not_found_message)
    name = rows[0].shown_as(str(getattr(rows[0], f"{side}_tenure")))
    for row in rows:
        row.delete()
    return ActionResult(success=True, message=f"{name} removed from {category.name} {list_name}.")


@dataclass
class SetSocialConsentPreferenceAction(Action):
    """Toggle the master social-consent opt-out switch for a tenure."""

    key: str = "set_social_consent_preference"
    name: str = "Set Social Consent Preference"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import set_social_consent_preference  # noqa: PLC0415

        tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
        if tenure is None:
            return ActionResult(success=False, message=err)
        allow = kwargs.get("allow_social_actions")
        if not isinstance(allow, bool):
            return ActionResult(
                success=False,
                message="allow_social_actions must be a boolean.",
            )
        set_social_consent_preference(tenure, allow)
        state = "allowed" if allow else "blocked"
        return ActionResult(success=True, message=f"Social actions are now {state}.")


@dataclass
class SetSocialConsentCategoryRuleAction(Action):
    """Set or clear a per-category consent mode."""

    key: str = "set_social_consent_category_rule"
    name: str = "Set Consent Category Rule"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            remove_social_consent_category_rule,
            set_social_consent_category_rule,
        )

        tenure, err = _resolve_owner_tenure(actor, kwargs.get("tenure_id"))
        if tenure is None:
            return ActionResult(success=False, message=err)
        category, err = _resolve_category(kwargs.get("category_key"))
        if category is None:
            return ActionResult(success=False, message=err)
        mode = kwargs.get("mode")
        try:
            preference = tenure.social_consent_preference
        except ObjectDoesNotExist:
            from world.consent.services import set_social_consent_preference  # noqa: PLC0415

            preference = set_social_consent_preference(tenure, True)
        if mode == _MODE_DEFAULT or mode is None:
            remove_social_consent_category_rule(preference, category)
            return ActionResult(
                success=True,
                message=f"{category.name} reverted to default (everyone).",
            )
        try:
            set_social_consent_category_rule(preference, category, mode)
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(
            success=True,
            message=f"{category.name} set to {_display_mode(mode)}.",
        )


@dataclass
class AddSocialConsentWhitelistAction(Action):
    """Allow a character to target the owner in a restricted category."""

    key: str = "add_social_consent_whitelist"
    name: str = "Add Consent Whitelist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            add_social_consent_whitelist,
            set_social_consent_preference,
        )

        targets, error = _resolve_consent_targets(
            actor,
            kwargs,
            require_allowed_active=True,
            not_found_message=_MSG_ADD_NOT_FOUND,
        )
        if error is not None:
            return error
        tenure, category, allowed_tenure, face = targets
        preference = tenure.social_consent_preference_or_none
        if preference is None:
            set_social_consent_preference(tenure, True)
        add_social_consent_whitelist(tenure, allowed_tenure, category, face=face)
        return ActionResult(
            success=True,
            message=(
                f"{_listed_as(allowed_tenure, face)} may target you with {category.name} actions."
            ),
        )


@dataclass
class RemoveSocialConsentWhitelistAction(Action):
    """Remove a character from a category whitelist."""

    key: str = "remove_social_consent_whitelist"
    name: str = "Remove Consent Whitelist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _remove_listed_face(
            actor, kwargs, side="allowed", not_found_message=_MSG_REMOVE_NOT_FOUND
        )


@dataclass
class AddSocialConsentBlacklistAction(Action):
    """Bar a character from antagonizing the owner in a category (#1698)."""

    key: str = "add_social_consent_blacklist"
    name: str = "Add Consent Blacklist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.consent.services import (  # noqa: PLC0415
            add_social_consent_blacklist,
            set_social_consent_preference,
        )

        targets, error = _resolve_consent_targets(
            actor,
            kwargs,
            require_allowed_active=False,
            not_found_message=_MSG_BLACKLIST_ADD_NOT_FOUND,
        )
        if error is not None:
            return error
        tenure, category, blocked_tenure, face = targets
        preference = tenure.social_consent_preference_or_none
        if preference is None:
            set_social_consent_preference(tenure, True)
        add_social_consent_blacklist(tenure, blocked_tenure, category, face=face)
        return ActionResult(
            success=True,
            message=(
                f"{_listed_as(blocked_tenure, face)} may no longer target you with "
                f"{category.name} actions."
            ),
        )


@dataclass
class RemoveSocialConsentBlacklistAction(Action):
    """Remove a character from a category antagonism blacklist (#1698)."""

    key: str = "remove_social_consent_blacklist"
    name: str = "Remove Consent Blacklist Entry"
    icon: str = "shield"
    category: str = "consent"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return _remove_listed_face(
            actor, kwargs, side="blocked", not_found_message=_MSG_BLACKLIST_REMOVE_NOT_FOUND
        )
