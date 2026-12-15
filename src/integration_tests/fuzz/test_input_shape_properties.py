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
- Today's lookup is kept, not dropped: two visible matches for a typed name give Evennia's
  numbered list (numbered within each display name), `2-bob` picks the second, and staff and
  a GM acting as one find a concealed character the way ``get_search_result`` lets them.

The scene is one room: Ysmay, a visible Charlie, a concealed Charlotte (the game's
``conceals_from_perception`` condition, the way the handling-your-things journeys hide a
character), a carried cape, a wall, and a crate that is movable.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.base import Action
from actions.constants import ActionBackend
from actions.definitions.currency import GiveCoinsAction
from actions.errors import (
    TARGET_INVALID_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.binding import bind_inputs, offered_rows
from actions.inputs.kinds import Choice, InputKind, Number, ShapedInput, Target
from actions.inputs.requirements import HasProperty, Requirement
from actions.inputs.shapes import Carried, PersonSeen, Present, WornBy
from actions.player_interface import _dispatch_scene_adaptive
from actions.registry import ACTIONS_BY_KEY
from actions.types import ActionContext, ActionRef, ActionResult, PersonInput, TargetType
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.currency.constants import parse_coppers
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.roster.factories import grant_test_tenure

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


def runnable_probe(inputs: dict[str, InputKind]) -> tuple[Action, list[dict[str, Any]]]:
    """A probe that executes, and the kwargs each ``execute`` saw."""
    seen: list[dict[str, Any]] = []

    @dataclass
    class Runnable(Action):
        key: str = "probe_run"
        name: str = "Lift"
        icon: str = "hand"
        category: str = "test"
        target_type: TargetType = TargetType.SINGLE

        def execute(
            self,
            actor: ObjectDB,
            context: ActionContext | None = None,
            **kwargs: Any,
        ) -> ActionResult:
            del actor, context
            seen.append(kwargs)
            return ActionResult(success=True, message="done")

    Runnable.inputs = inputs
    return Runnable(), seen


EXTRAS = st.dictionaries(st.sampled_from(["text", "note"]), st.text(max_size=12), max_size=2)


class Effort(StrEnum):
    LOW = "low"
    HIGH = "high"


class InputShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDBFactory(db_key="The Lantern", db_typeclass_path="typeclasses.rooms.Room")
        people = {}
        for name in ("Ysmay", "Charlie", CONCEALED, "Marshal"):
            character = CharacterFactory(db_key=name, location=room)
            people[name] = CharacterSheetFactory(character=character)
        # Three Bobs: two the actor sees, and a third in hiding.
        bobs = [
            CharacterSheetFactory(character=CharacterFactory(db_key="Bob", location=room))
            for _ in range(3)
        ]
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=people[CONCEALED].character, condition=hidden)
        ConditionInstanceFactory(target=bobs[2].character, condition=hidden)
        grant_test_tenure(people["Marshal"], AccountFactory(username="marshal", is_staff=True))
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
        cls.bob_pks = [sheet.pk for sheet in bobs]
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.person_pks["Ysmay"])

    def staff(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.person_pks["Marshal"])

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

    @given(length=st.integers(2, 3), shout=st.booleans())
    @settings(max_examples=20, deadline=None)
    def test_two_visible_matches_give_the_numbered_list(self, length: int, shout: bool) -> None:
        typed = "Bob"[:length].upper() if shout else "Bob"[:length]
        for shape in (PersonSeen(), Present()):
            action = probe({"target": Target(shape)})
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(action, self.actor(), {"target": typed})
            # The hidden third Bob is neither listed nor counted.
            self.assertEqual(
                caught.exception.user_message,
                f"More than one match for '{typed}' (please narrow target):\n 1-Bob\n 2-Bob",
            )
            self.assertIsNone(caught.exception.reason)

    @given(length=st.integers(2, 3), shout=st.booleans())
    @settings(max_examples=20, deadline=None)
    def test_a_number_narrows_to_the_nth_visible_match(self, length: int, shout: bool) -> None:
        typed = "Bob"[:length].upper() if shout else "Bob"[:length]
        for shape in (PersonSeen(), Present()):
            action = probe({"target": Target(shape)})
            actor = self.actor()
            found = []
            for number in (1, 2):
                bound = bind_inputs(action, actor, {"target": f"{number}-{typed}"})["target"]
                found.append(bound.character.pk if isinstance(bound, PersonInput) else bound.pk)
            listed = shape.named(actor, typed, {})
            self.assertEqual(
                found,
                [
                    each.character.pk if isinstance(each, PersonInput) else each.pk
                    for each in listed
                ],
            )
            self.assertEqual(sorted(found), sorted(self.bob_pks[:2]))
            # The hidden Bob is no third match.
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(action, actor, {"target": f"3-{typed}"})
            self.assertEqual(caught.exception.user_message, f"'3-{typed}' not found.")

    def test_staff_find_a_concealed_character_as_a_search_does(self) -> None:
        staff, player = self.staff(), self.actor()
        for typed in ("Charlotte", "Charlo", "Bob"):
            searched = {each.pk for each in staff.search(typed, quiet=True)}
            for shape in (PersonSeen(), Present()):
                found = shape.named(staff, typed, {})
                pks = {
                    each.character.pk if isinstance(each, PersonInput) else each.pk
                    for each in found
                }
                self.assertEqual(pks, searched, (typed, shape))
                self.assertEqual(len(found), len(searched))
            # The same text finds nothing hidden for a player, by search or by shape.
            self.assertNotIn(
                self.person_pks[CONCEALED], {each.pk for each in player.search(typed, quiet=True)}
            )
        self.assertEqual(len(PersonSeen().named(staff, "Bob", {})), 3)
        bound = bind_inputs(probe({"target": Target(PersonSeen())}), staff, {"target": "Charlotte"})
        self.assertEqual(bound["target"].character.pk, self.person_pks[CONCEALED])
        bound = bind_inputs(probe({"target": Target(Present())}), staff, {"target": "Charlotte"})
        self.assertEqual(bound["target"].pk, self.person_pks[CONCEALED])

    @given(amount=st.integers(1, 10**9))
    @settings(max_examples=40, deadline=None)
    def test_a_parsed_number_is_not_read_again(self, amount: int) -> None:
        """A number that is already a number is bound as it is: the reader is for typed text."""
        calls: list[str] = []

        def reader(text: str) -> int | None:
            calls.append(text)
            return None

        action = probe({"amount": Number(minimum=1, reader=reader)})
        bound = bind_inputs(action, self.actor(), {"amount": amount})
        self.assertEqual(bound["amount"], amount)
        self.assertEqual(calls, [])
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"amount": str(amount)})
        self.assertEqual(calls, [str(amount)])
        self.assertEqual(
            caught.exception.user_message, "'amount' must be a whole number of 1 or more."
        )

    @given(amount=st.integers(1, 10**6))
    @settings(max_examples=40, deadline=None)
    def test_a_bare_number_is_not_coin(self, amount: int) -> None:
        """``parse_coppers`` "rejects item-ish text (no unit match)": ``give 3 to Bob`` names an
        item called "3", and ``3c`` is coin."""
        action = probe({"amount": GiveCoinsAction.inputs["amount"]})
        with self.assertRaises(InputRefused):
            bind_inputs(action, self.actor(), {"amount": str(amount)})
        bound = bind_inputs(action, self.actor(), {"amount": f"{amount}c"})
        self.assertEqual(bound["amount"], amount)
        self.assertEqual(parse_coppers(str(amount)), None)

    def test_every_action_declares_an_input_after_what_it_reads(self) -> None:
        """Inputs are bound in the order declared, so a shape that reads another input comes
        after it."""
        for key, action in ACTIONS_BY_KEY.items():
            names = list(action.inputs)
            for position, name in enumerate(names):
                kind = action.inputs[name]
                for read in kind.shape.reads if isinstance(kind, ShapedInput) else ():
                    self.assertIn(read, names[:position], f"{key}: {name} reads {read}")

    @given(extras=EXTRAS)
    @settings(max_examples=25, deadline=None)
    def test_an_action_without_inputs_is_untouched(self, extras: dict[str, str]) -> None:
        action, seen = runnable_probe({})
        with patch("actions.base.bind_inputs") as check:
            result = action.run(self.actor(), **extras)
        check.assert_not_called()
        self.assertTrue(result.success)
        self.assertEqual(seen, [extras])

    @given(extras=EXTRAS)
    @settings(max_examples=25, deadline=None)
    def test_a_flow_passing_a_concealed_object_is_refused(self, extras: dict[str, str]) -> None:
        """``run()`` checks an object as it checks a name, whoever resolved it."""
        action, seen = runnable_probe({"target": Target(PersonSeen())})
        hidden = ObjectDB.objects.get(pk=self.person_pks[CONCEALED])
        refused = action.run(self.actor(), target=hidden, **extras)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, f"'{CONCEALED}' not found.")
        self.assertEqual(seen, [])
        charlie = ObjectDB.objects.get(pk=self.person_pks["Charlie"])
        done = action.run(self.actor(), target=charlie, **extras)
        self.assertTrue(done.success)
        [reached] = seen
        self.assertEqual({key: reached[key] for key in extras}, extras)
        self.assertEqual(reached["target"].pk, charlie.pk)

    @given(extras=EXTRAS)
    @settings(max_examples=15, deadline=None)
    def test_a_round_declaration_checks_inputs_and_records_nothing(
        self, extras: dict[str, str]
    ) -> None:
        action, seen = runnable_probe({"target": Target(PersonSeen())})
        ref = ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="probe_run")
        hidden = ObjectDB.objects.get(pk=self.person_pks[CONCEALED])
        ctx = MagicMock()
        with patch("actions.player_interface.get_action", return_value=action):
            result = _dispatch_scene_adaptive(
                self.actor(), ref, {"target": hidden, **extras}, ctx=ctx
            )
        self.assertFalse(result.deferred)
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, f"'{CONCEALED}' not found.")
        ctx.record_declaration.assert_not_called()
        self.assertEqual(seen, [])
