"""The ``time`` and ``weather`` readout and the weather echo's squelch (#1522, #2845, #5350).

``TimeAction`` is the IC clock, the server clock, the moon at night and the weather where the
actor stands. The squelch pair flips the account's weather echo (the periodic push), which the
account's own tab still lists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar
from zoneinfo import ZoneInfo

from actions.base import Action
from actions.errors import NOT_ABLE_MESSAGE, NOT_IN_ROOM_MESSAGE
from actions.kwarg_parsing import acting_account
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

# Player-facing server-clock timezone (#2845): the game's scheduling anchor is US-Eastern
# (the weekly rollover anchors EST), so the `time` command reports it there. Display-only —
# Django's TIME_ZONE stays UTC; %Z renders EST/EDT correctly across daylight saving.
SERVER_DISPLAY_TIMEZONE = ZoneInfo("America/New_York")


def time_line(conditions: Any) -> str:
    """One line for the IC clock (time/phase/season), or a not-running notice."""
    if conditions.ic_time is None:
        return "|xThe world's clock isn't running yet.|n"
    descriptor = conditions.phase.label if conditions.phase is not None else "an hour"
    if conditions.season is not None:
        descriptor = f"{descriptor} in {conditions.season.label}"
    from world.game_clock.services import format_ic_date_long  # noqa: PLC0415

    clock = conditions.ic_time.strftime("%H:%M")
    return f"|wIt is {descriptor} — {clock}, {format_ic_date_long(conditions.ic_time)}.|n"


def server_time_line() -> str:
    """One line for the real server clock, in the game's US-Eastern anchor zone."""
    from django.utils import timezone  # noqa: PLC0415

    now = timezone.now().astimezone(SERVER_DISPLAY_TIMEZONE)
    return f"|xServer time: {now.strftime('%H:%M %Z, %B %d')}.|n"


def moon_lines(conditions: Any) -> list[str]:
    """The moon phase, shown at night only (#2845 — matches the web widget)."""
    from world.game_clock.constants import TimePhase  # noqa: PLC0415

    if conditions.phase != TimePhase.NIGHT or conditions.moon_phase is None:
        return []
    return [f"|wThe moon:|n {conditions.moon_phase.label}"]


def weather_lines(conditions: Any) -> list[str]:
    """The room's effective weather and its emit line, or an unremarkable notice."""
    if conditions.weather_type is None:
        return ["|xThe weather here is unremarkable.|n"]
    lines = [f"|wWeather here:|n {conditions.weather_type.name}"]
    if conditions.emit_text:
        lines.append(f"  |x{conditions.emit_text}|n")
    return lines


@dataclass
class TimeAction(Action):
    """Check the IC time and the weather where you are."""

    key: str = "time"
    name: str = "Time and Weather"
    icon: str = "clock"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
        from world.narrative.services import is_category_muted  # noqa: PLC0415
        from world.weather.services import current_conditions  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        conditions = current_conditions(room)
        lines: list[str] = [
            time_line(conditions),
            server_time_line(),
            *moon_lines(conditions),
            *weather_lines(conditions),
        ]
        account = acting_account(actor, kwargs)
        if account is not None and is_category_muted(
            account=account, category=NarrativeCategory.WEATHER
        ):
            lines.append("|x(weather echoes squelched; `weather unsquelch` to resume)|n")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class SquelchWeatherAction(Action):
    """Stop the periodic weather echo; it stays readable in its tab."""

    key: str = "squelch_weather"
    name: str = "Squelch Weather"
    icon: str = "cloud-off"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    #: Whether the echo is muted once this action has run.
    muted: ClassVar[bool] = True
    done: ClassVar[str] = "Weather echoes squelched."

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
        from world.narrative.services import set_category_mute  # noqa: PLC0415

        account = acting_account(actor, kwargs)
        if account is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        set_category_mute(account=account, category=NarrativeCategory.WEATHER, muted=self.muted)
        return ActionResult(success=True, message=self.done)


@dataclass
class UnsquelchWeatherAction(SquelchWeatherAction):
    """Resume the periodic weather echo."""

    key: str = "unsquelch_weather"
    name: str = "Unsquelch Weather"
    icon: str = "cloud"

    muted: ClassVar[bool] = False
    done: ClassVar[str] = "Weather echoes restored."
