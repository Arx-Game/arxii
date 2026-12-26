"""The items a being asks for, and the keepsakes and Relic it answers to (#4530, #4462 6.4).

Example numbers: a request is worth 3 points; requests must be cheap (value 5 or less); a
keepsake of the being eases 3 per point; a rite eases 3 per point. Checks are forced through
``force_check_outcome``; everything else is the real path.
"""

from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from evennia_extensions.factories import ObjectDBFactory
from world.ceremonies.services import sacrifice_items
from world.checks.test_helpers import force_check_outcome
from world.items.factories import ItemInstanceFactory
from world.items.models import ItemInstance
from world.magic.factories import FacetFactory
from world.worship.factories import RequestedItemFactory
from world.worship.invocation_services import get_devotion_config
from world.worship.models import RequestedItem
from world.worship.pledge_services import close_pledge, pledge_card, take_pledge
from world.worship.tests.test_pledges import PledgeTestBase


class RequestedItemTestBase(PledgeTestBase):
    def _held(self, template=None, *, value: int = 2, days: int = 1) -> ItemInstance:
        """An item the sheet carries and bought: no history, so no meaning of its own."""
        obj = ObjectDBFactory(db_key="errand", db_typeclass_path="typeclasses.objects.Object")
        obj.db_location = self.sheet.character
        obj.save(update_fields=["db_location"])
        kwargs = {"template": template} if template is not None else {"template__value": value}
        return ItemInstanceFactory(
            game_object=obj,
            holder_character_sheet=self.sheet,
            held_since=timezone.now() - timedelta(days=days),
            **kwargs,
        )

    def _sacrifice(self, outcome_name: str, *items):
        with force_check_outcome(self.outcomes[outcome_name]) as capture:
            result = sacrifice_items(self.sheet, list(items))
        return result, capture


class RequestedItemSacrificeTests(RequestedItemTestBase):
    def test_the_pledge_card_lists_each_request_with_the_count_given(self) -> None:
        details = take_pledge(self.sheet, self.pledge)
        item = self._held(value=2)
        RequestedItemFactory(
            pledge=self.pledge, item_template=item.template, points=3, hint="[staff-authored hint]"
        )
        RequestedItemFactory(
            pledge=None, rite=self.rite, item_template=None, facet=self.silk, points=2
        )

        before = pledge_card(details).requests
        self._sacrifice("Success", item)
        after = pledge_card(details).requests

        self.assertEqual(
            [(r.asked_for, r.given, r.quantity, r.points, r.where) for r in before],
            [
                (item.template.name, 0, 1, 3, "pledge"),
                ("any cheap item with the Silk facet", 0, 1, 2, "closing rite"),
            ],
        )
        self.assertEqual([r.given for r in after], [1, 0])
        self.assertEqual(after[0].hint, "[staff-authored hint]")


class RequestedItemAuthoringTests(RequestedItemTestBase):
    def test_a_template_above_the_value_ceiling_is_refused(self) -> None:
        dear = ItemInstanceFactory(
            template__value=get_devotion_config().requested_item_max_value + 1
        )

        with self.assertRaises(ValidationError) as refused:
            RequestedItemFactory.build(pledge=self.pledge, item_template=dear.template).clean()

        self.assertIn("item_template", refused.exception.message_dict)

    def test_points_are_limited(self) -> None:
        cheap = ItemInstanceFactory(template__value=1)
        with self.assertRaises(ValidationError) as refused:
            RequestedItemFactory.build(
                pledge=self.pledge,
                item_template=cheap.template,
                points=get_devotion_config().requested_item_max_points + 1,
            ).clean()
        self.assertIn("points", refused.exception.message_dict)

    def test_a_request_belongs_to_one_pledge_or_rite_and_asks_for_one_thing(self) -> None:
        cheap = ItemInstanceFactory(template__value=1)
        with self.assertRaises(ValidationError):
            RequestedItem(pledge=self.pledge, rite=self.rite, item_template=cheap.template).clean()
        with self.assertRaises(ValidationError):
            RequestedItem(pledge=self.pledge, item_template=cheap.template, facet=self.silk).clean()


class RiteGiftTests(RequestedItemTestBase):
    def test_the_pledges_own_request_eases_its_closing_rite(self) -> None:
        details = take_pledge(self.sheet, self.pledge)
        self._reach_target(details)
        item = self._held(value=2)
        RequestedItemFactory(pledge=self.pledge, item_template=item.template, points=3)

        with force_check_outcome(self.outcomes["Critical Failure"]):
            closed = close_pledge(self.sheet, scene=self.scene, offered_items=[item])

        self.assertEqual(closed.outcome_name, "Failure")  # lifted: it cannot botch
        (line,) = pledge_card(details).requests
        self.assertEqual(line.given, 1)


class FacetMergeTests(RequestedItemTestBase):
    def test_a_request_for_a_merged_facet_follows_the_surviving_facet(self) -> None:
        from world.magic.services.facets import merge_facets

        winner, loser = FacetFactory(name="Kestrel"), FacetFactory(name="Kestril")
        request = RequestedItemFactory(pledge=self.pledge, item_template=None, facet=loser)

        merge_facets(winner, [loser])

        request.refresh_from_db()
        self.assertEqual(request.facet, winner)


class RiteGiftMessageTests(RequestedItemTestBase):
    def test_an_item_past_the_weeks_limit_says_so_instead_of_meaning_nothing(self) -> None:
        from actions.definitions.worship import PerformWorshipRiteAction

        config = get_devotion_config()
        config.sacrifices_per_week = 0
        config.save(update_fields=["sacrifices_per_week"])
        item = self._carried_item(days=30)

        with force_check_outcome(self.outcomes["Success"]):
            result = PerformWorshipRiteAction().run(
                actor=self.sheet.character, rite=self.rite, item_ids=[item.pk]
            )

        self.assertTrue(result.success, result.message)
        self.assertIn("it did not count", result.message)
