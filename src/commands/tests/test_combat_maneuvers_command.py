"""Tests for the ``combat <subverb>`` command and its listings (#1453, #1452, #5350).

The command reads its line through its forms, so what is tested here is the table (each
subverb reaches its action), what the bound inputs mean to a maneuver body (their wires),
and the status and combo listings, which are actions.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.definitions import combat_status
from actions.definitions.combat_status import combo_lines
from actions.definitions.maneuver_inputs import (
    AWAY,
    BARE,
    autopull_off_wire,
    default_technique_wire,
    destination_wire,
    dodge_technique_wire,
    fighter_wire,
    soulfray_wire,
    weapon_wire,
)
from actions.inputs.kinds import IdUnder
from commands.combat_maneuvers import CmdCombat, CmdStrike
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import PendingOpponentAttack
from world.combat.types import ComboSlotFill, ComboSlotMatch, RoundCombo

_ROUTES = {
    "flee": "combat_flee",
    "cover": "combat_cover",
    "interpose": "combat_interpose",
    "succor": "combat_succor",
    "use": "combat_use",
    "rally": "rally",
    "digdeep": "combat_dig_deep",
    "demoralize": "combat_demoralize",
    "taunt": "taunt",
    "parley": "combat_parley",
    "mark": "combat_mark",
    "dodge": "combat_dodge",
    "dodgewith": "dodge_settings",
    "dodgedefault": "dodge_settings",
    "autopull": "dodge_settings",
    "pull": "combat_pull",
    "charge": "combat_charge",
    "strike": "combat_strike",
    "joust": "combat_joust",
    "await": "combat_await_opening",
    "engage": "combat_engage",
    "disengage": "combat_disengage",
    "join": "combat_join",
    "leave": "combat_leave",
    "ready": "combat_ready",
    "combo": "combat_combo",
    "revert": "combat_revert",
    "yield": "yield",
    "combos": "combat_combos",
}

# A subverb whose second form reaches a second action: a strike at a thing is its own action.
_SECOND_FORMS = {("strike", "combat_strike_thing")}


class CmdCombatFormsTests(TestCase):
    def test_every_subverb_reaches_its_action(self) -> None:
        routed = {(form.sub_verb, form.action.key) for form in CmdCombat.forms if form.sub_verb}
        self.assertEqual(routed, set(_ROUTES.items()) | _SECOND_FORMS)

    def test_bare_combat_is_the_status(self) -> None:
        bare = [form for form in CmdCombat.forms if form.sub_verb is None]
        self.assertEqual([form.action.key for form in bare], ["combat_status"])

    def test_strike_is_its_own_command_with_the_same_action(self) -> None:
        self.assertEqual(
            [form.action.key for form in CmdStrike.forms],
            ["combat_strike", "combat_strike_thing"],
        )


class WireTests(TestCase):
    """What a bound input means to a maneuver body: the keys its ``wire`` writes."""

    def test_a_bound_row_is_written_under_its_id_key(self) -> None:
        self.assertEqual(
            IdUnder("ally_participant_id")(MagicMock(pk=3)), {"ally_participant_id": 3}
        )
        self.assertEqual(IdUnder("opponent_id")(MagicMock(pk=4)), {"opponent_id": 4})
        self.assertEqual(IdUnder("technique_id")(MagicMock(pk=5)), {"technique_id": 5})

    def test_a_value_that_is_no_row_writes_nothing(self) -> None:
        self.assertEqual(IdUnder("technique_id")("default"), {})
        self.assertEqual(IdUnder("technique_id")(None), {})

    def test_soulfray_switch_is_the_soulfray_consent(self) -> None:
        self.assertEqual(soulfray_wire(True), {"confirm_soulfray_risk": True})
        self.assertEqual(soulfray_wire(False), {})

    def test_a_fighter_is_an_ally_or_an_opponent_by_its_kind(self) -> None:
        from world.combat.models import CombatOpponent

        self.assertEqual(fighter_wire(MagicMock(pk=8)), {"ally_participant_id": 8})
        self.assertEqual(fighter_wire(MagicMock(spec=CombatOpponent, pk=9)), {"opponent_id": 9})

    def test_away_is_no_destination_and_bare_hands_no_weapon(self) -> None:
        self.assertEqual(destination_wire(AWAY), {})
        self.assertEqual(weapon_wire(BARE), {})
        self.assertEqual(weapon_wire(MagicMock(pk=2)), {"weapon_id": 2})

    def test_dodgewith_default_clears_the_technique(self) -> None:
        self.assertEqual(dodge_technique_wire("default"), {"technique_id": ""})
        self.assertEqual(dodge_technique_wire(MagicMock(pk=6)), {"technique_id": 6})

    def test_dodgedefault_saves_the_technique(self) -> None:
        self.assertEqual(
            default_technique_wire(MagicMock(pk=6)), {"technique_id": 6, "save_default": True}
        )

    def test_autopull_off_turns_the_defensive_pull_off(self) -> None:
        self.assertEqual(autopull_off_wire("off"), {"auto_pull": False})


class CmdCombatPendingWindupsQueryTests(TestCase):
    """DB-backed coverage of `_pending_windups`' scope/select_related/order (#3572).

    The mock-based hub test above never exercises the real ORM query. This
    covers encounter scoping, `select_related` (via a zero-query assertion on
    the nested attributes the render step reads), and the `resolves_round,
    id` ordering.
    """

    def setUp(self) -> None:
        self.encounter = CombatEncounterFactory(round_number=2)
        pool = ThreatPoolFactory()
        self.entry = ThreatPoolEntryFactory(pool=pool)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter, threat_pool=pool, name="Ogre"
        )
        self.target = CombatParticipantFactory(encounter=self.encounter)

    def _pending(self, encounter: object, **overrides: object) -> PendingOpponentAttack:
        fields = {
            "encounter": encounter,
            "opponent": self.opponent,
            "threat_entry": self.entry,
            "target": self.target,
            "declared_round": 1,
            "resolves_round": 2,
        }
        fields.update(overrides)
        return PendingOpponentAttack.objects.create(**fields)

    def test_scopes_to_encounter_and_orders_by_round_then_id(self) -> None:
        row_round_4 = self._pending(self.encounter, resolves_round=4)
        row_round_2_first = self._pending(self.encounter, resolves_round=2)
        row_round_2_second = self._pending(self.encounter, resolves_round=2)
        other_encounter = CombatEncounterFactory()
        self._pending(other_encounter, declared_round=0, resolves_round=1)

        result = combat_status._pending_windups(self.encounter)

        self.assertEqual(result, [row_round_2_first, row_round_2_second, row_round_4])
        # select_related("opponent", "target__character_sheet__character") must
        # make these nested reads free (no N+1 per wind-up row).
        with self.assertNumQueries(0):
            _ = result[0].opponent.name
            _ = str(result[0].target.character_sheet.character)


class CmdCombatRenderWindupLinesTests(TestCase):
    """DB-backed coverage of `_render_windup_lines`' formatting branches (#3572)."""

    def setUp(self) -> None:
        self.encounter = CombatEncounterFactory(round_number=2)
        self.participant = CombatParticipantFactory(encounter=self.encounter)
        pool = ThreatPoolFactory()
        self.entry = ThreatPoolEntryFactory(pool=pool)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter, threat_pool=pool, name="Ogre"
        )
        self.target = CombatParticipantFactory(encounter=self.encounter)

    def _pending(self, **overrides: object) -> PendingOpponentAttack:
        fields = {
            "encounter": self.encounter,
            "opponent": self.opponent,
            "threat_entry": self.entry,
            "target": self.target,
            "declared_round": 1,
            "resolves_round": 2,
        }
        fields.update(overrides)
        return PendingOpponentAttack.objects.create(**fields)

    def test_render_covers_zero_round_plural_stagger_no_notes_and_no_target(self) -> None:
        # resolves_round == the current round, no notes: "lands this round", no "(...)".
        lands_now = self._pending(resolves_round=2, called_out=False, downgrades=0)
        # Plural stagger count, no called-out note.
        staggers = self._pending(resolves_round=5, called_out=False, downgrades=2)
        # Room-targeting (target=None): "no one in particular".
        no_target = self._pending(target=None, resolves_round=3)

        lines = combat_status._render_windup_lines(
            self.participant,
            [lands_now, staggers, no_target],
        )

        target_name = str(self.target.character_sheet.character)
        self.assertEqual(
            lines,
            [
                "|wWind-ups|n:",
                f"  Ogre -> {target_name}, lands this round",
                f"  Ogre -> {target_name}, lands in 3 rounds (2 staggers)",
                "  Ogre -> no one in particular, lands in 1 round",
            ],
        )


def _slot(number: int, label: str) -> MagicMock:
    slot = MagicMock()
    slot.slot_number = number
    slot.requirement_label = label
    return slot


def _match(number: int, participant_pk: int, name: str, technique: str) -> ComboSlotMatch:
    participant = MagicMock()
    participant.pk = participant_pk
    # Nobody here wears another face, so a fighter is called by her own (#5403).
    participant.character_sheet.active_persona = None
    participant.character_sheet.primary_persona.name = name
    action = MagicMock()
    action.focused_action.name = technique
    return ComboSlotMatch(slot_number=number, participant=participant, action=action)


class CombatCombosListingTests(TestCase):
    """``combat combos`` lists every slot of every combo taking shape (#3553)."""

    def _combo(self, name: str, *, bonus: int, bypass: bool) -> MagicMock:
        combo = MagicMock()
        combo.name = name
        combo.bonus_damage = bonus
        combo.bypass_soak = bypass
        return combo

    def test_lists_filled_and_open_slots_with_the_rider(self) -> None:
        participant = MagicMock()
        participant.pk = 7
        participant.encounter.round_number = 2
        partial = RoundCombo(
            combo=self._combo("Pincer", bonus=7, bypass=False),
            slot_fills=[
                ComboSlotFill(slot=_slot(1, "Attack"), match=_match(1, 7, "Kira", "Firebolt")),
                ComboSlotFill(slot=_slot(2, "Defense (Shield role)"), match=None),
            ],
            known_by_participant=True,
        )
        complete = RoundCombo(
            combo=self._combo("Tidewall", bonus=0, bypass=True),
            slot_fills=[
                ComboSlotFill(slot=_slot(1, "Attack"), match=_match(1, 7, "Kira", "Firebolt")),
                ComboSlotFill(slot=_slot(2, "Attack"), match=_match(2, 9, "Bram", "Cleave")),
            ],
            known_by_participant=False,
        )
        with (
            patch.object(combat_status, "declaring_participant", return_value=participant),
            patch(
                "world.combat.services.scan_round_combos", return_value=[partial, complete]
            ) as scan,
        ):
            text = "\n".join(combo_lines(MagicMock()))
        scan.assert_called_once_with(participant.encounter, 2)
        self.assertIn("Combos this round", text)
        self.assertIn("Pincer (known): 1 of 2 slots filled, +7 damage", text)
        self.assertIn("  1. Attack - you (Firebolt)", text)
        self.assertIn("  2. Defense (Shield role) - open", text)
        self.assertIn("Needs one more: Defense (Shield role)", text)
        self.assertIn("Tidewall (not known): ready to chain, bypasses soak", text)
        self.assertIn("  2. Attack - Bram (Cleave)", text)

    def test_nothing_taking_shape(self) -> None:
        participant = MagicMock()
        participant.encounter.round_number = 1
        with (
            patch.object(combat_status, "declaring_participant", return_value=participant),
            patch("world.combat.services.scan_round_combos", return_value=[]),
        ):
            lines = combo_lines(MagicMock())
        self.assertIn("No combos are taking shape", lines[0])

    def test_outside_combat(self) -> None:
        with patch.object(combat_status, "declaring_participant", return_value=None):
            lines = combo_lines(MagicMock())
        self.assertIn("not currently declaring in combat", lines[0])
