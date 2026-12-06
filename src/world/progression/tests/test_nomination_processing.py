"""Weekly nomination settlement (#3738): four paths on one stepped curve, and the week's
second nomination award for poses about a goal or a quirk (#5381)."""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.journals.factories import JournalEntryFactory
from world.progression.constants import (
    BEST_IN_SCENE_FIRST_XP,
    NOMINATION_FIRST_XP,
    NominationTargetType,
)
from world.progression.models import Nomination, XPTransaction
from world.progression.services.nomination_processing import (
    process_weekly_nominations,
    stepped_xp,
    weekly_nomination_processing_task,
)
from world.progression.types import ProgressionReason
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory


def _player():
    account = AccountFactory()
    player_data = PlayerDataFactory(account=account)
    persona = PersonaFactory()
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return account, persona


def _cite(nominator, piece, *, kind=NominationTargetType.INTERACTION, week=None):
    """A nomination row straight into the table (the service's rules are tested elsewhere)."""
    sheet = (
        piece.persona.character_sheet if kind == NominationTargetType.INTERACTION else piece.author
    )
    return Nomination.objects.create(
        nominator=nominator,
        game_week=week or get_current_game_week(),
        nominee=sheet,
        target_type=kind,
        target_id=piece.pk,
    )


def _xp(account, reason=None) -> int:
    rows = XPTransaction.objects.filter(account=account)
    if reason is not None:
        rows = rows.filter(reason=reason)
    return sum(row.amount for row in rows)


class SteppedXPTest(TestCase):
    """The reviewer's tiers: 1 | 2-3 | 4-6 | 7-10 | 11-16 | 17-25 | 26-38 | 39-58 | 59-88
    | 89-133."""

    def test_front_loaded_nomination_curve(self) -> None:
        expected = {
            0: 0,
            1: 3,
            2: 4,
            3: 4,
            4: 5,
            6: 5,
            7: 6,
            10: 6,
            11: 7,
            16: 7,
            17: 8,
            25: 8,
            26: 9,
            38: 9,
            39: 10,
            58: 10,
            59: 11,
            88: 11,
            89: 12,
            100: 12,
            133: 12,
            134: 13,
        }
        for count, xp in expected.items():
            assert stepped_xp(count, NOMINATION_FIRST_XP) == xp, (count, xp)

    def test_best_in_scene_curve_from_one(self) -> None:
        assert stepped_xp(1, BEST_IN_SCENE_FIRST_XP) == 1
        assert stepped_xp(3, BEST_IN_SCENE_FIRST_XP) == 2
        assert stepped_xp(10, BEST_IN_SCENE_FIRST_XP) == 4
        assert stepped_xp(12, BEST_IN_SCENE_FIRST_XP) == 5
        assert stepped_xp(20, BEST_IN_SCENE_FIRST_XP) == 6

    def test_past_the_table_each_tier_widens_by_half(self) -> None:
        # The last table width is 45 (89 to 133); then 67 (134 to 200), then 100 (201 to 300).
        assert stepped_xp(200, NOMINATION_FIRST_XP) == 13
        assert stepped_xp(201, NOMINATION_FIRST_XP) == 14
        assert stepped_xp(300, NOMINATION_FIRST_XP) == 14
        assert stepped_xp(301, NOMINATION_FIRST_XP) == 15
        prev = 0
        for count in range(400):
            current = stepped_xp(count, NOMINATION_FIRST_XP)
            assert current >= prev
            prev = current


class SettlementTest(TestCase):
    def setUp(self) -> None:
        Nomination.flush_instance_cache()
        XPTransaction.flush_instance_cache()
        self.week = get_current_game_week()
        self.scene = SceneFactory()

    def test_one_scene_one_friend_pays_five(self) -> None:
        """The reviewer's example: 3 for the person, 1 for their best prose, 1 best in scene."""
        writer_account, writer = _player()
        friend, _ = _player()
        pose = InteractionFactory(persona=writer, scene=self.scene)
        _cite(friend, pose)

        process_weekly_nominations(self.week)

        assert _xp(writer_account, ProgressionReason.NOMINATION) == 3
        assert _xp(writer_account, ProgressionReason.MOST_NOMINATED_PROSE) == 1
        assert _xp(writer_account, ProgressionReason.BEST_IN_SCENE) == 1
        assert _xp(writer_account) == 5

    def test_twelve_people_in_one_scene_pay_nine(self) -> None:
        """Twelve people sit in the 11 to 16 tier: 7 for the person, 1 prose, 1 scene."""
        writer_account, writer = _player()
        pose = InteractionFactory(persona=writer, scene=self.scene)
        for _ in range(12):
            _cite(AccountFactory(), pose)

        process_weekly_nominations(self.week)

        assert _xp(writer_account) == 7 + 1 + 1, list(
            XPTransaction.objects.filter(account=writer_account).values_list("reason", "amount")
        )

    def test_many_pieces_from_one_person_is_one_nomination(self) -> None:
        writer_account, writer = _player()
        friend, _ = _player()
        for _ in range(5):
            _cite(friend, InteractionFactory(persona=writer, scene=self.scene))

        process_weekly_nominations(self.week)

        assert _xp(writer_account, ProgressionReason.NOMINATION) == 3
        assert _xp(writer_account, ProgressionReason.MOST_NOMINATED_PROSE) == 1

    def test_best_in_scene_goes_to_the_most_nominated_pose_and_ties_pay_everyone(self) -> None:
        a_account, a = _player()
        b_account, b = _player()
        c_account, c = _player()
        pose_a = InteractionFactory(persona=a, scene=self.scene)
        pose_b = InteractionFactory(persona=b, scene=self.scene)
        pose_c = InteractionFactory(persona=c, scene=self.scene)
        for _ in range(2):
            _cite(AccountFactory(), pose_a)
            _cite(AccountFactory(), pose_b)
        _cite(AccountFactory(), pose_c)

        process_weekly_nominations(self.week)

        assert _xp(a_account, ProgressionReason.BEST_IN_SCENE) == 1
        assert _xp(b_account, ProgressionReason.BEST_IN_SCENE) == 1
        assert _xp(c_account, ProgressionReason.BEST_IN_SCENE) == 0

    def test_scene_wins_pay_on_the_curve(self) -> None:
        writer_account, writer = _player()
        for _ in range(3):
            _cite(AccountFactory(), InteractionFactory(persona=writer, scene=SceneFactory()))

        process_weekly_nominations(self.week)

        assert _xp(writer_account, ProgressionReason.BEST_IN_SCENE) == 2

    def test_a_pose_outside_any_scene_earns_no_scene_award(self) -> None:
        writer_account, writer = _player()
        _cite(AccountFactory(), InteractionFactory(persona=writer, scene=None))

        process_weekly_nominations(self.week)

        assert _xp(writer_account, ProgressionReason.BEST_IN_SCENE) == 0
        assert _xp(writer_account, ProgressionReason.MOST_NOMINATED_PROSE) == 1

    def test_the_most_nominated_journal_pays_its_writer_and_ties_pay_both(self) -> None:
        a_account, a = _player()
        b_account, b = _player()
        c_account, c = _player()
        entry_a = JournalEntryFactory(author=a.character_sheet)
        entry_b = JournalEntryFactory(author=b.character_sheet)
        entry_c = JournalEntryFactory(author=c.character_sheet)
        for _ in range(2):
            _cite(AccountFactory(), entry_a, kind=NominationTargetType.JOURNAL)
            _cite(AccountFactory(), entry_b, kind=NominationTargetType.JOURNAL)
        _cite(AccountFactory(), entry_c, kind=NominationTargetType.JOURNAL)

        process_weekly_nominations(self.week)

        assert _xp(a_account, ProgressionReason.MOST_NOMINATED_JOURNAL) == 1
        assert _xp(b_account, ProgressionReason.MOST_NOMINATED_JOURNAL) == 1
        assert _xp(c_account, ProgressionReason.MOST_NOMINATED_JOURNAL) == 0
        # A journal is prose too: c still has their most nominated prose.
        assert _xp(c_account) == 3 + 1

    def test_settlement_marks_rows_and_never_pays_twice(self) -> None:
        writer_account, writer = _player()
        _cite(AccountFactory(), InteractionFactory(persona=writer, scene=self.scene))

        process_weekly_nominations(self.week)
        process_weekly_nominations(self.week)

        assert _xp(writer_account) == 5
        Nomination.flush_instance_cache()
        assert not Nomination.objects.filter(processed=False).exists()

    def test_an_unplayed_nominee_is_skipped_without_breaking_the_week(self) -> None:
        played_account, played = _player()
        orphan = PersonaFactory()  # no tenure: nobody to pay
        _cite(AccountFactory(), InteractionFactory(persona=orphan, scene=self.scene))
        _cite(AccountFactory(), InteractionFactory(persona=played, scene=self.scene))

        process_weekly_nominations(self.week)

        assert _xp(played_account) == 5

    def test_the_weekly_task_settles_the_week_that_just_ended(self) -> None:
        writer_account, writer = _player()
        pose = InteractionFactory(persona=writer, scene=self.scene)
        _cite(AccountFactory(), pose, week=self.week)
        advance_game_week()

        weekly_nomination_processing_task()

        assert _xp(writer_account) == 5


class TaggedNominationSettlementTest(TestCase):
    """The week's second nomination award: nominations of a character's poses whose roll
    its writer said was about a goal, a like or a struggle (#5381).

    The owner's correction of 2026-12-06: "What I meant was that a regular nomination (ie
    an old school vote) that for any interaction, vs one for a goal or a quirk, are
    separate xp awards, with different diminishing returns. Like if someone has had 50
    interactions nominated, that is on the far downward curve of xp. If then someone has
    another interaction with a struggle tagged, that's their 51st interaction nom, but
    first quirk/goal nom, so tiny + full". A tag on a pose with no roll "earns nothing and
    costs nothing" (call 95).

    The second curve starts where the regular one does, at 3, and its tiers are the
    reviewer's: 1 | 2-3 | 4-6 | 7-10 | 11-16 | 17-25 | 26-38 | 39-58.
    """

    def setUp(self) -> None:
        Nomination.flush_instance_cache()
        XPTransaction.flush_instance_cache()
        self.week = get_current_game_week()
        self.scene = SceneFactory()
        self.writer_account, self.writer = _player()
        self.sheet = self.writer.character_sheet
        self.pose = InteractionFactory(persona=self.writer, scene=self.scene)

    def _tagged_rows(self, account=None) -> list[tuple[int, str]]:
        return list(
            XPTransaction.objects.filter(
                account=account or self.writer_account,
                reason=ProgressionReason.TAGGED_NOMINATION,
            )
            .order_by("description")
            .values_list("amount", "description")
        )

    def _struggle_on(self, pose) -> None:
        TaggedCheckFactory(
            character=self.sheet,
            interaction=pose,
            quirk=QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE),
        )

    def test_a_rolled_like_pays_the_second_award_beside_the_regular_one(self) -> None:
        TaggedCheckFactory(character=self.sheet, interaction=self.pose)
        _cite(AccountFactory(), self.pose)

        process_weekly_nominations(self.week)

        # The regular 3 + 1 + 1 is untouched, and the second award is a first step of 3.
        assert _xp(self.writer_account, ProgressionReason.NOMINATION) == 3
        assert _xp(self.writer_account, ProgressionReason.MOST_NOMINATED_PROSE) == 1
        assert _xp(self.writer_account, ProgressionReason.BEST_IN_SCENE) == 1
        assert self._tagged_rows() == [(3, "Nominated for good RP about a like")]
        assert _xp(self.writer_account) == 5 + 3

    def test_fifty_people_then_a_first_nomination_of_a_tagged_pose_pay_tiny_plus_full(
        self,
    ) -> None:
        """The owner's example. Fifty people and fifty-one both sit in the 39 to 58 tier,
        the eighth, which pays 3 + 7 = 10 on the regular award. So the fifty-first person
        adds nothing there, and as the first to nominate a tagged pose they bring the
        whole first step, 3, on the second award."""
        twin_account, twin = _player()
        plain_pose = InteractionFactory(persona=self.writer, scene=None)
        twins_pose = InteractionFactory(persona=twin, scene=None)
        tagged_pose = InteractionFactory(persona=self.writer, scene=None)
        self._struggle_on(tagged_pose)
        for _ in range(50):
            reader = AccountFactory()
            _cite(reader, plain_pose)
            _cite(reader, twins_pose)
        _cite(AccountFactory(), tagged_pose)

        process_weekly_nominations(self.week)

        # The twin has the fifty and no tagged pose.
        assert _xp(twin_account, ProgressionReason.NOMINATION) == 10
        assert self._tagged_rows(twin_account) == []
        # The writer has the same fifty and the fifty-first, on a pose about a struggle.
        assert _xp(self.writer_account, ProgressionReason.NOMINATION) == 10
        assert self._tagged_rows() == [(3, "Nominated for good RP about a struggle")]
        assert _xp(self.writer_account) - _xp(twin_account) == 0 + 3

    def test_the_second_curve_counts_the_people_across_all_her_tagged_poses(self) -> None:
        other_tagged = InteractionFactory(persona=self.writer, scene=self.scene)
        plain_pose = InteractionFactory(persona=self.writer, scene=self.scene)
        self._struggle_on(self.pose)
        TaggedCheckFactory(character=self.sheet, interaction=other_tagged)
        of_both = AccountFactory()
        _cite(of_both, self.pose)
        _cite(of_both, other_tagged)
        _cite(AccountFactory(), self.pose)
        _cite(AccountFactory(), other_tagged)
        _cite(AccountFactory(), other_tagged)
        # People who nominated a plain pose of hers count on the regular curve alone.
        for _ in range(7):
            _cite(AccountFactory(), plain_pose)

        process_weekly_nominations(self.week)

        # Four people nominated a tagged pose: the 4 to 6 tier, the third, 3 + 2. It is one
        # award for the week, whatever the poses were about.
        assert self._tagged_rows() == [(5, "Nominated for good RP about a like or a struggle")]
        # All eleven count on the regular curve: the 11 to 16 tier, the fifth, 3 + 4.
        assert _xp(self.writer_account, ProgressionReason.NOMINATION) == 7

    def test_one_person_nominating_many_tagged_poses_is_one_nomination(self) -> None:
        friend = AccountFactory()
        for _ in range(3):
            pose = InteractionFactory(persona=self.writer, scene=self.scene)
            self._struggle_on(pose)
            _cite(friend, pose)

        process_weekly_nominations(self.week)

        assert self._tagged_rows() == [(3, "Nominated for good RP about a struggle")]

    def test_a_pose_about_a_goal_and_a_like_counts_once(self) -> None:
        TaggedCheckFactory(
            character=self.sheet,
            interaction=self.pose,
            goal=CharacterGoalFactory(character=self.sheet),
        )
        _cite(AccountFactory(), self.pose)
        _cite(AccountFactory(), self.pose)

        process_weekly_nominations(self.week)

        # Two people sit in the second tier: 3 + 1, paid once.
        assert self._tagged_rows() == [(4, "Nominated for good RP about a like or a goal")]

    def test_a_tag_with_no_roll_and_a_reverie_alone_earn_nothing(self) -> None:
        TaggedCheckFactory(character=self.sheet, interaction=self.pose, outcome=None)
        reverie_pose = InteractionFactory(persona=self.writer, scene=self.scene)
        TaggedCheckFactory(
            character=self.sheet, interaction=reverie_pose, quirk=None, reverie_spent=True
        )
        _cite(AccountFactory(), self.pose)
        _cite(AccountFactory(), reverie_pose)

        process_weekly_nominations(self.week)

        assert self._tagged_rows() == []

    def test_a_tagged_roll_nobody_nominated_earns_no_xp(self) -> None:
        TaggedCheckFactory(character=self.sheet, interaction=self.pose)
        _cite(AccountFactory(), InteractionFactory(persona=self.writer, scene=self.scene))

        process_weekly_nominations(self.week)

        assert self._tagged_rows() == []
        assert _xp(self.writer_account) == 5

    def test_a_second_run_pays_nothing_more(self) -> None:
        TaggedCheckFactory(character=self.sheet, interaction=self.pose)
        _cite(AccountFactory(), self.pose)

        process_weekly_nominations(self.week)
        process_weekly_nominations(self.week)

        assert self._tagged_rows() == [(3, "Nominated for good RP about a like")]

    def test_the_nominator_is_paid_nothing_whether_or_not_the_pose_is_tagged(self) -> None:
        TaggedCheckFactory(character=self.sheet, interaction=self.pose)
        plain_pose = InteractionFactory(persona=self.writer, scene=self.scene)
        of_the_tagged, _ = _player()
        of_the_plain, _ = _player()
        _cite(of_the_tagged, self.pose)
        _cite(of_the_plain, plain_pose)

        process_weekly_nominations(self.week)

        assert not XPTransaction.objects.filter(account=of_the_tagged).exists()
        assert not XPTransaction.objects.filter(account=of_the_plain).exists()

    def test_the_first_xp_is_the_config_number(self) -> None:
        QuirkConfig.objects.create(pk=SINGLETON_PK, tagged_check_first_xp=4)
        TaggedCheckFactory(character=self.sheet, interaction=self.pose)
        _cite(AccountFactory(), self.pose)
        _cite(AccountFactory(), self.pose)

        process_weekly_nominations(self.week)

        # Two people sit in the second tier: one above the first tier's 4.
        assert self._tagged_rows() == [(5, "Nominated for good RP about a like")]
