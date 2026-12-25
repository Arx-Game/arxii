"""Messages that go out only if the work that sent them is kept (#5753).

A message is sent at once, and the database can still roll back afterwards: the room then
reads something that never happened. Inside ``sent_on_commit`` every ``msg`` to an object or
an account waits for the commit, in the order it was sent among the other commit hooks, and a
rollback drops it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import transaction

_WAIT_FOR_COMMIT: ContextVar[bool] = ContextVar("messages_wait_for_commit", default=False)


@contextmanager
def sent_on_commit() -> Iterator[None]:
    """Hold what the block sends until its transaction commits. Enter it inside ``atomic()``."""
    token = _WAIT_FOR_COMMIT.set(True)
    try:
        yield
    finally:
        _WAIT_FOR_COMMIT.reset(token)


def send(message: Callable[[], None]) -> None:
    """Send ``message`` now, or on commit inside ``sent_on_commit``."""
    if _WAIT_FOR_COMMIT.get():
        transaction.on_commit(message, robust=True)
    else:
        message()
