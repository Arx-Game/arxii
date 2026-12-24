"""Journey: the food the game says it moved is the food that moved (#5710).

An army called up eats the amount its message names, drawn from every store of its house
(``provision_army``: food is deducted "proportionally across stockpiles").
"""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.agriculture.models import FoodStockpile
from world.agriculture.services.production import get_food_config
from world.areas.factories import AreaFactory
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
)
from world.magic.constants import ParticipantState, ParticipationRule, ReferenceKind
from world.magic.factories import (
    RitualFactory,
    RitualSessionFactory,
    RitualSessionParticipantFactory,
)
from world.magic.models.sessions import RitualSessionReference
from world.magic.services.sessions import fire_session
from world.societies.houses.services import create_domain


class FeedingAnArmy(JourneyCase):
    """Ysmay and Hobb answer the banners of a covenant whose house holds four stores."""

    @tag("regression")
    def test_four_small_stores_give_up_all_the_food_the_army_eats(self) -> None:
        """Regression for #5710. Rounding asked the last store for more than it held."""
        config = get_food_config()
        config.army_food_per_member = 5
        config.save()
        field = self.make_room("The Muster Field")
        ysmay, hobb = (self.make_player(name, room=field) for name in ("Ysmay", "Hobb"))
        self.connect_telnet(ysmay)
        self.watch(ysmay)
        covenant = CovenantFactory(
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=True,
        )
        role = CovenantRoleFactory(covenant_type=CovenantType.BATTLE)
        for member in (ysmay, hobb):
            CharacterCovenantRoleFactory(
                character_sheet=member.sheet_data, covenant=covenant, covenant_role=role
            )
        for index, stored in enumerate((1, 5, 13, 1)):
            domain = create_domain(
                area=AreaFactory(), name=f"Vale {index}", owner_org=covenant.organization
            )
            FoodStockpile.objects.create(domain=domain, stored=stored)
        session = RitualSessionFactory(
            initiator=ysmay.sheet_data,
            ritual=RitualFactory(
                participation_rule=ParticipationRule.FORMATION,
                service_function_path=("world.covenants.services.rise_battle_covenant_via_session"),
            ),
        )
        RitualSessionReference.objects.create(
            session=session, kind=ReferenceKind.COVENANT, ref_covenant=covenant
        )
        for member in (ysmay, hobb):
            RitualSessionParticipantFactory(
                session=session, character_sheet=member.sheet_data, state=ParticipantState.ACCEPTED
            )

        with self.captureOnCommitCallbacks(execute=True):
            fire_session(session=session)

        self.assertTold(ysmay, "10 food mustered from the domain stockpiles.")
        left = list(FoodStockpile.objects.order_by("pk").values_list("stored", flat=True))
        self.assertEqual(sum(left), 10, left)
        self.assertTrue(all(food >= 0 for food in left), left)
