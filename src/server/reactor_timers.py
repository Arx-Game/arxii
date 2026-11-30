"""Evennia timers armed and cancelled on the reactor thread (#3771).

Django views run in Evennia's web thread pool, and the reactor's timer list is not thread
safe: a timer armed there does not wake the reactor, so it can fire late. Code that a web
request can reach imports ``delay`` and ``cancel`` from here instead of calling
``evennia.utils.delay`` and ``task.cancel()``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from evennia.utils import delay as evennia_delay
from twisted.internet import reactor
from twisted.python.threadable import isInIOThread

if TYPE_CHECKING:
    from evennia.scripts.taskhandler import TaskHandlerTask


def _must_hand_over() -> bool:
    """Whether a reactor is running and this is not its thread."""
    return reactor.running and not isInIOThread()


def delay(seconds: float, callback: Callable[..., object], *args: object) -> TaskHandlerTask | None:
    """``evennia.utils.delay`` from any thread.

    Off the reactor thread the arming is queued for the reactor and None comes back, so a
    caller that may later stop the timer also guards its callback with a token. With no
    running reactor (tests, management commands) the caller arms it, as in Evennia.
    """
    if _must_hand_over():
        reactor.callFromThread(evennia_delay, seconds, callback, *args)
        return None
    return evennia_delay(seconds, callback, *args)


def cancel(task: TaskHandlerTask) -> None:
    """Cancel a timer ``delay`` armed, from any thread."""
    if _must_hand_over():
        reactor.callFromThread(task.cancel)
        return
    task.cancel()
