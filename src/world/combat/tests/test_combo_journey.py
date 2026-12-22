"""E2E journey test for team finisher combo (#2017).

Tests the full journey: multi-PC declare → detect → upgrade → resolve_round
→ fused payoff (rider on every contributor) → ComboLearning written →
discovery ceremony fired → combo picker shows learned combo on next round.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from world.achievements.factories import AchievementFactory
from world.achievements.models import CharacterAchievement
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import (
    ENTITY_TYPE_PC,
    ActionCategory,
    ComboLearningMethod,
    OpponentTier,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatRoundAction, ComboLearning
from world.combat.services import (
    detect_available_combos,
    resolve_round,
    upgrade_action_to_combo,
)
from world.combat.services.boss.break_bar import assess_break_bar
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.covenants.factories import CovenantRoleFactory
from world.fatigue.models import FatiguePool
from world.magic.factories import (
    CharacterAnimaFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.services.cast_observation import CastAudience
from world.mechanics.factories import CharacterEngagementFactory
from world.roster.factories import grant_test_tenure
from world.scenes.constants import RoundStatus
from world.scenes.models import Interaction
from world.vitals.models import CharacterVitals


def _landing_attack(*args: object, **kwargs: object):
    """Every attack roll lands: a combo's bonus rides only on an attack that landed (#5424)."""
    return make_check_result(1)


class ComboJourneyTests(TestCase):
    """E2E test: the full combo discovery + fused payoff journey."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.effect_attack = EffectTypeFactory(name="Attack (Journey)", base_power=20)
        cls.effect_buff = EffectTypeFactory(name="Buff (Journey)", base_power=None)
        cls.gift = GiftFactory()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
        )
        self.pool = ThreatPoolFactory()
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            tier=OpponentTier.BOSS,
            health=1000,
            max_health=1000,
            soak_value=50,
            threat_pool=self.pool,
        )

        self.participants: list = []
        self.actions: list = []

        # Create two PCs with techniques matching different combo slots.
        self._setup_pc(effect=self.effect_attack, speed_rank=5)
        self._setup_pc(effect=self.effect_buff, speed_rank=3)

        # Create a 2-slot combo: Attack + Buff.
        achievement = AchievementFactory(
            name="Journey Combo Discovery",
            hidden=True,
        )
        self.combo = ComboDefinitionFactory(
            discoverable_via_combat=True,
            bonus_damage=50,
            bypass_soak=True,
            discovery_first_body="A new combo has been discovered in battle!",
            discovery_personal_body="You have discovered a new combo.",
        )
        self.combo.discovery_achievement = achievement
        self.combo.save()
        from world.combat.factories import ComboSlotFactory

        ComboSlotFactory(
            combo=self.combo,
            slot_number=1,
            required_action_type=self.effect_attack,
        )
        ComboSlotFactory(
            combo=self.combo,
            slot_number=2,
            required_action_type=self.effect_buff,
        )

    def _setup_pc(self, *, effect: object, speed_rank: int) -> None:
        """Create a PC participant with a technique matching the given effect type."""
        sheet = CharacterSheetFactory()
        # Achievement eligibility requires a live, non-staff RosterTenure (#3024).
        grant_test_tenure(sheet)
        role = CovenantRoleFactory(speed_rank=speed_rank)
        participant = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=sheet,
            covenant_role=role,
        )
        CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        FatiguePool.objects.create(character_sheet=sheet)
        CharacterEngagementFactory(character=sheet)
        technique = TechniqueFactory(
            gift=self.gift,
            effect_type=effect,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
        )
        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=self.opponent,
        )
        self.participants.append(participant)
        self.actions.append(action)

    def test_full_combo_journey(self) -> None:
        """Multi-PC declare → detect → upgrade → resolve → fused payoff + discovery."""
        # 1. Detect available combos — should find our 2-slot combo.
        available = detect_available_combos(self.encounter, 1)
        self.assertEqual(len(available), 1)
        self.assertEqual(available[0].combo, self.combo)
        self.assertFalse(available[0].known_by_participant)  # nobody knows it yet

        # 2. Both PCs upgrade their actions to the combo.
        for action in self.actions:
            upgrade_action_to_combo(action, self.combo)

        # 3. Resolve the round.
        result = resolve_round(self.encounter, offense_check_fn=_landing_attack)

        # 4. Verify fused payoff: every contributor's outcome has combo_used set.
        pc_outcomes = [o for o in result.action_outcomes if o.entity_type == ENTITY_TYPE_PC]
        self.assertEqual(len(pc_outcomes), 2)
        for outcome in pc_outcomes:
            self.assertIsNotNone(outcome.combo_used)
            self.assertEqual(outcome.combo_used, self.combo)
            # Each contributor should have damage results (the combo rider at minimum).
            self.assertTrue(len(outcome.damage_results) > 0)

        # 5. Verify ComboLearning was written for each participant.
        for participant in self.participants:
            # Use values_list to bypass SharedMemoryModel identity map cache.
            learning_data = (
                ComboLearning.objects.filter(
                    combo=self.combo,
                    character_sheet=participant.character_sheet,
                )
                .values_list("learned_via", "use_count")
                .first()
            )
            self.assertIsNotNone(learning_data)
            self.assertEqual(learning_data[0], ComboLearningMethod.COMBAT)
            self.assertGreaterEqual(learning_data[1], 1)

        # 6. Verify discovery ceremony fired — achievement granted.
        for participant in self.participants:
            self.assertTrue(
                CharacterAchievement.objects.filter(
                    achievement=self.combo.discovery_achievement,
                    character_sheet=participant.character_sheet,
                ).exists()
            )

        # 7. Verify the opponent took damage (combo bonus_damage = 50, bypasses soak).
        self.opponent.refresh_from_db()
        self.assertLess(self.opponent.health, self.opponent.max_health)

    def test_combo_finisher_narration_uses_persona_name_not_sheet_for(self) -> None:
        """The joint finisher line names each contributor's persona, never
        str(CombatParticipant)'s "Sheet for {key}" (#4091 fix round 3)."""
        persona = self.participants[0].character_sheet.primary_persona
        persona.name = "The Journey Vanguard"
        persona.save(update_fields=["name"])
        for action in self.actions:
            upgrade_action_to_combo(action, self.combo)

        resolve_round(self.encounter, offense_check_fn=_landing_attack)

        from world.scenes.constants import InteractionMode
        from world.scenes.models import Interaction

        contents = " ".join(
            Interaction.objects.filter(
                scene=self.encounter.scene, mode=InteractionMode.OUTCOME
            ).values_list("content", flat=True)
        )
        self.assertIn("The Journey Vanguard", contents)
        self.assertNotIn("Sheet for", contents)

    def test_learned_combo_surfaces_in_picker(self) -> None:
        """After discovery, the combo shows as known_by_participant=True."""
        # First, resolve a round with the combo to trigger discovery.
        for action in self.actions:
            upgrade_action_to_combo(action, self.combo)
        resolve_round(self.encounter, offense_check_fn=_landing_attack)

        # Advance to round 2 — re-declare and detect.
        self.encounter.refresh_from_db()
        self.encounter.round_number = 2
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.save(update_fields=["round_number", "status"])

        # Re-declare actions for round 2.
        for participant, action in zip(self.participants, self.actions, strict=False):
            CombatRoundAction.objects.create(
                participant=participant,
                round_number=2,
                focused_category=ActionCategory.PHYSICAL,
                focused_action=action.focused_action,
                focused_opponent_target=self.opponent,
            )

        available = detect_available_combos(self.encounter, 2)
        self.assertEqual(len(available), 1)
        self.assertTrue(available[0].known_by_participant)  # now known

    def test_single_contributor_combo_still_works(self) -> None:
        """A single-PC combo still resolves (backward compatibility)."""
        # Only upgrade one PC's action.
        upgrade_action_to_combo(self.actions[0], self.combo)

        result = resolve_round(self.encounter, offense_check_fn=_landing_attack)

        pc_outcomes = [o for o in result.action_outcomes if o.entity_type == ENTITY_TYPE_PC]
        # The upgrader should have combo_used set.
        upgrader_outcomes = [o for o in pc_outcomes if o.combo_used is not None]
        self.assertEqual(len(upgrader_outcomes), 1)

        # ComboLearning should be written for the upgrader.
        self.assertTrue(
            ComboLearning.objects.filter(
                combo=self.combo,
                character_sheet=self.participants[0].character_sheet,
            ).exists()
        )

    def _resolve_combo_with_hidden_casters(self, *hidden: int) -> dict:
        """Resolve the combo with the casts of ``hidden`` contributors concealed.

        ``saw_first`` saw only the first contributor's caster, ``saw_all`` every hidden one and
        ``saw_none`` neither. Returns what each of them and each contributor was sent.
        """
        room = self.encounter.room
        contributors = [p.character_sheet.primary_persona for p in self.participants]
        watchers = {
            key: CharacterSheetFactory().primary_persona
            for key in ("saw_all", "saw_first", "saw_none")
        }
        people = {**watchers, "first": contributors[0], "second": contributors[1]}
        sent: dict[str, list[str]] = {key: [] for key in people}
        # Played before the fight, so the rows they are told pin their account.
        self.accounts = {
            key: grant_test_tenure(persona.character_sheet).player_data.account
            for key, persona in watchers.items()
        }
        telnet = SimpleNamespace(protocol_key="telnet")
        for key, persona in people.items():
            # The identity-map instance the delivery reads.
            character = ObjectDB.objects.get(pk=persona.character_sheet_id)
            character.location = room
            character.save()
            for patcher in (
                patch.object(character.sessions, "all", return_value=[telnet]),
                patch.object(
                    character,
                    "msg",
                    lambda *a, _key=key, **_kw: sent[_key].extend(str(arg) for arg in a),
                ),
            ):
                patcher.start()
                self.addCleanup(patcher.stop)

        def notice(*, caster, **_kwargs) -> CastAudience:
            index = next(
                (i for i, p in enumerate(self.participants) if p.character_sheet_id == caster.pk)
            )
            if index not in hidden:
                return CastAudience(concealed=False, full=[], vague=[], effect_only=[])
            saw = [contributors[index], watchers["saw_all"]]
            if index == 0:
                saw.append(watchers["saw_first"])
            missed = [w for w in watchers.values() if w not in saw]
            return CastAudience(concealed=True, full=saw, vague=[], effect_only=missed)

        for action in self.actions:
            upgrade_action_to_combo(action, self.combo)
        with patch(
            "world.magic.services.cast_observation.resolve_cast_audience",
            autospec=True,
            side_effect=notice,
        ):
            resolve_round(self.encounter, offense_check_fn=_landing_attack)

        self.watchers = watchers
        return {key: "\n".join(lines) for key, lines in sent.items()}

    def _feed(self, key: str) -> str:
        """What a refetch of the feed gives the watcher ``key``."""
        rows = Interaction.objects.visible_to(
            self.accounts[key], persona_ids=[self.watchers[key].pk]
        )
        return "\n".join(rows.values_list("content", flat=True))

    @tag("regression")
    def test_a_finisher_line_names_a_hidden_contributor_only_to_those_who_saw_them(self) -> None:
        """Regression for #5618.

        The finisher line names every contributor, so with a hidden one it reaches those who saw
        that caster and the contributors.
        """
        sent = self._resolve_combo_with_hidden_casters(0)

        finisher = f"unleash {self.combo.name}"
        hidden_name = self.participants[0].character_sheet.primary_persona.name
        for key in ("saw_all", "saw_first", "first", "second"):
            self.assertIn(finisher, sent[key], key)
        self.assertIn(finisher, self._feed("saw_all"))
        # They read the hidden cast's unattributed line, then nothing naming its caster.
        for text in (sent["saw_none"], self._feed("saw_none")):
            self.assertIn("is struck", text)
            self.assertNotIn(finisher, text)
            self.assertNotIn(hidden_name, text)

    @tag("regression")
    def test_a_finisher_with_two_hidden_contributors_needs_both_seen(self) -> None:
        """Regression for #5618. Seeing one hidden caster is not seeing the other."""
        sent = self._resolve_combo_with_hidden_casters(0, 1)

        finisher = f"unleash {self.combo.name}"
        for key in ("saw_all", "first", "second"):
            self.assertIn(finisher, sent[key], key)
        for key in ("saw_first", "saw_none"):
            self.assertIn("is struck", sent[key], key)
            self.assertNotIn(finisher, sent[key], key)
            self.assertNotIn(finisher, self._feed(key), key)

    def test_an_overt_finisher_line_reaches_the_room(self) -> None:
        sent = self._resolve_combo_with_hidden_casters()

        for key, text in sent.items():
            self.assertIn(f"unleash {self.combo.name}", text, key)

    def _break_the_wall(self, *hidden: int) -> tuple[str, str, list[str]]:
        """Break the boss's wall with the combo, the casts of ``hidden`` contributors concealed.

        Returns the wall-breaking line someone who saw no hidden cast was sent, what their feed
        then holds, and the contributors' names.
        """
        self.opponent.break_bar_threshold = 1
        self.opponent.break_bar_current = 1
        self.opponent.save(update_fields=["break_bar_threshold", "break_bar_current"])
        names = [p.character_sheet.primary_persona.name for p in self.participants]

        sent = self._resolve_combo_with_hidden_casters(*hidden)

        (line,) = [line for line in sent["saw_none"].split("\n") if "wall breaks" in line]
        return line, self._feed("saw_none"), names

    @tag("regression")
    def test_the_wall_breaking_line_leaves_out_a_hidden_contributor(self) -> None:
        """Regression for #5618.

        Everyone sees the wall break, so the room reads the line, without the hidden name.
        """
        line, feed, names = self._break_the_wall(0)

        expected = f"{self.opponent.name}'s wall breaks — {names[1]} broke through!"
        self.assertEqual(line, expected)
        self.assertIn(expected, feed)
        self.assertNotIn(names[0], line)

    @tag("regression")
    def test_the_wall_breaking_line_names_nobody_when_every_contributor_hid(self) -> None:
        """Regression for #5618. With only hidden contributors the line carries no name."""
        line, feed, names = self._break_the_wall(0, 1)

        self.assertEqual(line, f"{self.opponent.name}'s wall breaks!")
        self.assertIn(line, feed)
        for name in names:
            self.assertNotIn(name, line)

    @tag("regression")
    def test_the_wall_breaking_line_leaves_out_whose_effect_outlasts_a_hidden_cast(self) -> None:
        """Regression for #5618.

        A weakness picked in the round after a hidden cast lands with no cast beside it, so the
        round's own actions say nothing about whether the room saw who it came from.
        """
        self.opponent.break_bar_threshold = 1000
        self.opponent.break_bar_current = 1000
        self.opponent.save(update_fields=["break_bar_threshold", "break_bar_current"])
        self._resolve_combo_with_hidden_casters(0)
        self.assertNotIn("wall breaks", self._feed("saw_none"))
        hidden, opened = self.participants
        ConditionInstanceFactory(
            target=self.opponent.objectdb,
            condition=ConditionTemplateFactory(
                category=ConditionCategoryFactory(alters_behavior=True)
            ),
            source_character=hidden.character_sheet.character,
        )
        self.encounter.round_started_at = timezone.now() - timedelta(minutes=1)
        self.encounter.round_number += 1
        self.encounter.save(update_fields=["round_started_at", "round_number"])
        self.opponent.break_bar_current = 1
        self.opponent.save(update_fields=["break_bar_current"])

        assess_break_bar(self.encounter, [])

        self.assertIn(
            f"{self.opponent.name}'s wall breaks — "
            f"{opened.character_sheet.primary_persona.name} broke through!",
            self._feed("saw_none"),
        )

    def test_the_wall_breaking_line_names_every_open_contributor(self) -> None:
        line, _feed, names = self._break_the_wall()

        self.assertIn(" broke through!", line)
        for name in names:
            self.assertIn(name, line)
