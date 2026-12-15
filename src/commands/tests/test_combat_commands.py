"""Unit tests for the cast command's inputs: what ``cast`` types becomes the engine's kwargs.

The line itself is read by the shared form parser (``commands.syntax``), which its own tests
cover; the cast journeys (``integration_tests/pipeline/test_*cast_telnet_e2e.py``) type whole
lines. What is tested here is the part a journey cannot reach cheaply: the translation from
bound inputs to the kwargs the cast engine reads (``cast_engine_kwargs``) and the shape that
names a face in the scene (``ScenePersona``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from django.test import TestCase, tag

from actions.constants import ActionCategory, CombatActionSlot
from actions.definitions.cast_inputs import CAST_INPUTS, cast_engine_kwargs
from actions.definitions.magic_shapes import ScenePersona
from actions.errors import ActionDispatchError
from actions.inputs.kinds import PairValue
from commands.combat import CmdDeclareTechnique
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import CharacterResonanceFactory, ThreadFactory
from world.magic.types.pull import CastPullDeclaration
from world.roster.factories import RosterTenureFactory
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.models import Scene


class CastEngineKwargsTests(TestCase):
    """The bound inputs of a cast, read as the kwargs the cast engine reads."""

    def test_nothing_typed_writes_nothing(self) -> None:
        kwargs, refusal = cast_engine_kwargs({})
        self.assertEqual(kwargs, {})
        self.assertIsNone(refusal)

    def test_technique_becomes_technique_id_and_the_input_is_dropped(self) -> None:
        technique = MagicMock(pk=42)
        kwargs, _ = cast_engine_kwargs({"technique": technique})
        self.assertEqual(kwargs, {"technique_id": 42})

    def test_soulfray_switch_becomes_confirm_soulfray_risk(self) -> None:
        """'cast/soulfray Firebolt' (#3573) reaches the engine as confirm_soulfray_risk=True."""
        kwargs, _ = cast_engine_kwargs({"soulfray": True})
        self.assertEqual(kwargs, {"confirm_soulfray_risk": True})

    def test_a_switch_left_off_writes_no_key(self) -> None:
        """A plain cast carries no confirm_soulfray_risk key, so the engine's own default
        (False) gates on any active Soulfray stage."""
        kwargs, _ = cast_engine_kwargs({"soulfray": False, "base": False, "openly": False})
        self.assertEqual(kwargs, {})

    def test_base_and_openly_switches(self) -> None:
        kwargs, _ = cast_engine_kwargs({"base": True, "openly": True})
        self.assertEqual(kwargs, {"use_base_form": True, "cast_openly": True})

    def test_secondary_switch_names_the_slot_of_the_techniques_category(self) -> None:
        technique = MagicMock(pk=1, action_category=ActionCategory.SOCIAL)
        kwargs, _ = cast_engine_kwargs({"technique": technique, "secondary": True})
        self.assertEqual(kwargs["action_slot"], CombatActionSlot.PASSIVE_SOCIAL)

    def test_the_engines_own_keys_win_over_an_input(self) -> None:
        """A replay that already carries technique_id (the Soulfray confirmation) is kept."""
        kwargs, _ = cast_engine_kwargs({"technique_id": 7, "technique": MagicMock(pk=8)})
        self.assertEqual(kwargs["technique_id"], 7)

    def test_an_aim_is_written_under_the_key_for_its_kind(self) -> None:
        from world.combat.models import CombatOpponent, CombatParticipant

        opponent = MagicMock(spec=CombatOpponent, pk=3)
        ally = MagicMock(spec=CombatParticipant, pk=4)
        self.assertEqual(
            cast_engine_kwargs({"aim": opponent})[0], {"focused_opponent_target_id": 3}
        )
        self.assertEqual(cast_engine_kwargs({"aim": ally})[0], {"focused_ally_target_id": 4})

    def test_a_wound_with_no_aim_asks_for_a_target(self) -> None:
        kwargs, refusal = cast_engine_kwargs({"wound": 1})
        self.assertNotIn("focused_wound_id", kwargs)
        self.assertFalse(refusal.success)
        self.assertEqual(
            refusal.message, ActionDispatchError(ActionDispatchError.TARGET_MISSING).user_message
        )

    def test_one_position_is_a_destination_and_two_are_a_pair(self) -> None:
        gate, well = MagicMock(pk=10), MagicMock(pk=11)
        self.assertEqual(
            cast_engine_kwargs({"position": gate})[0],
            {"position_params": {"destination_position_id": 10}},
        )
        self.assertEqual(
            cast_engine_kwargs({"position_a": gate, "position_b": well})[0],
            {"position_params": {"position_a_id": 10, "position_b_id": 11}},
        )

    def test_the_first_of_a_position_pair_alone_is_refused(self) -> None:
        _, refusal = cast_engine_kwargs({"position_a": MagicMock(pk=10)})
        self.assertFalse(refusal.success)

    def test_every_declared_input_is_dropped_from_the_engine_kwargs(self) -> None:
        bound = dict.fromkeys(CAST_INPUTS)
        kwargs, _ = cast_engine_kwargs(bound)
        self.assertEqual(kwargs, {})


class CastPullInputsTests(TestCase):
    """``pull``, ``burn``, ``tier`` and ``beseech`` become one CastPullDeclaration (#1455)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.cr = CharacterResonanceFactory(balance=50)
        cls.sheet = cls.cr.character_sheet
        cls.resonance = cls.cr.resonance
        cls.thread = ThreadFactory(owner=cls.sheet, resonance=cls.resonance, name="Ember Strand")

    def test_a_pull_makes_a_declaration_at_tier_one(self) -> None:
        kwargs, _ = cast_engine_kwargs({"pull": [PairValue(self.thread)]})
        pull = kwargs["cast_pull"]
        self.assertIsInstance(pull, CastPullDeclaration)
        self.assertEqual(pull.tier, 1)
        self.assertEqual(pull.threads, (self.thread,))
        self.assertEqual(pull.resonances, (self.resonance,))
        self.assertNotIn("pull", kwargs)

    def test_tier_beseech_and_payer(self) -> None:
        kwargs, _ = cast_engine_kwargs(
            {
                "pull": [PairValue(self.thread, self.resonance)],
                "tier": 2,
                "beseech": 3,
            }
        )
        pull = kwargs["cast_pull"]
        self.assertEqual(pull.tier, 2)
        self.assertEqual(pull.beseech_bonus, 3)
        self.assertEqual(pull.payers, {self.thread.pk: self.resonance})

    def test_burn_parts(self) -> None:
        kwargs, _ = cast_engine_kwargs(
            {"pull": [PairValue(self.thread)], "burn": [PairValue(self.resonance, 2)]}
        )
        (part,) = kwargs["cast_pull"].burn_parts
        self.assertEqual((part.resonance, part.points), (self.resonance, 2))

    def test_a_burn_with_no_pull_is_refused_in_the_shared_line(self) -> None:
        _, refusal = cast_engine_kwargs({"burn": [PairValue(self.resonance, 2)]})
        self.assertFalse(refusal.success)
        self.assertEqual(
            refusal.message,
            ActionDispatchError(ActionDispatchError.BURN_NEEDS_PULL).user_message,
        )

    def test_a_resonance_burned_twice_is_refused(self) -> None:
        _, refusal = cast_engine_kwargs(
            {
                "pull": [PairValue(self.thread)],
                "burn": [PairValue(self.resonance, 1), PairValue(self.resonance, 1)],
            }
        )
        self.assertEqual(
            refusal.message,
            ActionDispatchError(ActionDispatchError.BURN_INVALID).user_message,
        )

    def test_a_declaration_the_caller_built_is_kept(self) -> None:
        built = CastPullDeclaration(tier=3, threads=(self.thread,))
        kwargs, _ = cast_engine_kwargs({"cast_pull": built})
        self.assertIs(kwargs["cast_pull"], built)


class CastFormsTests(TestCase):
    def test_the_forms_are_the_listing_and_the_cast(self) -> None:
        keys = [form.action.key for form in CmdDeclareTechnique.forms]
        self.assertEqual(keys, ["cast_list", "cast_technique"])


class ScenePersonaShapeTests(TestCase):
    """Non-combat ``at <name>`` target resolution is scoped to the active scene."""

    def setUp(self) -> None:
        # ObjectDB fixtures must be built in setUp (idmapper/DbHolder trap).
        self.room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.caller_char = ObjectDBFactory(
            db_key="Alice",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.target_char = ObjectDBFactory(
            db_key="Bob",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.bystander_char = ObjectDBFactory(
            db_key="Cleo",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.caller_sheet = CharacterSheetFactory(character=self.caller_char)
        self.target_sheet = CharacterSheetFactory(character=self.target_char)
        self.bystander_sheet = CharacterSheetFactory(character=self.bystander_char)

        self.caller_account = AccountFactory()
        self.target_account = AccountFactory()
        self.bystander_account = AccountFactory()
        RosterTenureFactory(
            player_data=self.caller_account.player_data,
            roster_entry__character_sheet=self.caller_sheet,
        )
        RosterTenureFactory(
            player_data=self.target_account.player_data,
            roster_entry__character_sheet=self.target_sheet,
        )
        RosterTenureFactory(
            player_data=self.bystander_account.player_data,
            roster_entry__character_sheet=self.bystander_sheet,
        )

        self.shared_name = "SharedName"
        self.target_persona = self.target_sheet.primary_persona
        self.target_persona.name = self.shared_name
        self.target_persona.save()
        self.bystander_persona = self.bystander_sheet.primary_persona
        self.bystander_persona.name = self.shared_name
        self.bystander_persona.save()

        self.scene = SceneFactory(
            is_active=True,
            room=self.room,
            participants=[self.caller_account, self.target_account],
        )
        # A character is in the scene once she has posed in it (#5288).
        InteractionFactory(persona=self.caller_sheet.primary_persona, scene=self.scene)
        InteractionFactory(persona=self.target_persona, scene=self.scene)
        if hasattr(self.room, "_active_scene_cache"):
            del self.room._active_scene_cache

    def _named(self, text: str) -> list:
        return ScenePersona().named(self.caller_char, text, {})

    def test_resolve_target_scoped_to_scene_participants(self) -> None:
        """A name shared with a non-participant resolves to the participant's persona."""
        self.assertEqual(self._named(self.shared_name), [self.target_persona])

    @tag("regression")
    def test_resolve_target_ignores_unposed_character_on_a_participating_account(self) -> None:
        """Regression for #5288. A second character on a participating account, who never
        posed in the scene, was targetable by name because the lookup walked the account's
        characters. Only a character who posed in the scene can be named."""
        other_char = ObjectDBFactory(
            db_key="Dana",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        other_sheet = CharacterSheetFactory(character=other_char)
        RosterTenureFactory(
            player_data=self.target_account.player_data,
            roster_entry__character_sheet=other_sheet,
        )
        dana = other_sheet.primary_persona
        dana.name = "Dana"
        dana.save()

        self.assertEqual(self._named("Dana"), [])

        InteractionFactory(persona=dana, scene=self.scene)
        self.assertEqual(self._named("Dana"), [dana])

    def test_resolve_target_requires_active_scene(self) -> None:
        """No active scene at the caller's location names nobody."""
        Scene.objects.filter(pk=self.scene.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            is_active=False,
        )
        if hasattr(self.room, "_active_scene_cache"):
            del self.room._active_scene_cache

        self.assertEqual(self._named(self.shared_name), [])


class CmdsetRegistrationTests(TestCase):
    def test_cast_command_registered(self) -> None:
        from commands.default_cmdsets import CharacterCmdSet

        cmdset = CharacterCmdSet()
        cmdset.at_cmdset_creation()
        keys = {c.key for c in cmdset.commands}
        self.assertIn("cast", keys)

    def test_attempt_command_not_registered(self) -> None:
        """CmdAttempt was removed; 'attempt' must no longer appear in the cmdset."""
        from commands.default_cmdsets import CharacterCmdSet

        cmdset = CharacterCmdSet()
        cmdset.at_cmdset_creation()
        keys = {c.key for c in cmdset.commands}
        self.assertNotIn("attempt", keys)
