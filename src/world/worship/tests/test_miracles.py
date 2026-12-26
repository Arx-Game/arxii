"""The seeded miracle content and who may read the miracle catalog (#2360)."""

from django.test import TestCase, override_settings

from world.worship.constants import MiracleTrigger
from world.worship.factories import WorshippedBeingFactory, wire_miracle_content
from world.worship.models import Miracle


@override_settings(SEED_SAMPLE_CONTENT=True)
class WireMiracleContentTests(TestCase):
    """Tests for wire_miracle_content seed (#2360).

    Gates on SEED_SAMPLE_CONTENT (#2698) — the Cooldown ConditionTemplate is
    content-repo-owned.
    """

    def test_seeds_trigger_and_config(self) -> None:
        wire_miracle_content()

        from flows.models import TriggerDefinition

        self.assertTrue(
            TriggerDefinition.objects.filter(name="divine_intervention_on_incapacitated").exists()
        )

        from world.conditions.models import ConditionTemplate

        self.assertTrue(
            ConditionTemplate.objects.filter(name="Divine Intervention Cooldown").exists()
        )

    def test_idempotent(self) -> None:
        wire_miracle_content()
        wire_miracle_content()

        from flows.models import TriggerDefinition

        self.assertEqual(
            TriggerDefinition.objects.filter(name="divine_intervention_on_incapacitated").count(),
            1,
        )


class MiracleAPITests(TestCase):
    """Tests for the staff-facing MiracleViewSet (#2360)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from django.contrib.auth import get_user_model

        cls.being = WorshippedBeingFactory()
        Miracle.objects.create(
            name="Test Miracle",
            being=cls.being,
            resonance_pool_cost=100,
            intervention_trigger=MiracleTrigger.INCAPACITATED,
            narrative_text="A miracle.",
        )
        User = get_user_model()
        cls.staff_user = User.objects.create_user(username="staff", password="pass", is_staff=True)
        cls.player_user = User.objects.create_user(username="player", password="pass")

    def test_staff_can_list_miracles(self) -> None:
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=self.staff_user)
        response = client.get("/api/worship/miracles/")
        self.assertEqual(response.status_code, 200)

    def test_non_staff_cannot_access(self) -> None:
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=self.player_user)
        response = client.get("/api/worship/miracles/")
        self.assertEqual(response.status_code, 403)
