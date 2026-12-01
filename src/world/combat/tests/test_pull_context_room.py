"""A character in her own sanctum can pull its thread in a fight (#5363).

The fight's pull context (picker and charge) left the caster's room out of the action, so a
SANCTUM thread was refused with "You are not in that thread's sanctum." in her own sanctum.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import ParticipantStatus
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.models import CombatPull
from world.combat.pull_helpers import commit_combat_pull
from world.magic.constants import SanctumSlotKind, TargetKind
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import SanctumDetails, SanctumOwnerMode, Thread
from world.magic.services.pull_applicability import PullActionContext, compute_thread_applicability
from world.magic.types.pull import CastPullDeclaration
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.scenes.constants import RoundStatus


class SanctumThreadInAFightTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.resonance = ResonanceFactory()
        cls.technique = TechniqueFactory()
        cls.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING, round_number=1)
        cls.participant = CombatParticipantFactory(
            encounter=cls.encounter,
            character_sheet=cls.sheet,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterResonanceFactory(character_sheet=cls.sheet, resonance=cls.resonance, balance=10)
        CharacterAnimaFactory(character=cls.sheet, current=10, maximum=20)
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
        ThreadPullEffectFactory(
            resonance=cls.resonance, target_kind=TargetKind.SANCTUM, tier=1, flat_bonus_amount=3
        )
        room_profile = RoomProfileFactory(objectdb=cls.encounter.room)
        instance = RoomFeatureInstanceFactory(
            room_profile=room_profile,
            feature_kind=RoomFeatureKindFactory(
                service_strategy=RoomFeatureServiceStrategy.SANCTUM
            ),
        )
        sanctum = SanctumDetails.objects.create(
            feature_instance=instance,
            resonance_type=cls.resonance,
            owner_mode=SanctumOwnerMode.PERSONAL,
        )
        cls.thread = Thread.objects.create(
            owner=cls.sheet,
            resonance=cls.resonance,
            target_kind=TargetKind.SANCTUM,
            target_sanctum_details=sanctum,
            slot_kind=SanctumSlotKind.HELPER,
        )

    def setUp(self) -> None:
        self.sheet.character.location = self.encounter.room

    @tag("regression")
    def test_the_picker_offers_a_sanctum_thread_in_the_room_of_the_fight(self) -> None:
        """Regression for #5363. In a fight the picker marked a sanctum thread as not usable
        in the room it is the sanctum of."""
        context = PullActionContext(
            technique=self.technique, effect_type_id=None, target_persona_id=None, scene_id=None
        )

        (row,) = compute_thread_applicability(self.sheet, context)

        self.assertTrue(row.applicable, row.reason)

    @tag("regression")
    def test_the_charge_takes_a_sanctum_thread_in_the_room_of_the_fight(self) -> None:
        """Regression for #5363. The fight's charge refused the same thread."""
        pull = CastPullDeclaration(tier=1, threads=(self.thread,))

        commit_combat_pull(pull, self.participant, self.encounter, self.technique.pk)

        self.assertTrue(CombatPull.objects.filter(participant=self.participant).exists())
