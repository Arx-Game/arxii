"""Result type for resolving a magic check's check type plus its terms (#4450, #5394)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm


@dataclass(frozen=True)
class CastCheck:
    """What a magic check rolls: the check type and the terms added to it (#4450, #5394).

    ``check_type`` is the shared "Magic Check" check type for a caster with a Path, else
    the technique's action template check. ``extra_traits`` is passed straight to the
    check engine's ``extra_traits`` argument, in a fixed order: the technique skill term
    first, when one resolves, then one term for each of the Path's stats. It is empty when
    neither resolves. A reader finds the skill term by its trait type (SKILL), never by
    position: with no skill the first term is a stat.
    """

    check_type: CheckType
    extra_traits: tuple[ExtraTraitTerm, ...]
