"""Tests for VisibilityMixin behavior.

The VisibilityMixin is abstract and requires a concrete model to test fully.
Full integration tests are in codex/tests/test_visibility.py using
CodexTeachingOffer which implements the mixin.

These tests verify the mixin structure and enum values.
"""

from django.test import TestCase

from world.consent.models import VisibilityMixin


class VisibilityMixinTests(TestCase):
    """Tests for VisibilityMixin structure."""

    def test_default_visibility_mode(self):
        """Default visibility mode is PRIVATE."""
        # Check the field definition
        field = VisibilityMixin._meta.get_field("visibility_mode")
        assert field.default == VisibilityMixin.VisibilityMode.PRIVATE
