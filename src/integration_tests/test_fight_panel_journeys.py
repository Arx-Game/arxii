"""Journeys for the fight panel's choices and refusals (#5838).

One open fight at "The Weir", with a GM and two players. Mira has a focused strike that
takes a Fury step (her Wrath is kindled) and a passive of another kind; Tomas stands beside
her. Mira's page sends a submit as two requests, the cast and then the passive, and the tests
send them the same way. The refusal tests ask the fight's web requests for something the
rules do not allow and read the sentence that comes back.

Hand-worked: the Seething step surrenders 6 control, so a round that resolves the cast with
it leaves 6 on Mira's engagement. The bandit starts at 50 health.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import tag
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.areas.services import get_room_profile
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.combat.constants import (
    ActionCategory,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    ParticipantStatus,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ComboDefinitionFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
)
from world.combat.services import resolve_round
from world.combat.services.encounter.config import get_strain_config
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import CompulsionResult
from world.conditions.factories import (
    CompulsionFactory,
    CompulsionResistBandFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    SoulfrayTemplateFactory,
)
from world.conditions.models import ConditionStage
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.items.factories import ItemInstanceFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    FuryConfigFactory,
    FuryDegreeShareFactory,
    FuryTierFactory,
    GiftFactory,
    KindledStrengthTierFactory,
    KindlingFactory,
    ResonanceFactory,
    SoulfrayConfigFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import Technique
from world.mechanics.constants import EngagementType
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.services import begin_engagement
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

SURRENDERED = 6
BANDIT_HEALTH = 50


class _AtTheWeir(JourneyCase):
    """The shared fight. Only primary keys are kept; every accessor reads by key."""

    mira_pk: int
    tomas_pk: int
    gm_pk: int
    encounter_pk: int
    bandit_pk: int
    mira_seat_pk: int
    tomas_seat_pk: int
    strike_pk: int
    passive_pk: int
    wrath_pk: int
    seething_pk: int
    stage_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        seed_damage_levels()
        room = cls.make_room("The Weir")
        mira = cls.make_player("Mira", room=room)
        tomas = cls.make_player("Tomas", room=room)
        gm = AccountFactory(username="weir_gm")
        scene = SceneFactory(location=get_room_profile(room))
        SceneParticipationFactory(scene=scene, account=gm, is_gm=True)

        cast_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=cast_check, trait=StatTraitFactory(), weight=1)
        strike = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Weirstrike", base_power=20),
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=cast_check),
        )
        passive = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Weirstill", base_power=None),
            damage_profile=False,
            action_category=ActionCategory.MENTAL,
            action_template=ActionTemplateFactory(check_type=cast_check),
        )
        TechniqueAppliedConditionFactory(technique=passive, target_kind="self")

        encounter = CombatEncounterFactory(
            scene=scene,
            room=room,
            status=RoundStatus.DECLARING,
            round_number=1,
            encounter_type=EncounterType.OPEN_ENCOUNTER,
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        bandit = CombatOpponentFactory(
            encounter=encounter,
            name="Bandit",
            tier=OpponentTier.MOOK,
            health=BANDIT_HEALTH,
            max_health=BANDIT_HEALTH,
            threat_pool=pool,
        )
        seats = []
        for player in (mira, tomas):
            sheet = player.sheet_data
            CharacterVitals.objects.create(
                character_sheet=sheet, health=50, max_health=50, base_max_health=50
            )
            CharacterAnimaFactory(character=sheet, current=50, maximum=50)
            seats.append(CombatParticipantFactory(encounter=encounter, character_sheet=sheet))

        sheet = mira.sheet_data
        for technique in (strike, passive):
            CharacterTechniqueFactory(character=sheet, technique=technique)
        wrath = ResonanceFactory(name="Wrath")
        CharacterResonanceFactory(character_sheet=sheet, resonance=wrath)
        FuryConfigFactory()
        KindledStrengthTierFactory(
            rank=3, name="Blazing", give_in_max_depth=2, give_in_bonus_percent=20
        )
        KindlingFactory(character_sheet=sheet, resonance=wrath, strength=3, encounter=encounter)
        config = get_strain_config()
        config.intensity_per_control_surrendered = Decimal("1.50")
        config.save()
        for name in CANONICAL_OUTCOME_LEVELS:
            FuryDegreeShareFactory(
                outcome_tier=ensure_canonical_check_outcome(name), intensity_percent=75
            )
        seething = FuryTierFactory(name="Seething", depth=1, control_surrendered=SURRENDERED)
        begin_engagement(mira, EngagementType.COMBAT, source=encounter)

        template = SoulfrayTemplateFactory()
        stage = ConditionStageFactory(
            condition=template, name="Fraying", stage_order=1, severity_threshold=1
        )
        SoulfrayConfigFactory(condition=template)

        cls.mira_pk, cls.tomas_pk, cls.gm_pk = mira.pk, tomas.pk, gm.pk
        cls.encounter_pk, cls.bandit_pk = encounter.pk, bandit.pk
        cls.mira_seat_pk, cls.tomas_seat_pk = seats[0].pk, seats[1].pk
        cls.strike_pk, cls.passive_pk = strike.pk, passive.pk
        cls.wrath_pk, cls.seething_pk, cls.stage_pk = wrath.pk, seething.pk, stage.pk
        flush_cache()

    # -- reading by key ---------------------------------------------------------

    def mira(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.mira_pk)

    def tomas(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.tomas_pk)

    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    def set_status(self, status: str) -> None:
        encounter = self.encounter()
        encounter.status = status
        encounter.save(update_fields=["status"])

    # -- the requests the page sends ---------------------------------------------

    def send(self, technique_pk: int, slot: str, **kwargs: object) -> None:
        """One of the page's submit requests."""
        mira = self.mira()
        response = self.api_as(mira).post(
            f"/api/actions/characters/{mira.pk}/dispatch/",
            {
                "ref": {"backend": "combat", "technique_id": technique_pk, "action_slot": slot},
                "kwargs": {"effort_level": EffortLevel.MEDIUM, **kwargs},
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

    def cast(self, *, fury: bool = False, confirm: bool = False) -> None:
        kwargs: dict[str, object] = {"focused_opponent_target_id": self.bandit_pk}
        if fury:
            kwargs.update(fury_commitment_id=self.seething_pk, fury_resonance_id=self.wrath_pk)
        if confirm:
            kwargs["confirm_soulfray_risk"] = True
        self.send(self.strike_pk, "focused", **kwargs)

    def passive(self) -> None:
        self.send(self.passive_pk, "passive-mental")

    def resolve(self) -> None:
        """Resolve the round with every roll a Success."""
        outcome = ensure_canonical_check_outcome("Success")
        rolled = make_check_result(outcome.success_level, outcome=outcome)
        with (
            patch("world.checks.services.perform_check", return_value=rolled),
            patch("world.combat.services.perform_check", return_value=rolled),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter())

    def surrendered(self) -> int:
        sheet = self.mira().sheet_data
        return CharacterEngagement.objects.get(character=sheet).fury_control_surrendered

    def bandit_health(self) -> int:
        return CombatOpponent.objects.get(pk=self.bandit_pk).health

    def declared(self) -> CombatRoundAction:
        return CombatRoundAction.objects.get(participant_id=self.mira_seat_pk, round_number=1)

    def fray(self) -> None:
        """Mira already carries Soulfray, so a cast asks her to accept the risk."""
        stage = ConditionStage.objects.get(pk=self.stage_pk)
        ConditionInstanceFactory(
            target=self.mira(),
            condition=stage.condition,
            current_stage=stage,
            severity=stage.severity_threshold,
            rounds_remaining=None,
        )


class AChoiceBesideAPassive(_AtTheWeir):
    @tag("regression")
    def test_the_fury_step_is_still_there_when_the_round_resolves(self) -> None:
        """Regression for #5838. The passive's request wiped the cast's Fury step."""
        self.cast(fury=True)
        self.passive()

        self.resolve()

        self.assertEqual(self.surrendered(), SURRENDERED)
        self.assertLess(self.bandit_health(), BANDIT_HEALTH)

    @tag("regression")
    def test_the_accepted_soulfray_risk_is_still_there_when_the_round_resolves(self) -> None:
        """Regression for #5838. The passive's request wiped the risk, and the cast stopped."""
        self.fray()
        self.cast(confirm=True)
        self.passive()

        self.resolve()

        self.assertLess(self.bandit_health(), BANDIT_HEALTH)

    def test_a_passive_sent_first_takes_nothing_from_the_cast_after_it(self) -> None:
        self.fray()
        self.passive()
        self.cast(fury=True, confirm=True)

        self.resolve()

        self.assertEqual(self.surrendered(), SURRENDERED)
        self.assertLess(self.bandit_health(), BANDIT_HEALTH)

    def test_a_new_cast_without_a_fury_step_takes_the_earlier_one_away(self) -> None:
        self.cast(fury=True, confirm=True)
        self.passive()
        self.cast()
        self.passive()

        action = self.declared()
        self.assertIsNone(action.fury_commitment)
        self.assertIsNone(action.fury_resonance)
        self.assertFalse(action.confirm_soulfray_risk)
        self.resolve()
        self.assertEqual(self.surrendered(), 0)


class ARefusalSaysWhy(_AtTheWeir):
    def post(self, character: ObjectDB, verb: str, data: dict | None = None):
        return self.api_as(character).post(
            f"/api/combat/{self.encounter_pk}/{verb}/", data or {}, format="json"
        )

    def gm(self):
        return self.api(AccountDB.objects.get(pk=self.gm_pk))

    def assertRefused(self, response, sentence: str) -> None:  # noqa: N802 - unittest style
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], sentence)

    @tag("regression")
    def test_a_player_the_gm_removed_is_told_so_on_join(self) -> None:
        """Regression for #5838. The answer read "Already in this encounter."."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        removed = self.gm().post(
            f"/api/combat/{self.encounter_pk}/remove_participant/",
            {"participant_id": self.tomas_seat_pk},
            format="json",
        )
        self.assertEqual(removed.status_code, 200, removed.content)

        self.assertRefused(self.post(self.tomas(), "join"), "A GM removed you from this fight.")
        web = self.web(self.tomas(), "combat_join", encounter_id=self.encounter_pk)
        self.assertEqual(web.detail.message, "A GM removed you from this fight.")

    @tag("regression")
    def test_a_compelled_player_who_cannot_break_away_is_told_so_on_leave(self) -> None:
        """Regression for #5838. The answer read that the encounter's status was wrong."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        compulsion = CompulsionFactory()
        failure = ensure_canonical_check_outcome("Failure")
        CompulsionResistBandFactory(
            compulsion=compulsion, outcome=failure, result=CompulsionResult.COMPULSION_ACTS
        )
        apply_condition(self.mira(), compulsion.condition, severity=3, duration_rounds=3)

        with force_check_outcome(failure):
            response = self.post(self.mira(), "leave")

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("You cannot break away.", response.json()["detail"])
        seat = CombatParticipant.objects.get(pk=self.mira_seat_pk)
        self.assertEqual(seat.status, ParticipantStatus.ACTIVE)

    @tag("regression")
    def test_a_refused_declaration_answers_with_its_own_sentence(self) -> None:
        """Regression for #5838. Each of these read "Failed to declare action." or nothing."""
        mine = self.mira_seat_pk
        refusals = [
            ("cover", {"ally_participant_id": mine}, "Cannot cover yourself."),
            ("interpose", {"ally_participant_id": mine}, "Cannot interpose yourself."),
            ("rally", {"ally_participant_id": mine}, "Cannot rally yourself."),
            (
                "parley",
                {"opponent_id": self.bandit_pk},
                "Cannot parley: the opponent's nerve is steady and you hold no standing with "
                "them. Break their resolve first, or build rapport.",
            ),
        ]
        for verb, data, sentence in refusals:
            with self.subTest(verb=verb):
                self.assertRefused(self.post(self.mira(), verb, data), sentence)

    @tag("regression")
    def test_a_request_outside_the_declaring_phase_says_so(self) -> None:
        """Regression for #5838. Flee gave a fixed line; ready and revert answered as done."""
        self.cast()
        self.set_status(RoundStatus.RESOLVING)
        for verb in ("flee", "ready", "revert_combo"):
            with self.subTest(verb=verb):
                self.assertRefused(
                    self.post(self.mira(), verb), "The round is being resolved right now."
                )

    @tag("regression")
    def test_a_combo_the_action_cannot_join_says_so(self) -> None:
        """Regression for #5838. The answer read "Cannot upgrade to the requested combo."."""
        self.cast()
        combo = ComboDefinitionFactory()

        self.assertRefused(
            self.post(self.mira(), "upgrade_combo", {"combo_id": combo.pk}),
            "Combo is not available for this declared action.",
        )

    @tag("regression")
    def test_an_item_she_does_not_hold_is_named_as_the_reason(self) -> None:
        """Regression for #5838. The answer read "Failed to declare action."."""
        item = ItemInstanceFactory().pk

        self.assertRefused(
            self.post(self.mira(), "use_item", {"item_instance_id": item}),
            "Cannot use item: you aren't holding it.",
        )

    @tag("regression")
    def test_a_defeated_foe_is_named_as_the_page_showed_it(self) -> None:
        """Regression for #5843. The answer read "Failed to declare action."."""
        bandit = CombatOpponent.objects.get(pk=self.bandit_pk)
        bandit.status = OpponentStatus.DEFEATED
        bandit.save(update_fields=["status"])

        self.assertRefused(
            self.post(
                self.mira(),
                "demoralize",
                {"opponent_id": self.bandit_pk, "labels": {"opponent_id": "Bandit"}},
            ),
            "'Bandit' not found.",
        )

    @tag("regression")
    def test_a_gm_step_out_of_turn_says_why(self) -> None:
        """Regression for #5838. The answer read that the status was wrong, not which."""
        self.assertRefused(
            self.gm().post(f"/api/combat/{self.encounter_pk}/begin_round/"),
            "The fight is taking declarations right now.",
        )
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        self.assertRefused(
            self.gm().post(f"/api/combat/{self.encounter_pk}/resolve_round/"),
            "The fight is between rounds.",
        )


class APageAMomentBehind(_AtTheWeir):
    """The page still shows Tomas, the Bandit and an open round after the server has moved on.

    The three requests are sent as the fight panel sends them: Cover, Rally and Parley, each
    with the number and the name the page showed.
    """

    def post(self, verb: str, data: dict):
        return self.api_as(self.mira()).post(
            f"/api/combat/{self.encounter_pk}/{verb}/", data, format="json"
        )

    def gm_removes(self) -> None:
        """The GM takes Tomas and the Bandit out while the round is open.

        A second foe stays, so the round stays open with no Bandit in it.
        """
        CombatOpponentFactory(encounter=self.encounter(), name="Lookout")
        gm = self.api(AccountDB.objects.get(pk=self.gm_pk))
        for verb, data in (
            ("remove_participant", {"participant_id": self.tomas_seat_pk}),
            ("remove_opponent", {"opponent_id": self.bandit_pk}),
        ):
            response = gm.post(f"/api/combat/{self.encounter_pk}/{verb}/", data, format="json")
            self.assertEqual(response.status_code, 200, response.content)

    def requests(self):
        """Each control's verb, registry key, request body and the name the page showed."""
        ally = {
            "ally_participant_id": self.tomas_seat_pk,
            "labels": {"ally_participant_id": "Tomas"},
        }
        foe = {"opponent_id": self.bandit_pk, "labels": {"opponent_id": "Bandit"}}
        return (
            ("cover", "combat_cover", ally, "Tomas"),
            ("rally", "rally", ally, "Tomas"),
            ("parley", "combat_parley", foe, "Bandit"),
        )

    def assert_both_routes_say(self, sentence_for) -> None:
        for verb, key, data, name in self.requests():
            with self.subTest(verb=verb):
                response = self.post(verb, data)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["detail"], sentence_for(name))
                web = self.web(self.mira(), key, **data)
                self.assertEqual(web.detail.message, sentence_for(name))

    @tag("regression")
    def test_somebody_who_left_is_named_as_the_page_showed_them(self) -> None:
        """Regression for #5843. Cover read "Failed to declare action."."""
        self.gm_removes()

        self.assert_both_routes_say(lambda name: f"'{name}' not found.")
        for line, typed in (
            ("combat cover Tomas", "Tomas"),
            ("combat rally Tomas", "Tomas"),
            ("combat parley Bandit", "Bandit"),
        ):
            with self.subTest(line=line):
                self.assertIn(f"'{typed}' not found.", self.telnet(self.mira(), line))

    @tag("regression")
    def test_a_closed_round_is_named_instead_of_the_target(self) -> None:
        """Regression for #5843. Each request read that its target was not found."""
        moments = (
            (RoundStatus.RESOLVING, "The round is being resolved right now."),
            (RoundStatus.BETWEEN_ROUNDS, "The fight is between rounds."),
            (RoundStatus.COMPLETED, "You are not in an active combat round."),
        )
        for status, sentence in moments:
            with self.subTest(status=status):
                self.set_status(status)
                self.assert_both_routes_say(lambda _name, said=sentence: said)
                for line in (
                    "combat cover Tomas",
                    "combat rally Tomas",
                    "combat parley Bandit",
                    "clash Bandit with Still Water",
                ):
                    with self.subTest(line=line):
                        self.assertIn(sentence, self.telnet(self.mira(), line))

    @tag("regression")
    def test_somebody_in_no_fight_is_told_they_are_in_no_round(self) -> None:
        """Regression for #5843. The line said that the typed name was not found."""
        sefa = self.make_player("Sefa", room=self.mira().location)

        for line in ("combat cover Tomas", "combat parley Bandit"):
            with self.subTest(line=line):
                self.assertIn("You are not in an active combat round.", self.telnet(sefa, line))

    @tag("regression")
    def test_a_mistyped_taunt_outside_a_fight_names_the_name(self) -> None:
        """Regression for #5843. The line said that she was in no combat round."""
        self.set_status(RoundStatus.COMPLETED)

        self.assertIn("'Tomsa' not found.", self.telnet(self.mira(), "taunt Tomsa"))
        taunted = self.telnet(self.mira(), "taunt Tomas")
        self.assertNotIn("active combat round", taunted)
        self.assertNotIn("not found", taunted)

    def test_a_request_without_a_name_reads_the_number_it_sent(self) -> None:
        self.gm_removes()

        response = self.post("cover", {"ally_participant_id": self.tomas_seat_pk})

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], f"'{self.tomas_seat_pk}' not found.")

    def test_a_rally_and_a_cast_outside_a_fight_still_work(self) -> None:
        self.set_status(RoundStatus.COMPLETED)
        technique = Technique.objects.get(pk=self.passive_pk)
        technique.name = "Still Water"
        technique.save(update_fields=["name"])

        rallied = self.telnet(self.mira(), "rally Tomas")
        cast = self.telnet(self.mira(), "cast Still Water")

        for told in (rallied, cast):
            self.assertNotIn("active combat round", told)
            self.assertNotIn("not found", told)
