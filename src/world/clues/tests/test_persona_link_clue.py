"""PERSONA_LINK clue (#2120) — the Clue-based in-game producer for PersonaDiscovery."""

from django.test import TestCase

from world.clues.constants import ClueTargetKind
from world.clues.models import Clue
from world.clues.services import grant_clue_target
from world.roster.factories import RosterEntryFactory
from world.scenes.models import PersonaDiscovery


class GrantPersonaLinkTargetTests(TestCase):
    def test_grant_is_noop_when_untargeted(self) -> None:
        clue = Clue(target_kind=ClueTargetKind.PERSONA_LINK, name="x", description="y")
        discoverer = RosterEntryFactory()

        grant_clue_target(clue, discoverer)

        assert not PersonaDiscovery.objects.exists()
