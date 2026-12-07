"""Tests for SleepAction and extended WakeAction (#2290)."""

from django.test import TestCase, override_settings

from world.character_sheets.services import create_character_with_sheet
from world.vitals.factories import grant_dreamside_opening
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)
from world.vitals.services import perceives_dreamside


@override_settings(SEED_SAMPLE_CONTENT=True)
class SleepActionTests(TestCase):
    """Tests for SleepAction and extended WakeAction.

    Gates on SEED_SAMPLE_CONTENT (#2698) — drives the real Sleeping condition.
    """

    def setUp(self):
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        self.char, self.sheet, _ = create_character_with_sheet(
            character_key="Sleeper",
            primary_persona_name="Sleeper",
        )

    def test_sleep_applies_sleeping_condition(self):
        from actions.definitions.dreams import SleepAction
        from world.conditions.models import ConditionTemplate
        from world.conditions.services import has_condition
        from world.vitals.constants import SLEEPING_CONDITION_NAME

        result = SleepAction().run(self.char)
        assert result.success
        sleeping = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        assert has_condition(self.char, sleeping)
        # Sleep alone is rest: the dream side needs a condition that opens it (#5381).
        assert perceives_dreamside(self.sheet) is False

    def test_sleep_opens_the_dream_side_for_one_who_holds_an_opening(self):
        from actions.definitions.dreams import SleepAction

        grant_dreamside_opening(self.char)
        assert perceives_dreamside(self.sheet) is False
        result = SleepAction().run(self.char)
        assert result.success
        assert perceives_dreamside(self.sheet) is True

    def test_wake_removes_sleeping(self):
        from actions.definitions.dreams import SleepAction
        from actions.definitions.vitals import WakeAction

        grant_dreamside_opening(self.char)
        SleepAction().run(self.char)
        assert perceives_dreamside(self.sheet) is True
        result = WakeAction().run(self.char)
        assert result.success
        assert perceives_dreamside(self.sheet) is False

    def test_wake_when_already_awake(self):
        from actions.definitions.vitals import WakeAction

        result = WakeAction().run(self.char)
        assert not result.success
        assert "awake" in result.message.lower()
