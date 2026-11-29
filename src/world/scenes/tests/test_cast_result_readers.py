"""Who reads the caster's own lines on a cast result (#3771)."""

from django.test import TestCase, tag
from rest_framework.test import APIRequestFactory

from world.magic.factories import AffinityFactory
from world.magic.types import TechniqueUseResult
from world.magic.types.substance import SubstanceCallUp
from world.magic.types.techniques import AnimaCostResult
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.action_serializers import TechniqueResultSerializer
from world.scenes.factories import SceneActionRequestFactory


class CastResultReaderTests(TestCase):
    """A cast another character accepts resolves on their request, and answers them."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.action_request = SceneActionRequestFactory()
        cls.caster_account = cls._player_of(cls.action_request.initiator_persona)
        cls.target_account = cls._player_of(cls.action_request.target_persona)
        affinity = AffinityFactory()
        cls.result = TechniqueUseResult(
            anima_cost=AnimaCostResult(
                base_cost=3, effective_cost=3, control_delta=0, current_anima=10, deficit=0
            ),
            substance_call_up=SubstanceCallUp(label="fire", anima=2, room_changed=False),
            worth_by_affinity={affinity.pk: 130},
        )

    @staticmethod
    def _player_of(persona):
        entry = RosterEntryFactory(character_sheet=persona.character_sheet)
        return RosterTenureFactory(roster_entry=entry).player_data.account

    def read_by(self, account) -> dict:
        request = APIRequestFactory().get("/")
        request.user = account
        context = {"request": request, "action_request": self.action_request}
        return TechniqueResultSerializer(self.result, context=context).data

    @tag("regression")
    def test_only_the_casters_player_reads_the_worth_line_and_the_call_up(self) -> None:
        """Regression for #3771. The target who accepts a cast read both."""
        caster = self.read_by(self.caster_account)
        target = self.read_by(self.target_account)

        self.assertIn("worth 130 percent", caster["worth_line"])
        self.assertEqual(caster["substance_call_up"]["anima"], 2)
        self.assertEqual(target["worth_line"], "")
        self.assertIsNone(target["substance_call_up"])
