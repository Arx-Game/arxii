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

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import assume, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.base import Action
from actions.constants import ActionBackend
from actions.definitions.currency import GiveCoinsAction
from actions.definitions.locations import StartBuildingRenovationAction
from actions.definitions.magic_shapes import OwnThread
from actions.definitions.movement import GiveAction
from actions.definitions.perception import LookAtItemAction
from actions.definitions.standoff_inputs import GROUP_HERE
from actions.definitions.study import StudyAction, StudyItemAction
from actions.errors import (
    TARGET_INVALID_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.binding import bind_inputs, offered_rows
from actions.inputs.kinds import (
    Choice,
    InputKind,
    Number,
    Pair,
    PairValue,
    Record,
    ShapedInput,
    Target,
    Text,
    sent_as,
)
from actions.inputs.requirements import HasCapability, HasProperty, IsItem, Requirement
from actions.inputs.shapes import (
    Carried,
    ContainerInReach,
    Here,
    ItemSeen,
    KnownTechnique,
    NamedRow,
    OpponentInFight,
    PersonSeen,
    Present,
    label_of,
)
from actions.kwarg_parsing import acting_account
from actions.player_interface import (
    _dispatch_scene_adaptive,
    _web_dispatch_kwargs,
    dispatch_player_action,
)
from actions.prerequisites import Prerequisite
from actions.registry import ACTIONS_BY_KEY
from actions.target_menu_types import MENU_TARGET_KEY
from actions.types import ActionContext, ActionRef, ActionResult, PersonInput, TargetType
from commands.command import ArxCommand
from commands.default_cmdsets import CharacterCmdSet
from commands.evennia_overrides.movement import CmdGive
from commands.evennia_overrides.perception import CmdLook
from commands.study import CmdStudy
from commands.syntax.forms import Word, parse_line
from commands.utils.thread_lookup import anchor_labels, thread_label
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CreatureTemplateFactory
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.covenants.constants import CovenantType
from world.covenants.factories import CovenantRoleFactory
from world.currency.constants import parse_coppers
from world.forms.constants import StudyKind
from world.forms.services.study import PERSON_PURPOSES
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, TemplateSlotFactory
from world.items.models import ItemInstance
from world.items.services.equip import equip_item
from world.magic.factories import ThreadFactory
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.roster.factories import grant_test_tenure
from world.societies.factories import OrganizationFactory
from world.societies.models import Organization
from world.standoffs.factories import StandoffGroupFactory
from world.traits.factories import TraitFactory
from world.traits.models import Trait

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
        for wearer, garment in (("Charlie", "Linen Shirt"), (CONCEALED, "Silk Cape")):
            template = ItemTemplateFactory(name=garment)
            TemplateSlotFactory(
                template=template, body_region=BodyRegion.TORSO, equipment_layer=EquipmentLayer.BASE
            )
            template.__dict__.pop("cached_slots", None)
            worn = ItemInstanceFactory(
                template=template,
                game_object=ObjectDBFactory(db_key=garment, location=people[wearer].character),
                holder_character_sheet=people[wearer],
            )
            equip_item(
                character_sheet=people[wearer],
                item_instance=worn,
                body_region=BodyRegion.TORSO,
                equipment_layer=EquipmentLayer.BASE,
            )
        for bag_name, is_open, coin_name in (
            ("Canvas Bag", True, "Brass Coin"),
            ("Sealed Bag", False, "Tin Coin"),
        ):
            bag = ItemInstanceFactory(
                template=ItemTemplateFactory(
                    name=bag_name,
                    is_container=True,
                    supports_open_close=True,
                    container_capacity=2,
                    container_max_item_size=5,
                ),
                game_object=ObjectDBFactory(db_key=bag_name, location=people["Ysmay"].character),
                holder_character_sheet=people["Ysmay"],
                is_open=is_open,
            )
            ItemInstanceFactory(
                template=ItemTemplateFactory(name=coin_name),
                game_object=ObjectDBFactory(db_key=coin_name, location=bag.game_object),
                contained_in=bag,
            )
        # Two chests in another room, one open and one shut, for the staff reach.
        cellar = ObjectDBFactory(db_key="The Cellar", db_typeclass_path="typeclasses.rooms.Room")
        for chest_name, is_open, coin_name in (
            ("Open Chest", True, "Gold Coin"),
            ("Locked Chest", False, "Silver Coin"),
        ):
            chest = ItemInstanceFactory(
                template=ItemTemplateFactory(
                    name=chest_name,
                    is_container=True,
                    supports_open_close=True,
                    container_capacity=2,
                    container_max_item_size=5,
                ),
                game_object=ObjectDBFactory(db_key=chest_name, location=cellar),
                is_open=is_open,
            )
            ItemInstanceFactory(
                template=ItemTemplateFactory(name=coin_name),
                game_object=ObjectDBFactory(db_key=coin_name, location=chest.game_object),
                contained_in=chest,
            )
        ObjectDBFactory(db_key="Pebble", location=people["Ysmay"].character)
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

    def person(self, name: str) -> PersonInput:
        pk = self.bob_pks[0] if name == "Bob" else self.person_pks[name]
        character = ObjectDB.objects.get(pk=pk)
        return PersonInput(character=character, persona=character.character_sheet.primary_persona)

    def item(self, name: str) -> ItemInstance:
        return ItemInstance.objects.get(template__name=name)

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
        self.assertFalse(
            ItemSeen("owner", None).admits(actor, cape[0], {"owner": self.person("Charlie")})
        )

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
                f"More than one match for '{typed}' (name the target more exactly):"
                "\n 1-Bob\n 2-Bob",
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
        self.assertEqual(bound["target"].character.pk, self.person_pks[CONCEALED])

    BOUND_CONTEXTS = (
        "none",
        "worn by Charlie",
        "worn by Charlotte",
        "in Canvas Bag",
        "in Sealed Bag",
    )

    def bound_context(self, kind: str) -> dict[str, Any]:
        return {
            "none": {},
            "worn by Charlie": {"owner": self.person("Charlie")},
            "worn by Charlotte": {"owner": self.person(CONCEALED)},
            "in Canvas Bag": {"container": self.item("Canvas Bag")},
            "in Sealed Bag": {"container": self.item("Sealed Bag")},
        }[kind]

    @given(
        typed=st.one_of(
            st.sampled_from(
                [
                    *("Bob", "bo", "Cha", "char", "Velvet", "Linen", "Silk", "Canvas", "Brass"),
                    *("Tin", "Pebble", "Wall", "Crate", "here", "me", "SELF", "Ysmay", "Sealed"),
                    "2-bob",
                ]
            ),
            st.text(max_size=8),
        ),
        context=st.sampled_from(BOUND_CONTEXTS),
        staff=st.booleans(),
    )
    @settings(max_examples=120, deadline=None)
    def test_named_and_offered_stay_inside_admits(
        self, typed: str, context: str, staff: bool
    ) -> None:
        """The spec's central rule: ``named`` matches only among what ``admits`` passes, and the
        picker's ``offered`` list is built from the same rule."""
        actor = self.staff() if staff else self.actor()
        bound = self.bound_context(context)
        shapes = (
            Here(),
            Present(),
            Present(held=True, room=True),
            PersonSeen(),
            Carried(),
            ItemSeen("owner", "container"),
            ItemSeen("owner", None),
            ContainerInReach(),
            OpponentInFight(),
            KnownTechnique(),
        )
        for shape in shapes:
            for value in [*shape.named(actor, typed, bound), *(shape.offered(actor, bound) or [])]:
                self.assertTrue(shape.admits(actor, value, bound), (shape, typed, context, value))

    @given(
        word=st.sampled_from(["me", "self"]),
        flips=st.lists(st.booleans(), min_size=4, max_size=4),
        padding=st.sampled_from(["", " ", "  "]),
    )
    @settings(max_examples=30, deadline=None)
    def test_me_and_self_name_the_actor(self, word: str, flips: list[bool], padding: str) -> None:
        typed = (
            padding
            + "".join(
                each.upper() if flip else each for each, flip in zip(word, flips, strict=False)
            )
            + word[len(flips) :]
            + padding
        )
        actor = self.actor()
        for shape in (Present(), PersonSeen()):
            [found] = shape.named(actor, typed, {})
            self.assertEqual(found.character.pk, actor.pk)
            bound = bind_inputs(probe({"target": Target(shape)}), actor, {"target": typed})
            self.assertEqual(bound["target"].character.pk, actor.pk)

    def test_here_names_the_room_only_where_the_shape_admits_it(self) -> None:
        actor = self.actor()
        room = ObjectDB.objects.get(pk=self.room_pk)
        self.assertEqual(Here().named(actor, "here", {}), [room])
        self.assertEqual(Present(room=True).named(actor, "HERE", {}), [room])
        self.assertEqual(Present().named(actor, "here", {}), [])
        self.assertTrue(Present(room=True).admits(actor, room, {}))
        self.assertFalse(Present().admits(actor, room, {}))
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(probe({"target": Target(Present())}), actor, {"target": "here"})
        self.assertEqual(caught.exception.user_message, "'here' not found.")

    @given(length=st.integers(2, 6))
    @settings(max_examples=10, deadline=None)
    def test_a_held_thing_is_found_only_with_held(self, length: int) -> None:
        actor = self.actor()
        pebble = ObjectDB.objects.get(db_key="Pebble")
        typed = "Pebble"[:length]
        self.assertEqual(Present().named(actor, typed, {}), [])
        self.assertFalse(Present().admits(actor, pebble, {}))
        self.assertEqual(Present(held=True).named(actor, typed, {}), [pebble])
        self.assertTrue(Present(held=True).admits(actor, pebble, {}))

    @given(label=st.text(min_size=1, max_size=20), nobody=st.integers(10**6, 10**9))
    @settings(max_examples=30, deadline=None)
    def test_every_web_id_of_a_hidden_person_reads_like_an_id_nobody_has(
        self, label: str, nobody: int
    ) -> None:
        """A concealed character's persona id, the same character's object id and an id nobody
        has are refused in the same line, whichever web key the id came under."""
        action = probe({"target": Target(Present())})
        hidden = ObjectDB.objects.get(pk=self.person_pks[CONCEALED])
        sent = (
            {"target_persona_id": self.persona_pk(CONCEALED)},
            {"target_id": hidden.pk},
            {"target_id": nobody},
            {"target_persona_id": nobody},
        )
        lines = []
        for ids in sent:
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(action, self.actor(), ids, labels=dict.fromkeys(ids, label))
            lines.append(caught.exception.user_message)
        self.assertEqual(lines, [f"'{label}' not found."] * 4)
        seen = bind_inputs(action, self.actor(), {"target_persona_id": self.persona_pk("Charlie")})
        self.assertEqual(seen["target"].character.key, "Charlie")
        seen = bind_inputs(action, self.actor(), {"target_id": self.thing("Wall").pk})
        self.assertEqual(seen["target"].key, "Wall")

    def test_an_item_is_seen_only_where_the_line_says_it_is(self) -> None:
        actor = self.actor()
        shape = ItemSeen("owner", "container")
        shirt, silk = self.item("Linen Shirt"), self.item("Silk Cape")
        coin, tin = self.item("Brass Coin"), self.item("Tin Coin")
        cape = self.item("Velvet Cape")
        bob = {"owner": self.person("Bob")}
        charlie = self.bound_context("worn by Charlie")
        cases = [
            (shirt, charlie, True),
            (shirt, bob, False),
            (shirt, self.bound_context("in Canvas Bag"), False),
            (shirt, {}, False),
            (silk, self.bound_context("worn by Charlotte"), False),
            (coin, self.bound_context("in Canvas Bag"), True),
            (coin, charlie, False),
            (coin, self.bound_context("in Sealed Bag"), False),
            (coin, {}, False),
            (tin, self.bound_context("in Sealed Bag"), False),
            (cape, {}, True),
            (cape, charlie, False),
        ]
        for item, bound, expected in cases:
            self.assertIs(shape.admits(actor, item, bound), expected, (item, bound))
        self.assertEqual(
            [each.display_name for each in shape.named(actor, "linen", charlie)], ["Linen Shirt"]
        )
        self.assertEqual(shape.named(actor, "linen", bob), [])
        self.assertEqual(shape.named(actor, "linen", {}), [])

    @given(name=st.sampled_from(["Charlie", "Marshal", "me"]), extras=EXTRAS)
    @settings(max_examples=15, deadline=None)
    def test_a_person_bound_as_target_reaches_the_lifecycle_as_the_character(
        self, name: str, extras: dict[str, str]
    ) -> None:
        """An action's ``target`` input may hold a person. The intent event, the prerequisites
        and the result event read ``target`` as a game object, so they are handed the character
        behind the person while ``execute`` still gets the person."""
        met: list[Any] = []
        events: list[Any] = []

        @dataclass
        class Recorder(Prerequisite):
            def is_met(self, actor, target=None, context=None):  # noqa: ARG002 - the hook's shape
                met.append(target)
                return True, ""

        action, seen = runnable_probe({"target": Target(PersonSeen())})
        action.get_prerequisites = lambda: [Recorder()]  # type: ignore[method-assign]

        def record(event: Any, payload: Any, **kwargs: Any) -> MagicMock:
            del kwargs
            events.append((event, payload))
            return MagicMock(was_cancelled=MagicMock(return_value=False))

        with patch("flows.emit.emit_event", side_effect=record):
            done = action.run(self.actor(), target=name, **extras)
        self.assertTrue(done.success, done.message)
        [reached] = seen
        self.assertIsInstance(reached["target"], PersonInput)
        character = reached["target"].character
        self.assertEqual(met, [character])
        self.assertEqual([payload.target for _event, payload in events], [character, character])

    @given(label=st.text(min_size=1, max_size=20), nobody=st.integers(10**6, 10**9))
    @settings(max_examples=20, deadline=None)
    def test_an_id_on_the_reference_is_checked_like_one_in_the_kwargs(
        self, label: str, nobody: int
    ) -> None:
        """A client that puts the id on the action reference is answered as one that puts it in
        the kwargs: a hidden person and a person nobody has read the same, and neither shows
        the room."""
        lines = []
        for persona_id in (self.persona_pk(CONCEALED), nobody):
            in_kwargs = dispatch_player_action(
                self.actor(),
                ActionRef(backend=ActionBackend.REGISTRY, registry_key="look"),
                {"target_persona_id": persona_id, "labels": {"target_persona_id": label}},
            ).detail
            on_reference = dispatch_player_action(
                self.actor(),
                ActionRef(
                    backend=ActionBackend.REGISTRY,
                    registry_key="look",
                    target_persona_id=persona_id,
                ),
                {"labels": {"target_persona_id": label}},
            ).detail
            self.assertEqual(on_reference.message, in_kwargs.message)
            lines.append(on_reference.message)
        self.assertEqual(lines, [f"'{label}' not found."] * 2)
        ref = ActionRef(
            backend=ActionBackend.REGISTRY,
            registry_key="look",
            target_persona_id=self.persona_pk("Charlie"),
        )
        _ref, kwargs, refusal = _web_dispatch_kwargs(self.actor(), ref, {})
        self.assertIsNone(refusal)
        self.assertEqual(kwargs["target_persona_id"], self.persona_pk("Charlie"))

    PURPOSE = {"target": Target(PersonSeen()), "purpose": StudyAction.inputs["purpose"]}

    @given(
        text=st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGH 0123'", min_size=1, max_size=12)
    )
    @settings(max_examples=80, deadline=None)
    def test_a_purpose_that_is_no_question_number_or_piece_is_not_found(self, text: str) -> None:
        """What follows ``for`` is a named question, the number of a finding, a handle or a worn
        piece the actor can see. Anything else is "not found", quoting what was typed."""
        typed = text.strip().lower()
        assume(typed)
        assume(typed not in {kind.value for kind in PERSON_PURPOSES})
        assume(not (typed.isdigit() and int(typed) >= 1))
        assume(typed not in "linen shirt")
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(probe(self.PURPOSE), self.actor(), {"target": "Charlie", "purpose": text})
        self.assertEqual(caught.exception.user_message, f"'{text}' not found.")

    @given(number=st.integers(1, 10**6), sent_as_number=st.booleans())
    @settings(max_examples=30, deadline=None)
    def test_a_number_of_a_finding_passes_and_the_roll_decides(
        self, number: int, sent_as_number: bool
    ) -> None:
        """A number past the end of the list reads like one the roll did not find, so the shape
        does not look it up."""
        sent = number if sent_as_number else str(number)
        bound = bind_inputs(
            probe(self.PURPOSE), self.actor(), {"target": "Charlie", "purpose": sent}
        )
        self.assertEqual(bound["purpose"], number)

    @given(
        question=st.sampled_from(sorted(kind.value for kind in PERSON_PURPOSES)),
        shout=st.booleans(),
    )
    @settings(max_examples=10, deadline=None)
    def test_a_named_question_a_handle_and_a_worn_piece_are_found(
        self, question: str, shout: bool
    ) -> None:
        actor = self.actor()
        bound = bind_inputs(
            probe(self.PURPOSE),
            actor,
            {"target": "Charlie", "purpose": question.upper() if shout else question},
        )
        self.assertEqual(bound["purpose"], question)
        handle = "0123456789abcdef"
        bound = bind_inputs(probe(self.PURPOSE), actor, {"target": "Charlie", "purpose": handle})
        self.assertEqual(bound["purpose"], handle)
        bound = bind_inputs(probe(self.PURPOSE), actor, {"target": "Charlie", "purpose": "shirt"})
        self.assertEqual(bound["purpose"].display_name, "Linen Shirt")
        with self.assertRaises(InputRefused):
            bind_inputs(probe(self.PURPOSE), actor, {"target": "Bob 1", "purpose": "shirt"})

    @given(question=st.text(max_size=10))
    @settings(max_examples=40, deadline=None)
    def test_a_thing_is_studied_for_credits_or_enchantment_and_nothing_else(
        self, question: str
    ) -> None:
        action = probe({"purpose": StudyItemAction.inputs["purpose"]})
        typed = question.strip().lower()
        assume(typed)
        if typed in ("credits", "enchantment"):
            self.assertEqual(
                bind_inputs(action, self.actor(), {"purpose": question})["purpose"], typed
            )
            return
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"purpose": question})
        self.assertEqual(
            caught.exception.user_message, "'purpose' must be one of: credits, enchantment."
        )

    @given(typed=st.text(alphabet="abcdefghijklmnopqrstuvwxyz ABC", min_size=1, max_size=12))
    @settings(max_examples=40, deadline=None)
    def test_a_closed_container_reads_the_same_whatever_it_holds(self, typed: str) -> None:
        """``look <thing> in <container>`` names a closed container as closed and never what
        is or is not inside it; an open one is asked for the thing, and a thing that is not
        inside is not found (a typed name is found by the start of the name or of any word of
        it, so ``coin`` finds "Brass Coin")."""
        assume(typed.strip() and typed.strip() == typed)
        assume(not {" in ", " on "} & {typed[i : i + 4] for i in range(len(typed))})
        # A typed name finds a thing by the start of its name or of any one word of it.
        name_starts = ["brass coin", "brass", "coin"]
        assume(not any(start.startswith(typed.lower()) for start in name_starts))
        actor = self.actor()
        for thing in (typed, "Tin Coin", "Brass Coin"):
            with self.assertRaises(InputRefused) as closed:
                parse_line(actor, CmdLook(), f"{thing} in Sealed Bag", [])
            self.assertEqual(
                closed.exception.user_message, "That cannot be done now. Sealed Bag is closed."
            )
        with self.assertRaises(InputRefused) as open_bag:
            parse_line(actor, CmdLook(), f"{typed} in Canvas Bag", [])
        self.assertEqual(open_bag.exception.user_message, f"'{typed}' not found.")
        found = parse_line(actor, CmdLook(), "Brass Coin in Canvas Bag", [])
        self.assertEqual(found.kwargs["item"].display_name, "Brass Coin")

    @staticmethod
    def _flip(text: str, flips: list[bool]) -> str:
        return "".join(
            char.upper() if flips[index % len(flips)] else char.lower()
            for index, char in enumerate(text)
        )

    def _web_look_at(self, owner: str, item: str, label: str) -> ActionResult:
        wire = {
            "kind": "items",
            "target_id": self.item(item).pk,
            "owner_persona_id": self.persona_pk(owner),
        }
        return dispatch_player_action(
            self.actor(),
            ActionRef(backend=ActionBackend.REGISTRY, registry_key="look_at_item"),
            {"menu_target": wire, "labels": {"menu_target": label}},
        ).detail

    @given(flips=st.lists(st.booleans(), min_size=1, max_size=5))
    @settings(max_examples=20, deadline=None)
    def test_a_typed_look_and_the_web_menu_read_a_worn_piece_alike(self, flips: list[bool]) -> None:
        """What is worn on someone is found by a typed line and by the menu's wire the same
        way, and a concealed wearer's piece is refused in one line on both."""
        actor = self.actor()
        typed = self._flip("Charlie's Linen Shirt", flips)
        parsed = parse_line(actor, CmdLook(), typed, [])
        self.assertEqual(parsed.action.key, "look_at_item")
        self.assertEqual(parsed.kwargs["item"].display_name, "Linen Shirt")
        self.assertEqual(parsed.kwargs["owner"].character.key, "Charlie")
        shown = self._web_look_at("Charlie", "Linen Shirt", "Charlie's Linen Shirt")
        self.assertTrue(shown.success, shown.message)
        line = f"{CONCEALED}'s Silk Cape"
        with self.assertRaises(InputRefused) as caught:
            parse_line(actor, CmdLook(), self._flip(line, flips), [])
        self.assertEqual(caught.exception.user_message, f"'{self._flip(line, flips)}' not found.")
        web = self._web_look_at(CONCEALED, "Silk Cape", line)
        self.assertFalse(web.success)
        self.assertEqual(web.message, f"'{line}' not found.")

    def test_a_bare_look_shows_the_room_and_a_look_at_a_name_shows_the_person(self) -> None:
        actor = self.actor()
        bare = parse_line(actor, CmdLook(), "", [])
        self.assertEqual((bare.action.key, bare.kwargs), ("look", {}))
        named = parse_line(actor, CmdLook(), "Charlie", [])
        self.assertEqual(named.action.key, "look")
        self.assertEqual(named.kwargs["target"].character.key, "Charlie")
        web = dispatch_player_action(
            actor, ActionRef(backend=ActionBackend.REGISTRY, registry_key="look"), {}
        ).detail
        self.assertTrue(web.success, web.message)
        self.assertIn("The Lantern", web.message)

    @given(typed=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8))
    @settings(max_examples=30, deadline=None)
    def test_give_reads_coin_and_things_on_two_forms_and_names_what_is_not_there(
        self, typed: str
    ) -> None:
        """An amount goes to the coin form, a carried thing to the item form, and anything
        else (a bare number among it) is the item that is not there, quoted as typed."""
        actor = self.actor()
        coin = parse_line(actor, CmdGive(), "3s to Charlie", [])
        self.assertEqual(coin.action.key, "give_coins")
        self.assertEqual(coin.kwargs["amount"], parse_coppers("3s"))
        thing = parse_line(actor, CmdGive(), "velvet cape to Charlie", [])
        self.assertEqual(thing.action.key, "give")
        self.assertEqual(thing.kwargs["item"].display_name, "Velvet Cape")
        for line, quoted in ((f"{typed}zz to Charlie", f"{typed}zz"), ("3 to Charlie", "3")):
            with self.assertRaises(InputRefused) as caught:
                parse_line(actor, CmdGive(), line, [])
            self.assertEqual(caught.exception.user_message, f"'{quoted}' not found.")
        with self.assertRaises(InputRefused) as caught:
            parse_line(actor, CmdGive(), f"velvet cape to {typed}zz", [])
        self.assertEqual(caught.exception.user_message, f"'{typed}zz' not found.")

    @given(label=st.text(min_size=1, max_size=12), nobody=st.integers(10**6, 10**9))
    @settings(max_examples=20, deadline=None)
    def test_the_web_picks_a_recipient_from_the_list_the_typed_name_reads(
        self, label: str, nobody: int
    ) -> None:
        actor = self.actor()
        offered = PersonSeen(not_self=True).offered(actor, {})
        labels = sorted(label_of(row) for row in offered)
        self.assertNotIn(CONCEALED, labels)
        self.assertIn("Charlie", labels)
        self.assertNotIn("Ysmay", labels)
        bound = bind_inputs(
            GiveAction(),
            actor,
            {
                "item": self.item("Velvet Cape"),
                "recipient_persona_id": self.persona_pk("Charlie"),
            },
        )
        self.assertEqual(bound["recipient"].character.key, "Charlie")
        for gone in (nobody, self.persona_pk(CONCEALED)):
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(
                    GiveAction(),
                    actor,
                    {
                        "item": self.item("Velvet Cape"),
                        "recipient_persona_id": gone,
                    },
                    labels={"recipient_persona_id": label},
                )
            self.assertEqual(caught.exception.user_message, f"'{label}' not found.")

    def test_without_the_capability_the_refusal_names_it_and_no_number(self) -> None:
        action = probe({"item": Target(Present(), needs=(HasProperty("movable", 1),))})
        type(action).needs = (HasCapability("force", minimum=1),)
        self.addCleanup(setattr, type(action), "needs", ())
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"item": "Crate"})
        self.assertEqual(
            caught.exception.user_message, "You are not able to do that. Lift needs force."
        )

    @given(
        flips=st.lists(st.booleans(), min_size=1, max_size=4),
        word=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=9),
    )
    @settings(max_examples=30, deadline=None)
    def test_with_and_for_read_in_either_order_and_an_unknown_sight_is_not_found(
        self, flips: list[bool], word: str
    ) -> None:
        actor = self.actor()
        sight = f"nonsense{word}"
        lines = set()
        for line in (
            f"Charlie with {sight} for identity",
            f"Charlie for identity with {sight}",
            f"Charlie for identity with {sight}".upper(),
        ):
            with self.assertRaises(InputRefused) as caught:
                parse_line(actor, CmdStudy(), self._flip(line, flips), [])
            lines.add(caught.exception.user_message.lower())
        self.assertEqual(lines, {f"'{sight}' not found."})
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(
                StudyAction(),
                actor,
                {
                    "target_persona_id": self.persona_pk("Charlie"),
                    "technique_id": 987654321,
                },
                labels={"technique_id": sight},
            )
        self.assertEqual(caught.exception.user_message, f"'{sight}' not found.")
        plain = parse_line(actor, CmdStudy(), "Charlie for identity", [])
        self.assertEqual(plain.kwargs["purpose"], StudyKind.IDENTITY)
        with self.assertRaises(InputRefused) as caught:
            parse_line(actor, CmdStudy(), "Charlie for moood", [])
        self.assertEqual(caught.exception.user_message, "'moood' not found.")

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

    def test_no_action_binds_its_inputs_a_second_way(self) -> None:
        """One binding path: an action reads its inputs through ``bind_inputs`` alone. What a
        body reads under other keys is an input's ``wire``, never an override of
        ``Action._bind_inputs``."""
        for key, action in ACTIONS_BY_KEY.items():
            self.assertIs(type(action)._bind_inputs, Action._bind_inputs, key)

    def test_no_text_input_is_a_name_to_look_up(self) -> None:
        """A name a player types is found by a shape, never carried as text for the body to
        search: no action declares a ``Text`` input called ``<thing>_name`` or
        ``<things>_names``. ``custom_name`` is the one name a player gives rather than finds."""
        offenders = [
            f"{key}: {name}"
            for key, action in ACTIONS_BY_KEY.items()
            for name, kind in action.inputs.items()
            if isinstance(kind, Text)
            and name.endswith(("_name", "_names"))
            and name != "custom_name"
        ]
        self.assertEqual(offenders, [])

    def test_the_actors_own_account_outranks_a_supplied_one(self) -> None:
        """An account-authorized act reads the account from the actor when it has one; a client
        cannot assert another."""
        mine = MagicMock()
        supplied = MagicMock()
        actor = MagicMock(account=mine)

        self.assertIs(acting_account(actor, {"account": supplied}), mine)
        self.assertIs(acting_account(None, {"account": supplied}), supplied)
        self.assertIsNone(acting_account(None, {}))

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
        self.assertTrue(done.success, done.message)
        [reached] = seen
        self.assertEqual({key: reached[key] for key in extras}, extras)
        self.assertEqual(reached["target"].character.pk, charlie.pk)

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

    # -- many and Pair (#5350, the council ruling on ``cast``) ---------------------------------

    @given(
        first=st.text(alphabet="xyz", min_size=1, max_size=5),
        second=st.text(alphabet="xyz", min_size=1, max_size=5),
    )
    @settings(max_examples=20, deadline=None)
    def test_a_list_binds_each_entry_and_the_first_that_fails_gives_the_line(
        self, first: str, second: str
    ) -> None:
        """Each entry is found as a single value is. The refusal quotes that entry alone."""
        action = probe({"things": Target(Carried(), many=True)})
        actor = self.actor()
        bound = bind_inputs(action, actor, {"things": "velvet cape, Canvas Bag"})
        self.assertEqual(
            [each.display_name for each in bound["things"]], ["Velvet Cape", "Canvas Bag"]
        )
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"things": f"velvet cape,{first},{second}"})
        self.assertEqual(caught.exception.user_message, f"'{first}' not found.")
        by_id = bind_inputs(
            action, actor, {"things_id": [self.item("Velvet Cape").pk, self.item("Canvas Bag").pk]}
        )
        self.assertEqual(by_id["things"], bound["things"])

    @given(low=st.integers(1, 3), high=st.integers(4, 12))
    @settings(max_examples=20, deadline=None)
    def test_a_list_of_numbers_and_choices_reads_each_by_its_kind(
        self, low: int, high: int
    ) -> None:
        action = probe(
            {
                "wounds": Number(minimum=1, maximum=3, many=True),
                "efforts": Choice(Effort, many=True, optional=True),
            }
        )
        actor = self.actor()
        bound = bind_inputs(action, actor, {"wounds": f"{low},1", "efforts": "LOW,high"})
        self.assertEqual(bound["wounds"], [low, 1])
        self.assertEqual(bound["efforts"], [Effort.LOW, Effort.HIGH])
        self.assertEqual(bind_inputs(action, actor, {"wounds": [low, 2]})["wounds"], [low, 2])
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"wounds": f"{low},{high}"})
        self.assertEqual(
            caught.exception.user_message, "'wounds' must be a whole number from 1 to 3."
        )
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"wounds": low, "efforts": "low,sideways"})
        self.assertEqual(caught.exception.user_message, "'efforts' must be one of: low, high.")

    @given(count=st.integers(1, 9), missing=st.text(alphabet="xyz", min_size=1, max_size=5))
    @settings(max_examples=20, deadline=None)
    def test_a_pair_of_a_shaped_input_and_a_number_binds_typed_and_sent(
        self, count: int, missing: str
    ) -> None:
        """A shaped half is found by ``named()`` and ``admits()``, a number half by its own
        reader, and the web dict binds equal to the line typed."""
        action = probe(
            {
                "stack": Pair(
                    Target(Carried(), kwarg_for_web="item_id"),
                    Number(minimum=1, maximum=9, kwarg_for_web="count"),
                    many=True,
                    optional=True,
                ),
            }
        )
        actor = self.actor()
        cape, bag = self.item("Velvet Cape"), self.item("Canvas Bag")
        typed = bind_inputs(action, actor, {"stack": f"Velvet Cape:{count},Canvas Bag:2"})
        self.assertEqual(typed["stack"], [PairValue(cape, count), PairValue(bag, 2)])
        sent = bind_inputs(
            action,
            actor,
            {"stack": [{"item_id": cape.pk, "count": count}, {"item_id": bag.pk, "count": 2}]},
        )
        self.assertEqual(sent["stack"], typed["stack"])
        again = bind_inputs(action, actor, {"stack": typed["stack"]})
        self.assertEqual(again["stack"], typed["stack"])
        for given_, quoted in (
            (f"Velvet Cape:{count},{missing}:2", missing),
            (f"{missing}:{count}", missing),
        ):
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(action, actor, {"stack": given_})
            self.assertEqual(caught.exception.user_message, f"'{quoted}' not found.")
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"stack": [{"item_id": 10**9, "count": count}]})
        self.assertEqual(caught.exception.user_message, f"'{10**9}' not found.")
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"stack": "Velvet Cape:0"})
        self.assertEqual(
            caught.exception.user_message, "'stack' must be a whole number of 1 or more."
        )

    @given(name=st.sampled_from(["Charlie", "Ysmay", "Marshal"]))
    @settings(max_examples=10, deadline=None)
    def test_a_character_passed_in_process_binds_as_the_person_a_persona_id_binds_as(
        self, name: str
    ) -> None:
        """A person input is bound to a ``PersonInput`` however it was sent, so an action reads
        ``.character`` without asking how: the character as an object, or its persona id."""
        actor = self.actor()
        character = ObjectDB.objects.get(pk=self.person_pks[name])
        persona = self.persona_pk(name)
        for shape, key in ((PersonSeen(), "target_persona_id"), (Present(), "target_persona_id")):
            action = probe({"target": Target(shape)})
            passed = bind_inputs(action, actor, {"target": character})["target"]
            sent = bind_inputs(action, actor, {key: persona})["target"]
            self.assertIsInstance(passed, PersonInput)
            self.assertEqual(passed, sent)

    @given(
        count=st.integers(1, 9),
        before=st.sampled_from(["", " ", "  "]),
        after=st.sampled_from(["", " ", "  "]),
    )
    @settings(max_examples=30, deadline=None)
    def test_a_pair_typed_with_spaces_around_its_colon_binds_as_one_without(
        self, count: int, before: str, after: str
    ) -> None:
        """``Velvet Cape : 3`` is ``Velvet Cape:3``, and a first half not found is quoted
        without the spaces typed around the colon."""
        action = probe(
            {"stack": Pair(Target(Carried()), Number(minimum=1, maximum=9), optional=True)}
        )
        actor = self.actor()
        tight = bind_inputs(action, actor, {"stack": f"Velvet Cape:{count}"})["stack"]
        loose = bind_inputs(action, actor, {"stack": f"Velvet Cape{before}:{after}{count}"})
        self.assertEqual(loose["stack"], tight)
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"stack": f"Nonesuch{before}:{after}{count}"})
        self.assertEqual(caught.exception.user_message, "'Nonesuch' not found.")

    @tag("regression")
    @given(flips=st.lists(st.booleans(), min_size=1, max_size=5))
    @settings(max_examples=15, deadline=None)
    def test_staff_look_inside_a_container_in_another_room_and_a_player_does_not(
        self, flips: list[bool]
    ) -> None:
        """Regression for #5350. Staff, and a GM acting as one, reach a container the way they
        find a concealed character (``finds_by_real_name``), so a look inside a container in
        another room works for them. A player is told it is not found, and a shut container
        is shut for staff too."""
        coin = self._flip("gold coin", flips)
        chest, locked = self.item("Open Chest"), self.item("Locked Chest")
        looked = LookAtItemAction().run(self.staff(), container=chest, item=coin)
        self.assertTrue(looked.success, looked.message)
        self.assertIn("Gold Coin", looked.message or "")
        refused = LookAtItemAction().run(self.actor(), container=chest, item=coin)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "'Open Chest' not found.")
        shut = LookAtItemAction().run(self.staff(), container=locked, item="silver coin")
        self.assertFalse(shut.success)
        self.assertEqual(shut.message, "That cannot be done now. Locked Chest is closed.")
        self.assertTrue(ContainerInReach().admits(self.staff(), chest, {}))
        self.assertFalse(ContainerInReach().admits(self.actor(), chest, {}))

    @tag("regression")
    @given(
        flips=st.lists(st.booleans(), min_size=1, max_size=6), missing=st.text("xyz", min_size=1)
    )
    @settings(max_examples=15, deadline=None)
    def test_a_found_thing_that_cannot_be_given_is_not_a_valid_target(
        self, flips: list[bool], missing: str
    ) -> None:
        """Regression for #5350. A bare object in the giver's hands (no item behind it) is
        found by its name, so the refusal is "That is not a valid target.", never "'<name>'
        not found.", which only finding may say. Typed or handed over as the object."""
        actor = self.actor()
        charlie = self.person("Charlie")
        pebble = self._flip("pebble", flips)
        for line in (f"{pebble} to Charlie", "pebble to Charlie"):
            with self.assertRaises(InputRefused) as caught:
                parse_line(actor, CmdGive(), line, [])
            self.assertEqual(caught.exception.user_message, TARGET_INVALID_MESSAGE)
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(
                GiveAction(), actor, {"item": self.thing_held("Pebble"), "recipient": charlie}
            )
        self.assertEqual(caught.exception.user_message, TARGET_INVALID_MESSAGE)
        with self.assertRaises(InputRefused) as caught:
            parse_line(actor, CmdGive(), f"{missing}zz to Charlie", [])
        self.assertEqual(caught.exception.user_message, f"'{missing}zz' not found.")
        given_ = parse_line(actor, CmdGive(), "velvet cape to Charlie", [])
        self.assertEqual(given_.kwargs["item"].display_name, "Velvet Cape")

    @given(
        extras=st.dictionaries(st.sampled_from(["note", "text", "kind2"]), st.text(max_size=8)),
        nobody=st.integers(10**6, 10**7),
    )
    @settings(max_examples=25, deadline=None)
    def test_a_web_item_wire_with_no_label_never_prints_the_wire(
        self, extras: dict[str, str], nobody: int
    ) -> None:
        """The wire is a dict, and a refusal never quotes one. With no label the line names the
        item the wire points at while the actor holds it or sees it lie in her reach, and
        otherwise quotes the number the client sent, the same "not found." for an id nobody has
        and for an item she cannot reach (a piece worn by someone hidden), so the id of an item
        she cannot see never gives its name away."""
        actor = self.actor()
        lantern = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Dropped Lantern"),
            game_object=ObjectDBFactory(db_key="Dropped Lantern", location=actor.location),
        )
        charlie = self.person("Charlie")
        silk_cape = self.item("Silk Cape").pk
        cases = {
            nobody: f"'{nobody}' not found.",
            silk_cape: f"'{silk_cape}' not found.",
            lantern.pk: "'Dropped Lantern' not found.",
        }
        for item_pk, expected in cases.items():
            wire = {"kind": "items", "target_id": item_pk, **extras}
            with self.assertRaises(InputRefused) as caught:
                bind_inputs(GiveAction(), actor, {MENU_TARGET_KEY: wire, "recipient": charlie})
            self.assertEqual(caught.exception.user_message, expected)
            self.assertNotIn("{", caught.exception.user_message)
        shown = {MENU_TARGET_KEY: "Dusty Lamp"}
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(
                GiveAction(),
                actor,
                {MENU_TARGET_KEY: {"kind": "items", "target_id": nobody}, "recipient": charlie},
                labels=shown,
            )
        self.assertEqual(caught.exception.user_message, "'Dusty Lamp' not found.")

    def test_an_items_game_object_is_an_item_to_the_requirement(self) -> None:
        """The core requirement reads an item's game object as the item it belongs to, as
        ``Carried`` does; an object with no item behind it still is not one."""
        actor = self.actor()
        cape = self.item("Velvet Cape")
        self.assertIsNone(IsItem().check(actor, cape))
        self.assertIsNone(IsItem().check(actor, cape.game_object))
        self.assertEqual(IsItem().check(actor, self.thing_held("Pebble")), (None, {}))
        bound = bind_inputs(
            GiveAction(), actor, {"item": cape.game_object, "recipient": self.person("Charlie")}
        )
        self.assertEqual(bound["item"], cape.game_object)

    def thing_held(self, key: str) -> ObjectDB:
        return ObjectDB.objects.get(db_key=key, db_location_id=self.person_pks["Ysmay"])


class RowLabelProperties(HypothesisTestCase):
    """Rows are listed and numbered under the name a player types, never an internal label.

    "Several visible matches give the numbered list; ``2-bob`` narrows." The list prints each
    row as the shape labels it, so rows sharing one name are numbered 1, 2, ... under that
    name, and ``N-name`` binds the Nth.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.character_pk = CharacterFactory(db_key="Ysmay").pk
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.character_pk)

    @given(count=st.integers(2, 3), name=st.sampled_from(["Warden", "Bravery", "Sword Sworn"]))
    @settings(max_examples=12, deadline=None)
    def test_rows_sharing_a_name_are_numbered_under_that_name_and_bind_by_number(
        self, count: int, name: str
    ) -> None:
        from world.covenants.models import CovenantRole

        CovenantRole.objects.filter(name=name).delete()
        # A role's name is unique within its covenant type, so the roles sharing one name sit
        # in different types.
        roles = [
            CovenantRoleFactory(
                name=name, slug=f"{name.lower().replace(' ', '-')}-{kind}", covenant_type=kind
            )
            for kind in list(CovenantType)[:count]
        ]
        action = probe(
            {"role": Target(NamedRow(CovenantRole, lambda _: CovenantRole.objects.order_by("pk")))}
        )
        actor = self.actor()
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"role": name})
        listed = [f" {number}-{name}" for number in range(1, count + 1)]
        self.assertEqual(
            caught.exception.user_message,
            "\n".join(
                [f"More than one match for '{name}' (name the target more exactly):", *listed]
            ),
        )
        for number, role in enumerate(roles, start=1):
            bound = bind_inputs(action, actor, {"role": f"{number}-{name}"})["role"]
            self.assertEqual(bound.pk, role.pk)

    @given(
        suffixes=st.lists(
            st.sampled_from(["Dancer", "Keeper", "Wright", "Walker"]),
            min_size=2,
            max_size=4,
            unique=True,
        ),
        shout=st.booleans(),
    )
    @settings(max_examples=15, deadline=None)
    def test_the_numbers_run_one_to_n_over_every_match_and_bind_the_row_printed(
        self, suffixes: list[str], shout: bool
    ) -> None:
        """Rows the typed name finds are numbered 1 to N in print order, whatever each is
        called, and ``N-<typed>`` binds the Nth printed row (a thread named Flame and one
        anchored on Flame print ``1-Flame`` and ``2-Flame (Loom Strand)``)."""
        rows = [TraitFactory(name=f"Flame {suffix}") for suffix in suffixes]
        typed = "FLAME" if shout else "flame"
        shape = NamedRow(Trait, lambda _: Trait.objects.filter(name__startswith="Flame "))
        action = probe({"trait": Record(shape)})
        actor = self.actor()
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, actor, {"trait": typed})
        printed = caught.exception.user_message.splitlines()[1:]
        self.assertEqual(
            [line.split("-", 1)[0].strip() for line in printed],
            [str(number) for number in range(1, len(rows) + 1)],
        )
        by_label = {row.name: row for row in rows}
        for number, line in enumerate(printed, start=1):
            label = line.split("-", 1)[1]
            bound = bind_inputs(action, actor, {"trait": f"{number}-{typed}"})["trait"]
            self.assertEqual(bound.pk, by_label[label].pk)

    def test_a_row_is_labelled_by_its_name_not_its_internal_label(self) -> None:
        """Trait and Organization print ``Bravery (Stat)`` and ``Name (society)`` as text."""
        trait = TraitFactory(name="Bravery")
        organization = OrganizationFactory(name="Road Wardens")
        self.assertNotEqual(str(trait), "Bravery")
        self.assertNotEqual(str(organization), "Road Wardens")
        self.assertEqual(NamedRow(Trait, lambda _: Trait.objects.all()).label(trait), "Bravery")
        self.assertEqual(
            NamedRow(Organization, lambda _: Organization.objects.all()).label(organization),
            "Road Wardens",
        )
        action = probe({"trait": Record(NamedRow(Trait, lambda _: Trait.objects.all()))})
        rows = offered_rows(action, self.actor(), "trait")
        self.assertIn("Bravery", [row.label for row in rows])

    def test_a_standoff_group_is_labelled_by_the_name_a_player_calls_it(self) -> None:
        group = StandoffGroupFactory(creature_template=CreatureTemplateFactory(name="Road Bandits"))
        self.assertNotEqual(str(group), "Road Bandits")
        self.assertEqual(GROUP_HERE.label(group), "Road Bandits")

    def test_a_thread_is_labelled_as_threads_lists_it(self) -> None:
        sheet = CharacterSheetFactory(character=self.actor())
        thread = ThreadFactory(owner=sheet, name="Flame", _trait_value=100)
        anchors = anchor_labels([thread])
        self.assertEqual(OwnThread().label(thread), thread_label(thread, anchors[thread.pk]))


class Reflection(StrEnum):
    EMBRACE = "EMBRACE"
    DISOWN = "DISOWN"
    HALF_WAY = "HALF_WAY"


class InputWordProperties(HypothesisTestCase):
    """A refusal speaks in the words a player types, never an internal name or a stored value.

    "A Choice or Number is typed ``name=value``": the refusal lists the values as they are typed
    (lowercase) and quotes the input's own typed word, so an input a client sends under an
    older key is renamed to a plain word and keeps the key it was sent under.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.character_pk = CharacterFactory(db_key="Ysmay").pk
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.character_pk)

    @given(typed=st.text(alphabet="xyz ", min_size=1, max_size=6))
    @settings(max_examples=20, deadline=None)
    def test_a_choice_refusal_lists_the_values_a_player_types_in_lowercase(
        self, typed: str
    ) -> None:
        assume(typed.strip())
        action = probe({"reflection": Choice(Reflection)})
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"reflection": typed})
        self.assertEqual(
            caught.exception.user_message,
            "'reflection' must be one of: embrace, disown, half_way.",
        )

    @given(shout=st.booleans(), spaced=st.booleans())
    @settings(max_examples=20, deadline=None)
    def test_a_value_is_still_read_in_any_case(self, shout: bool, spaced: bool) -> None:
        typed = "half_way"
        typed = typed.replace("_", " ") if spaced else typed
        action = probe({"reflection": Choice(Reflection)})
        bound = bind_inputs(action, self.actor(), {"reflection": typed.upper() if shout else typed})
        self.assertEqual(bound["reflection"], Reflection.HALF_WAY)

    def test_an_input_with_a_label_is_refused_under_the_label(self) -> None:
        action = probe(
            {
                "reach_id": Number(minimum=1, label="reach"),
                "mood": Choice(Reflection, label="feeling"),
            }
        )
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"reach_id": "many", "mood": "embrace"})
        self.assertEqual(
            caught.exception.user_message, "'reach' must be a whole number of 1 or more."
        )
        with self.assertRaises(InputRefused) as caught:
            bind_inputs(action, self.actor(), {"reach_id": 2, "mood": "nobody"})
        self.assertEqual(
            caught.exception.user_message,
            "'feeling' must be one of: embrace, disown, half_way.",
        )

    @given(number=st.integers(1, 500), as_text=st.booleans())
    @settings(max_examples=25, deadline=None)
    def test_a_renamed_input_is_read_from_its_old_key_and_written_under_it(
        self, number: int, as_text: bool
    ) -> None:
        """A client that sends ``prompt_id`` still reaches ``prompt``, and a body that reads
        ``prompt_id`` still finds it."""
        action = probe({"prompt": sent_as("prompt_id", Number(minimum=1))})
        sent = str(number) if as_text else number
        for kwargs in ({"prompt_id": sent}, {"prompt": sent}):
            bound = bind_inputs(action, self.actor(), kwargs)
            self.assertEqual(bound["prompt"], number)
            self.assertEqual(bound["prompt_id"], number)

    def test_no_input_is_typed_by_an_internal_name(self) -> None:
        """A player types the word an input is named, so no input is named for a column, a
        number or a type: nothing ends in ``_id`` or ``_amount``, and ``target_type``,
        ``body_region`` and ``equipment_layer`` are not words anyone types. A name with an
        underscore (``risk_level``, ``pace_mode``) is a structured name, never a word. An input
        that must keep such a name carries a ``label``, which is the word the refusal quotes. A
        flag has no label: it is typed as a switch, so its name is what the player types."""

        internal = ("_id", "_ids", "_amount")
        columns = {"target_type", "body_region", "equipment_layer"}
        offenders = [
            f"{key}: {name}"
            for key, action in ACTIONS_BY_KEY.items()
            for name, kind in action.inputs.items()
            if kind.label is None and (name.endswith(internal) or name in columns or "_" in name)
        ]
        self.assertEqual(offenders, [])

    def test_no_typed_word_of_any_command_has_an_underscore(self) -> None:
        """A player types plain words: no switch, clause word, option, sub-verb, joining word
        or the word a usage line calls an input holds an underscore (``name_there=``,
        ``/clear_about``). The web keeps whatever key it sends; that is ``kwarg_for_web``, never
        the typed word."""
        offenders: list[str] = []
        commands = {
            type(each)
            for each in CharacterCmdSet().commands
            if isinstance(each, ArxCommand) and each.forms
        }
        for command in sorted(commands, key=lambda each: each.__name__):
            for form in command.forms:
                typed = [f"/{flag}" for flag in form.flags]
                typed += [clause.word for clause in form.clauses]
                typed += [f"{name}=" for name in form.options]
                typed += [form.sub_verb or ""]
                typed += [part.text for part in form.head if isinstance(part, Word)]
                typed += [
                    form.action.inputs[name].typed_word(name)
                    for name in (*form.placed, *form.options, *form.flags)
                ]
                offenders += [
                    f"{command.__name__} {form.pattern}: {word}" for word in typed if "_" in word
                ]
        self.assertEqual(sorted(set(offenders)), [])

    def test_a_bare_renovate_reaches_the_action_that_lists_the_kinds(self) -> None:
        """``room/renovate`` with no kind is the action's own listing of the kinds a building
        may be renovated to, not a refusal asking for a target first."""
        bound = bind_inputs(StartBuildingRenovationAction(), self.actor(), {})
        self.assertNotIn("target_kind", bound)
