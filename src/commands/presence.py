"""Telnet presence-privacy commands (#1463): ``afk`` and ``offline``/``online``.

Two per-character self-presence toggles that pair with the ``who``/``where`` surfaces, each a
thin command over an action in ``actions/definitions/presence.py``:

- **afk** — a transient "away from keyboard" marker (lives on the puppet's ndb; cleared on
  toggle or reload). While set, you show as ``away`` on ``who`` regardless of real idle.
- **offline** / **online** — quiet/hidden mode (persistent
  ``TenureDisplaySettings.appear_offline``).
  While hidden you drop off ``where``/``who`` and become unpageable — EXCEPT to people on your
  allowlist, who still see and reach you. Mail, missions, and channels keep working, and people
  in your own room always see you. Persists across logins.

These are thin OOC toggles (Django patterns, no flows — see roster/CLAUDE.md); the web frontend
will offer the same hide switch off the player's own visibility settings as a follow-up.
"""

from __future__ import annotations

from typing import ClassVar

from actions.definitions.presence import (
    AppearOnlineAction,
    ToggleAfkAction,
    ToggleAppearOfflineAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdAfk(ArxCommand):
    """Mark yourself away, or back again.

    While away you show as ``away`` on ``who`` no matter how recently you typed. The marker is
    transient: it clears when you toggle it off or the server reloads.
    """

    key = "afk"
    aliases: ClassVar[list[str]] = ["/afk"]
    locks = "cmd:all()"
    help_category = "General"
    action = ToggleAfkAction()
    forms = (Form("", ToggleAfkAction),)


class CmdHide(ArxCommand):
    """Appear offline, or come back online.

    While hidden you drop off ``where`` and ``who`` and others can't page you: they get the same
    response as if you were offline. The exception is your allowlist: friends on it still see you
    and can page you, and you can page them. Mail, missions, and chat channels all keep working,
    and people in your own room always see you; this is just for some peace and quiet at a
    distance. Your choice persists across logins.

    ``offline`` toggles hidden mode on or off; ``online`` comes back online.
    """

    key = "offline"
    locks = "cmd:all()"
    help_category = "General"
    action = ToggleAppearOfflineAction()
    forms = (Form("", ToggleAppearOfflineAction),)


class CmdUnhide(ArxCommand):
    """Come back online after appearing offline. See ``offline``."""

    key = "online"
    locks = "cmd:all()"
    help_category = "General"
    action = AppearOnlineAction()
    forms = (Form("", AppearOnlineAction),)
