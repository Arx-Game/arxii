"""The wheel's percentages are the card's, whole numbers that add to 100 (#5373)."""

from django.test import TestCase, tag

from actions.types import WeightedConsequence
from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.display import describe_check
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.services import perform_check_with_modifiers
from world.checks.theater import build_wheel_payload
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome, ResultChart

DIFFICULTY = 40
EXTRA_POINTS = 7


def _row(outcome: CheckOutcome, weight: int, *, can_kill: bool = False) -> WeightedConsequence:
    consequence = ConsequenceFactory(outcome_tier=outcome, weight=weight, character_loss=can_kill)
    return WeightedConsequence(
        consequence=consequence, weight=weight, character_loss=consequence.character_loss
    )


@tag("regression")
class WheelPercentsRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="<roller>")
        CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(name="<test check>")
        cls.success = CheckOutcome.objects.get(name="Success")
        cls.failure = CheckOutcome.objects.get(name="Failure")
        # A level no chart reaches, so it has no chance on any roll.
        cls.beyond = CheckOutcomeFactory(name="<Beyond>", success_level=9)
        cls.rows = [
            _row(cls.success, 50),
            _row(cls.success, 30),
            _row(cls.success, 20),
            _row(cls.failure, 1),
            _row(cls.beyond, 1, can_kill=True),
        ]

    def _roll_and_card(self):
        result = perform_check_with_modifiers(
            self.character, self.check_type, DIFFICULTY, EXTRA_POINTS
        )
        card = describe_check(
            self.character,
            self.check_type,
            DIFFICULTY,
            self.rows,
            extra_modifiers=EXTRA_POINTS,
        )
        payload = build_wheel_payload(
            title="<wheel>",
            check_result=result,
            rows=self.rows,
            selected=None,
            landed_outcome=result.outcome,
            hidden_ids=frozenset(),
            roller=None,
        )
        return card, payload

    def test_every_level_reads_the_chance_the_card_gives_it(self) -> None:
        """Regression for #5373."""
        card, payload = self._roll_and_card()

        on_card = {r.success_level: r.chance_percent for r in card.results if r.chance_percent}
        on_wheel = {level["success_level"]: level["percent"] for level in payload["levels"]}

        self.assertEqual({k: v for k, v in on_wheel.items() if v}, on_card)
        self.assertEqual(sum(on_wheel.values()), 100)

    def test_a_level_that_can_kill_shows_at_no_chance(self) -> None:
        """Regression for #5373."""
        _card, payload = self._roll_and_card()

        beyond = [level for level in payload["levels"] if level["success_level"] == 9]

        self.assertEqual(len(beyond), 1)
        self.assertEqual(beyond[0]["percent"], 0)
        self.assertEqual(beyond[0]["weight"], 0)
        self.assertTrue(beyond[0]["can_kill"])

    def test_a_lower_wheel_reads_its_own_weights_in_whole_percents(self) -> None:
        """Regression for #5373."""
        _card, payload = self._roll_and_card()

        success = next(
            level
            for level in payload["levels"]
            if level["success_level"] == self.success.success_level
        )

        self.assertEqual([o["percent"] for o in success["outcomes"]], [50, 30, 20])


@tag("regression")
class OwnedCheckNameRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.character = CharacterFactory(db_key="<roller>")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        cls.check_type = CheckTypeFactory(
            name=f"<Own Check - sheet {cls.sheet.pk}>", owner_sheet=cls.sheet
        )

    def test_the_card_and_the_wheel_name_a_check_made_for_one_character_by_its_category(
        self,
    ) -> None:
        """Regression for #5373."""
        result = perform_check_with_modifiers(self.character, self.check_type, DIFFICULTY, 0)
        card = describe_check(self.character, self.check_type, DIFFICULTY)
        payload = build_wheel_payload(
            title="<wheel>",
            check_result=result,
            rows=[],
            selected=None,
            landed_outcome=result.outcome,
            hidden_ids=frozenset(),
            roller=None,
        )

        self.assertNotIn(self.check_type.name, card.check_name)
        self.assertNotIn(self.check_type.name, payload["check_name"])
        self.assertEqual(card.check_name, self.check_type.category.name)
        self.assertEqual(payload["check_name"], self.check_type.category.name)
