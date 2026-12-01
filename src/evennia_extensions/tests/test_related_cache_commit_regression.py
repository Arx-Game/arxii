"""A row an owner caches is cleared again when the write's transaction commits."""

from __future__ import annotations

from django.core.serializers.base import DeserializedObject
from django.test import TestCase, tag

from web.admin.services import save_deserialized
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckTypeTrait
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionCheckModifier
from world.traits.factories import TraitFactory


@tag("regression")
class ARowIsClearedAgainOnCommit(TestCase):
    """Each write is followed, before its commit, by another connection's read of the rows as
    they were, which the owner keeps; after the commit the owner reads the stored rows.
    """

    def setUp(self) -> None:
        self.check_type = CheckTypeFactory()
        self.template = ConditionTemplateFactory()

    def test_a_saved_row(self) -> None:
        """Regression for #5373. The owner kept rows read before the commit."""
        with self.captureOnCommitCallbacks(execute=True):
            row = CheckTypeTrait.objects.create(check_type=self.check_type, trait=TraitFactory())
            self.check_type.__dict__["cached_trait_rows"] = []
        self.assertEqual(self.check_type.cached_trait_rows, [row])

    def test_a_deleted_row(self) -> None:
        """Regression for #5373. The owner kept a row deleted before the commit."""
        row = ConditionCheckModifier.objects.create(
            condition=self.template, check_type=self.check_type, modifier_value=5
        )
        read_before = ConditionCheckModifier.objects.get(pk=row.pk)
        with self.captureOnCommitCallbacks(execute=True):
            row.delete()
            self.template.__dict__["cached_check_modifiers"] = [read_before]
        self.assertEqual(self.template.cached_check_modifiers, [])

    def test_a_row_a_queryset_deletes(self) -> None:
        """Regression for #5373. The owner kept a row a queryset deleted before the commit."""
        row = ConditionCheckModifier.objects.create(
            condition=self.template, check_type=self.check_type, modifier_value=5
        )
        read_before = ConditionCheckModifier.objects.get(pk=row.pk)
        with self.captureOnCommitCallbacks(execute=True):
            ConditionCheckModifier.objects.filter(pk=row.pk).delete()
            self.template.__dict__["cached_check_modifiers"] = [read_before]
        self.assertEqual(self.template.cached_check_modifiers, [])

    def test_an_imported_row(self) -> None:
        """Regression for #5373. The owner kept rows read before an import committed."""
        new = CheckTypeTrait(check_type=self.check_type, trait=TraitFactory())
        with self.captureOnCommitCallbacks(execute=True):
            save_deserialized(DeserializedObject(new, {}))
            self.check_type.__dict__["cached_trait_rows"] = []
        self.assertEqual([row.pk for row in self.check_type.cached_trait_rows], [new.pk])
