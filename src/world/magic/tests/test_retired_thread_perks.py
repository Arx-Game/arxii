"""A thread retired by a service takes its perks' conditions with it (#4458).

Three services retire threads in bulk: dissolving a Sanctum, dissolving a Soul Tether and an
NPC copy that removes a gift. Each then calls ``sync_thread_perks``. The sync reads the
identity-mapped ``Thread``, so the retirement has to reach that cached row and not only the
table.
"""

from __future__ import annotations

from django.test import TestCase, tag

from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.magic.constants import SanctumSlotKind, TargetKind
from world.magic.factories import (
    ResonanceFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import SanctumDetails, SanctumOwnerMode
from world.magic.services.perks import perk_is_active, sync_thread_perks
from world.magic.services.sanctum_install import _retire_sanctum_threads
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory


@tag("regression")
class ADissolvedSanctumSuppressesItsThreadsPerkConditionsTests(TestCase):
    def test_the_perk_condition_is_suppressed_once_the_sanctum_thread_is_retired(self) -> None:
        """Regression for #4458. A bulk update left the cached thread live, so the perk stayed on.

        The thread is loaded before the retirement, as an online character's threads are.
        """
        sanctum = SanctumDetails.objects.create(
            feature_instance=RoomFeatureInstanceFactory(
                feature_kind=RoomFeatureKindFactory(), level=3
            ),
            resonance_type=ResonanceFactory(),
            owner_mode=SanctumOwnerMode.PERSONAL,
        )
        thread = ThreadFactory(
            target_kind=TargetKind.SANCTUM,
            target_trait=None,
            target_sanctum_details=sanctum,
            slot_kind=SanctumSlotKind.PERSONAL_OWN,
        )
        template = ConditionTemplateFactory()
        holding = ThreadPerkHoldingFactory(
            thread=thread, perk=ThreadPerkFactory(condition_template=template)
        )
        sync_thread_perks(thread.owner)
        character = thread.owner.character
        applied = ConditionInstance.objects.get(target=character, condition=template)
        self.assertFalse(applied.is_suppressed)
        self.assertTrue(perk_is_active(holding))

        _retire_sanctum_threads(sanctum)

        self.assertIsNotNone(thread.retired_at)
        self.assertFalse(perk_is_active(holding))
        after = ConditionInstance.objects.get(target=character, condition=template)
        self.assertTrue(after.is_suppressed)
