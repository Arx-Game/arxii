"""Fuzz: an outcome nobody has discovered keeps its name out of every payload (#5373).

The maintainer's rule, from the issue:

    8. "Probably blank/clearly hidden. I'd say it'd appear, person gets achievement/discovery,
    everyone sees."

A pool of outcomes spans the success levels. A generated share of them give a condition
whose discovery achievement nobody has earned; the rest give ordinary conditions. Every
outcome has its own generated label. The property reads the check card and the wheel for a
roll that landed on an ordinary outcome and looks for the labels and condition names of the
undiscovered ones anywhere in what a client receives. The seeded check tables live once in
``setUpTestData``; the pool's rows are made inside each example, which the test case rolls
back.
"""

from __future__ import annotations

from dataclasses import asdict
import json
import string

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.types import WeightedConsequence
from evennia_extensions.factories import CharacterFactory
from world.achievements.factories import AchievementFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.display import describe_check, hidden_consequence_ids
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.serializers import CheckCardSerializer
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.checks.theater import build_wheel_payload
from world.conditions.factories import ConditionTemplateFactory
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart

OUTCOME_NAMES = ("Critical Failure", "Failure", "Partial Success", "Success", "Critical Success")

#: An outcome of the pool: the name of its success level, whether its condition is
#: undiscovered, and the letters that make its label and condition name its own.
outcomes = st.tuples(
    st.sampled_from(OUTCOME_NAMES),
    st.booleans(),
    st.text(alphabet=string.ascii_letters, min_size=6, max_size=12),
)

#: A pool with at least one undiscovered outcome and at least one ordinary one.
pools = st.lists(outcomes, min_size=2, max_size=7).filter(
    lambda drawn: any(hidden for _name, hidden, _letters in drawn)
    and any(not hidden for _name, hidden, _letters in drawn)
)

#: Which ordinary outcome the roll lands on, as a position among the ordinary ones.
landings = st.integers(min_value=0, max_value=6)

DIFFICULTY = 0


class AnUndiscoveredOutcomeStaysNameless(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="<roller>")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")
        cls.levels = {name: CheckOutcome.objects.get(name=name) for name in OUTCOME_NAMES}

    def _build_pool(
        self, drawn: list[tuple[str, bool, str]]
    ) -> tuple[list[WeightedConsequence], list[WeightedConsequence], list[str], list[str]]:
        """The pool as weighted rows, its ordinary rows, and the labels and the names that
        belong to undiscovered outcomes (secrets) and to ordinary ones (named)."""
        rows: list[WeightedConsequence] = []
        ordinary: list[WeightedConsequence] = []
        secrets: list[str] = []
        named: list[str] = []
        for index, (level_name, undiscovered, letters) in enumerate(drawn):
            label = f"<Outcome {index} {letters}>"
            if undiscovered:
                condition_name = f"<Condition {index} {letters}>"
                achievement_name = f"<Found {index} {letters}>"
                condition = ConditionTemplateFactory(
                    name=condition_name,
                    discovery_achievement=AchievementFactory(
                        name=achievement_name, slug=f"found-{index}"
                    ),
                )
                secrets += [label, condition_name, achievement_name]
            else:
                condition = ConditionTemplateFactory(name=f"<Ordinary {index} {letters}>")
                named.append(label)
            consequence = ConsequenceFactory(
                outcome_tier=self.levels[level_name], label=label, weight=1
            )
            ConsequenceEffectFactory(
                consequence=consequence,
                effect_type=EffectType.APPLY_CONDITION,
                condition_template=condition,
                target=EffectTarget.SELF,
            )
            row = WeightedConsequence(consequence=consequence, weight=1, character_loss=False)
            rows.append(row)
            if not undiscovered:
                ordinary.append(row)
        return rows, ordinary, secrets, named

    @given(pools, landings)
    @example([("Success", True, "abcdef"), ("Failure", False, "ghijkl")], 0)
    @example(
        [
            ("Success", True, "abcdef"),
            ("Success", False, "ghijkl"),
            ("Critical Failure", True, "mnopqr"),
        ],
        0,
    )
    @settings(max_examples=25, deadline=None)
    def test_the_name_of_an_undiscovered_outcome_is_in_no_payload_before_its_discovery(
        self, drawn: list[tuple[str, bool, str]], landing: int
    ) -> None:
        """The name of an undiscovered outcome is in no payload before its discovery (rule 8)."""
        rows, ordinary, secrets, named = self._build_pool(drawn)
        landed = ordinary[landing % len(ordinary)]

        card = describe_check(self.character, self.check_type, DIFFICULTY, rows)
        card_text = json.dumps(CheckCardSerializer(asdict(card)).data, sort_keys=True)

        with force_check_outcome(landed.outcome_tier):
            result = perform_check(self.character, self.check_type, DIFFICULTY)
        wheel = build_wheel_payload(
            title="<test title>",
            check_result=result,
            rows=rows,
            selected=landed,
            landed_outcome=landed.outcome_tier,
            hidden_ids=hidden_consequence_ids(rows),
            roller_name="<roller>",
            roller_sheet_id=self.sheet.pk,
        )
        wheel_text = json.dumps(wheel, sort_keys=True)

        for secret in secrets:
            assert secret not in card_text, f"{secret} is in the card"
            assert secret not in wheel_text, f"{secret} is in the wheel"
        for label in named:
            assert label in card_text, f"{label} is missing from the card"
        assert wheel["discovery"] is None
        assert wheel["revealed_label"] is None
        hidden_on_card = [
            outcome
            for result_row in card.results
            for outcome in result_row.outcomes
            if outcome.hidden
        ]
        assert len(hidden_on_card) == len(drawn) - len(named)
        assert all(outcome.label is None for outcome in hidden_on_card)
