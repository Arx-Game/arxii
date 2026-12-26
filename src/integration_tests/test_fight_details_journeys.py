"""Journey for the details a player opens on a fight's line (#5700).

Two fights go on at the same time in two rooms. In each, a caster burns an oiled enemy, and
the fire sets off the same condition on it. Once the rounds are over, Hobb opens the details of
his own cast. They name the enemy of his fight and nobody from the other one, and they still do
in the next round. A player who is not in the fight reads no effects at all.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.test_technique_effect_damage_journeys import _DamageField
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatEncounter, CombatOpponent, CombatRoundAction
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import (
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionDamageInteractionFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueAppliedConditionFactory,
)
from world.magic.models import Technique
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneParticipationFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals


@tag("regression")
class TheDetailsOfOneFightOfTwo(_DamageField):
    """Hobb burns a Bandit in the Yard while Ysmay burns a Cutpurse in the Cellar."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.lash = self.technique(self.ember, (1, self.fire))
        cellar = self.make_room("The Cellar")
        self.ysmay = self.make_player("Ysmay", room=cellar)
        self.maud = self.make_player("Maud", room=self.yard)
        sheet = self.ysmay.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterTechniqueFactory(character=sheet, technique=self.lash)
        self.elsewhere = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS, round_number=0, room=cellar
        )
        CombatParticipantFactory(
            encounter=self.elsewhere, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        self.cutpurse = CombatOpponentFactory(
            encounter=self.elsewhere, name="Cutpurse", health=200, max_health=200
        )
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save()

        self.oiled = ConditionTemplateFactory(name="Oiled")
        self.ablaze = ConditionTemplateFactory(name="Ablaze")
        ConditionDamageInteractionFactory(
            condition=self.oiled,
            damage_type=self.fire,
            removes_condition=True,
            applies_condition=self.ablaze,
        )
        for enemy in (self.bandit, self.cutpurse):
            apply_condition(enemy.objectdb, self.oiled)

    def burn(self, caster: ObjectDB, fight: CombatEncounter, enemy: CombatOpponent) -> int:
        return self.cast(self.lash, caster, fight, focused_opponent_target_id=enemy.pk)

    def cast(
        self, technique: Technique, caster: ObjectDB, fight: CombatEncounter, **target: int
    ) -> int:
        """The cast as the web client sends it, and the round played; the cast's line."""
        round_number = CombatEncounter.objects.get(pk=fight.pk).round_number
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            caster, ref, {"effort_level": EffortLevel.MEDIUM, **target}
        )
        self.assertTrue(declared.deferred, declared)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(fight)
        action = CombatRoundAction.objects.get(
            participant__encounter=fight, round_number=round_number
        )
        self.assertIsNotNone(action.interaction_id)
        return action.interaction_id

    def effects(self, reader: ObjectDB, line: int) -> list[str]:
        response = self.api(self.account_of(reader)).get(
            "/api/combat/action-outcome-details/", {"action_interaction_ids": str(line)}
        )
        self.assertEqual(response.status_code, 200, response.data)
        return [row["label"] for row in response.data[0]["effects"]]

    def test_the_details_name_only_this_fights_enemy(self) -> None:
        """Regression for #5700. Both enemies caught fire while Hobb's round was open."""
        begin_declaration_phase(self.encounter)
        begin_declaration_phase(self.elsewhere)
        elsewhere_line = self.burn(self.ysmay, self.elsewhere, self.cutpurse)
        line = self.burn(self.hobb, self.encounter, self.bandit)
        self.assertCountEqual(
            ConditionInstance.objects.filter(
                condition=self.ablaze, source_description="Triggered by Fire damage"
            ).values_list("target_id", flat=True),
            [self.bandit.objectdb_id, self.cutpurse.objectdb_id],
        )
        fight = CombatEncounter.objects.get(pk=self.encounter.pk)
        self.assertEqual(fight.status, RoundStatus.BETWEEN_ROUNDS)

        self.assertEqual(self.effects(self.hobb, line), ["Synergy: Ablaze on Bandit"])
        self.assertEqual(self.effects(self.ysmay, elsewhere_line), ["Synergy: Ablaze on Cutpurse"])
        for stranger in (self.ysmay, self.maud):
            self.assertEqual(self.effects(stranger, line), [])

    def test_the_details_stay_with_their_own_round(self) -> None:
        """Regression for #5700. The Bandit caught fire in round one and not in round two."""
        begin_declaration_phase(self.encounter)
        first = self.burn(self.hobb, self.encounter, self.bandit)
        begin_declaration_phase(self.encounter)
        self.assertEqual(self.effects(self.hobb, first), ["Synergy: Ablaze on Bandit"])

        second = self.burn(self.hobb, self.encounter, self.bandit)
        self.assertEqual(self.effects(self.hobb, first), ["Synergy: Ablaze on Bandit"])
        self.assertEqual(self.effects(self.hobb, second), [])

    def test_a_condition_the_blaze_takes_off_no_longer_reacts_to_the_blow(self) -> None:
        """Regression for #5854. The blow sets the oil ablaze and the blaze ends the chill,
        so the same blow finds no chill to turn to steam."""
        chilled = ConditionTemplateFactory(name="Chilled")
        steaming = ConditionTemplateFactory(name="Steaming")
        ConditionDamageInteractionFactory(
            condition=chilled, damage_type=self.fire, applies_condition=steaming
        )
        ConditionConditionInteractionFactory(
            condition=self.ablaze,
            other_condition=chilled,
            trigger=ConditionInteractionTrigger.ON_SELF_APPLIED,
            outcome=ConditionInteractionOutcome.REMOVE_OTHER,
        )
        apply_condition(self.bandit.objectdb, chilled)
        begin_declaration_phase(self.encounter)
        line = self.burn(self.hobb, self.encounter, self.bandit)

        self.assertEqual(self.effects(self.hobb, line), ["Synergy: Ablaze on Bandit"])
        carried = ConditionInstance.objects.filter(target_id=self.bandit.objectdb_id)
        self.assertEqual({row.condition for row in carried}, {self.ablaze})

    def test_a_foe_and_a_fallen_friend_are_named_by_the_faces_of_the_fight(self) -> None:
        """Regression for #5700. Bram is the foe behind one mask and Maud the friend behind
        another. Both take their masks off before Hobb reads the details."""
        bram = self.make_player("Bram", room=self.yard)
        self.telnet(bram, "persona mask the Fox")
        self.telnet(self.maud, "persona mask the Heron")
        fox = CombatOpponentFactory(
            encounter=self.encounter,
            name="the Fox",
            persona=bram.sheet_data.primary_persona,
            health=200,
            max_health=200,
        )
        apply_condition(bram, self.oiled)
        vitals = CharacterVitals.objects.create(
            character_sheet=self.maud.sheet_data, health=100, max_health=100, base_max_health=100
        )
        seat = CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.maud.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        begin_declaration_phase(self.encounter)
        at_the_foe = self.burn(self.hobb, self.encounter, fox)
        begin_declaration_phase(self.encounter)
        ward = self.technique(self.ember)
        TechniqueAppliedConditionFactory(
            technique=ward,
            condition=ConditionTemplateFactory(name="Shielded"),
            target_kind=ConditionTargetKind.ALLY,
        )
        at_the_friend = self.cast(ward, self.hobb, self.encounter, focused_ally_target_id=seat.pk)
        self.telnet(bram, "persona Bram")
        self.telnet(self.maud, "persona Maud")
        vitals.life_state = CharacterLifeState.DEAD
        vitals.save()

        self.assertEqual(self.effects(self.hobb, at_the_foe), ["Synergy: Ablaze on the Fox"])
        self.assertEqual(
            self.effects(self.hobb, at_the_friend),
            ["the Heron dead", "Applied Shielded to the Heron"],
        )

    def test_a_hidden_condition_is_named_to_its_bearer_the_gm_and_staff(self) -> None:
        """Regression for #5700. Hobb's ward lays a condition nobody else can see on Maud.

        Maud wore a mask when the ward reached her, so every line names the mask, also once
        she has taken it off.
        """
        bram, gwen, wren = (
            self.make_player(name, room=self.yard) for name in ("Bram", "Gwen", "Wren")
        )
        SceneParticipationFactory(
            scene=self.encounter.scene, account=self.account_of(gwen), is_gm=True
        )
        staff = self.account_of(wren)
        staff.is_staff = True
        staff.save()
        seats = {}
        for fighter in (self.maud, bram):
            sheet = fighter.sheet_data
            CharacterVitals.objects.create(
                character_sheet=sheet, health=100, max_health=100, base_max_health=100
            )
            seats[fighter.key] = CombatParticipantFactory(
                encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
            )
        ward = self.technique(self.ember)
        for condition in (
            ConditionTemplateFactory(name="Shielded"),
            ConditionTemplateFactory(name="Watched Over", is_visible_to_others=False),
        ):
            TechniqueAppliedConditionFactory(
                technique=ward, condition=condition, target_kind=ConditionTargetKind.ALLY
            )
        self.ablaze.is_visible_to_others = False
        self.ablaze.save()
        self.telnet(self.maud, "persona mask the Heron")

        begin_declaration_phase(self.encounter)
        # Fire from another source catches Bram and the Bandit while the round is open.
        for caught in (bram, self.bandit.objectdb):
            apply_condition(caught, self.ablaze, source_description="Triggered by Fire damage")
        line = self.cast(ward, self.hobb, self.encounter, focused_ally_target_id=seats["Maud"].pk)
        self.telnet(self.maud, "persona Maud")

        seen_by_all = ["Applied Shielded to the Heron"]
        wards = [*seen_by_all, "Applied Watched Over to the Heron"]
        # The line is about Maud and records no face for Bram, so he is not named.
        fires = ["Synergy: Ablaze", "Synergy: Ablaze on Bandit"]
        for reader, labels in (
            (self.hobb, seen_by_all),
            (bram, [*seen_by_all, "Synergy: Ablaze"]),
            (self.maud, wards),
            (gwen, [*wards, *fires]),
            (wren, [*wards, *fires]),
        ):
            with self.subTest(reader=reader.key):
                self.assertCountEqual(self.effects(reader, line), labels)
