"""Tests for the Durance ritual + officiant/training-site bootstrap (#2121).

Proves that a seeded database holds the ritual by name and one training site for
each starting path, and that re-seeding preserves a staff edit to an officiant's
level. The first rite led by a seeded officiant is
``integration_tests/test_walking_the_durance_journeys``.
"""

from __future__ import annotations

from django.test import TestCase

from world.classes.factories import CharacterClassFactory
from world.magic.models import Ritual
from world.progression.models import (
    DuranceTrainingSite,
)
from world.progression.seeds import (
    _DURANCE_OFFICIANT_LEVEL,
    _DURANCE_OFFICIANT_PATH_NAMES,
    seed_durance_officiants,
)
from world.seeds.database import seed_dev_database
from world.seeds.tests.content_stub import stub_content_root
from world.seeds.tests.press_helpers import seed_dev_database_with_sample_topup


class SeedDurancePrerequisitesTests(TestCase):
    """seed_dev_database() (magic + progression clusters) content shape."""

    @stub_content_root()
    def test_ritual_of_the_durance_is_seeded_by_name(self) -> None:
        """ "Ritual of the Durance" is content-repo-owned (#2698) — sample
        content must be on for the stub root to yield the row this asserts.

        seed_dev_database() itself now refuses SEED_SAMPLE_CONTENT once the
        stub content root's own load makes the universe non-empty (#3017), so
        this presses once (sampling off) then tops up via
        seed_dev_database_with_sample_topup()."""
        seed_dev_database_with_sample_topup()
        self.assertTrue(Ritual.objects.filter(name="Ritual of the Durance").exists())

    @stub_content_root()
    def test_one_training_site_per_prospect_path(self) -> None:
        seed_dev_database()
        sites = DuranceTrainingSite.objects.select_related("training_path")
        self.assertEqual(sites.count(), len(_DURANCE_OFFICIANT_PATH_NAMES))
        site_path_names = {s.training_path.name for s in sites}
        self.assertEqual(site_path_names, set(_DURANCE_OFFICIANT_PATH_NAMES))
        for site in sites:
            self.assertTrue(site.is_active)
            self.assertEqual(site.officiant.current_level, _DURANCE_OFFICIANT_LEVEL)


class SeedDurationOfficiantsIdempotencyTests(TestCase):
    """Re-running seed_durance_officiants() is a no-op that preserves staff edits."""

    @stub_content_root()
    def test_rerun_preserves_staff_edit_to_officiant_level(self) -> None:
        from world.classes.services import set_primary_class_level

        seed_dev_database()
        site = DuranceTrainingSite.objects.select_related("officiant").first()
        staff_class = CharacterClassFactory()
        set_primary_class_level(site.officiant.character, staff_class, 20)

        seed_durance_officiants()

        site.officiant.invalidate_class_level_cache()
        self.assertEqual(site.officiant.current_level, 20)
