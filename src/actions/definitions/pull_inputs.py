"""The inputs a thread pull is typed with, and the one place they become a declaration (#5350).

``pull=<thread>[:<resonance>][,...]``, ``burn=<resonance>:<n>[,...]``, ``tier=<n>`` and
``beseech=<n>`` are typed the same on ``cast``, ``clash`` and ``combat pull``, so each action
that takes a pull spreads ``pull_inputs()`` into its ``inputs`` and calls ``pull_declaration``.
The web names a pull by raw ids (``pull_thread_ids``, ``pull_payers``, ``pull_burn``) and the
combat seams read those through ``world.combat.pull_helpers.resolve_pull_from_kwargs``; they are
not inputs, so they pass through ``bind_inputs`` untouched.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from actions.definitions.magic_shapes import HeldResonance, OwnThread
from actions.errors import ActionDispatchError
from actions.inputs.kinds import InputKind, Number, Pair, PairValue, Record, Tool

if TYPE_CHECKING:
    from world.magic.types.pull import CastPullDeclaration

# The most a pull's tier may be, and the one it has when none is typed.
MAX_PULL_TIER = 3
DEFAULT_PULL_TIER = 1


def pull_inputs() -> dict[str, InputKind]:
    """The four inputs of a pull. Declared in this order, so ``pull`` is bound before ``burn``."""
    return {
        # A thread, and after a colon the held resonance that pays for it.
        "pull": Pair(
            Tool(OwnThread(), kwarg_for_web="thread_id"),
            Record(HeldResonance(), kwarg_for_web="resonance_id"),
            many=True,
            optional=True,
            optional_second=True,
        ),
        # A held resonance, and the points of it to burn with the pull.
        "burn": Pair(
            Record(HeldResonance(), kwarg_for_web="resonance_id"),
            Number(minimum=0, kwarg_for_web="points"),
            many=True,
            optional=True,
        ),
        "tier": Number(minimum=1, maximum=MAX_PULL_TIER, optional=True),
        "beseech": Number(minimum=0, optional=True),
    }


def pull_declaration(kwargs: dict[str, Any]) -> CastPullDeclaration | None:
    """The ``CastPullDeclaration`` the bound ``pull``, ``burn``, ``tier`` and ``beseech`` make.

    None when nothing is pulled. A declaration the caller already built (``cast_pull``) is kept.

    Raises:
        ActionDispatchError: ``BURN_NEEDS_PULL`` for a burn with no pull, ``BURN_INVALID`` for a
            resonance burned twice or more points than a burn may ask.
    """
    from world.magic.constants import MAX_RESONANCE_BURN  # noqa: PLC0415
    from world.magic.types.burn import BurnPartRequest  # noqa: PLC0415
    from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

    built = kwargs.get("cast_pull")
    if isinstance(built, CastPullDeclaration):
        return built
    pulls: list[PairValue] = list(kwargs.get("pull") or [])
    burns: list[PairValue] = list(kwargs.get("burn") or [])
    ids = [part.first.pk for part in burns]
    if len(set(ids)) != len(ids) or sum(part.second for part in burns) > MAX_RESONANCE_BURN:
        raise ActionDispatchError(ActionDispatchError.BURN_INVALID)
    if not pulls:
        if any(part.second > 0 for part in burns):
            raise ActionDispatchError(ActionDispatchError.BURN_NEEDS_PULL)
        return None
    return CastPullDeclaration(
        tier=kwargs.get("tier") or DEFAULT_PULL_TIER,
        threads=tuple(part.first for part in pulls),
        beseech_bonus=kwargs.get("beseech") or 0,
        burn_parts=tuple(
            BurnPartRequest(resonance=part.first, points=part.second) for part in burns
        ),
        payers={part.first.pk: part.second for part in pulls if part.second is not None},
    )


PULL_INPUT_NAMES = ("pull", "burn", "tier", "beseech")
