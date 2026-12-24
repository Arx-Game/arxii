"""Fuzz: what may be nominated, and what a week of nominations pays (#3738, #5381).

The rules are the reviewer's and the owner's, as the issues and ``docs/systems/progression.md``
record them:

- The curve: "1 | 2-3 | 4-6 | 7-10 | 11-16 | 17-25 | 26-38 | 39-58 | 59-88 | 89-133", each tier
  one XP more than the last, and past the table each tier is half as wide again as the one
  before (67 wide, 134 to 200, then 100, 201 to 300, then 150, 301 to 450).
- "One account nominating one character in one week is one nomination however many pieces it
  cites." Distinct people pay the curve from 3. The character's own most nominated piece pays a
  flat 1. The scenes in which their pose was the most nominated pay the curve from 1, and "ties
  count for all". The one journal entry with the most nominators in the game pays a flat 1, and
  "ties pay all". "One scene, one friend nominates you, 3 + 1 + 1 = 5."
- A nominator is paid nothing, a character nobody plays is paid nothing, and a second run pays
  nothing.
- What may be nominated: "a pose or a public journal entry from the current game week that the
  nominator could see", never "your own characters (any alt)", "an unplayed character" or "a
  piece you already cited"; a post mortem is revealed and not public. A settled one stands.
- The second award's line "names the kinds of entry the counted rolls were about, in the order
  like, struggle, goal"; "a record that only says a reverie was spent earns nothing"
  (``docs/systems/quirks.md``). Its first step is the number staff write.

What the second award counts is ``test_tagged_check_reward_properties``'s. The oracles below are
written from those sentences.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.journals.factories import JournalEntryFactory
from world.journals.models import JournalEntry
from world.progression.constants import NominationTargetType
from world.progression.models import Nomination, XPTransaction
from world.progression.services.nomination_processing import (
    process_weekly_nominations,
    stepped_xp,
)
from world.progression.services.nominations import nominate, withdraw_nomination
from world.progression.types import ProgressionError, ProgressionReason
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig, TaggedCheck
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.scenes.models import Interaction

#: The last count of each tier, the first tier first.
TIER_ENDS = (1, 3, 6, 10, 16, 25, 38, 58, 88, 133, 200, 300, 450)

POSE = NominationTargetType.INTERACTION
JOURNAL = NominationTargetType.JOURNAL


def _on_the_curve(count: int, first: int) -> int:
    """``first`` in the first tier, one more in each after it, nothing for nobody."""
    if not count:
        return 0
    return first + next(tier for tier, end in enumerate(TIER_ENDS) if count <= end)


def _flush() -> None:
    """Drop the rows an earlier example left in memory; its database rows are gone."""
    for model in (Interaction, JournalEntry, Nomination, QuirkConfig, TaggedCheck, XPTransaction):
        model.flush_instance_cache()


def _player(player_data=None):
    """A played character's face, and the player."""
    player_data = player_data or PlayerDataFactory(account=AccountFactory())
    persona = PersonaFactory()
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return persona, player_data


def _paid(account) -> dict[str, list[int]]:
    """Every award the account was paid, by what it was for."""
    paid: dict[str, list[int]] = {}
    for reason, amount in XPTransaction.objects.filter(account=account).values_list(
        "reason", "amount"
    ):
        paid.setdefault(reason, []).append(amount)
    return paid


class TheNominationCurve(HypothesisTestCase):
    @settings(max_examples=200, deadline=None)
    @given(count=st.integers(0, 450), first=st.integers(1, 5))
    @example(count=0, first=3)
    @example(count=1, first=3)
    @example(count=2, first=3)
    @example(count=3, first=1)
    @example(count=4, first=3)
    @example(count=6, first=3)
    @example(count=7, first=3)
    @example(count=10, first=1)
    @example(count=11, first=3)
    @example(count=16, first=3)
    @example(count=17, first=3)
    @example(count=20, first=1)
    @example(count=25, first=3)
    @example(count=26, first=3)
    @example(count=38, first=3)
    @example(count=39, first=3)
    @example(count=58, first=3)
    @example(count=59, first=3)
    @example(count=88, first=3)
    @example(count=89, first=3)
    @example(count=133, first=3)
    @example(count=134, first=3)
    @example(count=200, first=3)
    @example(count=201, first=3)
    @example(count=300, first=3)
    @example(count=301, first=3)
    def test_every_count_pays_its_tier(self, count: int, first: int) -> None:
        self.assertEqual(stepped_xp(count, first), _on_the_curve(count, first))


#: The writers of the week. The last of them is a character nobody plays.
WRITERS = 4
UNPLAYED = WRITERS - 1


@dataclass(frozen=True)
class Piece:
    """One pose, in one of two scenes or in none, or one journal entry, and its readers."""

    writer: int
    where: str
    readers: frozenset[int]


readers = st.frozensets(st.integers(0, 5), max_size=6)
weeks = st.lists(
    st.builds(
        Piece,
        writer=st.integers(0, WRITERS - 1),
        where=st.sampled_from(["the lantern", "the road", "no scene", "a journal"]),
        readers=readers,
    ),
    max_size=7,
)
EVERYONE = frozenset(range(12))


class AWeekOfNominationsIsSettled(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(week_of=weeks, runs=st.integers(1, 2))
    # One scene and one friend is five; twelve people is nine.
    @example(week_of=[Piece(0, "the lantern", frozenset({0}))], runs=2)
    @example(week_of=[Piece(0, "the lantern", EVERYONE)], runs=1)
    # Best in two scenes, and one friend who cites five pieces.
    @example(
        week_of=[
            Piece(0, "the lantern", frozenset({0})),
            Piece(0, "the lantern", frozenset({0})),
            Piece(0, "the road", frozenset({0})),
            Piece(0, "no scene", frozenset({0})),
            Piece(0, "a journal", frozenset({0})),
        ],
        runs=1,
    )
    # Two tie for a scene and a third is behind; the same three with journals.
    @example(
        week_of=[
            Piece(0, "the lantern", frozenset({0, 1})),
            Piece(1, "the lantern", frozenset({2, 3})),
            Piece(2, "the lantern", frozenset({4})),
        ],
        runs=1,
    )
    @example(
        week_of=[
            Piece(0, "a journal", frozenset({0, 1})),
            Piece(1, "a journal", frozenset({2, 3})),
            Piece(2, "a journal", frozenset({4})),
        ],
        runs=1,
    )
    # The unplayed writer has the best pose, and the week still pays the other.
    @example(
        week_of=[
            Piece(UNPLAYED, "the lantern", frozenset({0, 1})),
            Piece(0, "the lantern", frozenset({2})),
        ],
        runs=1,
    )
    def test_each_writer_is_paid_by_people_and_by_prose(
        self, week_of: list[Piece], runs: int
    ) -> None:
        """Given any poses and journals of three players' characters and of one nobody plays,
        nominated by any readers, and the run made once or twice: each played writer is paid
        once on each path, for the people who nominated them on anything, for having a piece
        nominated, for the scenes where theirs was the most nominated pose, and for the
        week's most nominated journal. Nobody is paid for reading."""
        _flush()
        week = get_current_game_week()
        faces = [_player() for _ in range(UNPLAYED)]
        personas = [persona for persona, _player_data in faces] + [PersonaFactory()]
        reading = [AccountFactory() for _ in EVERYONE]
        scenes = {"the lantern": SceneFactory(), "the road": SceneFactory(), "no scene": None}
        for piece in week_of:
            persona = personas[piece.writer]
            if piece.where == "a journal":
                kind, row = JOURNAL, JournalEntryFactory(author=persona.character_sheet)
            else:
                kind, row = POSE, InteractionFactory(persona=persona, scene=scenes[piece.where])
            for reader in piece.readers:
                Nomination.objects.create(
                    nominator=reading[reader],
                    game_week=week,
                    nominee=persona.character_sheet,
                    target_type=kind,
                    target_id=row.pk,
                )

        for _ in range(runs):
            process_weekly_nominations(week)

        cited = [piece for piece in week_of if piece.readers]
        scene_wins: Counter[int] = Counter()
        for scene in ("the lantern", "the road"):
            scene_wins.update(self._most_nominated(cited, scene))
        journal_wins = self._most_nominated(cited, "a journal")
        for writer, (_persona, player_data) in enumerate(faces):
            people = frozenset().union(*(p.readers for p in cited if p.writer == writer))
            expected = {
                ProgressionReason.NOMINATION: _on_the_curve(len(people), 3),
                ProgressionReason.MOST_NOMINATED_PROSE: 1 if people else 0,
                ProgressionReason.BEST_IN_SCENE: _on_the_curve(scene_wins[writer], 1),
                ProgressionReason.MOST_NOMINATED_JOURNAL: 1 if writer in journal_wins else 0,
            }
            self.assertEqual(
                _paid(player_data.account),
                {reason: [amount] for reason, amount in expected.items() if amount},
                week_of,
            )
        everyone_paid = XPTransaction.objects.values_list("account_id", flat=True)
        self.assertFalse(set(everyone_paid) & {account.pk for account in reading})
        self.assertFalse(Nomination.objects.filter(processed=False).exists())

    @staticmethod
    def _most_nominated(cited: list[Piece], where: str) -> set[int]:
        """The writers of the pieces there that the most readers nominated."""
        there = [piece for piece in cited if piece.where == where]
        most = max((len(piece.readers) for piece in there), default=0)
        return {piece.writer for piece in there if len(piece.readers) == most}


#: The line's words for each set of kinds, in the order the doc gives.
SENTENCES = {
    frozenset(): None,
    frozenset({QuirkKind.LIKE}): "a like",
    frozenset({QuirkKind.STRUGGLE}): "a struggle",
    frozenset({"goal"}): "a goal",
    frozenset({QuirkKind.LIKE, QuirkKind.STRUGGLE}): "a like or a struggle",
    frozenset({QuirkKind.LIKE, "goal"}): "a like or a goal",
    frozenset({QuirkKind.STRUGGLE, "goal"}): "a struggle or a goal",
    frozenset({QuirkKind.LIKE, QuirkKind.STRUGGLE, "goal"}): "a like, a struggle or a goal",
}


class TheSecondAwardSaysWhatTheRollsWereAbout(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(
        rolls=st.lists(
            st.tuples(st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]), st.booleans()),
            min_size=1,
            max_size=3,
        ),
        first=st.integers(1, 6),
        people=st.integers(0, 3),
    )
    # A reverie on its own; one roll about two things; three rolls about all of them.
    @example(rolls=[(None, False)], first=3, people=2)
    @example(rolls=[(QuirkKind.LIKE, True)], first=3, people=2)
    @example(
        rolls=[(None, True), (QuirkKind.STRUGGLE, False), (QuirkKind.LIKE, False)],
        first=4,
        people=1,
    )
    # A roll about a like that nobody nominated.
    @example(rolls=[(QuirkKind.LIKE, False)], first=3, people=0)
    def test_the_line_names_the_kinds_and_the_first_step_is_staffs(
        self, rolls: list[tuple[str | None, bool]], first: int, people: int
    ) -> None:
        """Given poses whose rolls were about a like, a struggle, a goal, a goal and one of the
        others, or only spent a reverie, all nominated by the same readers: the week's one
        second award is the curve from the number staff wrote, its line names each kind the
        rolls were about once and in order, and there is none when no roll was about anything
        or nobody nominated one."""
        _flush()
        QuirkConfig.objects.update_or_create(
            pk=SINGLETON_PK, defaults={"tagged_check_first_xp": first}
        )
        week = get_current_game_week()
        persona, player_data = _player()
        sheet = persona.character_sheet
        reading = [AccountFactory() for _ in range(people)]
        for quirk_kind, with_goal in rolls:
            pose = InteractionFactory(persona=persona, scene=None)
            TaggedCheckFactory(
                character=sheet,
                interaction=pose,
                quirk=QuirkFactory(character=sheet, kind=quirk_kind) if quirk_kind else None,
                goal=CharacterGoalFactory(character=sheet) if with_goal else None,
                reverie_spent=not (quirk_kind or with_goal),
            )
            for account in reading:
                Nomination.objects.create(
                    nominator=account,
                    game_week=week,
                    nominee=sheet,
                    target_type=POSE,
                    target_id=pose.pk,
                )

        process_weekly_nominations(week)

        about = {kind for kind, _goal in rolls if kind} | {"goal" for _k, goal in rolls if goal}
        sentence = SENTENCES[frozenset(about)]
        self.assertEqual(
            list(
                XPTransaction.objects.filter(
                    account=player_data.account, reason=ProgressionReason.TAGGED_NOMINATION
                ).values_list("amount", "description")
            ),
            [(_on_the_curve(people, first), f"Nominated for good RP about {sentence}")]
            if people and sentence
            else [],
        )


@dataclass(frozen=True)
class Candidate:
    """A piece somebody might nominate: whose it is, and what might rule it out."""

    kind: str
    writer: str
    this_week: bool
    public: bool
    exists: bool


candidates = st.builds(
    Candidate,
    kind=st.sampled_from([POSE, JOURNAL]),
    writer=st.sampled_from(["another player", "another player", "an alt", "nobody"]),
    this_week=st.booleans(),
    public=st.booleans(),
    exists=st.sampled_from([True, True, True, False]),
)


class WhatMayBeNominated(HypothesisTestCase):
    @staticmethod
    def _wrong_with(piece: Candidate) -> set[str]:
        """Every sentence that is true of the piece and rules it out."""
        if not piece.exists:
            return {ProgressionError.NO_AUTHOR}
        reasons = {
            ProgressionError.NOT_THIS_WEEK: not piece.this_week,
            ProgressionError.NOT_VISIBLE: piece.kind == JOURNAL and not piece.public,
            ProgressionError.SELF_NOMINATION: piece.writer == "an alt",
            ProgressionError.NO_PLAYER: piece.writer == "nobody",
        }
        return {reason for reason, holds in reasons.items() if holds}

    @settings(max_examples=60, deadline=None)
    @given(piece=candidates, settled=st.booleans())
    @example(piece=Candidate(POSE, "another player", True, True, True), settled=False)
    @example(piece=Candidate(POSE, "another player", True, True, True), settled=True)
    @example(piece=Candidate(JOURNAL, "another player", True, True, True), settled=False)
    @example(piece=Candidate(JOURNAL, "another player", True, False, True), settled=False)
    @example(piece=Candidate(POSE, "an alt", True, True, True), settled=False)
    @example(piece=Candidate(POSE, "nobody", True, True, True), settled=False)
    @example(piece=Candidate(POSE, "another player", False, True, True), settled=False)
    @example(piece=Candidate(JOURNAL, "another player", False, True, True), settled=False)
    @example(piece=Candidate(POSE, "another player", True, True, False), settled=False)
    def test_a_piece_is_nominated_once_or_refused_for_a_reason_that_holds(
        self, piece: Candidate, settled: bool
    ) -> None:
        """Given a pose or a journal entry: it is nominated exactly when it exists, was written
        this week, can be read (a pose in the open always can) and is another player's. Any
        other is refused with a sentence for one of the things wrong with it, and leaves no
        row. A piece nominated cannot be nominated again, though the writer's next piece can,
        and can be taken back until the week is settled."""
        _flush()
        week = get_current_game_week()
        _face, player_data = _player()
        account = player_data.account
        author = {
            "another player": lambda: _player()[0],
            "an alt": lambda: _player(player_data)[0],
            "nobody": PersonaFactory,
        }[piece.writer]()
        written = week.started_at + timedelta(days=0 if piece.this_week else -1)
        rows = []
        for _ in range(2):
            if piece.kind == JOURNAL:
                row = JournalEntryFactory(author=author.character_sheet, is_public=piece.public)
                changed = {"created_at": written}
            else:
                row = InteractionFactory(persona=author)
                changed = {"timestamp": written}
            type(row).objects.filter(pk=row.pk).update_with_reason(
                reason="test fixture: the week the piece was written in", **changed
            )
            rows.append(row.pk)
        _flush()
        target = rows[0] if piece.exists else 999_999

        wrong = self._wrong_with(piece)
        mine = Nomination.objects.filter(nominator=account)
        if wrong:
            with self.assertRaises(ProgressionError) as refused:
                nominate(account, piece.kind, target)
            self.assertIn(refused.exception.user_message, wrong, piece)
            self.assertFalse(mine.exists())
            return

        nominate(account, piece.kind, target)
        with self.assertRaises(ProgressionError) as refused:
            nominate(account, piece.kind, target)
        self.assertEqual(refused.exception.user_message, ProgressionError.ALREADY_NOMINATED)
        nominate(account, piece.kind, rows[1])
        self.assertEqual(
            sorted(mine.values_list("nominee_id", "target_id", "game_week_id")),
            sorted((author.character_sheet_id, pk, week.pk) for pk in rows),
        )

        if settled:
            process_weekly_nominations(week)
            Nomination.flush_instance_cache()
            with self.assertRaises(ProgressionError) as refused:
                withdraw_nomination(account, piece.kind, target)
            self.assertEqual(refused.exception.user_message, ProgressionError.NOMINATION_PROCESSED)
            self.assertEqual(mine.count(), 2)
        else:
            withdraw_nomination(account, piece.kind, target)
            self.assertEqual(list(mine.values_list("target_id", flat=True)), [rows[1]])
            with self.assertRaises(ProgressionError) as refused:
                withdraw_nomination(account, piece.kind, target)
            self.assertEqual(refused.exception.user_message, ProgressionError.NOMINATION_NOT_FOUND)
