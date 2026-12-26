"""Fuzz: what a tagged check pays in the weekly run, and what a nominator learns (#5381).

The owner's card row, from the issue:

    Real Winners Quit: "The character gains development on a skill or specialization they
    successfully check for a Struggle. Each interaction gives 20 times (its nominations
    plus 1), up to 100 times the character's level a week."
    Its twin: "It works the same way for a Like."

his rulings:

    28. "a roll succeeds when its final result is Success or better ... A Partial Success
        neither earns nor costs."
    50. "A nominated interaction that carries a tagged check earns additional XP that
        tapers off. The XP is counted from the players who nominate it."
    27. "Staff and the characters an entry is shared with see the tag on the interaction.
        Nobody else sees it, even when the entry is public."

his correction of ruling 50 on 2026-12-06:

    "What I meant was that a regular nomination (ie an old school vote) that for any
    interaction, vs one for a goal or a quirk, are separate xp awards, with different
    diminishing returns. Like if someone has had 50 interactions nominated, that is on the
    far downward curve of xp. If then someone has another interaction with a struggle
    tagged, that's their 51st interaction nom, but first quirk/goal nom, so tiny + full"

and the rules nominations have had since #3738: the curve's tiers are 1 | 2-3 | 4-6 | 7-10
people and on, the first worth 3 and each tier after it one more; a nomination pays the
nominee, and "a nominee learns only the settled XP". So a reader who nominates a pose is
paid nothing for it and is shown nothing new, whether or not the pose carried a tag.

The oracles below are written from those sentences, never read back from the code. The
resonance a card adds to a marked act is a property of marking
(``test_attested_marking_properties``).
"""

from __future__ import annotations

from dataclasses import dataclass
import json

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIRequestFactory

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeSpecializationFactory,
    CheckTypeTraitFactory,
)
from world.checks.test_helpers import make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.game_clock.week_services import get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.mechanics.constants import (
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.constants import NominationTargetType
from world.progression.models import DevelopmentTransaction, Nomination, XPTransaction
from world.progression.services.nomination_processing import process_weekly_nominations
from world.progression.types import DevelopmentSource, ProgressionReason
from world.quirks.check_context import open_check_context, settle_check_context, tag_interaction
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import TaggedCheck
from world.quirks.rewards import process_weekly_tagged_development
from world.quirks.types import CheckContext
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.scenes.interaction_serializers import InteractionListSerializer
from world.skills.factories import (
    CharacterSpecializationValueFactory,
    SkillFactory,
    SpecializationFactory,
)
from world.traits.factories import CheckOutcomeFactory, StatTraitFactory

GOAL_TITLE = "goaltitlezq8"
QUIRK_NAME = "quirknamezq8"

SUCCESS_OR_BETTER = 1

#: One roll of the week: what it was about, where its final result landed, and how many
#: players nominated its interaction.
week_rolls = st.lists(
    st.tuples(
        st.sampled_from([QuirkKind.STRUGGLE, QuirkKind.LIKE]),
        st.integers(-2, 4),
        st.integers(0, 5),
    ),
    max_size=8,
)


def _outcome_at(level: int) -> object:
    return CheckOutcomeFactory(name=f"<result at {level}>", success_level=level)


class AWeekOfDevelopmentNeverPassesTheCap(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(
        level=st.integers(1, 4),
        struggle_card=st.sampled_from([0, 20, 35]),
        like_card=st.sampled_from([0, 20, 7]),
        rolls=week_rolls,
        holds_a_specialization=st.booleans(),
        runs=st.integers(1, 3),
    )
    # The card's own figures: 20 for a roll nobody nominated, 60 for one two players did.
    @example(
        level=1,
        struggle_card=20,
        like_card=0,
        rolls=[(QuirkKind.STRUGGLE, 1, 0), (QuirkKind.STRUGGLE, 1, 2)],
        holds_a_specialization=False,
        runs=1,
    )
    # Past the cap: three rolls at 60 each for a character of level 1.
    @example(
        level=1,
        struggle_card=20,
        like_card=20,
        rolls=[(QuirkKind.STRUGGLE, 2, 2), (QuirkKind.LIKE, 1, 2), (QuirkKind.STRUGGLE, 1, 2)],
        holds_a_specialization=True,
        runs=2,
    )
    @example(
        level=4,
        struggle_card=20,
        like_card=0,
        rolls=[
            (QuirkKind.STRUGGLE, -2, 1),
            (QuirkKind.STRUGGLE, -1, 1),
            (QuirkKind.STRUGGLE, 0, 1),
            (QuirkKind.STRUGGLE, 2, 0),
            (QuirkKind.STRUGGLE, 3, 0),
        ],
        holds_a_specialization=False,
        runs=1,
    )
    def test_the_week_pays_what_the_cards_owe_up_to_a_hundred_times_her_level(  # noqa: PLR0913
        self,
        level: int,
        struggle_card: int,
        like_card: int,
        rolls: list[tuple[str, int, int]],
        holds_a_specialization: bool,
        runs: int,
    ) -> None:
        """Given a character of any level holding either card or neither, a week of rolls
        about her likes and struggles landing anywhere from Critical Failure to the top
        tier, each nominated by any number of players, and the weekly run made once or
        several times: the development she is paid is what the cards owe, which is the
        card's points times (nominations plus 1) for each roll that ended in Success or
        better, and never more than 100 times her level. However the points are shared
        between the skill and a specialization she holds, they add up to the same."""
        TaggedCheck.flush_instance_cache()
        Nomination.flush_instance_cache()
        week = get_current_game_week()
        sheet = CharacterSheetFactory()
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        persona = PersonaFactory(character_sheet=sheet)
        skill = SkillFactory()
        check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check, trait=StatTraitFactory())
        CheckTypeTraitFactory(check_type=check, trait=skill)
        if holds_a_specialization:
            specialization = SpecializationFactory(parent_skill=skill)
            CheckTypeSpecializationFactory(check_type=check, specialization=specialization)
            CharacterSpecializationValueFactory(character=sheet, specialization=specialization)
        cards = {QuirkKind.STRUGGLE: struggle_card, QuirkKind.LIKE: like_card}
        if struggle_card:
            grant_lever(
                sheet,
                TAGGED_DEVELOPMENT_CATEGORY_NAME,
                TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
                struggle_card,
            )
        if like_card:
            grant_lever(
                sheet,
                TAGGED_DEVELOPMENT_CATEGORY_NAME,
                TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
                like_card,
            )
        quirks = {kind: QuirkFactory(character=sheet, kind=kind) for kind in cards}
        readers = [
            AccountFactory() for _ in range(max((people for _, _, people in rolls), default=0))
        ]
        for kind, landed, people in rolls:
            pose = InteractionFactory(persona=persona)
            TaggedCheckFactory(
                character=sheet,
                quirk=quirks[kind],
                outcome=_outcome_at(landed),
                check_type=check,
                interaction=pose,
            )
            for reader in readers[:people]:
                Nomination.objects.create(
                    nominator=reader,
                    game_week=week,
                    nominee=sheet,
                    target_type=NominationTargetType.INTERACTION,
                    target_id=pose.pk,
                )

        for _ in range(runs):
            process_weekly_tagged_development(week)

        paid = sum(
            DevelopmentTransaction.objects.filter(
                character_sheet=sheet, source=DevelopmentSource.TAGGED_CHECK
            ).values_list("amount", flat=True)
        )
        owed = sum(
            cards[kind] * (people + 1)
            for kind, landed, people in rolls
            if landed >= SUCCESS_OR_BETTER
        )
        assert paid <= 100 * level, (paid, level)
        assert paid == min(owed, 100 * level), (paid, owed, level)


@dataclass(frozen=True)
class Tagged:
    """How the writer's nominated pose was tagged."""

    with_goal: bool
    quirk_kind: str | None
    rolled: bool
    success_level: int
    holds_the_cards: bool


tagged_poses = st.builds(
    Tagged,
    with_goal=st.booleans(),
    quirk_kind=st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]),
    rolled=st.booleans(),
    success_level=st.integers(-2, 4),
    holds_the_cards=st.booleans(),
).filter(lambda case: case.with_goal or case.quirk_kind is not None)


def _player() -> tuple[object, object]:
    """A played character: the account and the persona its poses are written under."""
    account = AccountFactory()
    persona = PersonaFactory()
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    RosterTenureFactory(roster_entry=entry, player_data=PlayerDataFactory(account=account))
    return account, persona


def _cite(nominator: object, pose: object, week: object) -> None:
    Nomination.objects.create(
        nominator=nominator,
        game_week=week,
        nominee=pose.persona.character_sheet,
        target_type=NominationTargetType.INTERACTION,
        target_id=pose.pk,
    )


def _row_for(pose: object, account: object, persona: object) -> dict:
    """The feed row ``account`` is sent for ``pose``, as another player in the scene."""
    request = APIRequestFactory().get("/")
    request.user = account
    sheet = persona.character_sheet
    context = {
        "request": request,
        "character_sheet_ids": {sheet.pk},
        "viewer_sheet_ids": {sheet.pk},
        "viewer_sheet": sheet,
        "roster_entry_ids": set(),
        "persona_ids": {persona.pk},
        "is_staff": False,
    }
    return json.loads(
        json.dumps(dict(InteractionListSerializer(pose, context=context).data), default=str)
    )


def _ledger(account: object) -> list[tuple[int, str, str]]:
    """Everything ``account`` was paid in XP: the amount, the reason and the line."""
    return sorted(
        XPTransaction.objects.filter(account=account).values_list("amount", "reason", "description")
    )


class ANominatorLearnsNothingAboutATag(HypothesisTestCase):
    @settings(max_examples=25, deadline=None)
    @given(case=tagged_poses, people=st.integers(1, 3))
    def test_the_nominator_of_a_tagged_pose_reads_and_earns_what_the_nominator_of_a_plain_one_does(
        self, case: Tagged, people: int
    ) -> None:
        """Given a writer with two poses in one week, one that she tagged with a goal, a
        like or a struggle (rolled or not, landing anywhere, with or without the cards that
        pay for it) and one that she did not, each nominated by the same number of players
        who were each nominated once themselves: after the weekly run every nominator has
        been paid the same, nothing for the nomination they gave, and nothing for a tag.
        The row a nominator is sent for the tagged pose is exactly the row they were sent
        before the tag existed, names neither entry and carries no check context. Only
        the writer is paid for the tag, and only when it had a rolled result."""
        TaggedCheck.flush_instance_cache()
        Nomination.flush_instance_cache()
        XPTransaction.flush_instance_cache()
        week = get_current_game_week()
        scene = SceneFactory()
        writer_account, writer = _player()
        sheet = writer.character_sheet
        tagged_pose = InteractionFactory(persona=writer, scene=scene)
        plain_pose = InteractionFactory(persona=writer, scene=scene)
        if case.holds_the_cards:
            for target in (
                TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
                TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
            ):
                grant_lever(sheet, TAGGED_DEVELOPMENT_CATEGORY_NAME, target, 20)

        of_the_tagged = [_player() for _ in range(people)]
        of_the_plain = [_player() for _ in range(people)]
        for account, _persona in of_the_tagged:
            _cite(account, tagged_pose, week)
        for account, _persona in of_the_plain:
            _cite(account, plain_pose, week)
        # Each nominator wrote something the writer nominated, outside any scene, so each
        # has a nomination award of their own to compare.
        for _account, persona in (*of_the_tagged, *of_the_plain):
            _cite(writer_account, InteractionFactory(persona=persona, scene=None), week)

        before = [_row_for(tagged_pose, account, persona) for account, persona in of_the_tagged]

        goal = (
            CharacterGoalFactory(character=sheet, title=GOAL_TITLE, points=5)
            if case.with_goal
            else None
        )
        quirk = (
            QuirkFactory(character=sheet, kind=case.quirk_kind, name=QUIRK_NAME)
            if case.quirk_kind is not None
            else None
        )
        context = CheckContext(goal=goal, quirk=quirk)
        if case.rolled:
            check = CheckTypeFactory()
            CheckTypeTraitFactory(check_type=check, trait=SkillFactory())
            settle_check_context(
                open_check_context(sheet, context, check_type=check),
                make_check_result(case.success_level, check_type=check),
                interaction=tagged_pose,
            )
        else:
            tag_interaction(sheet, context, tagged_pose)

        tagged_rows = [
            _row_for(tagged_pose, account, persona) for account, persona in of_the_tagged
        ]
        assert tagged_rows == before, case

        process_weekly_nominations(week)
        process_weekly_tagged_development(week)

        ledgers = [_ledger(account) for account, _persona in (*of_the_tagged, *of_the_plain)]
        assert all(ledger == ledgers[0] for ledger in ledgers), (case, ledgers)
        for account, persona in (*of_the_tagged, *of_the_plain):
            assert not XPTransaction.objects.filter(
                account=account, reason=ProgressionReason.TAGGED_NOMINATION
            ).exists(), case
            assert not DevelopmentTransaction.objects.filter(
                character_sheet=persona.character_sheet
            ).exists(), case
        for account, persona in of_the_tagged:
            row = _row_for(tagged_pose, account, persona)
            sent = json.dumps(row)
            assert row["check_context"] is None, (case, row["check_context"])
            assert GOAL_TITLE not in sent, case
            assert QUIRK_NAME not in sent, case

        # The writer alone is paid for the tag: one second award for her week, whatever
        # the roll was about, and only for a roll.
        paid_for_the_tag = XPTransaction.objects.filter(
            account=writer_account, reason=ProgressionReason.TAGGED_NOMINATION
        ).count()
        assert paid_for_the_tag == (1 if case.rolled else 0), (case, paid_for_the_tag)


#: How many readers there are to nominate the writer in one week.
READERS = 8

#: What the nomination curve pays for a number of people, from the reviewer's tiers
#: (1 | 2-3 | 4-6 | 7-10) with the first worth 3. Written out, never asked of the code.
CURVE_FROM_THREE = {0: 0, 1: 3, 2: 4, 3: 4, 4: 5, 5: 5, 6: 5, 7: 6, 8: 6}

reader_sets = st.frozensets(st.integers(0, READERS - 1))


@dataclass(frozen=True)
class TaggedPose:
    """One pose the writer tagged: what it was about, whether it rolled, and which of
    the week's readers nominated it."""

    with_goal: bool
    quirk_kind: str | None
    rolled: bool
    readers: frozenset[int]


weeks_of_tagged_poses = st.lists(
    st.builds(
        TaggedPose,
        with_goal=st.booleans(),
        quirk_kind=st.sampled_from([None, QuirkKind.LIKE, QuirkKind.STRUGGLE]),
        rolled=st.booleans(),
        readers=reader_sets,
    ).filter(lambda pose: pose.with_goal or pose.quirk_kind is not None),
    max_size=4,
)


class TheSecondNominationAwardCountsPeopleAndNothingElse(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(poses=weeks_of_tagged_poses, of_a_plain_pose=reader_sets, runs=st.integers(1, 2))
    # The owner's example in small: seven people and eight both sit in the 7 to 10 tier, so
    # the eighth adds nothing to the regular award and, as the first to nominate a pose
    # about a struggle, brings the whole first step of the second.
    @example(
        poses=[TaggedPose(False, QuirkKind.STRUGGLE, True, frozenset({7}))],
        of_a_plain_pose=frozenset(range(7)),
        runs=1,
    )
    # One reader, three poses, five entries between them: still one person.
    @example(
        poses=[
            TaggedPose(True, QuirkKind.STRUGGLE, True, frozenset({0})),
            TaggedPose(True, QuirkKind.LIKE, True, frozenset({0})),
            TaggedPose(True, None, True, frozenset({0})),
        ],
        of_a_plain_pose=frozenset(),
        runs=2,
    )
    def test_the_second_award_is_the_curve_at_the_people_who_nominated_a_rolled_tagged_pose(
        self, poses: list[TaggedPose], of_a_plain_pose: frozenset[int], runs: int
    ) -> None:
        """Given a writer with any number of poses in one week that she said were about a
        goal, a like, a struggle, or a goal and one of the others, some of them tags with
        no roll, each nominated by any of eight readers, and a plain pose nominated by any
        of the same readers, with the weekly run made once or twice: her regular award is
        the curve at every reader who nominated anything of hers, tagged or not. Her
        second award is the curve, from the same first step, at the readers who nominated
        a pose with a rolled tag, each reader counted once. It is paid as one award, so
        the same readers pay the same whether they nominated one pose about one entry or
        several poses about several, and there is no award when there are no such
        readers."""
        TaggedCheck.flush_instance_cache()
        Nomination.flush_instance_cache()
        XPTransaction.flush_instance_cache()
        week = get_current_game_week()
        writer_account, writer = _player()
        sheet = writer.character_sheet
        readers = [AccountFactory() for _ in range(READERS)]
        goal = CharacterGoalFactory(character=sheet)
        quirks = {
            kind: QuirkFactory(character=sheet, kind=kind)
            for kind in (QuirkKind.LIKE, QuirkKind.STRUGGLE)
        }
        for tagged in poses:
            pose = InteractionFactory(persona=writer, scene=None)
            TaggedCheckFactory(
                character=sheet,
                interaction=pose,
                goal=goal if tagged.with_goal else None,
                quirk=quirks[tagged.quirk_kind] if tagged.quirk_kind is not None else None,
                **({} if tagged.rolled else {"outcome": None}),
            )
            for reader in tagged.readers:
                _cite(readers[reader], pose, week)
        plain_pose = InteractionFactory(persona=writer, scene=None)
        for reader in of_a_plain_pose:
            _cite(readers[reader], plain_pose, week)

        for _ in range(runs):
            process_weekly_nominations(week)

        everyone = set(of_a_plain_pose).union(*(tagged.readers for tagged in poses))
        of_a_rolled_tag = set().union(*(tagged.readers for tagged in poses if tagged.rolled))
        regular = list(
            XPTransaction.objects.filter(
                account=writer_account, reason=ProgressionReason.NOMINATION
            ).values_list("amount", flat=True)
        )
        second = list(
            XPTransaction.objects.filter(
                account=writer_account, reason=ProgressionReason.TAGGED_NOMINATION
            ).values_list("amount", flat=True)
        )
        assert regular == ([CURVE_FROM_THREE[len(everyone)]] if everyone else []), (
            poses,
            of_a_plain_pose,
            regular,
        )
        assert second == ([CURVE_FROM_THREE[len(of_a_rolled_tag)]] if of_a_rolled_tag else []), (
            poses,
            of_a_plain_pose,
            second,
        )
