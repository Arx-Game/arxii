"""One database row is one object in memory, also when two threads load it at once."""

from unittest import mock

from django.test import TestCase, tag
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import ObjectDBFactory
from world.missions.factories import MissionTemplateFactory


class TwoLoadsAtOnceTests(TestCase):
    def _assert_one_copy(self, model, pk: int) -> None:
        """Load the row while a load of the same row is half done, as a second thread does."""
        model.flush_instance_cache(force=True)
        build = model.__init__
        first: list = []

        def interrupted(row, *args, **kwargs) -> None:
            if not first:
                first.append(None)
                first[0] = model.objects.get(pk=pk)
            build(row, *args, **kwargs)

        with mock.patch.object(model, "__init__", interrupted):
            second = model.objects.get(pk=pk)

        self.assertIs(second, first[0])
        self.assertIs(model.objects.get(pk=pk), second)

    @tag("regression")
    def test_a_game_object_has_one_copy(self) -> None:
        """Regression for #6134. Two copies of a room: one player's rolls had no scene."""
        self._assert_one_copy(ObjectDB, ObjectDBFactory(db_key="Hall").pk)

    @tag("regression")
    def test_a_row_of_ours_has_one_copy(self) -> None:
        """Regression for #6134. The same for the models of the game's own."""
        template = MissionTemplateFactory()
        self._assert_one_copy(type(template), template.pk)
