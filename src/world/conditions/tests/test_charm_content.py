from django.test import TestCase, override_settings

from world.conditions.charm_content import ensure_charm_content
from world.conditions.constants import CALM_CONDITION_NAME, CHARM_CONDITION_NAME
from world.conditions.models import ConditionCategory, ConditionTemplate


@override_settings(SEED_SAMPLE_CONTENT=True)
class EnsureCharmContentTest(TestCase):
    """``ensure_charm_content`` gates its ConditionCategory/ConditionTemplate
    creation behind SEED_SAMPLE_CONTENT (#2698); this test drives the sample path."""

    def test_creates_charm_category_with_alters_behavior(self):
        ensure_charm_content()
        cat = ConditionCategory.objects.get(name="Charm")
        self.assertTrue(cat.alters_behavior)

    def test_creates_charmed_and_calm_templates(self):
        ensure_charm_content()
        self.assertTrue(ConditionTemplate.objects.filter(name=CHARM_CONDITION_NAME).exists())
        self.assertTrue(ConditionTemplate.objects.filter(name=CALM_CONDITION_NAME).exists())

    def test_is_idempotent(self):
        ensure_charm_content()
        ensure_charm_content()
        self.assertEqual(ConditionTemplate.objects.filter(name=CHARM_CONDITION_NAME).count(), 1)

    def test_a_new_calm_row_reads_in_the_owners_words(self):
        """Owner's wording of 2026-12-06 (it was "Calmed into holding", which no person says)."""
        ensure_charm_content()
        calm = ConditionTemplate.objects.get(name=CALM_CONDITION_NAME)
        self.assertEqual(calm.description, "Calmed down and no longer aggressive.")
        charmed = ConditionTemplate.objects.get(name=CHARM_CONDITION_NAME)
        self.assertEqual(charmed.description, "Charmed into fighting for the caster.")

    def test_an_existing_calm_rows_description_is_left_as_staff_wrote_it(self):
        """The seed never rewrites a row that exists: on such a database staff edit it."""
        ensure_charm_content()
        calm = ConditionTemplate.objects.get(name=CALM_CONDITION_NAME)
        calm.description = "Authored by staff."
        calm.save(update_fields=["description"])
        ensure_charm_content()
        calm.refresh_from_db()
        self.assertEqual(calm.description, "Authored by staff.")
