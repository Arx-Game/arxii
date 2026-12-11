"""Who reads the caster's own lines on a cast result (#3771)."""

from django.test import TestCase, tag
from rest_framework.test import APIRequestFactory

from world.magic.constants import PlaceCardStyle, PlaceStage
from world.magic.factories import AffinityFactory
from world.magic.types import TechniqueUseResult
from world.magic.types.place_conditions import PlaceLine, PlaceResist, ResistResult
from world.magic.types.substance import SubstanceConjuring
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
            substance_conjuring=SubstanceConjuring(label="fire", anima=2, room_changed=False),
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
    def test_only_the_casters_player_reads_the_worth_line_and_the_conjure(self) -> None:
        """Regression for #3771. The target who accepts a cast read both."""
        caster = self.read_by(self.caster_account)
        target = self.read_by(self.target_account)

        self.assertIn("worth 130 percent", caster["worth_line"])
        self.assertEqual(caster["substance_conjuring"]["anima"], 2)
        self.assertEqual(target["worth_line"], "")
        self.assertIsNone(target["substance_conjuring"])

    @tag("regression")
    def test_each_place_line_carries_its_card_style(self) -> None:
        """Regression for #3771. The cast card got no style of its own for a line."""
        self.result.place_resists = (
            PlaceResist(
                test=None,
                result=ResistResult.FAILURE,
                stage_before=PlaceStage.SECOND,
                stage_after=PlaceStage.SECOND,
                severe=True,
                fatigue_charged=0,
                toned_lines=(
                    PlaceLine("Power.", card_style=PlaceCardStyle.GAIN),
                    PlaceLine("Corruption.", card_style=PlaceCardStyle.HARM),
                    PlaceLine("Weakened."),
                ),
            ),
        )

        self.assertEqual(
            [dict(line) for line in self.read_by(self.caster_account)["place_lines"]],
            [
                {"text": "Power.", "card_style": "gain"},
                {"text": "Corruption.", "card_style": "harm"},
                {"text": "Weakened.", "card_style": "plain"},
            ],
        )
        self.assertEqual(self.read_by(self.target_account)["place_lines"], [])
