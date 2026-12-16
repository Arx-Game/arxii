"""Journeys for the one shared property reader (#5350).

Ysmay stands in a room with a gate that wants to be pried and she is mighty enough to try.
Prying needs the target to be ``noble`` (the capability's prerequisite, an invented rule for
the test). Whether a target is ``noble`` is one question with one answer, however it came to
be: a stored property row, a tag on the persona it presents as, or a condition that grants it.

Expected values are written from the spec (#5350, "Properties"), never read back from the
code: a property from a persona tag counts, and so does one from a hidden condition; it shows
unless every condition that grants it is hidden (``is_visible_to_others`` False); a stored row
carries its own value; a granted property is worth 1; a target with none reads 0 and does not
show; and a condition-granted ``flammable`` takes fire damage like a stored one.

The assertions live in ``_OnePropertyReaderScenes``. The fast tier runs them as
``OnePropertyReaderFast``; the journey, ``OnePropertyReader``, runs the same ones on Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar
from unittest.mock import patch

from django.contrib import admin
from django.forms import modelform_factory
from django.test import RequestFactory, TestCase
from django.urls import reverse
from evennia.commands.cmdset import CmdSet
from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.inputs.binding import offered_rows
from actions.inputs.kinds import InputKind, Target
from actions.inputs.requirements import HasProperty
from actions.inputs.shapes import Present
from actions.registry import ACTIONS_BY_KEY
from actions.types import ActionContext, ActionResult, TargetType
from commands.command import ArxCommand
from commands.syntax.forms import Form
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import SeededLevelLadderMixin
from world.conditions.admin import ConditionStageAdmin, ConditionTemplateAdmin
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionStage, ConditionTemplate
from world.conditions.services import apply_condition
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    ObjectPropertyFactory,
    PrerequisiteFactory,
    PropertyDamageModifierFactory,
    PropertyFactory,
)
from world.mechanics.property_reader import (
    NO_PROPERTY,
    PropertyReading,
    read_properties,
    read_property,
)
from world.mechanics.services import property_damage_bonus
from world.scenes.admin import PersonaAdmin
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.models import Persona
from world.seeds.modifier_values import seed_check_level_baselines

PRY = "Pry the gate"
FIRE_BONUS = 10


class _OnePropertyReaderScenes:
    """The scene and the rules; mixed into a ``TestCase`` and a ``JourneyCase``."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()  # ty: ignore[unresolved-attribute] - mixed in ahead of a TestCase
        cls.room = JourneyCase.make_room()
        cls.ysmay = JourneyCase.make_player("Ysmay", room=cls.room)
        cls.noble = PropertyFactory(name="noble")
        cls.stuck = PropertyFactory(name="Stuck shut")
        cls.flammable = PropertyFactory(name="flammable")

        hauling = CapabilityTypeFactory(name="Hauling", innate_level_tenths=0)
        hauling.prerequisite = PrerequisiteFactory(
            name="Only the noble",
            property=cls.noble,
            property_holder=PropertyHolder.TARGET,
            minimum_value=1,
        )
        hauling.save()
        mighty = ConditionTemplateFactory(name="Mighty")
        seed_check_level_baselines()
        ConditionCapabilityEffectFactory(condition=mighty, capability=hauling, level_tenths=5)
        apply_condition(cls.ysmay, mighty)

        cls.gate_template = ChallengeTemplateFactory(name="Stuck gate", severity_level=0)
        ChallengeTemplatePropertyFactory(challenge_template=cls.gate_template, property=cls.stuck)
        pry = ApplicationFactory(name="Pry gate", capability=hauling, target_property=cls.stuck)
        ChallengeApproachFactory(
            challenge_template=cls.gate_template,
            application=pry,
            check_type=CheckTypeFactory(),
            display_name=PRY,
        )
        cls.fire = DamageTypeFactory(name="Fire")
        PropertyDamageModifierFactory(
            property=cls.flammable, damage_type=cls.fire, modifier_value=FIRE_BONUS
        )

    # -- helpers --------------------------------------------------------------

    @staticmethod
    def save_through_admin(model_admin: admin.ModelAdmin, row, property_ids: list[int]) -> None:
        """Set ``row``'s properties the way its admin page saves them."""
        form_class = modelform_factory(type(row), fields=["properties"])
        form = form_class({"properties": property_ids}, instance=row)
        assert form.is_valid(), form.errors
        form.save(commit=False)
        request = RequestFactory().post("/")
        model_admin.save_related(request, form, [], change=True)

    def a_gate(self, name: str = "Gate"):
        """A gate on the landing that Ysmay may try to pry."""
        gate = ObjectDBFactory(db_key=name, location=self.room)
        ObjectPropertyFactory(object=gate, property=self.stuck)
        ChallengeInstanceFactory(
            template=self.gate_template, location=self.room, target_object=gate
        )
        return gate

    def condition_granting(self, prop, *, visible: bool, name: str):
        template = ConditionTemplateFactory(name=name, is_visible_to_others=visible)
        template.properties.add(prop)
        return template

    def offered(self, gate) -> bool:
        """Whether the web list offers Ysmay the pry on ``gate`` as something she can do now."""
        url = reverse("actions:available-actions", args=[self.ysmay.pk])
        response = JourneyCase.api(JourneyCase.account_of(self.ysmay)).get(url)
        self.assertEqual(response.status_code, 200, response.content[:500])  # ty: ignore[unresolved-attribute]
        entries = [
            entry
            for entry in response.data["results"]
            if entry["display_name"] == PRY
            and entry["ref"]["challenge_instance_id"] is not None
            and gate.pk == self._instance_target(entry["ref"]["challenge_instance_id"])
        ]
        return any(entry["prerequisite_met"] for entry in entries)

    @staticmethod
    def _instance_target(instance_id: int) -> int:
        from world.mechanics.models import ChallengeInstance

        return ChallengeInstance.objects.get(pk=instance_id).target_object_id

    # -- the rules ------------------------------------------------------------

    def test_a_persona_tag_on_the_target_counts(self) -> None:
        target = JourneyCase.make_player("Lord Aldous", room=self.room)
        target.sheet_data.primary_persona.properties.add(self.noble)
        gate = self.a_gate()
        self.assertFalse(self.offered(gate))  # the gate is not noble

        ChallengeInstanceFactory(
            template=self.gate_template, location=self.room, target_object=target
        )
        ObjectPropertyFactory(object=target, property=self.stuck)

        self.assertEqual(read_property(target, self.noble), PropertyReading(value=1, shows=True))
        self.assertTrue(self.offered(target))

    def test_only_the_face_presented_counts(self) -> None:
        target = JourneyCase.make_player("Lord Aldous", room=self.room)
        sheet = target.sheet_data
        sheet.primary_persona.properties.add(self.noble)
        mask = PersonaFactory(
            character_sheet=sheet, persona_type=PersonaType.TEMPORARY, name="A Veiled Stranger"
        )
        sheet.active_persona = mask
        sheet.save()

        self.assertEqual(read_property(target, self.noble), NO_PROPERTY)

        self.save_through_admin(PersonaAdmin(Persona, admin.site), mask, [self.noble.pk])

        self.assertEqual(read_property(target, self.noble), PropertyReading(1, True))

    def test_a_hidden_condition_counts_but_does_not_show(self) -> None:
        gate = self.a_gate()
        apply_condition(
            gate, self.condition_granting(self.noble, visible=False, name="Hidden bloodline")
        )

        self.assertEqual(read_property(gate, self.noble), PropertyReading(value=1, shows=False))
        self.assertTrue(self.offered(gate))

    def test_a_visible_condition_shows(self) -> None:
        gate = self.a_gate()
        apply_condition(gate, self.condition_granting(self.noble, visible=True, name="Gills"))

        self.assertEqual(read_property(gate, self.noble), PropertyReading(value=1, shows=True))

    def test_a_condition_stage_grants_through_its_template_visibility(self) -> None:
        gate = self.a_gate()
        template = ConditionTemplateFactory(
            name="Rising blood", has_progression=True, is_visible_to_others=False
        )
        stage = ConditionStageFactory(condition=template, stage_order=1)
        stage.properties.add(self.noble)
        ConditionInstanceFactory(target=gate, condition=template, current_stage=stage)

        self.assertEqual(read_property(gate, self.noble), PropertyReading(value=1, shows=False))

    def test_a_stored_value_is_its_own_and_shows(self) -> None:
        gate = self.a_gate()
        ObjectPropertyFactory(object=gate, property=self.noble, value=3)

        self.assertEqual(read_property(gate, self.noble), PropertyReading(value=3, shows=True))

    def test_the_highest_source_wins_and_any_showing_source_shows(self) -> None:
        gate = self.a_gate()
        ObjectPropertyFactory(object=gate, property=self.noble, value=3)
        apply_condition(
            gate, self.condition_granting(self.noble, visible=False, name="Hidden bloodline")
        )

        self.assertEqual(read_property(gate, self.noble), PropertyReading(value=3, shows=True))

    def test_a_target_with_none_reads_nothing_and_is_not_offered(self) -> None:
        gate = self.a_gate()

        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)
        self.assertFalse(self.offered(gate))

    def test_reading_many_holders_at_once_agrees_with_reading_each(self) -> None:
        stored = self.a_gate("Stored")
        ObjectPropertyFactory(object=stored, property=self.noble, value=2)
        granted = self.a_gate("Granted")
        apply_condition(
            granted, self.condition_granting(self.noble, visible=False, name="Hidden bloodline")
        )
        bare = self.a_gate("Bare")

        everything = read_properties([stored, granted, bare])

        self.assertEqual(everything[stored.pk][self.noble.pk], PropertyReading(2, True))
        self.assertEqual(everything[granted.pk][self.noble.pk], PropertyReading(1, False))
        self.assertNotIn(self.noble.pk, everything[bare.pk])
        self.assertEqual(everything[bare.pk], {self.stuck.pk: PropertyReading(1, True)})

    def test_a_condition_granted_flammable_takes_fire_damage(self) -> None:
        torch = ObjectDBFactory(db_key="Torch", location=self.room)
        apply_condition(
            torch, self.condition_granting(self.flammable, visible=False, name="Soaked in oil")
        )
        dry = ObjectDBFactory(db_key="Stone", location=self.room)

        self.assertEqual(property_damage_bonus(torch, self.fire), FIRE_BONUS)
        self.assertEqual(property_damage_bonus(dry, self.fire), 0)

    def test_a_sheets_has_property_reads_persona_tags_and_conditions(self) -> None:
        target = JourneyCase.make_player("Lord Aldous", room=self.room)
        sheet = target.sheet_data
        self.assertFalse(sheet.has_property(self.noble))

        apply_condition(
            target, self.condition_granting(self.noble, visible=False, name="Hidden bloodline")
        )

        self.assertTrue(sheet.has_property(self.noble))

    def test_a_characters_has_property_reads_by_name_through_the_reader(self) -> None:
        target = JourneyCase.make_player("Lord Aldous", room=self.room)
        self.assertFalse(target.has_property("noble"))

        self.save_through_admin(
            PersonaAdmin(Persona, admin.site), target.sheet_data.primary_persona, [self.noble.pk]
        )

        self.assertTrue(target.has_property("noble"))
        self.assertFalse(target.has_property("no such property"))


class OnePropertyReaderFast(_OnePropertyReaderScenes, SeededLevelLadderMixin, TestCase):
    """The fast tier's run of the rules, and what a repeat read costs."""

    def a_lord(self, name: str = "Lord Aldous"):
        """A character with a stored property, a persona tag and a hidden condition."""
        lord = JourneyCase.make_player(name, room=self.room)
        ObjectPropertyFactory(object=lord, property=self.stuck, value=2)
        lord.sheet_data.primary_persona.properties.add(self.noble)
        apply_condition(
            lord, self.condition_granting(self.flammable, visible=False, name=f"Oiled {name}")
        )
        return lord

    def test_a_repeat_read_of_one_holder_costs_no_query(self) -> None:
        lord = self.a_lord()
        first = read_property(lord, self.noble)

        with self.assertNumQueries(0):
            again = read_property(lord, self.noble)
            stored = read_property(lord, self.stuck)
            granted = read_property(lord, self.flammable)

        self.assertEqual(again, first)
        self.assertEqual(first, PropertyReading(1, True))
        self.assertEqual(stored, PropertyReading(2, True))
        self.assertEqual(granted, PropertyReading(1, False))

    def test_a_repeat_read_of_many_holders_costs_no_query(self) -> None:
        lord = self.a_lord()
        gate = self.a_gate()
        bare = ObjectDBFactory(db_key="Bare", location=self.room)
        first = read_properties([lord, gate, bare])

        with self.assertNumQueries(0):
            again = read_properties([lord, gate, bare])

        self.assertEqual(again, first)
        self.assertEqual(again[lord.pk][self.noble.pk], PropertyReading(1, True))
        self.assertEqual(again[bare.pk], {})

    def test_a_stored_row_written_after_a_read_is_seen(self) -> None:
        gate = self.a_gate()
        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)

        ObjectPropertyFactory(object=gate, property=self.noble, value=4)
        self.assertEqual(read_property(gate, self.noble), PropertyReading(4, True))

        gate.object_properties.filter(property=self.noble).delete()
        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)

    def test_a_persona_tag_added_through_its_admin_is_seen_by_the_next_read(self) -> None:
        target = JourneyCase.make_player("Lord Aldous", room=self.room)
        persona = target.sheet_data.primary_persona
        self.assertEqual(read_property(target, self.noble), NO_PROPERTY)

        self.save_through_admin(PersonaAdmin(Persona, admin.site), persona, [self.noble.pk])

        self.assertEqual(read_property(target, self.noble), PropertyReading(1, True))

        self.save_through_admin(PersonaAdmin(Persona, admin.site), persona, [])

        self.assertEqual(read_property(target, self.noble), NO_PROPERTY)

    def test_a_property_added_to_a_condition_template_through_its_admin_is_seen(self) -> None:
        gate = self.a_gate()
        template = ConditionTemplateFactory(name="Bloodline", is_visible_to_others=False)
        apply_condition(gate, template)
        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)

        self.save_through_admin(
            ConditionTemplateAdmin(ConditionTemplate, admin.site), template, [self.noble.pk]
        )

        self.assertEqual(read_property(gate, self.noble), PropertyReading(1, False))

        self.save_through_admin(ConditionTemplateAdmin(ConditionTemplate, admin.site), template, [])

        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)


class OnePropertyReader(_OnePropertyReaderScenes, SeededLevelLadderMixin, JourneyCase):
    """The journey's run of the rules, on Postgres."""

    def test_a_property_added_to_a_condition_stage_through_its_admin_is_seen(self) -> None:
        gate = self.a_gate()
        template = ConditionTemplateFactory(
            name="Rising blood", has_progression=True, is_visible_to_others=False
        )
        stage = ConditionStageFactory(condition=template, stage_order=1)
        ConditionInstanceFactory(target=gate, condition=template, current_stage=stage)
        self.assertEqual(read_property(gate, self.noble), NO_PROPERTY)

        self.save_through_admin(
            ConditionStageAdmin(ConditionStage, admin.site), stage, [self.noble.pk]
        )

        self.assertEqual(read_property(gate, self.noble), PropertyReading(1, False))


NOT_VALID = "That is not a valid target."
NEEDS_THREE = 3


@dataclass
class _Anoint(Action):
    """A probe action: anoint a thing that is noble at level 3 or more (#5350)."""

    key: str = "anoint"
    name: str = "Anoint"
    icon: str = "hand"
    category: str = "test"
    target_type: TargetType = TargetType.SINGLE
    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Present(), needs=(HasProperty("noble", NEEDS_THREE),))
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        del actor, context
        return ActionResult(success=True, message=f"You anoint {kwargs['item'].key}.")


@dataclass
class _Bless(Action):
    """A probe action: bless a thing that is blessed at level 3 or more. Some hidden condition
    grants ``blessed``, so a holder may carry it unseen (#5350)."""

    key: str = "bless"
    name: str = "Bless"
    icon: str = "hand"
    category: str = "test"
    target_type: TargetType = TargetType.SINGLE
    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Target(Present(), needs=(HasProperty("blessed", NEEDS_THREE),))
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        del actor, context
        return ActionResult(success=True, message=f"You bless {kwargs['item'].key}.")


class _CmdAnoint(ArxCommand):
    key = "anoint"
    locks = "cmd:all()"
    action = _Anoint()
    forms = (Form("<item>", _Anoint),)


class _CmdBless(ArxCommand):
    key = "bless"
    locks = "cmd:all()"
    action = _Bless()
    forms = (Form("<item>", _Bless),)


class _AnointCmdSet(CmdSet):
    key = "anoint_probe"

    def at_cmdset_creation(self) -> None:
        self.add(_CmdAnoint())
        self.add(_CmdBless())


class _HasPropertyThroughTheReaderScenes:
    """A target is noble enough by any route the one reader counts, and a miss is worded once.

    Ysmay may anoint a thing that is noble at level 3. Expected lines come from the spec
    (#5350, "Properties" and "Shared refusal lines"): a target with no source reads "is not
    noble", one that shows some below the need reads "is not noble enough", and
    one whose only source is hidden is listed as any other and refused in the shared
    "not a valid target" line with no reason.

    ``blessed`` is a property a hidden condition can grant (owner ruling 2026-12-16, "show all
    as valid"): its picker offers every target as available, so nobody can tell who carries
    it unseen, and a refusal on use says why. ``noble`` has no hidden source, so it shows on
    whoever holds it and a miss is named.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()  # ty: ignore[unresolved-attribute] - mixed in ahead of a TestCase
        cls.room = JourneyCase.make_room()
        cls.ysmay = JourneyCase.make_player("Ysmay", room=cls.room)
        cls.noble = PropertyFactory(name="noble")
        cls.plain = ObjectDBFactory(db_key="Plain", location=cls.room)
        cls.low = ObjectDBFactory(db_key="Low", location=cls.room)
        ObjectPropertyFactory(object=cls.low, property=cls.noble, value=1)
        cls.high = ObjectDBFactory(db_key="High", location=cls.room)
        ObjectPropertyFactory(object=cls.high, property=cls.noble, value=NEEDS_THREE)
        cls.blessed = PropertyFactory(name="blessed")
        cls.veiled = ObjectDBFactory(db_key="Veiled", location=cls.room)
        veil = ConditionTemplateFactory(name="Hidden blessing", is_visible_to_others=False)
        veil.properties.add(cls.blessed)
        apply_condition(cls.veiled, veil)

    def setUp(self) -> None:
        super().setUp()  # ty: ignore[unresolved-attribute] - mixed in ahead of a TestCase
        patcher = patch.dict(ACTIONS_BY_KEY, {"anoint": _Anoint(), "bless": _Bless()})
        patcher.start()
        self.addCleanup(patcher.stop)  # ty: ignore[unresolved-attribute]
        self.ysmay.cmdset.add(_AnointCmdSet)

    def test_the_picker_greys_what_lacks_a_showing_property_with_its_reason(self) -> None:
        rows = {row.label: row for row in offered_rows(_Anoint(), self.ysmay, "item")}

        self.assertFalse(rows["Plain"].available)
        self.assertEqual(["Plain is not noble."], rows["Plain"].reasons)
        self.assertFalse(rows["Low"].available)
        self.assertEqual(["Low is not noble enough."], rows["Low"].reasons)
        self.assertTrue(rows["High"].available)

    def test_a_property_that_can_be_held_unseen_offers_every_target_and_refuses_on_use(
        self,
    ) -> None:
        rows = {row.label: row for row in offered_rows(_Bless(), self.ysmay, "item")}
        for label in ("Plain", "Low", "High", "Veiled"):
            self.assertTrue(rows[label].available, label)
            self.assertEqual([], rows[label].reasons, label)

        # Once tried, a miss says why (owner ruling 2026-12-16). The one who carries it
        # unseen below the level and the one who has none read the same reason: a hidden
        # source never shows how much of it there is.
        for who in ("Plain", "Veiled"):
            line = f"{NOT_VALID} {who} is not blessed."
            self.assertEqual(line, self.telnet(self.ysmay, f"bless {who}").strip())  # ty: ignore[unresolved-attribute]
            self.assertEqual(
                line,
                self.web(self.ysmay, "bless", item=who).detail.message,  # ty: ignore[unresolved-attribute]
            )

    def test_the_refusal_names_the_same_reason_on_both_clients(self) -> None:
        line = f"{NOT_VALID} Low is not noble enough."
        self.assertEqual(line, self.telnet(self.ysmay, "anoint Low").strip())  # ty: ignore[unresolved-attribute]
        self.assertEqual(
            line,
            self.web(self.ysmay, "anoint", item="Low").detail.message,  # ty: ignore[unresolved-attribute]
        )
        self.assertEqual("You anoint High.", self.telnet(self.ysmay, "anoint High").strip())  # ty: ignore[unresolved-attribute]

    def test_a_challenge_prerequisite_gives_the_picker_the_same_reason(self) -> None:
        need = PrerequisiteFactory(
            name="Only the noble",
            property=self.noble,
            property_holder=PropertyHolder.TARGET,
            minimum_value=NEEDS_THREE,
        )
        evaluated = need.evaluate(self.ysmay, self.low, self.room)
        self.assertFalse(evaluated.met)
        self.assertEqual("Low is not noble enough.", evaluated.reason)
        self.assertEqual(
            "Plain is not noble.", need.evaluate(self.ysmay, self.plain, self.room).reason
        )
        self.assertTrue(need.evaluate(self.ysmay, self.high, self.room).met)


class HasPropertyThroughTheReader(_HasPropertyThroughTheReaderScenes, JourneyCase):
    """The journey: telnet through the handler, and web through dispatch, on Postgres."""
