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

from dataclasses import dataclass
from datetime import timedelta
from itertools import product

from django.test import SimpleTestCase, TestCase
from evennia.accounts.models import AccountDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.journals.factories import JournalEntryFactory
from world.journals.models import JournalEntry
from world.progression.constants import NominationTargetType
from world.progression.models import Nomination, XPTransaction
from world.progression.services.nomination_processing import (
    process_weekly_nominations,
    stepped_xp,
    weekly_nomination_processing_task,
)
from world.progression.services.nominations import has_nominated, nominate, withdraw_nomination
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


class TheNominationCurve(SimpleTestCase):
    """Every count, for every first step from 1 to 5."""

    def _pays_its_tier(self, counts: range) -> None:
        for first in range(1, 6):
            for count in counts:
                with self.subTest(count=count, first=first):
                    self.assertEqual(stepped_xp(count, first), _on_the_curve(count, first))

    def test_the_reviewers_ten_tiers(self) -> None:
        self._pays_its_tier(range(134))

    def test_past_the_table_each_tier_is_half_as_wide_again(self) -> None:
        self._pays_its_tier(range(134, 451))


#: The writers of the week. The last of them is a character nobody plays.
WRITERS = 4
UNPLAYED = WRITERS - 1
SCENES = ("the lantern", "the road", "the mill")


@dataclass(frozen=True)
class Piece:
    """One pose, in one of three scenes or in none, or one journal entry, and its readers."""

    writer: int
    where: str
    readers: frozenset[int]


readers = st.frozensets(st.integers(0, 5), max_size=6)
weeks = st.lists(
    st.builds(
        Piece,
        writer=st.integers(0, WRITERS - 1),
        where=st.sampled_from([*SCENES, "no scene", "a journal"]),
        readers=readers,
    ),
    max_size=7,
)
EVERYONE = frozenset(range(12))

NOMINATION = ProgressionReason.NOMINATION
PROSE = ProgressionReason.MOST_NOMINATED_PROSE
SCENE = ProgressionReason.BEST_IN_SCENE
BEST_JOURNAL = ProgressionReason.MOST_NOMINATED_JOURNAL


def _only(*who: int) -> frozenset[int]:
    return frozenset(who)


class AWeekOfNominationsIsSettled(HypothesisTestCase):
    """Any poses and journals of three players' characters and of one nobody plays, nominated
    by any readers. ``paid`` holds what each played writer was paid, by the reason."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.reader_pks = [AccountFactory().pk for _ in EVERYONE]

    def _settle(self, week_of: list[Piece], *, runs: int = 1) -> None:
        _flush()
        week = get_current_game_week()
        faces = [_player() for _ in range(UNPLAYED)]
        personas = [persona for persona, _player_data in faces] + [PersonaFactory()]
        self.readers = [AccountDB.objects.get(pk=pk) for pk in self.reader_pks]
        scenes = {name: SceneFactory() for name in SCENES} | {"no scene": None}
        for piece in week_of:
            persona = personas[piece.writer]
            if piece.where == "a journal":
                kind, row = JOURNAL, JournalEntryFactory(author=persona.character_sheet)
            else:
                kind, row = POSE, InteractionFactory(persona=persona, scene=scenes[piece.where])
            for reader in piece.readers:
                Nomination.objects.create(
                    nominator=self.readers[reader],
                    game_week=week,
                    nominee=persona.character_sheet,
                    target_type=kind,
                    target_id=row.pk,
                )
        for _ in range(runs):
            process_weekly_nominations(week)
        self.paid = [_paid(player_data.account) for _persona, player_data in faces]

    @staticmethod
    def _most_nominated(week_of: list[Piece], where: str) -> set[int]:
        """The writers of the pieces there that the most readers nominated."""
        there = [piece for piece in week_of if piece.readers and piece.where == where]
        most = max((len(piece.readers) for piece in there), default=0)
        return {piece.writer for piece in there if len(piece.readers) == most}

    @staticmethod
    def _people(week_of: list[Piece], writer: int) -> int:
        """How many distinct readers nominated the writer on anything."""
        return len(_only().union(*(p.readers for p in week_of if p.writer == writer)))

    def _scenes_won(self, week_of: list[Piece], writer: int) -> int:
        return sum(writer in self._most_nominated(week_of, scene) for scene in SCENES)

    def test_the_worked_examples(self) -> None:
        """ "One scene, one friend nominates you, 3 + 1 + 1 = 5." Twelve people sit in the 11
        to 16 tier: 7, and 1, and 1. One friend who cites five pieces is still one person."""
        lantern = "the lantern"
        for told, week_of, owed in (
            ("one friend", [Piece(0, lantern, _only(0))], {NOMINATION: 3, PROSE: 1, SCENE: 1}),
            ("twelve people", [Piece(0, lantern, EVERYONE)], {NOMINATION: 7, PROSE: 1, SCENE: 1}),
            (
                "one friend, five pieces",
                [Piece(0, lantern, _only(0))] * 5,
                {NOMINATION: 3, PROSE: 1, SCENE: 1},
            ),
        ):
            with self.subTest(told):
                self._settle(week_of)
                self.assertEqual(
                    self.paid[0], {reason: [amount] for reason, amount in owed.items()}
                )

    def test_the_people_pay_the_curve_and_the_best_piece_pays_one(self) -> None:
        """A pose and a journal entry count alike, and a reader of both counts once."""
        both = [Piece(0, "the lantern", _only(0, 1)), Piece(0, "a journal", _only(1, 2))]
        outdone = [Piece(1, "the lantern", _only(0, 1)), Piece(0, "the lantern", _only(2))]
        for told, week_of, owed in (
            ("three people over two pieces", both, ([4], [1])),
            ("one person, for a pose that won nothing", outdone, ([3], [1])),
        ):
            with self.subTest(told):
                self._settle(week_of)
                self.assertEqual((self.paid[0][NOMINATION], self.paid[0][PROSE]), owed)

    def test_the_most_nominated_pose_of_a_scene_wins_it_and_ties_count_for_all(self) -> None:
        tied = [
            Piece(0, "the lantern", _only(0, 1)),
            Piece(1, "the lantern", _only(2, 3)),
            Piece(2, "the lantern", _only(4)),
        ]
        for week_of, won in (
            (tied, [[1], [1], []]),
            # Best in one scene, in two and in three: tiers 1 and 2 to 3, from 1.
            ([Piece(0, scene, _only(0)) for scene in SCENES[:1]], [[1], [], []]),
            ([Piece(0, scene, _only(0)) for scene in SCENES[:2]], [[2], [], []]),
            ([Piece(0, scene, _only(at)) for at, scene in enumerate(SCENES)], [[2], [], []]),
            ([Piece(0, "no scene", _only(0))], [[], [], []]),
        ):
            with self.subTest(week_of=week_of):
                self._settle(week_of)
                self.assertEqual([paid.get(SCENE, []) for paid in self.paid], won)

    def test_the_weeks_most_nominated_journal_pays_one_and_ties_pay_all(self) -> None:
        tied = [
            Piece(0, "a journal", _only(0, 1)),
            Piece(1, "a journal", _only(2, 3)),
            Piece(2, "a journal", _only(4)),
        ]
        for week_of, won in ((tied, [[1], [1], []]), (tied[1:], [[], [1], []])):
            with self.subTest(week_of=week_of):
                self._settle(week_of)
                self.assertEqual([paid.get(BEST_JOURNAL, []) for paid in self.paid], won)
        # A journal is prose too: the last of them has their own best piece, and 3 for it.
        self.assertEqual(self.paid[2], {NOMINATION: [3], PROSE: [1]})

    @settings(max_examples=30, deadline=None)
    @given(week_of=weeks, runs=st.integers(1, 2))
    @example(week_of=[Piece(0, "the lantern", _only(0))], runs=2)
    # The unplayed writer ties for the scene, then has the best pose: the week still pays.
    @example(
        week_of=[Piece(UNPLAYED, "the lantern", _only(0)), Piece(0, "the lantern", _only(1))],
        runs=1,
    )
    @example(
        week_of=[Piece(UNPLAYED, "the lantern", _only(0, 1)), Piece(0, "the lantern", _only(2))],
        runs=1,
    )
    def test_a_week_is_settled_once_and_pays_only_the_played_writers(
        self, week_of: list[Piece], runs: int
    ) -> None:
        """The whole of what anybody was paid, after one run or two: nothing more to a writer,
        and nothing to a reader or for a character nobody plays."""
        self._settle(week_of, runs=runs)
        journal_winners = self._most_nominated(week_of, "a journal")
        for writer, paid in enumerate(self.paid):
            people = self._people(week_of, writer)
            owed = {
                NOMINATION: _on_the_curve(people, 3),
                PROSE: 1 if people else 0,
                SCENE: _on_the_curve(self._scenes_won(week_of, writer), 1),
                BEST_JOURNAL: 1 if writer in journal_winners else 0,
            }
            self.assertEqual(
                paid, {reason: [amount] for reason, amount in owed.items() if amount}, week_of
            )
        rows = XPTransaction.objects.values_list("account_id", flat=True)
        self.assertFalse(set(rows) & {account.pk for account in self.readers})
        self.assertEqual(len(rows), sum(len(paid) for paid in self.paid))
        self.assertFalse(Nomination.objects.filter(processed=False).exists())

    def test_the_weekly_task_settles_the_week_that_ended_and_not_the_new_one(self) -> None:
        _flush()
        persona, player_data = _player()
        nominated = []
        for _ in range(2):
            pose = InteractionFactory(persona=persona, scene=SceneFactory())
            nominated.append(
                Nomination.objects.create(
                    nominator=AccountFactory(),
                    game_week=get_current_game_week(),
                    nominee=persona.character_sheet,
                    target_type=POSE,
                    target_id=pose.pk,
                )
            )
            if len(nominated) == 1:
                advance_game_week()

        weekly_nomination_processing_task()

        self.assertEqual(_paid(player_data.account), {NOMINATION: [3], PROSE: [1], SCENE: [1]})
        waiting = Nomination.objects.filter(processed=False).values_list("pk", flat=True)
        self.assertEqual(list(waiting), [nominated[1].pk])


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


@dataclass(frozen=True)
class Roll:
    """What a pose's roll was about, or a tag on a pose that rolled nothing."""

    quirk: str | None = None
    goal: bool = False
    rolled: bool = True

    @property
    def about(self) -> set[str]:
        if not self.rolled:
            return set()
        return ({self.quirk} if self.quirk else set()) | ({"goal"} if self.goal else set())


LIKE, STRUGGLE = QuirkKind.LIKE, QuirkKind.STRUGGLE
#: A roll about nothing: it only spent a reverie.
REVERIE = Roll()
rolls_of_a_week = st.lists(
    st.builds(
        Roll,
        quirk=st.sampled_from([None, LIKE, STRUGGLE]),
        goal=st.booleans(),
        rolled=st.booleans(),
    ).filter(lambda roll: roll.rolled or roll.quirk or roll.goal),
    min_size=1,
    max_size=3,
)


class TheSecondAwardForAGoalOrAQuirk(HypothesisTestCase):
    """The owner, 2026-12-06: a regular nomination and "one for a goal or a quirk, are separate
    xp awards, with different diminishing returns ... that's their 51st interaction nom, but
    first quirk/goal nom, so tiny + full" (#5381)."""

    def setUp(self) -> None:
        _flush()
        self.week = get_current_game_week()

    @staticmethod
    def _pose(persona, roll: Roll | None = None, *, scene=None) -> Interaction:
        pose = InteractionFactory(persona=persona, scene=scene)
        if roll is not None:
            sheet = persona.character_sheet
            TaggedCheckFactory(
                character=sheet,
                interaction=pose,
                quirk=QuirkFactory(character=sheet, kind=roll.quirk) if roll.quirk else None,
                goal=CharacterGoalFactory(character=sheet) if roll.goal else None,
                reverie_spent=roll == REVERIE,
                **({} if roll.rolled else {"outcome": None}),
            )
        return pose

    def _cite(self, account, pose: Interaction) -> None:
        Nomination.objects.create(
            nominator=account,
            game_week=self.week,
            nominee=pose.persona.character_sheet,
            target_type=POSE,
            target_id=pose.pk,
        )

    @staticmethod
    def _second(account) -> list[tuple[int, str]]:
        return list(
            XPTransaction.objects.filter(
                account=account, reason=ProgressionReason.TAGGED_NOMINATION
            ).values_list("amount", "description")
        )

    def test_a_first_nomination_about_a_quirk_pays_in_full_beside_the_regular_awards(self) -> None:
        persona, player_data = _player()
        with self.subTest("one person, a like: 3 + 1 + 1, and 3"):
            self._cite(AccountFactory(), self._pose(persona, Roll(LIKE), scene=SceneFactory()))
            process_weekly_nominations(self.week)
            self.assertEqual(
                _paid(player_data.account),
                {NOMINATION: [3], PROSE: [1], SCENE: [1], ProgressionReason.TAGGED_NOMINATION: [3]},
            )
            self.assertEqual(
                self._second(player_data.account), [(3, "Nominated for good RP about a like")]
            )
        # Fifty people and fifty-one both sit in the 39 to 58 tier: 3 + 7 = 10.
        with self.subTest("the fifty-first person is the first for a struggle: tiny + full"):
            (writer, writers_player), (twin, twins_player) = _player(), _player()
            plain, twins_plain = self._pose(writer), self._pose(twin)
            for _ in range(50):
                reader = AccountFactory()
                self._cite(reader, plain)
                self._cite(reader, twins_plain)
            self._cite(AccountFactory(), self._pose(writer, Roll(STRUGGLE)))
            process_weekly_nominations(self.week)
            self.assertEqual(_paid(twins_player.account), {NOMINATION: [10], PROSE: [1]})
            self.assertEqual(
                _paid(writers_player.account),
                {NOMINATION: [10], PROSE: [1], ProgressionReason.TAGGED_NOMINATION: [3]},
            )
            self.assertEqual(
                self._second(writers_player.account),
                [(3, "Nominated for good RP about a struggle")],
            )

    def test_it_counts_each_person_once_across_her_tagged_poses(self) -> None:
        with self.subTest("four people over two poses, and seven for a plain one"):
            persona, player_data = _player()
            of_a_struggle = self._pose(persona, Roll(STRUGGLE))
            of_a_like = self._pose(persona, Roll(LIKE))
            plain = self._pose(persona)
            of_both = AccountFactory()
            for pose in (of_a_struggle, of_a_like):
                self._cite(of_both, pose)
            for pose in (of_a_struggle, of_a_like, of_a_like, *[plain] * 7):
                self._cite(AccountFactory(), pose)
            process_weekly_nominations(self.week)
            # The 4 to 6 tier, the third: 3 + 2. All eleven sit in the fifth: 3 + 4.
            self.assertEqual(
                self._second(player_data.account),
                [(5, "Nominated for good RP about a like or a struggle")],
            )
            self.assertEqual(_paid(player_data.account)[NOMINATION], [7])
        with self.subTest("one person for three poses"):
            persona, player_data = _player()
            friend = AccountFactory()
            for _ in range(3):
                self._cite(friend, self._pose(persona, Roll(STRUGGLE)))
            process_weekly_nominations(self.week)
            self.assertEqual(
                self._second(player_data.account),
                [(3, "Nominated for good RP about a struggle")],
            )
        with self.subTest("two people for one pose about a goal and a like"):
            persona, player_data = _player()
            pose = self._pose(persona, Roll(LIKE, goal=True))
            for _ in range(2):
                self._cite(AccountFactory(), pose)
            process_weekly_nominations(self.week)
            self.assertEqual(
                self._second(player_data.account),
                [(4, "Nominated for good RP about a like or a goal")],
            )

    @settings(max_examples=30, deadline=None)
    @given(
        rolls=rolls_of_a_week,
        first=st.integers(1, 6),
        people=st.integers(0, 3),
        runs=st.integers(1, 2),
    )
    # The number staff wrote is the first step; two people sit one step above it.
    @example(rolls=[Roll(LIKE)], first=4, people=2, runs=1)
    # A second run; a tag with no roll beside a reverie on its own; a roll nobody nominated.
    @example(rolls=[Roll(LIKE)], first=3, people=1, runs=2)
    @example(rolls=[Roll(LIKE, rolled=False), REVERIE], first=3, people=1, runs=1)
    @example(rolls=[Roll(LIKE)], first=3, people=0, runs=1)
    # One roll about two things; rolls about all of them; a tag names only what it rolled.
    @example(rolls=[Roll(LIKE, goal=True)], first=3, people=2, runs=1)
    @example(rolls=[Roll(goal=True), Roll(STRUGGLE), Roll(LIKE)], first=4, people=1, runs=1)
    @example(rolls=[Roll(STRUGGLE), Roll(LIKE, rolled=False)], first=3, people=1, runs=1)
    def test_the_line_names_the_kinds_and_the_first_step_is_staffs(
        self, rolls: list[Roll], first: int, people: int, runs: int
    ) -> None:
        """Given poses whose rolls were about a like, a struggle, a goal, a goal and one of the
        others, or only spent a reverie, or tags with no roll, all nominated by the same
        readers: the week's one second award is the curve from the number staff wrote, its
        line names each kind the rolls were about once and in order, and there is none when
        no roll was about anything or nobody nominated one. A second run pays nothing more,
        and the readers are paid nothing."""
        _flush()
        QuirkConfig.objects.update_or_create(
            pk=SINGLETON_PK, defaults={"tagged_check_first_xp": first}
        )
        persona, player_data = _player()
        reading = [AccountFactory() for _ in range(people)]
        for roll in rolls:
            pose = self._pose(persona, roll)
            for account in reading:
                self._cite(account, pose)

        for _ in range(runs):
            process_weekly_nominations(self.week)

        sentence = SENTENCES[frozenset().union(*(roll.about for roll in rolls))]
        self.assertEqual(
            self._second(player_data.account),
            [(_on_the_curve(people, first), f"Nominated for good RP about {sentence}")]
            if people and sentence
            else [],
        )
        self.assertFalse(XPTransaction.objects.filter(account__in=reading).exists())


@dataclass(frozen=True)
class Candidate:
    """A piece somebody might nominate: whose it is, and what might rule it out."""

    kind: str
    writer: str = "another player"
    this_week: bool = True
    public: bool = True

    def wrong(self) -> set[str]:
        """Every sentence that is true of the piece and rules it out."""
        reasons = {
            ProgressionError.NOT_THIS_WEEK: not self.this_week,
            ProgressionError.NOT_VISIBLE: self.kind == JOURNAL and not self.public,
            ProgressionError.SELF_NOMINATION: self.writer == "an alt",
            ProgressionError.NO_PLAYER: self.writer == "nobody",
        }
        return {reason for reason, holds in reasons.items() if holds}


WRITTEN_BY = ("another player", "an alt", "nobody")
#: Every pose and every journal entry there can be. A pose in the open can always be read.
CANDIDATES = [
    *(Candidate(POSE, writer, week) for writer, week in product(WRITTEN_BY, (True, False))),
    *(Candidate(JOURNAL, *rest) for rest in product(WRITTEN_BY, (True, False), (True, False))),
]


class WhatMayBeNominated(TestCase):
    def setUp(self) -> None:
        _flush()
        self.week = get_current_game_week()
        _face, self.player_data = _player()
        self.account = self.player_data.account

    @property
    def mine(self):
        return Nomination.objects.filter(nominator=self.account)

    def _write(self, piece: Candidate) -> tuple[int, int]:
        """The number of the piece and of the character who wrote it."""
        author = {
            "another player": lambda: _player()[0],
            "an alt": lambda: _player(self.player_data)[0],
            "nobody": PersonaFactory,
        }[piece.writer]()
        return self._write_as(author, piece), author.character_sheet_id

    def _write_as(self, author, piece: Candidate) -> int:
        written = self.week.started_at + timedelta(days=0 if piece.this_week else -1)
        if piece.kind == JOURNAL:
            row = JournalEntryFactory(author=author.character_sheet, is_public=piece.public)
            changed = {"created_at": written}
        else:
            row = InteractionFactory(persona=author)
            changed = {"timestamp": written}
        type(row).objects.filter(pk=row.pk).update_with_reason(
            reason="test fixture: the week the piece was written in", **changed
        )
        _flush()
        return row.pk

    def _refused(self, act, kind: str, target: int) -> str:
        with self.assertRaises(ProgressionError) as refused:
            act(self.account, kind, target)
        return refused.exception.user_message

    def test_only_this_weeks_readable_prose_by_another_player_is_nominated(self) -> None:
        """Any other piece is refused with a sentence for one of the things wrong with it, and
        leaves no row."""
        for piece in CANDIDATES:
            with self.subTest(piece=piece):
                target, author = self._write(piece)
                wrong = piece.wrong()
                if wrong:
                    self.assertIn(self._refused(nominate, piece.kind, target), wrong)
                    self.assertFalse(
                        self.mine.filter(target_type=piece.kind, target_id=target).exists()
                    )
                    self.assertFalse(has_nominated(self.account, piece.kind, target))
                    continue
                nominate(self.account, piece.kind, target)
                row = self.mine.get(target_type=piece.kind, target_id=target)
                self.assertEqual((row.nominee_id, row.game_week_id), (author, self.week.pk))
                self.assertTrue(has_nominated(self.account, piece.kind, target))
        for kind in (POSE, JOURNAL):
            with self.subTest("no such piece", kind=kind):
                self.assertEqual(self._refused(nominate, kind, 999_999), ProgressionError.NO_AUTHOR)

    def test_a_piece_is_cited_once_and_the_writers_next_piece_still_may_be(self) -> None:
        for kind in (POSE, JOURNAL):
            with self.subTest(kind=kind):
                author, _player_data = _player()
                first, second = (self._write_as(author, Candidate(kind)) for _ in range(2))
                nominate(self.account, kind, first)
                self.assertEqual(
                    self._refused(nominate, kind, first), ProgressionError.ALREADY_NOMINATED
                )
                nominate(self.account, kind, second)
                cited = self.mine.filter(target_type=kind)
                self.assertEqual(
                    sorted(cited.values_list("target_id", "nominee_id")),
                    sorted((pk, author.character_sheet_id) for pk in (first, second)),
                )

    def test_a_nomination_is_taken_back_until_the_week_is_settled(self) -> None:
        for kind in (POSE, JOURNAL):
            with self.subTest(kind=kind):
                target, _author = self._write(Candidate(kind))
                cited = self.mine.filter(target_type=kind, target_id=target)
                self.assertEqual(
                    self._refused(withdraw_nomination, kind, target),
                    ProgressionError.NOMINATION_NOT_FOUND,
                )
                nominate(self.account, kind, target)
                withdraw_nomination(self.account, kind, target)
                self.assertFalse(cited.exists())

                nominate(self.account, kind, target)
                process_weekly_nominations(self.week)
                Nomination.flush_instance_cache()
                self.assertEqual(
                    self._refused(withdraw_nomination, kind, target),
                    ProgressionError.NOMINATION_PROCESSED,
                )
                self.assertTrue(cited.exists())
