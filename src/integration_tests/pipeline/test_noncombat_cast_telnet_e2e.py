"""Telnet-driven non-combat cast E2E (#1332 / #1351): cast command → use_technique.

Proves the full pipeline:
  CmdDeclareTechnique.func()  (key="cast", SCENE_ADAPTIVE backend)
    → dispatch_player_action(SCENE_ADAPTIVE)
    → CastTechniqueAction.execute()
    → request_technique_cast(scene, persona, technique)
    → _resolve_cast()
    → use_technique()
    → anima deducted, OUTCOME Interaction written to scene, TECHNIQUE_CAST emitted

Setup uses setUp (not setUpTestData) for all ObjectDB objects to avoid copy.Error
in CI shard runs (DbHolder deepcopy trap — see project memory).

perform_check is patched to return SL=2 (full success) for determinism,
matching the pattern in test_combat_cast_telnet_e2e.py.

SQLite tier: passes cleanly. The benign self-cast path through request_technique_cast
→ _resolve_cast → use_technique does not invoke DISTINCT ON (no apply_condition
on the self-cast benign path), so no @tag("postgres") is needed.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase
from evennia import create_object
from evennia.utils.idmapper import models as idmapper_models

from actions.factories import ActionTemplateFactory
from commands.combat import CmdDeclareTechnique
from flows.constants import EventName
from world.checks.test_helpers import recordable_check_double
from world.magic.factories import BinaryEffectTypeFactory, CharacterAnimaFactory, TechniqueFactory
from world.scenes.constants import InteractionMode
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import Interaction
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.models import CharacterVitals


def _make_cast_cmd(caller, args: str) -> CmdDeclareTechnique:
    """Build a CmdDeclareTechnique wired to *caller* with *args*."""
    cmd = CmdDeclareTechnique()
    cmd.caller = caller
    cmd.args = args
    cmd.raw_string = f"cast {args}"
    cmd.cmdname = "cast"
    return cmd


class NoncombatCastTelnetE2ETests(TestCase):
    """CmdDeclareTechnique.func() (SCENE_ADAPTIVE) drives the full non-combat cast pipeline.

    Uses setUp (not setUpTestData) for ObjectDB objects to avoid the
    DbHolder deepcopy trap in CI shard runs.
    """

    def setUp(self) -> None:
        idmapper_models.flush_cache()
        CheckSystemSetupFactory.create()

        self.room = create_object("typeclasses.rooms.Room", key="CastTestRoom", nohome=True)
        self.scene = SceneFactory(room=self.room)

        self.persona = PersonaFactory()
        self.character = self.persona.character_sheet.character
        self.character.db_location = self.room
        self.character.save()

        # anima_cost=20 ensures effective_cost > 0 even with the unengaged social-safety
        # bonus (+10 control) applied by _get_social_safety_bonus(). Without this, the
        # delta formula floors at 0 and deduct_anima is called with 0 — no deduction.
        self.technique = TechniqueFactory(
            anima_cost=20,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        grant_technique(self.persona, self.technique)

        CharacterVitals.objects.create(
            character_sheet=self.persona.character_sheet,
            health=50,
            max_health=50,
            base_max_health=50,
        )
        self.anima = CharacterAnimaFactory(
            character=self.character.sheet_data,
            current=20,
            maximum=30,
        )

        self._check_patcher = patch(
            "actions.services.perform_check",
            return_value=recordable_check_double(
                success_level=2,
                outcome=None,
                outcome_name="Success",
            ),
        )
        self._check_patcher.start()
        self._accrue_patcher = patch("world.scenes.action_services.accrue")
        self._accrue_patcher.start()
        # SCENE_ADAPTIVE dispatch checks anti-spam via commands.pending_actions.check_anti_spam;
        # the module-level _LAST_ACTED dict persists between tests in the same process,
        # causing the second and third tests to be blocked by the cooldown from the first.
        # Patch it away so each test starts with no cooldown.
        self._antispam_patcher = patch(
            "commands.pending_actions.check_anti_spam",
            return_value=None,
        )
        self._antispam_patcher.start()

    def tearDown(self) -> None:
        self._check_patcher.stop()
        self._accrue_patcher.stop()
        self._antispam_patcher.stop()

    def test_cast_command_deducts_anima(self) -> None:
        """cast (SCENE_ADAPTIVE) drives use_technique which deducts anima."""
        anima_before = self.anima.current

        cmd = _make_cast_cmd(self.character, self.technique.name)
        cmd.func()

        self.anima.refresh_from_db()
        self.assertLess(
            self.anima.current,
            anima_before,
            "anima.current must decrease: use_technique deducts the technique's anima cost",
        )

    def test_cast_command_writes_outcome_interaction(self) -> None:
        """cast (SCENE_ADAPTIVE) causes an OUTCOME Interaction to be written to the scene."""
        cmd = _make_cast_cmd(self.character, self.technique.name)
        cmd.func()

        self.assertTrue(
            Interaction.objects.filter(
                scene=self.scene,
                mode=InteractionMode.OUTCOME,
            ).exists(),
            "An OUTCOME Interaction must exist in the scene after a resolved cast",
        )

    def test_cast_command_emits_technique_cast_event(self) -> None:
        """cast (SCENE_ADAPTIVE) causes TECHNIQUE_CAST to be emitted via emit_event.

        Patches world.magic.services.techniques.emit_event because techniques.py
        binds emit_event at import time; patching flows.emit.emit_event alone
        would not intercept calls made via that module-level binding.
        """
        from flows.emit import emit_event as _real_emit_event
        import world.magic.services.techniques as _techniques_mod

        with patch.object(
            _techniques_mod,
            "emit_event",
            wraps=_real_emit_event,
        ) as mock_emit:
            cmd = _make_cast_cmd(self.character, self.technique.name)
            cmd.func()

        technique_cast_calls = [
            c for c in mock_emit.call_args_list if c.args and c.args[0] == EventName.TECHNIQUE_CAST
        ]
        self.assertTrue(
            len(technique_cast_calls) >= 1,
            f"emit_event must be called with TECHNIQUE_CAST; calls: {mock_emit.call_args_list}",
        )
