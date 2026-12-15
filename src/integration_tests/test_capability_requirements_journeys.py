"""A character who cannot speak, use her hands, walk or see is refused the act (#5350, Task 39).

Journey row: "Requirements refuse the act" in ``docs/testing/journeys.md``. Each act declares the
capability it needs (``Action.needs``) and the one shared refusal answers a miss on the web and
on telnet alike. Capability is the gate, so a character whose speech is lowered by half a level
still speaks; one whose speech is 0 does not. Acts that need nothing (``pose``, ``emit``) go on,
and so does everything a dead character may do in the ghost window.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils import create as evennia_create

from actions.errors import NOT_ABLE_MESSAGE
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from evennia_extensions.models import ExitProfile
from integration_tests.harness import JourneyCase
from world.checks.constants import ModifierLane
from world.checks.models import ModifierLevelBaseline
from world.conditions.constants import DurationType, FoundationalCapability
from world.conditions.factories import (
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import (
    apply_condition,
    get_effective_capability_level,
    remove_condition,
)
from world.currency.services import get_or_create_purse, transfer
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.mechanics.factories import ModifierCategoryFactory
from world.mechanics.models import CharacterModifier, ModifierSource, ModifierTarget
from world.traits.factories import ensure_level_ladder
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.seeds import ensure_foundational_capabilities

VOICE = "Speaking needs a voice."
HANDS = "Handling things needs working hands."
LEGS = "Moving needs mobility."
SIGHT = "Looking needs sight."


def lower(character: ObjectDB, capability: str, tenths: int) -> None:
    """Take ``tenths`` of a level off ``capability`` for ``character``, by a condition."""
    template = ConditionTemplateFactory(
        name=f"Lowered {capability} {tenths}",
        default_duration_type=DurationType.UNTIL_CURED,
        default_duration_value=0,
    )
    ConditionCapabilityEffectFactory(
        condition=template,
        capability=CapabilityType.objects.get(name=capability),
        level_tenths=-tenths,
    )
    apply_condition(character, template)


class RequirementsRefuseTheAct(JourneyCase):
    """Ysmay is a speaker with hands, legs and eyes until a condition takes one away."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        self.hall = self.make_room("The Hall")
        self.yard = self.make_room("The Yard")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="north", location=self.hall, destination=self.yard
        )
        self.lantern = ObjectDBFactory(db_key="Brass Lantern", location=self.hall)
        self.lantern_item = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Brass Lantern"), game_object=self.lantern
        )
        self.watch(self.hobb)

    def assertRefused(self, told: str, reason: str) -> None:  # noqa: N802 - unittest style
        self.assertTrue(told.startswith(f"{NOT_ABLE_MESSAGE} {reason}"), told)

    def assertRefusedOnWeb(self, result, reason: str) -> None:  # noqa: N802 - unittest style
        self.assertFalse(result.detail.success, result.detail.message)
        self.assertTrue(
            result.detail.message.startswith(f"{NOT_ABLE_MESSAGE} {reason}"),
            result.detail.message,
        )

    def test_a_character_with_no_speech_is_refused_say_whisper_and_mutter(self) -> None:
        lower(self.ysmay, FoundationalCapability.SPEECH, 10)

        self.assertRefused(self.telnet(self.ysmay, "say hello"), VOICE)
        self.assertRefused(self.telnet(self.ysmay, "whisper Hobb=hello"), VOICE)
        self.assertRefused(self.telnet(self.ysmay, "mutter Hobb=hello"), VOICE)
        self.assertRefusedOnWeb(self.web(self.ysmay, "say", text="hello"), VOICE)
        self.assertRefusedOnWeb(
            self.web(self.ysmay, "whisper", target=self.hobb, text="hello"), VOICE
        )
        self.assertRefusedOnWeb(
            self.web(self.ysmay, "mutter", receivers=[self.hobb], text="hi"), VOICE
        )
        self.assertNotIn("hello", self.said(self.hobb))

        # Acts that name no capability go on: a gesture and a description need no voice.
        self.assertIn("waves", self.telnet(self.ysmay, "pose waves"))
        self.assertTrue(self.web(self.ysmay, "pose", text="waves").detail.success)
        self.assertTrue(self.web(self.ysmay, "emit", text="A bell rings.").detail.success)
        self.assertTold(self.hobb, "A bell rings.")

    def test_half_a_level_of_speech_is_still_speech(self) -> None:
        lower(self.ysmay, FoundationalCapability.SPEECH, 5)

        self.assertIn('You say "hello"', self.telnet(self.ysmay, "say hello"))
        self.assertTrue(self.web(self.ysmay, "say", text="hello again").detail.success)
        self.assertTold(self.hobb, "hello again")

    def test_a_character_with_no_limb_use_cannot_give_or_get(self) -> None:
        lower(self.ysmay, FoundationalCapability.LIMB_USE, 10)
        transfer(
            amount=100,
            reason="journey seed",
            to_purse=get_or_create_purse(self.ysmay.sheet_data),
        )

        self.assertRefused(self.telnet(self.ysmay, "get Brass Lantern"), HANDS)
        self.assertRefused(self.telnet(self.ysmay, "give 5c to Hobb"), HANDS)
        self.assertRefusedOnWeb(
            self.web(
                self.ysmay,
                "get",
                menu_target={"kind": "items", "target_id": self.lantern_item.pk},
            ),
            HANDS,
        )
        self.assertRefusedOnWeb(
            self.web(self.ysmay, "give_coins", recipient=self.hobb, amount=5), HANDS
        )
        self.assertEqual(self.lantern.location, self.hall)

    def test_a_character_with_no_movement_cannot_walk_an_exit(self) -> None:
        lower(self.ysmay, FoundationalCapability.MOVEMENT, 10)
        north = ObjectDB.objects.get(db_key="north", db_location=self.hall)

        self.assertRefused(self.telnet(self.ysmay, "north"), LEGS)
        self.assertRefusedOnWeb(self.web(self.ysmay, "traverse_exit", target=north), LEGS)
        self.assertEqual(self.ysmay.location, self.hall)

    def test_a_character_with_no_sight_cannot_look(self) -> None:
        lower(self.ysmay, FoundationalCapability.SIGHT, 10)

        self.assertRefused(self.telnet(self.ysmay, "look"), SIGHT)
        self.assertRefusedOnWeb(self.web(self.ysmay, "look"), SIGHT)

    def test_a_level_the_check_scale_has_no_row_for_is_a_refusal_and_a_logged_error(self) -> None:
        """A capability raised to a level past the top authored CHECK row cannot be read. The
        player is told the act cannot be done now, staff get an error in the log, and no
        traceback leaves the action."""
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK, level__gt=1).delete()
        lower(self.ysmay, FoundationalCapability.SPEECH, -15)  # +15 tenths: level 2.5
        told = "That cannot be done now. Staff have not finished setting this up."

        with self.assertLogs("actions.inputs.binding", level="ERROR") as logged:
            on_telnet = self.telnet(self.ysmay, "say hello")
            on_web = self.web(self.ysmay, "say", text="hello")

        self.assertIn(told, on_telnet)
        self.assertFalse(on_web.detail.success)
        self.assertEqual(on_web.detail.message, told)
        self.assertEqual(len(logged.records), 2)
        self.assertIn("speech", logged.output[0])
        self.assertNotIn("hello", self.said(self.hobb))

    def test_a_repeat_say_look_get_and_walk_read_no_capability_or_lock_row(self) -> None:
        """What the requirements and the gates read is kept in memory: the capability catalog
        (the rows ``say`` follows hearing through included), the conditions and modifiers that
        move a capability, and an exit's profile. The second time a line is typed, no query
        touches those tables, and the capability levels themselves are read with no query at
        all."""
        north = ObjectDB.objects.get(db_key="north", db_location=self.hall)
        ExitProfile.get_or_create_for_exit(north)
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="south", location=self.yard, destination=self.hall
        )
        lines = ("say hello", "look", "get Brass Lantern", "drop Brass Lantern", "north", "south")
        for line in lines:
            self.telnet(self.ysmay, line)
        self.assertEqual(self.ysmay.location, self.hall)

        for line in lines:
            with CaptureQueriesContext(connection) as queries:
                self.telnet(self.ysmay, line)
            read = [
                query["sql"]
                for query in queries.captured_queries
                if any(
                    f'FROM "{table}"' in query["sql"]
                    for table in (
                        "arxii_capabilitytype",
                        "arxii_application",
                        "arxii_exitprofile",
                        "arxii_charactermodifier",
                        "arxii_conditioncapabilityeffect",
                    )
                )
            ]
            self.assertEqual(read, [], line)
        self.assertEqual(self.ysmay.location, self.hall)

        sheet = self.ysmay.sheet_data
        for name in (
            FoundationalCapability.SPEECH,
            FoundationalCapability.MOVEMENT,
            FoundationalCapability.LIMB_USE,
            FoundationalCapability.SIGHT,
        ):
            capability = CapabilityType.objects.get(name=name)
            with self.assertNumQueries(0):
                level = get_effective_capability_level(sheet, capability)
            self.assertEqual(level, Decimal(1), name)

    def test_a_repeat_read_never_answers_with_a_level_a_write_has_changed(self) -> None:
        """Every writer of what a capability level adds up reaches the next read: applying and
        removing a condition, a staff edit to the condition's effect, and a character modifier
        added, deleted by queryset and deleted through its source. A temporary modifier that has
        run out stays out of a read that was cached while it ran."""
        speech = CapabilityType.objects.get(name=FoundationalCapability.SPEECH)
        sheet = self.ysmay.sheet_data
        self.assertIn('You say "hello"', self.telnet(self.ysmay, "say hello"))
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(1))

        template = ConditionTemplateFactory(
            name="Hushed",
            default_duration_type=DurationType.UNTIL_CURED,
            default_duration_value=0,
        )
        effect = ConditionCapabilityEffectFactory(
            condition=template, capability=speech, level_tenths=-10
        )
        apply_condition(self.ysmay, template)
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(0))
        self.assertRefused(self.telnet(self.ysmay, "say hello"), VOICE)

        effect.level_tenths = -5
        effect.save()
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal("0.5"))
        self.assertIn('You say "hello"', self.telnet(self.ysmay, "say hello"))

        remove_condition(self.ysmay, template)
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(1))

        target = ModifierTarget.objects.create(
            name="speech_points",
            category=ModifierCategoryFactory(name="capability"),
            description="test",
            display_order=0,
            is_active=True,
            target_capability=speech,
        )
        lapsed = CharacterModifier.objects.create(
            character=sheet,
            target=target,
            value=-30,
            source=ModifierSource.objects.create(),
            expires_at=timezone.now() - timedelta(hours=1),
        )
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(1))
        lapsed.delete()

        CharacterModifier.objects.create(
            character=sheet, target=target, value=-30, source=ModifierSource.objects.create()
        )
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(0))
        self.assertRefused(self.telnet(self.ysmay, "say hello"), VOICE)
        CharacterModifier.objects.filter(character=sheet, target=target).delete()
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(1))

        source = ModifierSource.objects.create()
        CharacterModifier.objects.create(character=sheet, target=target, value=-30, source=source)
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(0))
        source.delete()
        self.assertEqual(get_effective_capability_level(sheet, speech), Decimal(1))
        self.assertIn('You say "hello"', self.telnet(self.ysmay, "say hello"))

    def test_a_staff_avatar_with_no_sheet_holds_every_capability_at_its_innate_level(self) -> None:
        """Nothing can lower the capabilities of a character with no sheet, so the rows that
        every character holds at level 1 never refuse it: it walks, gets, gives, speaks and
        looks as it did before the rows existed."""
        avatar = CharacterFactory(db_key="Warden", location=self.hall)
        self.assertIsNone(avatar.character_sheet)
        north = ObjectDB.objects.get(db_key="north", db_location=self.hall)

        self.assertNotIn(NOT_ABLE_MESSAGE, self.telnet(avatar, "get Brass Lantern"))
        self.assertEqual(self.lantern.location, avatar)
        self.assertNotIn(NOT_ABLE_MESSAGE, self.telnet(avatar, "give Brass Lantern to Hobb"))
        self.assertEqual(self.lantern.location, self.hobb)
        self.assertNotIn(NOT_ABLE_MESSAGE, self.telnet(avatar, "say hello"))
        self.assertNotIn(NOT_ABLE_MESSAGE, self.telnet(avatar, "look"))
        self.assertTrue(self.web(avatar, "traverse_exit", target=north).detail.success)
        self.assertEqual(avatar.location, self.yard)

    def test_the_dead_in_the_ghost_window_still_look_and_pose(self) -> None:
        CharacterVitalsFactory(
            character_sheet=self.ysmay.sheet_data,
            life_state=CharacterLifeState.DEAD,
            died_at=timezone.now(),
        )

        self.assertTrue(self.web(self.ysmay, "look").detail.success)
        self.assertTrue(self.web(self.ysmay, "pose", text="drifts past.").detail.success)
        self.assertEqual(
            "The dead cannot do that.", self.web(self.ysmay, "say", text="x").detail.message
        )
