"""CmdStandoff: what each typed line reaches and the viewer-safe summary (#4145, #5350)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.constants import ActionBackend
from actions.types import ActionResult, DispatchResult
from commands.exceptions import CommandError
from commands.standoff import CmdStandoff
from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.combat.constants import CauseKind
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
)
from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
from world.mechanics.factories import PropertyFactory
from world.seeds.checks import seed_check_resolution_tables
from world.standoffs.constants import DriveStrength, RevealKind
from world.standoffs.factories import (
    CreatureDriveFactory,
    FactionRuleFactory,
    StandoffApproachFactory,
    StandoffGroupFactory,
    StandoffRevealFactory,
    StandoffTermsFactory,
    restamp_from_templates,
)
from world.standoffs.models import StandoffAngleShare, StandoffApproach, StandoffConfig
from world.standoffs.services.state import open_standoff
from world.traits.models import ResultChart

_DISPATCH = "commands.command.dispatch_player_action"


class CmdStandoffTests(TestCase):
    def setUp(self) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.character = CharacterFactory(db_key="standoffer")
        self.sheet = CharacterSheetFactory(character=self.character)
        self.encounter = CombatEncounterFactory()
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.sheet)
        self.template = CreatureTemplateFactory(name="Road Bandits", cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=self.template)
        self.group = open_standoff(self.encounter)[0]
        self.approach = StandoffApproachFactory(name="Hard Stare")
        self.terms = StandoffTermsFactory(name="Let Us Pass", description="They step aside.")

    def _cmd(self, args: str) -> CmdStandoff:
        cmd = CmdStandoff()
        cmd.caller = self.character
        cmd.args = args
        cmd.raw_string = f"standoff {args}"
        cmd.cmdname = "standoff"
        cmd.msg = MagicMock()
        cmd.parse()
        return cmd

    def _dispatched(self, args: str) -> tuple[str, dict]:
        """The action key and what each input found (a row as its number), as the line parses."""
        ref, kwargs = self._cmd(args).parse_forms()
        self.assertEqual(ref.backend, ActionBackend.REGISTRY)
        return ref.registry_key, {
            name: value.pk if hasattr(value, "pk") else value for name, value in kwargs.items()
        }

    def test_fight_dispatches_standoff_fight(self) -> None:
        self.assertEqual(self._dispatched("fight"), ("standoff_fight", {}))

    def test_press_resolves_multiword_names(self) -> None:
        key, kwargs = self._dispatched("press hard stare on road bandits")
        self.assertEqual(key, "standoff_press")
        self.assertEqual(kwargs, {"group": self.group.pk, "approach": self.approach.pk})

    def test_display_dispatches_the_technique_and_the_action_picks_the_casting_approach(
        self,
    ) -> None:
        from actions.definitions.standoff import NO_DISPLAY_MESSAGE, StandoffPressAction

        StandoffApproachFactory(name="Show of Power", casts_technique=True)
        technique = TechniqueFactory(name="Thunderclap")
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        key, kwargs = self._dispatched("display thunderclap on road bandits")
        self.assertEqual(key, "standoff_press")
        self.assertEqual(
            kwargs,
            {"group": self.group.pk, "technique": technique.pk},
        )
        # With no approach that casts a technique, a display has nothing to press with.
        StandoffApproach.objects.filter(casts_technique=True).delete()
        refused = StandoffPressAction().run(
            actor=self.character, group_id=self.group.pk, technique_id=technique.pk
        )
        self.assertEqual(refused.message, NO_DISPLAY_MESSAGE)

    def test_display_with_soulfray_accepts_the_risk(self) -> None:
        StandoffApproachFactory(name="Show of Power", casts_technique=True)
        technique = TechniqueFactory(name="Thunderclap")
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        _, kwargs = self._dispatched("/soulfray display thunderclap on road bandits")
        self.assertEqual(kwargs["technique"], technique.pk)
        self.assertEqual(kwargs["group"], self.group.pk)
        self.assertIs(kwargs["soulfray"], True)
        _, plain = self._dispatched("display thunderclap on road bandits")
        self.assertNotIn("soulfray", plain)

    def test_a_soulfray_refusal_says_how_to_accept(self) -> None:
        StandoffApproachFactory(name="Show of Power", casts_technique=True)
        technique = TechniqueFactory(name="Thunderclap")
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        cmd = self._cmd("/soulfray display thunderclap on road bandits")
        refused = DispatchResult(
            backend=ActionBackend.REGISTRY,
            deferred=False,
            detail=ActionResult(
                success=False,
                message="Your soul is fraying.",
                data={"soulfray_warning": {"stage_name": "Fraying"}},
            ),
        )
        with patch(_DISPATCH, return_value=refused):
            cmd.func()
        sent = [call.args[0] for call in cmd.msg.call_args_list if call.args]
        self.assertEqual(sent[0], ("Your soul is fraying.", {"type": "error"}))
        self.assertIn("standoff/soulfray display thunderclap on road bandits", sent[1])

    def test_display_of_an_unknown_technique_is_a_command_error(self) -> None:
        StandoffApproachFactory(name="Show of Power", casts_technique=True)
        cmd = self._cmd("display nothing on road bandits")
        with self.assertRaises(CommandError) as raised:
            cmd.parse_forms()
        self.assertEqual(str(raised.exception), "'nothing' not found.")

    def test_terms_resolves_names(self) -> None:
        key, kwargs = self._dispatched("terms Let Us Pass to Road Bandits")
        self.assertEqual(key, "standoff_terms")
        self.assertEqual(kwargs, {"group": self.group.pk, "terms": self.terms.pk})

    def test_read_bare_group_and_cause_focus(self) -> None:
        self.assertEqual(
            self._dispatched("read Road Bandits"), ("standoff_read", {"group": self.group.pk})
        )
        _, kwargs = self._dispatched("read Road Bandits about cause")
        self.assertEqual(kwargs["focus"].kind, RevealKind.CAUSE)

    def test_a_made_up_word_is_not_found_and_an_unrevealed_drive_reads(self) -> None:
        drive = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        with self.assertRaises(CommandError) as raised:
            self._cmd("read Road Bandits about zzzzqq").parse_forms()
        self.assertEqual(str(raised.exception), "'zzzzqq' not found.")
        real_key, real = self._dispatched(f"read Road Bandits about {drive.property.name}")
        self.assertEqual(real_key, "standoff_read")
        self.assertEqual(real["group"], self.group.pk)
        self.assertEqual(real["focus"].property_id, drive.property_id)

    def test_a_property_this_group_lacks_resolves_the_same_way(self) -> None:
        other = PropertyFactory(name="Unheld Property")
        _, kwargs = self._dispatched("read Road Bandits about unheld property")
        self.assertEqual(kwargs["focus"].property_id, other.pk)

    def test_share_resolves_own_angle(self) -> None:
        rule = FactionRuleFactory(creature_template=self.template, rule={}, angle_text="a pang")
        key, kwargs = self._dispatched("share a pang about Road Bandits")
        self.assertEqual(key, "standoff_share_angle")
        self.assertEqual(kwargs["angle"], rule.pk)

    def test_unknown_group_is_a_command_error(self) -> None:
        cmd = self._cmd("press Hard Stare on Nobody")
        with self.assertRaises(CommandError) as raised:
            cmd.parse_forms()
        self.assertEqual(str(raised.exception), "'Nobody' not found.")

    def test_summary_lists_groups_and_own_angles_only(self) -> None:
        FactionRuleFactory(creature_template=self.template, rule={}, angle_text="a pang")
        FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": 999999}},
            angle_text="SOMEONE ELSES SPARK",
        )
        CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        cmd = self._cmd("")
        cmd.func()
        text = cmd.msg.call_args.args[0]
        self.assertIn("Road Bandits (1)", text)
        self.assertIn("a pang", text)
        self.assertNotIn("SOMEONE ELSES SPARK", text)
        self.assertNotIn("PLACEHOLDER revealed", text)

    def test_summary_shows_revealed_cause_and_drives_but_not_hidden_ones(self) -> None:
        self.template.cause = CauseKind.PREDATION
        self.template.save(update_fields=["cause"])
        shown = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MAJOR)
        hidden = CreatureDriveFactory(creature_template=self.template, strength=DriveStrength.MINOR)
        restamp_from_templates(self.encounter)
        StandoffRevealFactory(group=self.group, kind=RevealKind.CAUSE)
        StandoffRevealFactory(group=self.group, kind=RevealKind.DRIVE, drive=shown.property)
        cmd = self._cmd("")
        cmd.func()
        text = cmd.msg.call_args.args[0]
        self.assertIn("Cause: Predation.", text)
        self.assertIn(f"Drive: {shown.property.name} (Major).", text)
        self.assertNotIn(hidden.property.name, text)

    def test_summary_lists_approach_and_terms_names_and_never_unshared_angles(self) -> None:
        FactionRuleFactory(creature_template=self.template, rule={}, angle_text="my own pang")
        FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": 999999}},
            angle_text="SOMEONE ELSES SPARK",
            revealed_text="SOMEONE ELSES DETAIL",
        )
        cmd = self._cmd("")
        cmd.func()
        text = cmd.msg.call_args.args[0]
        self.assertRegex(text, r"press Hard Stare: \[\S+ · Hard \(0\)\]")
        self.assertIn("terms Let Us Pass: They step aside.", text)
        self.assertIn("my own pang", text)
        self.assertNotIn("SOMEONE ELSES", text)
        self.assertIn("unread", text)

    def test_summary_shows_the_critical_upgrade_on_terms_that_have_one(self) -> None:
        from world.standoffs.constants import TermsEffect

        self.terms.critical_effect = TermsEffect.TURN
        self.terms.save(update_fields=["critical_effect"])
        StandoffTermsFactory(name="Plain Terms", description="They nod.")
        cmd = self._cmd("")
        cmd.func()
        text = cmd.msg.call_args.args[0]
        self.assertIn("terms Let Us Pass: They step aside. (on a critical: Turn)", text)
        self.assertNotIn("terms Plain Terms: They nod. (on a critical", text)

    def test_summary_shows_an_angle_another_character_shared(self) -> None:
        other = CharacterSheetFactory()
        CombatParticipantFactory(encounter=self.encounter, character_sheet=other)
        rule = FactionRuleFactory(
            creature_template=self.template,
            rule={"leaf": "has_species", "params": {"species_id": 999999}},
            angle_text="a shared pang",
        )
        StandoffAngleShare.objects.create(
            group=self.group, character_sheet=other, faction_rule=rule
        )
        cmd = self._cmd("")
        cmd.func()
        self.assertIn("Shared: a shared pang", cmd.msg.call_args.args[0])

    def test_group_names_take_a_unique_word_or_prefix_case_insensitively(self) -> None:
        for typed in ("bandits", "BANDITS", "road", "Road Ban"):
            _, kwargs = self._dispatched(f"press hard stare on {typed}")
            self.assertEqual(kwargs["group"], self.group.pk, typed)

    def test_an_ambiguous_group_name_lists_the_matches(self) -> None:
        other = CreatureTemplateFactory(name="Road Wolves", cause=CauseKind.NONE)
        CombatOpponentFactory(encounter=self.encounter, creature_template=other)
        StandoffGroupFactory(encounter=self.encounter, creature_template=other)
        cmd = self._cmd("press hard stare on road")
        with self.assertRaises(CommandError) as raised:
            cmd.parse_forms()
        self.assertIn("Road Bandits", str(raised.exception))
        self.assertIn("Road Wolves", str(raised.exception))
        # The exact whole name still wins.
        _, kwargs = self._dispatched("press hard stare on Road Wolves")
        self.assertNotEqual(kwargs["group"], self.group.pk)

    def test_summary_header_names_the_place_and_grades_use_labels(self) -> None:
        cmd = self._cmd("")
        cmd.func()
        text = cmd.msg.call_args.args[0]
        self.assertTrue(text.startswith(f"Standoff at {self.encounter.room.db_key}:"))
        self.assertNotIn("impossible", text)
        # An even match is a gap of 0, which the seeded charts name Hard.
        self.assertRegex(text, r"Hard Stare: \[\S+ · Hard \(0\)\]")

    def test_summary_outside_a_standoff(self) -> None:
        self.character = CharacterFactory(db_key="bystander")
        CharacterSheetFactory(character=self.character)
        cmd = self._cmd("")
        cmd.func()
        cmd.msg.assert_called_with(
            ("That cannot be done now. You are not in a standoff.", {"type": "error"})
        )


class CmdStandoffNamedNPCAndLanguageTests(TestCase):
    """#4373: a named NPC's group by name, and refused entries listed with the reason."""

    def setUp(self) -> None:
        from world.species.factories import make_language_with_target

        self.character = CharacterFactory(db_key="standoff_speaker")
        self.sheet = CharacterSheetFactory(character=self.character)
        self.encounter = CombatEncounterFactory()
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.sheet)
        self.language, _ = make_language_with_target("Telnet test tongue")
        self.template = CreatureTemplateFactory(
            name="Gate Sellswords", cause=CauseKind.NONE, language=self.language
        )
        CombatOpponentFactory(encounter=self.encounter, creature_template=self.template)
        npc = CharacterSheetFactory()
        self.persona = npc.primary_persona
        self.persona.name = "Quartermaster Test"
        self.persona.save(update_fields=["name"])
        CombatOpponentFactory(
            encounter=self.encounter, creature_template=self.template, persona=self.persona
        )
        open_standoff(self.encounter)
        config = StandoffConfig.load()
        config.terms_check_type = CheckTypeFactory()
        config.save()
        StandoffApproachFactory(name="Sweet Talk", is_verbal=True)
        StandoffApproachFactory(name="Show Steel", is_verbal=False)
        StandoffTermsFactory(name="Stand Aside")

    def _summary(self) -> str:
        cmd = CmdStandoff()
        cmd.caller = self.character
        cmd.args = ""
        cmd.raw_string = "standoff"
        cmd.cmdname = "standoff"
        cmd.msg = MagicMock()
        cmd.parse()
        cmd.func()
        return cmd.msg.call_args.args[0]

    def test_the_named_npc_is_listed_by_name(self) -> None:
        self.assertIn("Quartermaster Test (1)", self._summary())

    def test_refused_entries_say_why(self) -> None:
        text = self._summary()
        self.assertRegex(
            text, r"press Sweet Talk: [^\n]*refused: You share no language with them\."
        )
        self.assertNotRegex(text, r"press Show Steel: [^\n]*refused")
        self.assertRegex(text, r"terms Stand Aside: [^\n]*refused: You share no language")
