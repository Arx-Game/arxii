"""Rescue-as-clue mechanism (#931 Phase 4) — RESCUE clue kind + plant + grant + clear."""

from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.captivity.constants import CaptivityStatus
from world.captivity.services import capture_character, resolve_captivity
from world.character_sheets.factories import CharacterSheetFactory
from world.clues.services import (
    grant_clue_target,
    plant_rescue_clue,
)
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance
from world.roster.factories import RosterEntryFactory


def _rescue_template(name: str = "rescue-run"):
    """A minimal grantable template (entry node → one BRANCH option)."""
    template = MissionTemplateFactory(name=name)
    entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
    second = MissionNodeFactory(template=template, key="second")
    MissionOptionFactory(
        node=entry,
        option_kind=OptionKind.BRANCH,
        source_kind=OptionSource.AUTHORED,
        authored_ic_framing="PLACEHOLDER find the cell",
        branch_target=second,
    )
    return template


def _finder():
    roster = RosterEntryFactory()
    return roster, roster.character_sheet.character


class GrantRescueTargetTests(TestCase):
    def _held_with_rescue(self):
        captive = CharacterSheetFactory()
        captivity = capture_character(captive=captive)
        captivity.rescue_template = _rescue_template()
        captivity.save()
        return captive, captivity

    def test_grant_is_noop_once_the_captive_is_freed(self) -> None:
        _, captivity = self._held_with_rescue()
        placement = plant_rescue_clue(captivity, RoomProfileFactory(), name="x", description="y")
        resolve_captivity(captivity, status=CaptivityStatus.ESCAPED)
        roster, _ = _finder()

        grant_clue_target(placement.clue, roster)

        assert not MissionInstance.objects.exists()
