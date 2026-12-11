"""Telnet face of SetTheStageAction (#1498).

Thin command: a STARTING-tier-or-higher GM (or staff) caller instantiates a
``PositionBlueprint`` into their current room. Delegates to
``SetTheStageAction`` via ``action.run()`` -- the same seam the web
quick-action (``_set_the_stage_actions``) reaches. The command lock is
``cmd:all()`` -- real authorization lives entirely in the Action's
``MinimumGMLevelPrerequisite`` (#2117).
"""

from __future__ import annotations

from typing import Any

from actions.definitions.positioning import SetTheStageAction
from commands.command import ArxCommand
from commands.exceptions import CommandError
from world.areas.positioning.models import Position, PositionBlueprint

_REPLACE_TOKEN = "replace"  # noqa: S105
_LIST_SUBVERB = "list"


class CmdSetStage(ArxCommand):
    """Set the stage in your current room -- apply a position blueprint.

    Requires STARTING-tier GM trust or higher (or staff). You must be
    standing in the room to stage.

    Usage:
      stage positions                       -- show this room's positions
      stage positions list                  -- list all position blueprints
      stage positions <name|id>             -- instantiate <name|id> into this room
      stage positions <name|id> replace     -- replace existing positions

    The words "list" and "replace" are reserved: a blueprint literally named
    "list" must be invoked by id, and "replace" cannot be used as a blueprint
    name invoked by name.
    """

    key = "stage positions"
    aliases: list[str] = []
    locks = "cmd:all()"
    help_category = "Building"
    action = SetTheStageAction()

    def resolve_action_args(self) -> dict[str, Any]:
        """Parse ``<name|id> [replace]`` into SetTheStageAction kwargs."""
        raw = (self.args or "").strip()
        if not raw:
            msg = "Set the stage with which blueprint? (stage positions list to see them.)"
            raise CommandError(msg)

        parts = raw.split()
        replace = parts[-1].lower() == _REPLACE_TOKEN
        if replace:
            parts = parts[:-1]

        if not parts:
            msg = "Set the stage with which blueprint? (stage positions list to see them.)"
            raise CommandError(msg)

        blueprint = self.resolve_by_name_or_id(
            PositionBlueprint,
            " ".join(parts),
            not_found_msg="No such blueprint. (stage positions list to see them.)",
        )
        return {"blueprint_id": blueprint.pk, "replace": replace}

    def func(self) -> None:
        """Route bare/list to read-only hubs; otherwise run the action."""
        raw = (self.args or "").strip().lower()
        if not raw or raw == _LIST_SUBVERB:
            self._render_hub(show_all=(raw == _LIST_SUBVERB))
            return
        super().func()

    def _render_hub(self, *, show_all: bool) -> None:
        """Show the caller's current room positions, and optionally all blueprints."""
        room = self.caller.location
        if room is None:
            self.msg("You are nowhere to stage.")
            return

        if not show_all:
            positions = Position.objects.filter(room=room).order_by("name")
            if positions:
                lines = ["Positions here:"]
                lines += [f"  {p.name}" for p in positions]
            else:
                lines = ["No positions are set in this room yet."]
            self.msg("\n".join(lines))

            profile = room.room_profile_or_none
            default = profile.default_blueprint if profile is not None else None
            if default is not None:
                self.msg(f"Default blueprint here: {default.name} (pk {default.pk})")
            return

        blueprints = PositionBlueprint.objects.all().order_by("name")
        if blueprints:
            lines = ["Position blueprints:"]
            lines += [f"  {bp.pk}: {bp.name}" for bp in blueprints]
        else:
            lines = ["No position blueprints are defined."]
        self.msg("\n".join(lines))
