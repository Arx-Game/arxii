"""What a tagged check pays beyond the roll (#5381 rulings 28 and 53, call 93).

The owner's card rows, from the issue:

    Real Winners Quit: "The character gains development on a skill or specialization they
    successfully check for a Struggle. Each interaction gives 20 times (its nominations
    plus 1), up to 100 times the character's level a week."
    Its twin: "It works the same way for a Like."

and the rulings: "Development points that a card gives for a tagged check are paid in the
weekly run and never at the roll" (53); "a roll succeeds when its final result is Success
or better ... A Partial Success neither earns nor costs" (28).

The XP award of a nominated tagged check is tested with the nomination settlement that
pays it (``world.progression.tests.test_nomination_processing``). The resonance a card adds
to a marked act is at the bottom of this module.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeSpecializationFactory,
    CheckTypeTraitFactory,
)
from world.checks.test_helpers import make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.magic.factories import RecordedActFactory
from world.mechanics.constants import (
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
    TAGGED_RESONANCE_CATEGORY_NAME,
    TAGGED_RESONANCE_GOAL_TARGET_NAME,
    TAGGED_RESONANCE_QUIRK_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.progression.constants import NominationTargetType
from world.progression.models import DevelopmentPoints, DevelopmentTransaction, Nomination
from world.progression.types import DevelopmentSource
from world.quirks.check_context import open_check_context, settle_check_context
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory, TaggedCheckFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig, TaggedCheck
from world.quirks.rewards import (
    developed_by_check,
    process_weekly_tagged_development,
    tagged_development_weekly_cap,
    tagged_resonance_bonus,
    weekly_tagged_development_task,
)
from world.quirks.types import CheckContext
from world.scenes.factories import InteractionFactory, PersonaFactory
from world.skills.factories import (
    CharacterSpecializationValueFactory,
    SkillFactory,
    SpecializationFactory,
)
from world.skills.models import CharacterSpecializationValue
from world.traits.factories import StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome

REAL_WINNERS_QUIT = 20


class _AWeekOfTaggedRolls(TestCase):
    """One character with a struggle and a like, and a check that weighs one skill."""

    def setUp(self) -> None:
        TaggedCheck.flush_instance_cache()
        Nomination.flush_instance_cache()
        self.week = get_current_game_week()
        self.sheet = CharacterSheetFactory()
        self.persona = PersonaFactory(character_sheet=self.sheet)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.skill = SkillFactory(name="Persuasion (tagged development test)")
        self.check = CheckTypeFactory(name="Persuade (tagged development test)")
        CheckTypeTraitFactory(check_type=self.check, trait=StatTraitFactory())
        CheckTypeTraitFactory(check_type=self.check, trait=self.skill)

    def holds(self, target: str, points: int = REAL_WINNERS_QUIT) -> None:
        grant_lever(self.sheet, TAGGED_DEVELOPMENT_CATEGORY_NAME, target, points)

    def rolled(self, landing: str = "Success", *, quirk=None, nominated_by: int = 0, **kwargs):
        """A roll about ``quirk`` (her struggle unless told) on a pose of its own."""
        pose = InteractionFactory(persona=self.persona)
        record = TaggedCheckFactory(
            character=self.sheet,
            quirk=quirk or self.struggle,
            outcome=ensure_canonical_check_outcome(landing),
            check_type=self.check,
            interaction=pose,
            **kwargs,
        )
        for _ in range(nominated_by):
            Nomination.objects.create(
                nominator=AccountFactory(),
                game_week=self.week,
                nominee=self.sheet,
                target_type=NominationTargetType.INTERACTION,
                target_id=pose.pk,
            )
        return record

    def paid(self) -> list[tuple[str, int]]:
        """Each development payment the cards made her: the trait's name and the points."""
        return [
            (row.trait.name, row.amount)
            for row in DevelopmentTransaction.objects.filter(
                character_sheet=self.sheet, source=DevelopmentSource.TAGGED_CHECK
            ).order_by("pk")
        ]

    def earned(self, skill=None) -> int:
        row = DevelopmentPoints.objects.filter(
            character_sheet=self.sheet, trait=skill or self.skill
        ).first()
        return row.total_earned if row is not None else 0


class RealWinnersQuitTest(_AWeekOfTaggedRolls):
    def test_a_success_nobody_nominated_pays_the_card_once_to_the_skill(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.rolled()

        assert process_weekly_tagged_development(self.week) == 20

        # The skill, never the stat the check also weighs.
        assert self.paid() == [(self.skill.name, 20)]
        assert self.earned() == 20
        (row,) = DevelopmentTransaction.objects.filter(source=DevelopmentSource.TAGGED_CHECK)
        assert row.description == "Successful check about a struggle"

    def test_each_nomination_pays_the_card_once_more(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.rolled(nominated_by=2)

        process_weekly_tagged_development(self.week)

        # 20 times (2 nominations plus 1).
        assert self.paid() == [(self.skill.name, 60)]

    def test_only_a_success_or_better_pays(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        for landing in ("Critical Failure", "Failure", "Partial Success"):
            self.rolled(landing, nominated_by=1)
        self.rolled("Critical Success")
        self.rolled("Spectacular Success")

        process_weekly_tagged_development(self.week)

        assert self.paid() == [(self.skill.name, 20), (self.skill.name, 20)]

    def test_a_like_is_paid_by_its_own_card_and_a_goal_by_none(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.rolled(quirk=self.like)
        TaggedCheckFactory(
            character=self.sheet,
            quirk=None,
            goal=CharacterGoalFactory(character=self.sheet),
            check_type=self.check,
        )

        process_weekly_tagged_development(self.week)
        assert self.paid() == []

        # With the twin held, next week's roll about the like pays.
        self.week = advance_game_week()
        self.holds(TAGGED_DEVELOPMENT_LIKE_TARGET_NAME, 15)
        self.rolled(quirk=self.like, game_week=self.week)
        process_weekly_tagged_development(self.week)
        assert self.paid() == [(self.skill.name, 15)]
        (row,) = DevelopmentTransaction.objects.filter(source=DevelopmentSource.TAGGED_CHECK)
        assert row.description == "Successful check about a like"

    def test_a_character_with_no_card_is_paid_nothing(self) -> None:
        self.rolled(nominated_by=3)

        assert process_weekly_tagged_development(self.week) == 0
        assert self.paid() == []

    def test_a_tag_with_no_roll_pays_nothing(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        TaggedCheckFactory(
            character=self.sheet,
            quirk=self.struggle,
            outcome=None,
            interaction=InteractionFactory(persona=self.persona),
        )

        assert process_weekly_tagged_development(self.week) == 0

    def test_a_week_pays_at_most_a_hundred_times_her_level(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.holds(TAGGED_DEVELOPMENT_LIKE_TARGET_NAME)
        # No class level reads as level 1: 100 for the week, likes and struggles together.
        assert tagged_development_weekly_cap(self.sheet) == 100
        self.rolled(nominated_by=2)
        self.rolled(quirk=self.like, nominated_by=2)
        self.rolled(nominated_by=2)

        assert process_weekly_tagged_development(self.week) == 100

        # Oldest first: 60, then the 40 that is left, then nothing.
        assert self.paid() == [(self.skill.name, 60), (self.skill.name, 40)]

    def test_the_cap_follows_her_level_and_the_config_number(self) -> None:
        CharacterClassLevelFactory(character=self.sheet, level=3, is_primary=True)
        assert tagged_development_weekly_cap(self.sheet) == 300

        QuirkConfig.objects.create(pk=SINGLETON_PK, tagged_development_cap_per_level=10)
        assert tagged_development_weekly_cap(self.sheet) == 30

    def test_a_second_run_pays_nothing_more(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.rolled(nominated_by=1)

        assert process_weekly_tagged_development(self.week) == 40
        assert process_weekly_tagged_development(self.week) == 0

        assert self.paid() == [(self.skill.name, 40)]
        assert not TaggedCheck.objects.filter(development_settled=False).exists()

    def test_a_card_gained_after_the_run_pays_nothing_for_the_settled_week(self) -> None:
        self.rolled()
        process_weekly_tagged_development(self.week)

        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)

        assert process_weekly_tagged_development(self.week) == 0

    def test_the_weekly_task_pays_the_week_that_just_ended(self) -> None:
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME)
        self.rolled()
        advance_game_week()
        # A roll of the new week waits for its own week to end.
        self.rolled(game_week=get_current_game_week())

        weekly_tagged_development_task()

        assert self.paid() == [(self.skill.name, 20)]
        assert TaggedCheck.objects.filter(development_settled=False).count() == 1


class WhatARollCheckedTest(_AWeekOfTaggedRolls):
    def test_a_specialization_she_holds_shares_the_points_with_the_skill(self) -> None:
        held = SpecializationFactory(parent_skill=self.skill, name="Haggling")
        not_held = SpecializationFactory(parent_skill=self.skill, name="Oratory")
        CheckTypeSpecializationFactory(check_type=self.check, specialization=held)
        CheckTypeSpecializationFactory(check_type=self.check, specialization=not_held)
        CharacterSpecializationValueFactory(character=self.sheet, specialization=held, value=10)
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME, 5)

        assert developed_by_check(self.sheet, self.check) == [self.skill, held]

        self.rolled()
        process_weekly_tagged_development(self.week)

        # 5 shared between two: the odd point goes to the skill, which comes first.
        assert self.earned() == 3
        value = CharacterSpecializationValue.objects.get(character=self.sheet, specialization=held)
        assert value.development_points == 2
        # A specialization's payment is recorded against its parent skill, and names it.
        assert sorted(
            DevelopmentTransaction.objects.filter(
                character_sheet=self.sheet, source=DevelopmentSource.TAGGED_CHECK
            ).values_list("trait__name", "amount", "description")
        ) == [
            (self.skill.name, 2, "Successful check about a struggle: Haggling"),
            (self.skill.name, 3, "Successful check about a struggle"),
        ]
        assert not CharacterSpecializationValue.objects.filter(specialization=not_held).exists()

    def test_two_skills_are_ordered_heaviest_first(self) -> None:
        light = SkillFactory(name="Etiquette (tagged development test)")
        CheckTypeTraitFactory(check_type=self.check, trait=light, weight=Decimal("0.5"))

        assert developed_by_check(self.sheet, self.check) == [self.skill, light]

    def test_a_check_that_weighs_no_skill_pays_nothing_and_uses_none_of_the_cap(self) -> None:
        no_skill = CheckTypeFactory(name="Raw stat (tagged development test)")
        CheckTypeTraitFactory(check_type=no_skill, trait=StatTraitFactory())
        self.holds(TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME, 100)
        TaggedCheckFactory(character=self.sheet, quirk=self.struggle, check_type=no_skill)
        self.rolled()

        process_weekly_tagged_development(self.week)

        assert self.paid() == [(self.skill.name, 100)]

    def test_the_record_keeps_the_check_the_roll_made(self) -> None:
        opened = open_check_context(
            self.sheet, CheckContext(quirk=self.like), check_type=self.check
        )

        record = settle_check_context(opened, make_check_result(1, check_type=self.check))

        assert record is not None
        assert record.check_type == self.check
        assert record.development_settled is False


class TaggedResonanceBonusTest(TestCase):
    """Voracious and Rapacious: "When a check tagged with a quirk gives resonance, the
    character gains one more point"; "Voracious and Rapacious can both apply to one
    check"; "one extra point a rank, once for the interaction". The mark that pays it is
    proved in ``integration_tests.fuzz.test_attested_marking_properties``."""

    def setUp(self) -> None:
        TaggedCheck.flush_instance_cache()
        self.sheet = CharacterSheetFactory()
        self.act = RecordedActFactory(character_sheet=self.sheet)

    def voracious(self, rank: int = 1) -> None:
        grant_lever(
            self.sheet, TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_QUIRK_TARGET_NAME, rank
        )

    def rapacious(self, rank: int = 1) -> None:
        grant_lever(
            self.sheet, TAGGED_RESONANCE_CATEGORY_NAME, TAGGED_RESONANCE_GOAL_TARGET_NAME, rank
        )

    def test_an_act_no_tagged_roll_recorded_adds_nothing(self) -> None:
        self.voracious()
        self.rapacious()
        # A tagged roll of hers that recorded no act, and one that recorded another act.
        TaggedCheckFactory(character=self.sheet)
        TaggedCheckFactory(
            character=self.sheet, recorded_act=RecordedActFactory(character_sheet=self.sheet)
        )

        assert tagged_resonance_bonus(self.act) == 0

    def test_a_roll_about_a_quirk_adds_voracious_and_not_rapacious(self) -> None:
        self.voracious(2)
        self.rapacious(5)
        TaggedCheckFactory(character=self.sheet, recorded_act=self.act)

        assert tagged_resonance_bonus(self.act) == 2

    def test_a_roll_about_a_goal_adds_rapacious_and_not_voracious(self) -> None:
        self.voracious(5)
        self.rapacious(1)
        TaggedCheckFactory(
            character=self.sheet,
            quirk=None,
            goal=CharacterGoalFactory(character=self.sheet),
            recorded_act=self.act,
        )

        assert tagged_resonance_bonus(self.act) == 1

    def test_a_roll_about_both_adds_both(self) -> None:
        self.voracious(1)
        self.rapacious(1)
        TaggedCheckFactory(
            character=self.sheet,
            goal=CharacterGoalFactory(character=self.sheet),
            recorded_act=self.act,
        )

        assert tagged_resonance_bonus(self.act) == 2

    def test_a_character_with_neither_card_gains_nothing(self) -> None:
        TaggedCheckFactory(
            character=self.sheet,
            goal=CharacterGoalFactory(character=self.sheet),
            recorded_act=self.act,
        )

        assert tagged_resonance_bonus(self.act) == 0

    def test_a_record_that_only_spent_a_reverie_adds_nothing(self) -> None:
        self.voracious()
        self.rapacious()
        TaggedCheckFactory(
            character=self.sheet, quirk=None, reverie_spent=True, recorded_act=self.act
        )

        assert tagged_resonance_bonus(self.act) == 0
