"""Regression test: unit templates in the GM catalog that share a property each list it."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework import status as http_status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.battles.factories import BattleUnitTemplateFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.mechanics.factories import PropertyFactory


@tag("regression")
class SharedPropertyUnitTemplateTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory(username="<sharing gm>")
        GMProfileFactory(account=cls.account, level=GMLevel.JUNIOR)
        shared = PropertyFactory(name="<shared banner>")
        cls.shared_id = shared.pk
        for name in ("<pikes>", "<archers>"):
            BattleUnitTemplateFactory(name=name).properties.add(shared)

    def test_each_template_lists_the_shared_property(self) -> None:
        """Regression for #5373. Two templates sharing one property each list it."""
        client = APIClient()
        client.force_authenticate(user=self.account)
        response = client.get("/api/battles/unit-templates/")
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        listed = {row["name"]: row["properties"] for row in response.data["results"]}
        expected = [{"id": self.shared_id, "name": "<shared banner>"}]
        self.assertEqual(listed, {"<archers>": expected, "<pikes>": expected})
