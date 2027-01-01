"""The content repo is loaded into a database with no content, and never again (ADR-0238)."""

import json
import os
from pathlib import Path
import tempfile
from unittest import mock

from django.test import TestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from core.natural_keys import flush_natural_key_indexes
from core_management.content_fixtures import ContentError, content_models_with_rows
from world.magic.models import Technique, ThreadPullCost
from world.seeds.database import load_content_into_empty_database, seed_dev_database
from world.seeds.tests.content_stub import STUB_TRAIT_NAME, stub_content_root
from world.traits.models import Trait
from world.weather.models import WeatherType

AUTHORED = "Written by staff, with nobody credited."


@tag("regression")
class ContentLoadRefusalTests(TestCase):
    def setUp(self) -> None:
        # The rows of the test before were rolled back, and memory still holds them.
        flush_cache()
        flush_natural_key_indexes()

    def test_the_admin_page_leaves_a_database_with_content_alone(self) -> None:
        """Regression for #6203. The load replaced every authored row nobody was credited on."""
        trait = Trait.objects.create(name=STUB_TRAIT_NAME, description=AUTHORED)
        self.client.force_login(
            AccountDB.objects.create_superuser("rootadmin", "root@example.com", "pw-123456")
        )

        with stub_content_root():
            response = self.client.post(reverse("admin_content_load_run"), follow=True)

        trait.refresh_from_db()
        self.assertEqual(trait.description, AUTHORED)
        self.assertEqual(Trait.objects.count(), 1)
        self.assertContains(response, "already has content")
        page = self.client.get(reverse("admin_content_load"))
        self.assertContains(page, "already has content")
        self.assertNotContains(page, 'value="Load content repo"')

    def test_a_load_on_an_empty_database_finds_the_defaults_it_links_to(self) -> None:
        with stub_content_root() as root:
            load_content_into_empty_database(root)
        # Each stub technique names the "Technique Cast" row that the prerequisites create.
        self.assertTrue(Technique.objects.filter(name="Burning Strike").exists())

    def test_a_load_that_fails_halfway_can_be_tried_again(self) -> None:
        with stub_content_root() as root:
            with (
                mock.patch(
                    "core_management.grid_import.load_grid_bundles",
                    side_effect=ContentError("bad grid file"),
                ),
                self.assertRaises(ContentError),
            ):
                load_content_into_empty_database(root)
            self.assertEqual(content_models_with_rows(), [])
            load_content_into_empty_database(root)
        self.assertTrue(Trait.objects.filter(name=STUB_TRAIT_NAME).exists())

    def test_load_sane_defaults_adds_defaults_and_leaves_content_alone(self) -> None:
        """Regression for #6203. The button loaded the repo and its weather files every time."""
        with stub_content_root(), tempfile.TemporaryDirectory() as weather:
            path = Path(weather) / "weather_types.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "model": "weather.weathertype",
                            "fields": {"name": "Fog", "is_automated": True},
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"WEATHER_SEED_PATH": weather}):
                seed_dev_database()
                trait = Trait.objects.get(name=STUB_TRAIT_NAME)
                fog = WeatherType.objects.get(name="Fog")
                trait.description = AUTHORED
                trait.save()
                fog.is_automated = False
                fog.save()
                self.assertTrue(ThreadPullCost.objects.exists())
                ThreadPullCost.objects.all().delete()

                report = seed_dev_database()

        trait.refresh_from_db()
        fog.refresh_from_db()
        self.assertEqual(trait.description, AUTHORED)
        self.assertFalse(fog.is_automated)
        self.assertNotIn("content", report.clusters)
        self.assertTrue(ThreadPullCost.objects.exists())
