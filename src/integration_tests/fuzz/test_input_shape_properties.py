"""Fuzz: an input finds only what its shape admits, and a refusal gives nothing away (#5350).

The rules, from the approved spec ("Verified leak analysis" and "Capabilities and properties an
act needs"):

- "`named()` matches only among what `admits()` passes": a typed name never finds or counts a
  character the actor cannot see.
- "A web id for a concealed character" is refused as "'<label>' not found.", the same line an
  id nobody has gets, quoting the label the client sent.
- "A requirement is checked after the input is found, never as part of finding it": a wall that
  is not movable is found by name, and the refusal says so, never that it is not there.
- "`offered()` lists every target the shape admits. The picker greys out one that fails a
  requirement and shows its reason." A concealed character is never offered.

The scene is one room: Ysmay, a visible Charlie, a concealed Charlotte (the game's
``conceals_from_perception`` condition, the way the handling-your-things journeys hide a
character), a carried cape, a wall, and a crate that is movable.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.base import Action
from actions.errors import (
    TARGET_INVALID_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.binding import bind_inputs, offered_rows
from actions.inputs.kinds import Choice, InputKind, Number, Target
from actions.inputs.requirements import HasProperty, Requirement
from actions.inputs.shapes import Carried, PersonSeen, Present, WornBy
from actions.types import PersonInput, TargetType
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory

CONCEALED = "Charlotte"


def probe(inputs: dict[str, InputKind]) -> Action:
    """An action that declares ``inputs`` and nothing else."""

    @dataclass
    class Probe(Action):
        key: str = "probe"
        name: str = "Lift"
        icon: str = "hand"
        category: str = "test"
        target_type: TargetType = TargetType.SINGLE
        inputs: ClassVar[dict[str, InputKind]] = {}
        needs: ClassVar[tuple[Requirement, ...]] = ()

    Probe.inputs = inputs
    return Probe()


class Effort(StrEnum):
    LOW = "low"
    HIGH = "high"


class InputShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDBFactory(db_key="The Lantern", db_typeclass_path="typeclasses.rooms.Room")
        people = {}
        for name in ("Ysmay", "Charlie", CONCEALED):
            character = CharacterFactory(db_key=name, location=room)
            people[name] = CharacterSheetFactory(character=character)
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=people[CONCEALED].character, condition=hidden)
        ItemInstanceFactory(
            template=ItemTemplateFactory(name="Velvet Cape"),
            game_object=ObjectDBFactory(db_key="Velvet Cape", location=people["Ysmay"].character),
            holder_character_sheet=people["Ysmay"],
        )
        ObjectDBFactory(db_key="Wall", location=room)
        crate = ObjectDBFactory(db_key="Crate", location=room)
        ObjectPropertyFactory(object=crate, property=PropertyFactory(name="movable"))
        cls.room_pk = room.pk
        cls.person_pks = {name: sheet.pk for name, sheet in people.items()}
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.person_pks["Ysmay"])

    def persona_pk(self, name: str) -> int:
        return ObjectDB.objects.get(pk=self.person_pks[name]).character_sheet.primary_persona.pk

    def thing(self, key: str) -> ObjectDB:
        return ObjectDB.objects.get(db_key=key, db_location_id=self.room_pk)

    @given(length=st.integers(2, len(CONCEALED)), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_named_never_counts_a_concealed_person(self, length: int, shout: bool) -> None:
        typed = CONCEALED[:length].upper() if shout else CONCEALED[:length]
        actor = self.actor()
        for shape in (PersonSeen(), Present()):
            found = shape.named(actor, typed, {})
            characters = [
                each.character if isinstance(each, PersonInput) else each for each in found
            ]
            self.assertNotIn(self.person_pks[CONCEALED], [each.pk for each in characters])
            # What is left is the visible Charlie, whenever the typed start is his too.
            charlie_too = "Charlie".lower().startswith(typed.lower())
            self.assertEqual([each.key for each in characters], ["Charlie"] * charlie_too)

    @given(label=st.text(min_size=1, max_size=20), nobody=st.integers(10**6, 10**9))
    @settings(max_examples=40, deadline=None)
    def test_concealed_id_reads_like_unknown_id(self, label: str, nobody: int) -> None:
        action = probe({"target": Target(PersonSeen())})
        hidden = self.persona_pk(CONCEALED)
        lines = []
        for sent in (hidden, nobody, str(nobody)):
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(
                    action,
                    self.actor(),
                    {"target_persona_id": sent},
                    labels={"target_persona_id": label},
                )
            lines.append(caught.exception.user_message)
            self.assertIsNone(caught.exception.reason)
        self.assertEqual(lines, [f"'{label}' not found."] * 3)
        seen = bind_inputs(action, self.actor(), {"target_persona_id": self.persona_pk("Charlie")})[
            "target"
        ]
        self.assertEqual(seen.character.key, "Charlie")

    @given(length=st.integers(2, 4))
    @settings(max_examples=10, deadline=None)
    def test_requirement_checked_after_finding(self, length: int) -> None:
        action = probe({"item": Target(Present(), needs=(HasProperty("movable", 1),))})
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"item": "Wall"[:length]})
        self.assertEqual(caught.exception.line, TARGET_INVALID_MESSAGE)
        self.assertEqual(caught.exception.reason, RefusalReason.LACKS_PROPERTY)
        self.assertEqual(
            caught.exception.user_message, "That is not a valid target. Wall is not movable."
        )
        crate = self.thing("Crate")
        self.assertEqual(bind_inputs(action, self.actor(), {"item": crate})["item"], crate)

    def test_offered_greys_failing_target(self) -> None:
        action = probe({"item": Target(Present(), needs=(HasProperty("movable", 1),))})
        rows = {row.label: row for row in offered_rows(action, self.actor(), "item")}
        self.assertFalse(rows["Wall"].available)
        self.assertEqual(rows["Wall"].reasons, ["Wall is not movable."])
        self.assertTrue(rows["Crate"].available)
        self.assertEqual(rows["Crate"].reasons, [])
        self.assertNotIn(CONCEALED, rows)
        self.assertIn("Charlie", rows)

    @given(extra=st.integers(-5, 10))
    @settings(max_examples=30, deadline=None)
    def test_a_number_and_a_choice_refuse_in_the_lines_the_commands_use(self, extra: int) -> None:
        action = probe(
            {
                "wound": Number(minimum=1, maximum=3),
                "effort": Choice(Effort, optional=True),
            }
        )
        if 1 <= extra <= 3:
            bound = bind_inputs(action, self.actor(), {"wound": extra, "effort": "HIGH"})
            self.assertEqual((bound["wound"], bound["effort"]), (extra, Effort.HIGH))
            return
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"wound": extra})
        self.assertIn("'wound' must be a whole number", caught.exception.user_message)
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"wound": 1, "effort": "sideways"})
        self.assertEqual(caught.exception.user_message, "'effort' must be one of: low, high.")

    def test_carried_and_worn_scopes(self) -> None:
        actor = self.actor()
        cape = Carried().named(actor, "velvet", {})
        self.assertEqual([each.display_name for each in cape], ["Velvet Cape"])
        self.assertTrue(Carried().admits(actor, cape[0], {}))
        charlie = ObjectDB.objects.get(pk=self.person_pks["Charlie"])
        self.assertFalse(WornBy("owner").admits(actor, cape[0], {"owner": charlie}))
