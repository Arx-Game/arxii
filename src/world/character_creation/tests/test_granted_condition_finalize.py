"""Character creation gives the condition a held card gives (#5381).

The card table's row for Somehow Always Spotless: "The character comes out of character
creation with the Spotless condition".

U-keep: a module test of one finalize step; the creation journeys cover the whole flow.
"""

from django.test import TestCase
from evennia.accounts.models import AccountDB

from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import DistinctionFactory


def _held(distinction) -> dict:
    """A draft entry holding ``distinction`` as a catalogue pick."""
    return {
        "distinction_id": distinction.pk,
        "distinction_name": distinction.name,
        "rank": 1,
        "cost": distinction.cost_per_rank,
    }


class GrantedConditionFinalizeTests(FinalizationTestMixin, TestCase):
    def setUp(self) -> None:
        self._flush_common_caches()
        self.account = AccountDB.objects.create(username="spotless_5381")
        self._setup_finalization_base(self, prefix="Spotless", height_min=700, height_max=800)
        self.spotless = ConditionTemplateFactory(name="Spotless finalize 5381")
        self.card = DistinctionFactory(
            name="Somehow Always Spotless finalize",
            cost_per_rank=1,
            max_rank=1,
            granted_condition=self.spotless,
        )
        self.plain_card = DistinctionFactory(
            name="Plain finalize card 5381", cost_per_rank=1, max_rank=1
        )

    def _conditions(self, character) -> list:
        return list(
            ConditionInstance.objects.filter(target=character, resolved_at__isnull=True)
            .filter(condition=self.spotless)
            .values_list("condition_id", flat=True)
        )

    def test_a_held_card_gives_its_condition_once(self) -> None:
        draft = self._create_base_draft(first_name="Maud", distinctions=[_held(self.card)])

        character = finalize_character(draft, add_to_roster=True)

        self.assertEqual(self._conditions(character), [self.spotless.pk])

    def test_a_character_without_the_card_does_not_have_it(self) -> None:
        draft = self._create_base_draft(first_name="Maud", distinctions=[_held(self.plain_card)])

        character = finalize_character(draft, add_to_roster=True)

        self.assertEqual(self._conditions(character), [])
