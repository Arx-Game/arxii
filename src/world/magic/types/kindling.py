"""Kindled resonance result types (#5124).

``KindlingAct`` is what the character did, handed to the kindling situations so they can say
whether the act feeds a resonance. ``KindledResonance`` is one resonance's answer: kindled or
not, how strongly, and why in player words. Nothing here is stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm
    from world.combat.models import CombatEncounter
    from world.magic.models import KindledStrengthTier, KindlingSituation, Resonance
    from world.missions.models import MissionOption
    from world.scenes.models import Scene


@dataclass(frozen=True)
class KindlingAct:
    """One act of the character, as the kindling situations read it.

    ``kind`` is a ``KindlingActKind`` value. ``aids`` is true when the act helps someone
    (cover, interpose, succor, a heal, freeing them). ``label`` is the act in the player's
    own words (the mission option's title, the technique's name, "Struck the bandit"); a
    deed grant records it so the character can tell one deed from another later.

    ``category`` is the fatigue pool a gain from this act charges (an ``ActionCategory``
    value); blank means the one its ``kind`` implies (``act_fatigue_category``). ``check_type``
    is the act's own roll, whose heaviest stat the bonus resonance check borrows (#5327).
    ``extra_traits`` are the terms that roll added to ``check_type`` at call time. A magic
    check carries its Path's stats there and none on its check type (#5394), so the borrowed
    stat is the heaviest across the check type's rows and these terms; a caller whose roll
    added terms passes them.
    """

    kind: str
    target: CharacterSheet | None = None
    mission_option: MissionOption | None = None
    aids: bool = False
    label: str = ""
    category: str = ""
    check_type: CheckType | None = None
    extra_traits: tuple[ExtraTraitTerm, ...] = ()


@dataclass(frozen=True)
class MomentChange:
    """What one moment changed on one stored kindling, so it can be taken back (#5618).

    ``owner`` is the scene or the fight the kindling belongs to. ``strength_before`` is None
    when the moment made the row. The row ids are of the ``KindlingSituation`` the kindling
    named before and after.
    """

    owner: Scene | CombatEncounter
    kindling_id: int
    strength_before: int | None
    row_before_id: int | None
    strength_after: int
    row_after_id: int | None


@dataclass(frozen=True)
class KindlingEvidence:
    """One thing that made a situation hold, with what a strength comes from.

    ``bond_tier`` and ``severity`` are 0 when the evidence has none; a strength tier is
    reached through them only where its own reach column is above 0. ``rank`` is a strength
    rank the evidence names outright (a charged place's step, #3771), 0 when it names none.
    ``reason`` is the line a player reads. ``resonance_ids`` are the resonances of the thread
    that made a thread-mode situation hold (#5347); a row for such a situation kindles exactly
    these.
    """

    reason: str
    bond_tier: int = 0
    severity: int = 0
    resonance_ids: tuple[int, ...] = ()
    rank: int = 0


@dataclass(frozen=True)
class KindledResonance:
    """One resonance the character holds, and whether a situation kindles it now.

    ``tier is None`` means not kindled. ``tier`` adds the strongest strength of each kind of
    source (#3771). ``situations`` are the authored rows that kindled it, strongest first;
    ``reasons`` hold the strongest player-word line of each kind, strongest first, with no
    numbers. A kindling that came from a Rally or a GM adds a reason and may raise the tier but
    names no situation.

    ``fed_tier`` and ``fed_reasons`` are the part authored situations account for: the
    strength of the rows that held (with the act, when one was given), added across their kinds
    the same way, and the reasons of the rows only. A Rally or GM raises ``tier`` but never
    these, so what an act earns and what an option promises read them, never the Rally or GM
    strength.

    ``unplaced_tier`` is ``tier`` without the place's own kind (#3771): the two are equal
    when the place adds nothing.

    ``chosen_tier``, ``chosen_situation`` and ``chosen_reasons`` are the narrower part that
    authored choice rows alone reach (``CHOSEN_DEED_SITUATIONS``: a mission option's theme).
    Only these pay at once; every other row feeds ``fed_*`` and so suggests the resonance and
    strengthens it, and never pays (#5327).
    """

    resonance: Resonance
    tier: KindledStrengthTier | None
    reasons: tuple[str, ...]
    situations: tuple[KindlingSituation, ...]
    fed_tier: KindledStrengthTier | None = None
    fed_reasons: tuple[str, ...] = ()
    chosen_tier: KindledStrengthTier | None = None
    chosen_situation: KindlingSituation | None = None
    chosen_reasons: tuple[str, ...] = ()
    unplaced_tier: KindledStrengthTier | None = None

    @property
    def is_kindled(self) -> bool:
        return self.tier is not None

    @property
    def strongest_situation(self) -> KindlingSituation | None:
        """The authored row that kindled it most strongly, or None (a Rally or a GM only)."""
        return self.situations[0] if self.situations else None


@dataclass(frozen=True)
class PendingReach:
    """A checked reach a pose carries, waiting for the pose to post (#5308).

    ``resonance_id`` is the resonance the pose reaches for. Any resonance is valid, held or not.
    """

    resonance_id: int
