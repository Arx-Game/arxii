"""The shape of a secret a player picks from a numbered list (#1572, #1825, #5350).

A listing prints the secrets a character may act on, each behind its place in the list;
``NumberedSecret`` is what typing that number names. Which secrets the list holds is the
``source`` it is built with, so one shape serves the gossip list, the scandals a character may
refute and the frauds they may denounce. The web sends the secret's own id; who may act on it
is the service's rule, as for ``BoardPostNumbered``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.inputs.shapes import Shape
from actions.kwarg_parsing import id_kwarg

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.secrets.models import Secret


@dataclass(frozen=True)
class NumberedSecret(Shape):
    """A secret in a list the actor was shown, by its number there.

    ``source`` gives the list, in the order it is numbered. A typed number outside the list
    names nothing.
    """

    source: Callable[[ObjectDB], list[Secret]]

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.secrets.models import Secret  # noqa: PLC0415

        return isinstance(value, Secret) and value.pk is not None

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        if not (typed.isascii() and typed.isdigit()):
            return []
        listed = self.source(actor)
        number = int(typed)
        return [listed[number - 1]] if 1 <= number <= len(listed) else []

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self.source(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.secrets.models import Secret  # noqa: PLC0415

        secret_id = id_kwarg(raw_id)
        return None if secret_id is None else Secret.objects.filter(pk=secret_id).first()
