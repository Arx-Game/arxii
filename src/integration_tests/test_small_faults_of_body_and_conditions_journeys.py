"""Journeys: small faults of dreams, the calendar, held conditions and changing back.

The expected behavior comes from ``docs/systems/dreams.md`` (a dreamer perceives the dream room
they are in), ``docs/systems/conditions.md`` (a suppressed condition is held; one whose
suppression has run out is in force) and the docstrings of the services named in each test.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.test import override_settings, tag
from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.conditions.capability_content import AT_WILL_SHIFTING
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCategoryFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import (
    apply_condition,
    has_condition,
    is_concealed,
    suppress_condition,
)
from world.dreams.models import DreamReflection
from world.forms.factories import AlternateSelfFactory, CharacterFormFactory
from world.forms.models import ActiveAlternateSelf, CharacterFormState, FormType
from world.game_clock.factories import GameClockFactory
from world.game_clock.tasks import aging_birthday_tick_task
from world.mechanics.factories import ModifierCategoryFactory, ModifierSourceFactory
from world.mechanics.models import CharacterModifier, ModifierTarget
from world.traits.factories import ensure_level_ladder
from world.vitals.factories import grant_dreamside_opening
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class GoingDeeperIntoADream(JourneyCase):
    """Ysmay sleeps in the Tower, whose dream has a deeper dream under it."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        tower = self.make_room("The Tower")
        DreamReflection.objects.create(
            waking_room=RoomProfileFactory(objectdb=tower),
            dream_room=RoomProfileFactory(objectdb=self.make_room("The Tower in Mist")),
            descent_target=RoomProfileFactory(objectdb=self.make_room("The Drowned Stair")),
        )
        self.ysmay = self.make_player("Ysmay", room=tower)
        grant_dreamside_opening(self.ysmay)
        self.telnet(self.ysmay, "sleep")

    def panel_room(self) -> str:
        url = f"/api/dreams/{self.ysmay.sheet_data.pk}/"
        return self.api(self.account_of(self.ysmay)).get(url).json()["dream_room"]["key"]

    @tag("regression")
    def test_look_and_the_panel_show_the_deeper_dream(self) -> None:
        """Regression for the deeper dream showing as the shared dream room."""
        down = self.web(self.ysmay, "descend").detail
        self.assertTrue(down.success, down.message)

        self.assertIn("The Drowned Stair", self.telnet(self.ysmay, "look"))
        self.assertEqual(self.panel_room(), "The Drowned Stair")

        up = self.web(self.ysmay, "ascend").detail
        self.assertTrue(up.success, up.message)
        self.assertIn("The Tower in Mist", self.telnet(self.ysmay, "look"))
        self.assertEqual(self.panel_room(), "The Tower in Mist")


class TheFirstDayOfTheCalendar(JourneyCase):
    """The game clock stands on the first day of year 1."""

    @tag("regression")
    def test_the_birthday_task_runs(self) -> None:
        """Regression for the birthday task raising where there is no day before."""
        GameClockFactory(anchor_ic_time=datetime(1, 1, 1, tzinfo=UTC), paused=True)

        aging_birthday_tick_task()


class AHeldCondition(JourneyCase):
    """Ysmay carries a condition that hides them, and something holds it back."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Glade"))
        self.hidden = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        apply_condition(self.ysmay, self.hidden)

    def run_out(self) -> None:
        row = ConditionInstance.objects.get(target=self.ysmay)
        row.suppressed_until = timezone.now() - timedelta(hours=1)
        row.save(update_fields=["suppressed_until"])

    @tag("regression")
    def test_applying_it_again_keeps_it_held(self) -> None:
        """Regression for a second application of a suppressed condition raising."""
        suppress_condition(self.ysmay, self.hidden)

        result = apply_condition(self.ysmay, self.hidden)

        self.assertTrue(result.success, result.message)
        self.assertEqual(ConditionInstance.objects.filter(target=self.ysmay).count(), 1)
        self.assertFalse(has_condition(self.ysmay, self.hidden))

    @tag("regression")
    def test_it_hides_again_once_the_suppression_runs_out(self) -> None:
        """Regression for a run-out suppression still counting on some readers."""
        suppress_condition(self.ysmay, self.hidden, duration_rounds=2)
        self.assertFalse(is_concealed(self.ysmay))

        self.run_out()

        self.assertTrue(has_condition(self.ysmay, self.hidden))
        self.assertTrue(is_concealed(self.ysmay))

    @tag("regression")
    def test_a_new_suppression_holds_after_one_has_run_out(self) -> None:
        """Regression for an open-ended suppression keeping the old, passed end."""
        suppress_condition(self.ysmay, self.hidden, duration_rounds=2)
        self.run_out()

        suppress_condition(self.ysmay, self.hidden)

        self.assertFalse(has_condition(self.ysmay, self.hidden))


class ChangingBackWithNoTrueForm(JourneyCase):
    """Ysmay has alternate selves and no true form on record."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Glade"))
        self.sheet = self.ysmay.sheet_data
        capability = CapabilityTypeFactory(name=AT_WILL_SHIFTING, innate_level_tenths=0)
        target = ModifierTarget.objects.create(
            name=f"capability_{capability.pk}",
            category=ModifierCategoryFactory(name="capability"),
            target_capability=capability,
        )
        CharacterModifier.objects.create(
            character=self.sheet, target=target, source=ModifierSourceFactory(), value=1
        )

    def shift_and_revert(self, alt) -> None:
        shifted = self.web(self.ysmay, "shift_form", alternate_self_id=alt.pk).detail
        self.assertTrue(shifted.success, shifted.message)

        back = self.web(self.ysmay, "revert_form").detail

        self.assertTrue(back.success, back.message)
        self.assertIsNone(ActiveAlternateSelf.objects.get(character=self.sheet).alternate_self)

    @tag("regression")
    def test_a_self_with_no_body_of_its_own(self) -> None:
        """Regression for changing back raising when there is no true form."""
        self.shift_and_revert(AlternateSelfFactory(character=self.sheet, display_name="the Owl"))

    @tag("regression")
    def test_a_self_with_a_body_of_its_own(self) -> None:
        """Regression for changing back raising when there is no true form."""
        beast = CharacterFormFactory(
            character=self.sheet, name="Beast", form_type=FormType.ALTERNATE
        )
        self.shift_and_revert(
            AlternateSelfFactory(character=self.sheet, form=beast, display_name="the Beast")
        )

        self.assertIsNone(CharacterFormState.objects.get(character=self.sheet).active_form)
