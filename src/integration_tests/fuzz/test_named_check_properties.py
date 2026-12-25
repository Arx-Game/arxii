"""Fuzz: the checks the game rolls by name (#5697).

- A security situation rolls one named check (#2180). Breaking in and escaping through a window
  both roll Athletics (#2757), "strength for breaking, agility for escaping". The caller's
  difficulty and modifiers reach the roll as given.
- Perception has "the single AD&D-style perception check" (#2997), "at the points ``word`` asks
  at ``level``" (#5405), less what makes the face easier to read (#5337).
- A roll made at a given level replaces the roller's own level and "never adds to" it (#2707).
"""

from __future__ import annotations

from django.test import override_settings
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import SecurityCheckKind
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.perception_services import resolve_perception_check
from world.checks.security_services import resolve_security_check
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.scenes.action_constants import DifficultyChoice
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.security_checks import seed_security_check_content
from world.seeds.stealth_checks import seed_stealth_check_content
from world.skills.factories import CharacterSpecializationValueFactory
from world.skills.models import Specialization
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.traits.models import CharacterTraitValue, PointConversionRange, Trait, TraitType

#: The written table: each situation, the check it rolls and the stat it rolls on, if named.
SECURITY = {
    SecurityCheckKind.SNEAK: ("Stealth", None),
    SecurityCheckKind.LOCKPICK: ("Lockpick", None),
    SecurityCheckKind.BREAK_AND_ENTER: ("Athletics", "strength"),
    SecurityCheckKind.ESCAPE_THROUGH_WINDOW: ("Athletics", "agility"),
    SecurityCheckKind.GUARD_DETECTION: ("Guard Detection", None),
}

MAX_LEVEL = 20


@override_settings(SEED_SAMPLE_CONTENT=True)
class ASecuritySituationRollsItsNamedCheck(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        with override_settings(SEED_SAMPLE_CONTENT=True):
            seed_check_resolution_tables()
            seed_stealth_check_content()
            seed_security_check_content()

    def test_each_situation_rolls_its_written_check_on_its_written_stat(self) -> None:
        character = CharacterSheetFactory().character
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)

        assert set(SECURITY) == set(SecurityCheckKind)
        for kind, (name, stat) in SECURITY.items():
            with self.subTest(kind=kind), force_check_outcome(landed) as roll:
                result = resolve_security_check(kind, character)

                assert result.check_type.name == roll.check_type.name == name
                assert [call.stat_override for call in roll.calls] == [stat]

    @settings(max_examples=25)
    @given(
        kind=st.sampled_from(list(SecurityCheckKind)),
        difficulty=st.integers(-50, 200),
        modifiers=st.integers(-30, 30),
        agility=st.integers(10, 50),
    )
    @example(kind=SecurityCheckKind.LOCKPICK, difficulty=42, modifiers=0, agility=30)
    @example(kind=SecurityCheckKind.SNEAK, difficulty=0, modifiers=15, agility=30)
    @example(kind=SecurityCheckKind.GUARD_DETECTION, difficulty=25, modifiers=-5, agility=30)
    def test_the_callers_difficulty_and_modifiers_reach_the_roll_as_given(
        self, kind: SecurityCheckKind, difficulty: int, modifiers: int, agility: int
    ) -> None:
        sheet = CharacterSheetFactory()
        CharacterTraitValue.objects.create(
            character=sheet, trait=Trait.objects.get(name="agility"), value=agility
        )
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)

        with force_check_outcome(landed) as plain:
            bare = resolve_security_check(kind, sheet.character)
        with force_check_outcome(landed) as roll:
            result = resolve_security_check(
                kind, sheet.character, target_difficulty=difficulty, extra_modifiers=modifiers
            )

        assert (plain.target_difficulty, roll.target_difficulty) == (0, difficulty)
        assert result.total_points == bare.total_points + modifiers

    @given(
        kind=st.sampled_from(list(SecurityCheckKind)),
        missing=st.sampled_from(["switched off", "not there"]),
    )
    @example(kind=SecurityCheckKind.LOCKPICK, missing="not there")
    @example(kind=SecurityCheckKind.LOCKPICK, missing="switched off")
    def test_a_check_that_is_missing_or_switched_off_is_named_in_the_refusal(
        self, kind: SecurityCheckKind, missing: str
    ) -> None:
        name, _stat = SECURITY[kind]
        check_type = CheckType.objects.get(name=name)
        if missing == "switched off":
            check_type.is_active = False
        else:
            check_type.name = "<some other check>"
        check_type.save()

        with self.assertRaisesRegex(ValueError, name):
            resolve_security_check(kind, CharacterSheetFactory().character)

    @settings(max_examples=25)
    @given(value=st.integers(1, 100))
    @example(value=30)
    def test_training_at_locks_helps_at_a_lock_and_nowhere_else(self, value: int) -> None:
        sheet = CharacterSheetFactory()
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)

        def helped() -> set[SecurityCheckKind]:
            kinds = set()
            for kind in SecurityCheckKind:
                with force_check_outcome(landed):
                    if resolve_security_check(kind, sheet.character).specialization_points > 0:
                        kinds.add(kind)
            return kinds

        assert helped() == set()

        CharacterSpecializationValueFactory(
            character=sheet,
            specialization=Specialization.objects.get(
                name="Lockpicking", parent_skill__name="Skulduggery"
            ),
            value=value,
        )

        assert helped() == {SecurityCheckKind.LOCKPICK}

    @settings(max_examples=25)
    @given(strength=st.integers(10, 50), agility=st.integers(10, 50))
    @example(strength=50, agility=10)
    @example(strength=10, agility=50)
    def test_breaking_in_is_strength_and_the_window_is_agility(
        self, strength: int, agility: int
    ) -> None:
        sheet = CharacterSheetFactory()
        for name, value in (("strength", strength), ("agility", agility)):
            CharacterTraitValue.objects.create(
                character=sheet, trait=Trait.objects.get(name=name), value=value
            )
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)

        points = {}
        for kind in (SecurityCheckKind.BREAK_AND_ENTER, SecurityCheckKind.ESCAPE_THROUGH_WINDOW):
            with force_check_outcome(landed):
                points[kind] = resolve_security_check(kind, sheet.character).trait_points

        # Each point of either stat is worth one, so the two rolls differ as the stats do.
        breaking, escaping = points.values()
        assert breaking - escaping == strength - agility


class ThePerceptionCheck(HypothesisTestCase):
    """At level 1 on the standard ladder Normal asks 0 and Easy asks -26."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        PointConversionRange.objects.create(
            trait_type=TraitType.SKILL, min_value=1, max_value=100, points_per_level=1
        )
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)

    @settings(max_examples=25)
    @given(
        asked=st.sampled_from([(None, 0), (DifficultyChoice.EASY, -26)]),
        ease=st.integers(0, 40),
        active=st.booleans(),
        trained=st.booleans(),
    )
    @example(asked=(None, 0), ease=0, active=True, trained=True)
    @example(asked=(DifficultyChoice.EASY, -26), ease=0, active=True, trained=False)
    @example(asked=(DifficultyChoice.EASY, -26), ease=0, active=True, trained=True)
    @example(asked=(None, 0), ease=5, active=True, trained=False)
    @example(asked=(None, 0), ease=0, active=False, trained=False)
    def test_the_word_at_the_level_less_the_ease_is_what_she_rolls_against(
        self, asked: tuple[str | None, int], ease: int, active: bool, trained: bool
    ) -> None:
        word, points = asked
        check_type = CheckType.objects.get(name=PERCEPTION_CHECK_TYPE_NAME)
        check_type.is_active = active
        check_type.save()
        sheet = CharacterSheetFactory()
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)
        words = {} if word is None else {"word": word}
        if trained:
            # "``specialization``: optional owned specialization to fold into the roll".
            value = CharacterSpecializationValueFactory(character=sheet, value=30)
            words["specialization"] = value.specialization

        if not active:
            with self.assertRaisesRegex(ValueError, PERCEPTION_CHECK_TYPE_NAME):
                resolve_perception_check(sheet, level=1, ease=ease, **words)
            return
        with force_check_outcome(landed) as roll:
            result = resolve_perception_check(sheet, level=1, ease=ease, **words)

        assert roll.check_type == check_type
        assert roll.target_difficulty == points - ease
        assert result.outcome == landed
        assert (result.specialization_points > 0) is trained


class ARollMadeAtAGivenLevel(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()

    @settings(max_examples=25)
    @given(own=st.integers(1, MAX_LEVEL), given_level=st.integers(1, MAX_LEVEL))
    @example(own=1, given_level=15)
    @example(own=15, given_level=1)
    def test_it_replaces_her_own_level_and_never_adds_to_it(
        self, own: int, given_level: int
    ) -> None:
        check_type = CheckTypeFactory()
        landed = CheckOutcomeFactory(name="<landed>", success_level=1)
        character_class = CharacterClassFactory()
        roller, peer = CharacterSheetFactory(), CharacterSheetFactory()
        for sheet, level in ((roller, own), (peer, given_level)):
            CharacterClassLevelFactory(
                character=sheet, character_class=character_class, level=level
            )
            sheet.invalidate_class_level_cache()

        of_that_level = perform_check(peer.character, check_type)
        rolled = perform_check(roller.character, check_type, level_override=given_level)
        with force_check_outcome(landed):
            forced = perform_check(roller.character, check_type, level_override=given_level)

        for at_the_level in (rolled, forced):
            assert at_the_level.level_points == of_that_level.level_points
            assert at_the_level.total_points == of_that_level.total_points
