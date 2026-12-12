"""A study waiting on the sight cast it rides with, in a fight's round (#5423).

Owner ruling on PR #5508 (2026-12-12): "I'd prefer the look/study thing to be a single round."
In a fight a cast is declared for the round, so a study made with a sight ("Cast {sight}" on
the Study menu) is held here and runs when the round resolves that cast, in the same
resolution. The room holds one :class:`StudiesAfterCast` (``Room.studies_after_cast``), kept in
memory as the room keeps its line cooldowns: a server restart before the round resolves
forgets the study, and the cast still goes off.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StudyAfterCast:
    """What to study once the cast resolves: a person (by character pk) or a thing."""

    technique_id: int
    purpose: str = ""
    target_pk: int | None = None
    item_pk: int | None = None
    guess: str | None = None
    discreet: bool = False
    tell: bool = False


class StudiesAfterCast:
    """One room's studies waiting on a cast, one per caster. In memory only."""

    def __init__(self) -> None:
        self._held: dict[int, StudyAfterCast] = {}

    def hold(self, caster_sheet_pk: int, study: StudyAfterCast) -> None:
        """Hold ``study`` for the caster's declared cast; a later one replaces it."""
        self._held[caster_sheet_pk] = study

    def take(self, caster_sheet_pk: int, technique_id: int | None) -> StudyAfterCast | None:
        """The caster's held study if the cast resolving is the one it waits on.

        Taken either way: a round that resolved some other action has no sight to study
        with, so the held study is dropped.
        """
        study = self._held.pop(caster_sheet_pk, None)
        if study is None or study.technique_id != technique_id:
            return None
        return study
