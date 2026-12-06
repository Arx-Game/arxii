"""Journeys for routine rolls: one line in the feed, and one line of text on telnet (#5373).

Journey 6: Hobb Strikes a Bandit at the Steading while Wren, in the same fight's scene, reads
the round. Wren's browser is pushed the Strike's card with one check line for each of its
rolls, and reading the scene feed again returns the same lines. No wheel is sent to either
player. Hobb can open the list of what went into his own hit roll, and Wren asking for the
same roll gets an empty list.

Journey 7: Mira is raging under Berserk in a fight and types ``combat flee`` on telnet. The
line she is shown before the roll names the check, a difficulty word and a signed gap, and
says what happens if the roll fails. After the roll, the line the room is told carries the
same head and the result. Tomas on telnet hears it as text, and Wren in a browser is pushed a
feed line with the check, the word, the gap and the result and no modifiers.

Expected values are worked out here from the issue and the arrangement, not read back from the
display code:

- The seeded result charts are named by gap: Trivial (+5, +6), Easy (+3, +4), Normal (+1, +2),
  Hard (0, -1), Daunting (-2, -3, -4), Harrowing (-5, -6), Impossible (-7, -8).
- The check cards and lines name the check as it was arranged ("Unarmed Attack" for a bare
  handed Strike, "Resist compulsion" for the rage's check) and each roll's success level by
  the name of the success level the journey forced.
- A level 1 character with no trained willpower rolls the rage's check against a difficulty
  worth several ranks, so her gap is negative.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
import re
from typing import Any
from unittest.mock import patch

from integration_tests.harness import JourneyCase, Mailbox
from world.checks.constants import ModifierDirection, ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import FleeConfig
from world.combat.services import begin_declaration_phase, resolve_round
from world.conditions.berserk_content import ensure_berserk_content
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    DamageSuccessLevelMultiplierFactory,
)
from world.conditions.services import apply_condition
from world.magic.services.fury import get_berserk_template
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneParticipationFactory
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import CharacterTraitValueFactory, SkillTraitFactory, StatTraitFactory
from world.traits.models import ResultChart
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

# The word each rank gap reads as, from the seeded result chart names.
WORD_AT_GAP = {
    6: "Trivial",
    5: "Trivial",
    4: "Easy",
    3: "Easy",
    2: "Normal",
    1: "Normal",
    0: "Hard",
    -1: "Hard",
    -2: "Daunting",
    -3: "Daunting",
    -4: "Daunting",
    -5: "Harrowing",
    -6: "Harrowing",
    -7: "Impossible",
    -8: "Impossible",
}

# Keys no feed payload a player receives may carry: the old point totals and the old result
# text. A key named ``difficulty`` may not hold a number either.
GONE_KEYS = frozenset({"modifier_total", "outcome_display", "resolved_difficulty"})

SIZE_WORDS = frozenset(size.label for size in ModifierSize)
DIRECTIONS = frozenset(direction.value for direction in ModifierDirection)

# The bracketed head the warning and the room's line both open with, for the rage's check.
HEAD = r"\[Resist compulsion · (?P<word>[A-Za-z]+) \((?P<gap>[+-]\d+)\)\]"


def keys_in(value: object) -> set[str]:
    """Every dictionary key anywhere inside ``value``."""
    if isinstance(value, dict):
        found = set(value)
        for inner in value.values():
            found |= keys_in(inner)
        return found
    if isinstance(value, (list, tuple)):
        found = set()
        for inner in value:
            found |= keys_in(inner)
        return found
    return set()


def numbers_under(value: object, key: str) -> list[float]:
    """Every number held under a dictionary key called ``key`` anywhere inside ``value``."""
    found: list[float] = []
    if isinstance(value, dict):
        for name, inner in value.items():
            if name == key and isinstance(inner, (int, float)) and not isinstance(inner, bool):
                found.append(inner)
            found.extend(numbers_under(inner, key))
    elif isinstance(value, (list, tuple)):
        for inner in value:
            found.extend(numbers_under(inner, key))
    return found


def interaction_payloads(box: Mailbox) -> list[dict[str, Any]]:
    """The interaction frames pushed to a watched object, oldest first."""
    return [kwargs["interaction"][1] for _args, kwargs in box.calls if "interaction" in kwargs]


def live_lines(box: Mailbox) -> list[dict[str, Any]]:
    """The check lines of every interaction frame pushed to a watched object."""
    return [line for payload in interaction_payloads(box) for line in payload["check_lines"]]


def wheels_sent_to(box: Mailbox) -> list[dict[str, Any]]:
    """Every ``roulette_result`` payload a watched object was sent."""
    return [
        kwargs["roulette_result"][1] for _args, kwargs in box.calls if "roulette_result" in kwargs
    ]


class _TheFeed(JourneyCase):
    """Reading what the game sent a player through the seams a browser reads it by."""

    def get_json(self, account: Any, path: str, params: dict[str, Any] | None = None) -> Any:
        response = self.api(account).get(path, params or {})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def feed_rows(self, account: Any, scene_id: int) -> list[dict[str, Any]]:
        data = self.get_json(account, "/api/interactions/", {"scene": scene_id})
        return data["results"] if isinstance(data, dict) else data

    def feed_lines(self, account: Any, scene_id: int) -> list[dict[str, Any]]:
        return [line for row in self.feed_rows(account, scene_id) for line in row["check_lines"]]

    def assert_no_points(self, payload: object, where: str) -> None:
        self.assertEqual(keys_in(payload) & GONE_KEYS, set(), where)
        self.assertEqual(numbers_under(payload, "difficulty"), [], where)

    def assert_plain_line(self, line: dict[str, Any], *, check_name: str, where: str) -> None:
        """One check line names the check, a word from the seeded charts, a whole gap and a
        success level, and holds no modifier list."""
        self.assertEqual(line["check_name"], check_name, where)
        self.assertIsInstance(line["rank_gap"], int, where)
        self.assertIn(line["rank_gap"], WORD_AT_GAP, where)
        self.assertEqual(line["difficulty_word"], WORD_AT_GAP[line["rank_gap"]], where)
        self.assertNotEqual(line["success_level_name"], "", where)
        self.assertNotIn("modifiers", line, where)
        self.assertNotIn("modifier_total", line, where)


class _TheSteading(_TheFeed):
    """Hobb, bare handed, fights a Bandit; Wren is in the room and reads the scene."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_modifier_value_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        ensure_maneuver_effects()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("2.00"), label="Double"
        )
        strength = StatTraitFactory(name="strength")
        StatTraitFactory(name="agility")
        unarmed_skill = SkillTraitFactory(name="Unarmed Combat")
        self.unarmed = CheckTypeFactory(name="Unarmed Attack")
        CheckTypeTraitFactory(check_type=self.unarmed, trait=strength, weight=1)
        CheckTypeTraitFactory(check_type=self.unarmed, trait=unarmed_skill, weight=1)

        self.steading = self.make_room("The Steading")
        self.hobb = self.make_player("Hobb", room=self.steading)
        self.wren = self.make_player("Wren", room=self.steading)
        self.sheet = self.hobb.sheet_data
        CharacterTraitValueFactory(character=self.sheet, trait=unarmed_skill, value=25)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        # One bonus on Hobb's attack check, so his own list has a row to read.
        template = ConditionTemplateFactory(name="<Test condition>")
        ConditionCheckModifierFactory(
            condition=template, check_type=self.unarmed, check_category=None, modifier_value=5
        )
        ConditionInstanceFactory(target=self.hobb, condition=template)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS, round_number=0, room=self.steading
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.bandit = CombatOpponentFactory(
            encounter=self.encounter, name="Bandit", health=200, max_health=200
        )
        SceneParticipationFactory(scene=self.encounter.scene, account=self.account_of(self.wren))
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()
        self.hobb_box = self.mailbox(self.hobb)
        self.wren_box = self.mailbox(self.wren)

    @contextmanager
    def forced_rolls(self, *outcome_names: str) -> Iterator[None]:
        """Each Strike roll lands at the next named success level (hit roll, then impact roll).

        The hit roll goes through the combat services' name for ``perform_check`` and the
        impact roll through the check services' own, so both are patched.
        """
        outcomes = [ensure_canonical_check_outcome(name) for name in outcome_names]
        rolled: list[object] = []

        def forced(character, check_type, *args, **kwargs):
            rolled.append(check_type)
            outcome = outcomes[min(len(rolled), len(outcomes)) - 1]
            with force_check_outcome(outcome):
                return perform_check(character, check_type, *args, **kwargs)

        with (
            patch("world.combat.services.perform_check", side_effect=forced),
            patch("world.checks.services.perform_check", side_effect=forced),
        ):
            yield

    def strike_and_resolve(self) -> None:
        """Hobb declares a Strike at the Bandit and the round resolves, both rolls landing a
        Success."""
        declared = self.web(self.hobb, "combat_strike", opponent_id=self.bandit.pk)
        self.assertTrue(declared.detail.success, declared.detail.message)
        with self.captureOnCommitCallbacks(execute=True), self.forced_rolls("Success", "Success"):
            resolve_round(self.encounter)


class AStrikeInAFight(_TheSteading):
    """The round's feed carries one line for each roll of the Strike and no wheel."""

    def test_the_other_player_is_pushed_the_check_lines_and_reads_the_same_on_a_refetch(
        self,
    ) -> None:
        self.strike_and_resolve()

        live = live_lines(self.wren_box)
        self.assertTrue(live, interaction_payloads(self.wren_box))
        for line in live:
            self.assert_plain_line(line, check_name="Unarmed Attack", where="Wren's live push")
            self.assertEqual(line["success_level_name"], "Success")
            self.assertEqual(line["roller_persona_id"], self.sheet.primary_persona.pk)
            self.assertNotIn("roller_sheet_id", line)
            self.assertFalse(line["can_kill"])
            self.assertFalse(line["is_critical"])
            self.assertEqual(line["outcome_label"], "")

        read = self.feed_lines(self.account_of(self.wren), self.encounter.scene_id)
        self.assertEqual(read, live)
        self.assert_no_points(interaction_payloads(self.wren_box), "what Wren was pushed")
        self.assert_no_points(
            self.feed_rows(self.account_of(self.wren), self.encounter.scene_id), "Wren's feed"
        )

    def test_neither_player_is_sent_a_wheel_for_the_strike(self) -> None:
        self.strike_and_resolve()

        self.assertTrue(live_lines(self.wren_box))
        self.assertEqual(wheels_sent_to(self.hobb_box), [])
        self.assertEqual(wheels_sent_to(self.wren_box), [])

    def test_the_striker_opens_the_list_of_his_own_roll_and_the_other_player_gets_none(
        self,
    ) -> None:
        self.strike_and_resolve()
        hit_line = live_lines(self.wren_box)[0]
        detail_path = f"/api/checks/consequence-outcomes/{hit_line['outcome_id']}/"

        mine = self.get_json(self.account_of(self.hobb), detail_path)

        labels = [row["label"] for row in mine["modifiers"]]
        self.assertIn("<Test condition>", labels)
        for row in mine["modifiers"]:
            self.assertEqual({"label", "size", "direction"}, set(row), row)
            self.assertIn(row["direction"], DIRECTIONS)
        condition_row = mine["modifiers"][labels.index("<Test condition>")]
        self.assertEqual(condition_row["direction"], "bonus")
        self.assertIn(condition_row["size"], SIZE_WORDS)
        self.assertEqual(keys_in(mine) & GONE_KEYS, set())

        theirs = self.get_json(self.account_of(self.wren), detail_path)

        self.assertEqual(theirs["modifiers"], [])
        self.assertEqual(theirs["check_name"], "Unarmed Attack")
        self.assert_no_points(theirs, "Wren's read of the roll")


class _TheRoad(_TheFeed):
    """Mira, raging under Berserk, is in a fight with a Bandit Captain; Tomas is on telnet
    and Wren is on the web."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        ensure_berserk_content()
        self.berserk = get_berserk_template()
        self.success = ensure_canonical_check_outcome("Success")
        self.road = self.make_room("The Road")
        self.mira = self.make_player("Mira", room=self.road)
        self.tomas = self.make_player("Tomas", room=self.road)
        self.wren = self.make_player("Wren", room=self.road)
        CharacterVitals.objects.create(
            character_sheet=self.mira.sheet_data,
            health=100,
            max_health=100,
            base_max_health=100,
        )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.road
        )
        CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.mira.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        CombatOpponentFactory(
            encounter=self.encounter, name="Bandit Captain", health=5000, max_health=5000
        )
        flee_check = CheckTypeFactory(name="Run for it")
        FleeConfig.objects.filter(pk=1).delete()
        FleeConfig.objects.create(pk=1, check_type=flee_check)
        SceneParticipationFactory(scene=self.encounter.scene, account=self.account_of(self.wren))
        apply_condition(self.mira, self.berserk, severity=3, duration_rounds=3)
        self.connect_telnet(self.mira)
        self.connect_telnet(self.tomas)
        self.watch(self.mira, self.tomas, self.wren)

    def resolve_with_the_resist_roll_succeeding(self) -> None:
        """The round locks and Mira's resist roll lands a Success."""
        offense_result = make_check_result(2)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.success):
            resolve_round(
                self.encounter,
                offense_check_fn=lambda *_a, **_k: offense_result,
            )


class ResistingARageOnTelnet(_TheRoad):
    """Mira flees against Berserk; the warning, the roll's line and the web feed agree."""

    def test_the_warning_names_the_check_the_word_the_gap_and_what_failing_costs(self) -> None:
        told = self.telnet(self.mira, "combat flee")

        warning = re.search(
            r"Against Berserk: " + HEAD + r"\. If it fails, you attack instead\.", told
        )
        self.assertIsNotNone(warning, told)
        gap = int(warning["gap"])
        self.assertIn(warning["word"], set(ResultChart.objects.values_list("name", flat=True)))
        self.assertIn(gap, WORD_AT_GAP)
        self.assertEqual(warning["word"], WORD_AT_GAP[gap])
        self.assertLess(gap, 0)

    def test_the_room_is_told_the_same_head_with_the_result(self) -> None:
        told = self.telnet(self.mira, "combat flee")
        warning = re.search(HEAD, told)
        self.assertIsNotNone(warning, told)

        self.resolve_with_the_resist_roll_succeeding()

        for hearer in (self.mira, self.tomas):
            heard = re.search(
                r"Mira tries to flee against Berserk\. " + HEAD + r" Mira: Success\.",
                self.said(hearer),
            )
            self.assertIsNotNone(heard, f"{hearer.key} heard:\n{self.said(hearer)}")
            self.assertEqual((heard["word"], heard["gap"]), (warning["word"], warning["gap"]))

    def test_no_telnet_text_names_a_difficulty_as_a_number_or_carries_a_wheel(self) -> None:
        self.telnet(self.mira, "combat flee")

        self.resolve_with_the_resist_roll_succeeding()

        for who in (self.mira, self.tomas, self.wren):
            text = self.said(who)
            self.assertIsNone(re.search(r" vs \d", text), f"{who.key} was told:\n{text}")
            self.assertIsNone(
                re.search(r"difficulty\s*\d", text, re.IGNORECASE), f"{who.key} was told:\n{text}"
            )
            self.assertNotIn("roulette_result", text)
            self.assertEqual(wheels_sent_to(self.mailbox(who)), [], who.key)

    def test_the_web_player_is_pushed_a_feed_line_for_the_roll_and_reads_the_same_again(
        self,
    ) -> None:
        told = self.telnet(self.mira, "combat flee")
        warning = re.search(HEAD, told)
        self.assertIsNotNone(warning, told)

        self.resolve_with_the_resist_roll_succeeding()

        box = self.mailbox(self.wren)
        live = [line for line in live_lines(box) if line["check_name"] == "Resist compulsion"]
        self.assertEqual(len(live), 1, live_lines(box))
        line = live[0]
        self.assert_plain_line(line, check_name="Resist compulsion", where="Wren's live push")
        self.assertEqual(line["success_level_name"], "Success")
        self.assertEqual(line["roller_persona_id"], self.mira.sheet_data.primary_persona.pk)
        self.assertNotIn("roller_sheet_id", line)
        self.assertEqual(
            (line["difficulty_word"], line["rank_gap"]),
            (warning["word"], int(warning["gap"])),
        )
        self.assert_no_points(interaction_payloads(box), "what Wren was pushed")

        read = [
            row
            for row in self.feed_lines(self.account_of(self.wren), self.encounter.scene_id)
            if row["check_name"] == "Resist compulsion"
        ]
        self.assertEqual(read, live)
        self.assert_no_points(
            self.feed_rows(self.account_of(self.wren), self.encounter.scene_id), "Wren's feed"
        )
