"""Reading action kwargs that arrive in more than one shape.

Telnet passes strings and the web dispatcher may pass JSON booleans and numbers, so a
yes/no kwarg or an id is read the same way by every action that takes one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

# The spellings of "yes" a typed or web caller may send.
TRUTHY_KWARG_VALUES = frozenset({"yes", "y", "true", "1"})


def truthy_kwarg(value: Any) -> bool:
    """Whether a yes/no kwarg says yes: a bool as it is, else one of the yes spellings."""
    if isinstance(value, bool):
        return value
    return value is not None and str(value).strip().lower() in TRUTHY_KWARG_VALUES


def id_kwarg(value: Any) -> int | None:
    """A kwarg as an id: an int, or digits typed on telnet; anything else is no id."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def wire_item_id(raw_id: object) -> int | None:
    """The item number a web client sent: a bare id, or the typed menu's items wire
    (``{"kind": "items", "target_id": 12}``)."""
    from actions.target_menu_types import MenuTargetKind  # noqa: PLC0415

    if isinstance(raw_id, dict):
        if raw_id.get("kind") != MenuTargetKind.ITEMS.value:
            return None
        return id_kwarg(raw_id.get("target_id"))
    return id_kwarg(raw_id)


def acting_account(
    actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character, or None for an account call
    kwargs: dict[str, Any],
) -> AccountDB | None:
    """The account an account-authorized act is done under (#5350).

    The actor's own account outranks a supplied one: the ``account`` kwarg exists for the
    account-scoped web views and tests that run an action with no character, never for a client
    to assert whose account it is (``SERVER_SUPPLIED_KWARGS``).
    """
    if actor is not None:
        return actor.account
    return kwargs.get("account")
