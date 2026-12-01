"""Fuzz: what a check card says is what the roll resolves on (#5373).

The card is built by ``describe_check`` and the roll by ``perform_check_with_modifiers``, from
the same inputs. The property is generated over difficulties from nothing to far above any
rank and over sets of modifiers on the roller, positive and negative, of every kind a card
counts. The seeded check tables (rank ladder and the fifteen named result charts) live once
in ``setUpTestData`` (a Hypothesis test's own ``setUp`` runs outside any transaction, so it
would leak rows between examples).
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.display import describe_check
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check_with_modifiers
from world.checks.types import ModifierContribution
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.covenants.perks.context import SituationContext
from world.magic.factories import ThreadFactory
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneCheckModifier
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import ResultChart

#: Every kind of modifier a roller can carry, as the whole enum: a kind added later is
#: generated over without anyone naming it here.
KINDS = tuple(ModifierSourceKind)

#: Difficulty in points: nothing, through every rank of the seeded ladder, to above its top.
difficulties = st.integers(min_value=0, max_value=600)

#: A modifier the roller carries: its kind, and its worth in points (a penalty is negative).
contributions = st.lists(
    st.tuples(st.sampled_from(KINDS), st.integers(min_value=-60, max_value=120)),
    max_size=4,
)
extra_points = st.integers(min_value=-60, max_value=120)


class TheCardIsTheChartTheRollResolvesOn(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="<roller>")
        CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")
        # A vow perk that adds 40 points to every check its holder rolls: level 11's width
        # is 8 points and the perk is five tenths of a width times ten.
        role = CovenantRoleFactory()
        CharacterCovenantRoleFactory(
            character_sheet=cls.character.character_sheet,
            covenant=CovenantFactory(),
            covenant_role=role,
            engaged=True,
        )
        VowSituationalPerkFactory(
            covenant_role=role,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=50,
            check_type=None,
        )
        ThreadFactory(owner=cls.character.character_sheet, level=110, as_covenant_role_thread=role)
        cls.situation_ctx = SituationContext(
            holder=cls.character.character_sheet,
            subject=cls.character.character_sheet,
            target=None,
            resolution=None,
        )
        cls.scene = SceneFactory()
        SceneCheckModifier.objects.create(
            scene=cls.scene, check_type=cls.check_type, modifier_value=-25
        )
        cls.sheetless = CharacterFactory(db_key="<sheetless roller>")

    @staticmethod
    def _labelled(rows: list[tuple[str, int]]) -> list[ModifierContribution]:
        return [
            ModifierContribution(source_kind=kind, source_label=f"<modifier {index}>", value=value)
            for index, (kind, value) in enumerate(rows)
        ]

    @given(difficulties, contributions, extra_points)
    @example(0, [], 0)
    @example(18, [], 0)
    @example(600, [], 0)
    @example(40, [(ModifierSourceKind.CONDITION, 120)], -60)
    @settings(max_examples=60, deadline=None)
    def test_the_word_and_gap_on_a_card_are_the_chart_the_roll_resolves_on(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """The word and gap on a card are the chart the roll resolves on (rules 2 and 3)."""
        card = describe_check(
            self.character,
            self.check_type,
            difficulty,
            extra_modifiers=extra,
            extra_contributions=self._labelled(rows),
        )
        result = perform_check_with_modifiers(
            self.character,
            self.check_type,
            difficulty,
            extra,
            extra_contributions=self._labelled(rows),
        )

        assert result.chart is not None
        assert card.rank_gap == result.rank_difference
        assert card.difficulty_word == result.chart.name

    @given(difficulties, contributions, extra_points)
    @example(18, [], 0)
    @example(60, [(ModifierSourceKind.CONDITION, 5)], 0)
    @settings(max_examples=40, deadline=None)
    def test_a_situational_perk_in_force_moves_the_card_as_it_moves_the_roll(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """The word and gap on a card are the chart the roll resolves on, perk points too."""
        card = describe_check(
            self.character,
            self.check_type,
            difficulty,
            extra_modifiers=extra,
            extra_contributions=self._labelled(rows),
            situation_ctx=self.situation_ctx,
        )
        result = perform_check_with_modifiers(
            self.character,
            self.check_type,
            difficulty,
            extra,
            situation_ctx=self.situation_ctx,
            extra_contributions=self._labelled(rows),
        )

        assert result.chart is not None
        assert card.rank_gap == result.rank_difference
        assert card.difficulty_word == result.chart.name

    @given(difficulties, contributions, extra_points)
    @example(18, [], 0)
    @settings(max_examples=40, deadline=None)
    def test_a_scene_and_its_surroundings_count_on_the_card_as_on_the_roll(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """The word and gap on a card are the chart the roll resolves on, scene included."""
        card = describe_check(
            self.character,
            self.check_type,
            difficulty,
            extra_modifiers=extra,
            extra_contributions=self._labelled(rows),
            scene=self.scene,
        )
        result = perform_check_with_modifiers(
            self.character,
            self.check_type,
            difficulty,
            extra,
            scene=self.scene,
            extra_contributions=self._labelled(rows),
        )

        assert result.chart is not None
        assert card.rank_gap == result.rank_difference
        assert card.difficulty_word == result.chart.name

    @given(difficulties, contributions, extra_points)
    @example(18, [], 0)
    @example(40, [(ModifierSourceKind.CAPABILITY, 30)], 0)
    @settings(max_examples=40, deadline=None)
    def test_a_roller_with_no_sheet_counts_every_extra_point_on_the_card_as_on_the_roll(
        self, difficulty: int, rows: list[tuple[str, int]], extra: int
    ) -> None:
        """The word and gap on a card are the chart the roll resolves on, with no sheet."""
        card = describe_check(
            self.sheetless,
            self.check_type,
            difficulty,
            extra_modifiers=extra,
            extra_contributions=self._labelled(rows),
        )
        result = perform_check_with_modifiers(
            self.sheetless,
            self.check_type,
            difficulty,
            extra,
            extra_contributions=self._labelled(rows),
        )

        assert result.chart is not None
        assert card.rank_gap == result.rank_difference
        assert card.difficulty_word == result.chart.name
