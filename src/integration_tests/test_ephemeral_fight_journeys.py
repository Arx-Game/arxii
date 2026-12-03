"""Journeys for a fight fought in an ephemeral scene (#5373).

An ephemeral scene stores no content: its lines are pushed live and never written. Hobb, bare
handed, Strikes a Bandit while Wren, in the room and in the scene, watches. Both read the
round as it happens, the roll's check lines included, and afterwards the database holds no
line and no roll text. What the fight itself needs (the rolls, who was struck) is kept.

The setting is ``test_routine_rolls_journeys``'s Steading with its scene made ephemeral.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.test_routine_rolls_journeys import (
    _TheSteading,
    interaction_payloads,
    live_lines,
)
from world.checks.outcome_models import ConsequenceOutcome
from world.combat.models import CombatOpponent, CombatRoundAction
from world.scenes.constants import ScenePrivacyMode
from world.scenes.models import Interaction, InteractionTargetPersona
from world.scenes.place_models import InteractionReceiver

# What the room reads of a landed Strike.
STRIKE_LINE = "Hobb strikes Bandit"


class _TheEphemeralSteading(_TheSteading):
    """Hobb fights the Bandit in a scene that keeps nothing."""

    def setUp(self) -> None:
        super().setUp()
        # An ephemeral scene can be held only in a room that is not publicly listed.
        RoomProfileFactory(objectdb=self.steading, is_public=False)
        self.scene = self.encounter.scene
        self.scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        self.scene.save(update_fields=["privacy_mode"])

    def assert_no_text_stored(self) -> None:
        self.assertEqual(list(Interaction.objects.values_list("content", flat=True)), [])
        self.assertEqual(InteractionTargetPersona.objects.count(), 0)
        self.assertEqual(InteractionReceiver.objects.count(), 0)
        self.assertEqual(
            list(ConsequenceOutcome.objects.exclude(summary="").values_list("summary", flat=True)),
            [],
        )


class AStrikeInAnEphemeralFight(_TheEphemeralSteading):
    @tag("regression")
    def test_the_room_reads_the_round_and_no_line_or_roll_text_is_stored(self) -> None:
        """Regression for #5373. A fight in an ephemeral scene saves no text."""
        self.connect_telnet(self.wren)

        self.strike_and_resolve()

        pushed = [payload["content"] for payload in interaction_payloads(self.wren_box)]
        self.assertTrue(any(STRIKE_LINE in content for content in pushed), pushed)
        self.assertTold(self.wren, STRIKE_LINE)
        for payload in interaction_payloads(self.wren_box):
            self.assertEqual(payload["availability"], "temporary", payload)
            self.assertLess(payload["id"], 0, payload)
        lines = live_lines(self.wren_box)
        self.assertEqual(len(lines), 2, interaction_payloads(self.wren_box))
        for line in lines:
            self.assert_plain_line(line, check_name="Unarmed Attack", where="Wren's live push")
            self.assertEqual(line["roller_persona_id"], self.sheet.primary_persona.pk)

        self.assert_no_text_stored()

    @tag("regression")
    def test_the_fight_keeps_the_rolls_its_turn_panel_reads(self) -> None:
        """Regression for #5373. The rolls stay, with no link to a stored line."""
        self.strike_and_resolve()

        self.assert_no_text_stored()
        self.assertLess(CombatOpponent.objects.get(pk=self.bandit.pk).health, 200)
        action = CombatRoundAction.objects.get(participant__encounter=self.encounter)
        self.assertIsNone(action.interaction_id)
        shown = self.get_json(
            self.account_of(self.hobb),
            "/api/checks/consequence-outcomes/",
            {"character": self.sheet.pk, "encounter": self.encounter.pk},
        )["results"]
        damage_row, hit_row = shown
        self.assertEqual(hit_row["roll_breakdown"]["heading"], "Hit roll against Bandit's defense")
        self.assertEqual(hit_row["roll_breakdown"]["result_note"], "then the damage roll")
        self.assertEqual(damage_row["roll_breakdown"]["heading"], "Damage roll")

        # Wren, who watched, opens a line as in any scene: the check, and no modifiers.
        theirs = self.get_json(
            self.account_of(self.wren),
            f"/api/checks/consequence-outcomes/{hit_row['id']}/",
        )
        self.assertEqual(theirs["check_name"], "Unarmed Attack")
        self.assertEqual(theirs["modifiers"], [])

    @tag("regression")
    def test_the_blow_that_ends_the_fight_stores_no_outcome_or_aftermath_text(self) -> None:
        """Regression for #5373. The closing line and the private summary are not stored."""
        self.bandit.health = 1
        self.bandit.save(update_fields=["health"])

        self.strike_and_resolve()

        pushed = [payload["content"] for payload in interaction_payloads(self.hobb_box)]
        self.assertTrue(any("The field falls silent" in content for content in pushed), pushed)
        self.assert_no_text_stored()
