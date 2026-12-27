"""Species lineage and the codex entries it carries (#2880)."""

from django.test import TestCase

from world.species.factories import SpeciesFactory


class SpeciesLineageTests(TestCase):
    """``Species.lineage`` walks ``parent`` from the species outward."""

    @classmethod
    def setUpTestData(cls):
        cls.khati = SpeciesFactory(name="LineageKhati")
        cls.vulpi = SpeciesFactory(name="LineageVulpi", parent=cls.khati)

    def test_lineage_terminates_on_a_parent_cycle(self):
        """A cycle is a data defect, not a hang: each species appears once."""
        self.khati.parent = self.vulpi
        self.khati.save()
        self.addCleanup(self._break_cycle)

        self.assertEqual(self.vulpi.lineage, [self.vulpi, self.khati])

    def _break_cycle(self):
        self.khati.parent = None
        self.khati.save()
