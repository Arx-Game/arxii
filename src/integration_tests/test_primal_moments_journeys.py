"""Journeys for the clear moments that kindle a Primal resonance by themselves (#5618).

Nothing is declared and no fatigue is paid: a character finds something out in play, and the
kindled resonances panel says so, with the reason. Each test reads the panel of a character who
should be kindled and of one who should not, as their own players.

Isolde (who finds things), Ansel, Brida and Corvin stand in The Lantern in one live scene.
Ansel and Brida have Medita in their aura; Isolde and Corvin do not, and a test that needs
Isolde kindled gives her Medita first. Medita has one row for each of the eight kinds of
revelation, at the starting strengths of the design (1 for a foe sized up, 2 for the others),
reached as "Faint" and "Strong". The rows have no words of their own, so the panel names the
feeling: "Your Medita is kindled by an insight", whichever find it was.

The spectacle journeys add Vola, with one row for each of the six kinds of spectacle (1 for
someone sent flying, 2 for the others; a critical success counts at 10 percent or less).

The striving journeys add Civitas (a roll about a goal at 1, a goal completed at 2), Arderi
(success at something liked, 1) and Firma (another try and digging deep, 1 each), which Isolde
and Ansel have in their aura. Isolde has a goal, a like and a gift worked in Civitas. Here the
strength does come from her own roll.

A find's strength comes from its row and never from the roll, and whoever was told of a find
who has the resonance is kindled alike. The situation is built once; each test changes one
piece of it, and the classes hold only primary keys.
"""

from __future__ import annotations

from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from actions.constants import (
    ActionBackend,
    ActionCategory as SocialActionCategory,
    ActionTargetType,
)
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from commands import pending_actions
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_cast_resonance_journeys import _soulfray_warning_up
from world.action_points.models import ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_creation.factories import RealmFactory
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeTraitFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.checks.types import ResolutionContext
from world.clues.constants import ClueResolution
from world.clues.factories import ClueFactory, ClueTriggerFactory, RoomClueFactory
from world.clues.models import CharacterClue
from world.codex.factories import CodexEntryFactory
from world.combat.constants import ActionCategory, OpponentTier, ParticipantStatus, SurgeTriggerKind
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    EscalationCurveFactory,
    SurgeDegreeBandFactory,
    SurgeTuningFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatRoundAction,
    PendingSelection,
    SpectacleConfig,
)
from world.combat.sent_flying_content import ensure_sent_flying_content
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition, can_perceive
from world.consent.factories import SocialConsentCategoryFactory
from world.covenants.constants import InsightTargetKind
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantRoleFactory,
    InsightTableEntryFactory,
    WeaknessPoolEntryFactory,
)
from world.covenants.perks.constants import Situation
from world.fatigue.constants import EffortLevel
from world.goals.factories import CharacterGoalFactory
from world.magic.audere import PendingAudereOffer
from world.magic.constants import TechniqueFunction
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    MishapPoolTierFactory,
    RallyKindlingStrengthFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Kindling, Resonance
from world.magic.models.techniques import ConditionTargetKind
from world.magic.seeds_cast import ensure_technique_cast_content
from world.magic.services.cast_observation import CastAudience
from world.magic.tests.audere_test_helpers import build_audere_gate_fixture
from world.mechanics.constants import EngagementType
from world.mechanics.effect_handlers import apply_effect
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import PropertyFactory
from world.mechanics.services import begin_engagement
from world.narrative.line_cooldowns import FAILED_TRY
from world.npc_services.factories import FunctionaryFactory
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import TaggedCheck
from world.room_features.factories import TrapFactory
from world.room_features.models import Trap
from world.scenes.constants import RoundStatus, ScenePrivacyMode
from world.scenes.factories import (
    SceneFactory,
    SceneGMParticipationFactory,
)
from world.scenes.models import Interaction, Persona, Scene
from world.scenes.tests.cast_test_helpers import (
    grant_technique,
    make_benign_castable_technique,
)
from world.secrets.constants import SecretLevel
from world.secrets.factories import SecretFactory
from world.secrets.models import SecretGossip, SecretKnowledge
from world.seeds.investigation_checks import seed_investigation_check_content
from world.seeds.social_checks import seed_social_check_content
from world.skills.factories import CharacterSpecializationValueFactory
from world.skills.models import Specialization
from world.societies.constants import RenownRisk
from world.societies.factories import SocietyFactory
from world.societies.models import LegendContribution
from world.standoffs.factories import CreatureDriveFactory
from world.standoffs.models import StandoffConfig
from world.standoffs.services.state import open_standoff
from world.stories.factories import BeatFactory
from world.stories.models import StakeContractActivation
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome, ResultChart, ResultChartOutcome
from world.vitals.models import CharacterVitals
from world.worship.factories import WorshippedBeingFactory

KINDLED = "/api/magic/kindled-resonances/"
TRIUMPH = "<moment triumph>"

#: The design's starting strength of each kind of revelation.
REVELATIONS = {
    Situation.WEAKNESS_FOUND: 2,
    Situation.INSIGHT_IN_FIGHT: 2,
    Situation.FOE_SIZED_UP: 1,
    Situation.GROUP_READ: 2,
    Situation.HIDDEN_CONDITION_FOUND: 2,
    Situation.MASKED_FACE_NAMED: 2,
    Situation.CLUE_FOUND: 2,
    Situation.SECRET_LEARNED: 2,
}

WEAKNESS_FOUND = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
INSIGHT_CAME = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
FOE_SIZED_UP = {"Medita": ("Faint", ["Your Medita is kindled by an insight"])}
GROUP_READ = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
CONDITION_FOUND = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
FACE_NAMED = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
CLUE_FOUND = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
SECRET_LEARNED = {"Medita": ("Strong", ["Your Medita is kindled by an insight"])}
LONG_ODDS = {"Audax": ("Faint", ["Your Audax is kindled by daring"])}


class PrimalMomentsScenario(JourneyCase):
    """The Lantern, its scene, four players, and Medita with a row for each revelation."""

    room_pk: int
    scene_pk: int
    medita_pk: int
    finder_pk: int
    watcher_pk: int
    second_pk: int
    guest_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        seed_damage_levels()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
            KindledStrengthTierFactory(rank=rank, name=name)
        # The table would make a great roll "Blazing"; a find never reads it.
        RallyKindlingStrengthFactory(
            outcome_tier=CheckOutcomeFactory(name=TRIUMPH, success_level=3), strength=3
        )
        medita = ResonanceFactory(name="Medita", affinity=primal)
        for situation, strength in REVELATIONS.items():
            KindlingSituationFactory(resonance=medita, situation=situation, strength=strength)

        room = cls.make_room("The Lantern")
        RoomProfileFactory(objectdb=room)
        scene = SceneFactory(room=room, name="Supper at the Lantern")
        finder = cls.make_player("Isolde", room=room)
        watcher = cls.make_player("Ansel", room=room)
        second = cls.make_player("Brida", room=room)
        guest = cls.make_player("Corvin", room=room)
        for holder in (watcher, second):
            CharacterResonanceFactory(character_sheet=holder.sheet_data, resonance=medita)

        cls.room_pk = room.pk
        cls.scene_pk = scene.pk
        cls.medita_pk = medita.pk
        cls.finder_pk = finder.pk
        cls.watcher_pk = watcher.pk
        cls.second_pk = second.pk
        cls.guest_pk = guest.pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        # The scene's anti-spam memory is process-wide and keyed by sheet pk.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)

    # -- the scenario, fetched by key ----------------------------------------

    @property
    def room(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.room_pk)

    @property
    def finder(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.finder_pk)

    @property
    def watcher(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.watcher_pk)

    @property
    def second(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.second_pk)

    @property
    def guest(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.guest_pk)

    def give_medita(self, character: ObjectDB) -> None:
        CharacterResonanceFactory(
            character_sheet=character.sheet_data,
            resonance=Resonance.objects.get(pk=self.medita_pk),
        )

    def success(self) -> CheckOutcome:
        return CheckOutcome.objects.get(name="Success")

    # -- the seams -----------------------------------------------------------

    def told(self, character: ObjectDB, line: str) -> str:
        """A typed line, with the lines the game sends once it commits sent too."""
        with self.captureOnCommitCallbacks(execute=True):
            return strip_ansi(self.telnet(character, line))

    def kindled(self, character: ObjectDB) -> dict[str, tuple[str, list[str]]]:
        """The kindled panel as ``character``'s own player reads it: each kindled resonance
        with its strength word and reasons."""
        response = self.api(self.account_of(character)).get(
            KINDLED, {"character_sheet": character.sheet_data.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return {
            row["name"]: (row["strength_name"], row["reasons"])
            for row in response.json()["results"]
            if row["kindled"]
        }

    def assertNobodyKindled(self) -> None:  # noqa: N802 - unittest style
        for character in (self.finder, self.watcher, self.second, self.guest):
            self.assertEqual(self.kindled(character), {}, character.key)

    def assertNotReadBy(self, onlooker: ObjectDB, *names: str) -> None:  # noqa: N802
        """No line sent to ``onlooker``, on the web or on telnet, holds one of ``names``."""
        for name in names:
            self.assertNotShownRow(onlooker, name)
            self.assertNotIn(name, self.said(onlooker))

    # -- a fight ---------------------------------------------------------------

    def fight(self, **fields: object) -> CombatEncounter:
        """A fight in the Lantern's own scene, its first round declaring unless ``fields``
        says otherwise."""
        fields.setdefault("status", RoundStatus.DECLARING)
        fields.setdefault("round_number", 1)
        return CombatEncounterFactory(
            room=self.room, scene=Scene.objects.get(pk=self.scene_pk), **fields
        )

    def cast_a_reading(self, *, outcome_name: str = "Success", **role_flags: bool) -> None:
        """Isolde, under a vow with ``role_flags``, casts a reading technique at a boss and
        the round resolves."""
        sheet = self.finder.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant_role=CovenantRoleFactory(**role_flags),
            engaged=True,
        )
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        technique = TechniqueFactory(
            name="Long Look",
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueDamageProfileFactory(
            technique=technique,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.PERCEPTION)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        encounter = self.fight()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        template = CreatureTemplateFactory(tier=OpponentTier.BOSS)
        WeaknessPoolEntryFactory(creature_template=template)
        boss = CombatOpponentFactory(
            encounter=encounter,
            name="Wyrm",
            tier=OpponentTier.BOSS,
            creature_template=template,
            health=200,
            max_health=200,
        )
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.finder,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": boss.pk},
        )
        self.assertTrue(declared.deferred, declared)
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name=outcome_name)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(encounter)


class RevelationKindles(PrimalMomentsScenario):
    """Each kind of find, and who it reaches."""

    def test_a_weakness_found_kindles_everyone_in_the_room_alike(self) -> None:
        self.watch(self.watcher)

        self.cast_a_reading(outcome_name=TRIUMPH, reveals_weakness=True)

        self.assertEqual(PendingSelection.objects.count(), 1)
        self.assertShownRow(self.watcher, "finding cracks")
        # The great roll changes nothing: the strength is the row's.
        self.assertEqual(self.kindled(self.watcher), WEAKNESS_FOUND)
        self.assertEqual(self.kindled(self.second), WEAKNESS_FOUND)
        # Isolde has no Medita: her find is not wasted and she takes nothing from it.
        self.assertEqual(self.kindled(self.finder), {})
        self.assertEqual(self.kindled(self.guest), {})

    def test_what_an_unseen_cast_finds_kindles_only_those_who_saw_the_caster(self) -> None:
        InsightTableEntryFactory(
            target_kind=InsightTargetKind.SELF, prose="{caster} shares a vision with {target}!"
        )
        self.watch(self.watcher, self.second)
        # The double stands in for the dice: who noticed the cast.
        audience = CastAudience(
            concealed=True,
            full=[
                self.finder.sheet_data.primary_persona,
                self.watcher.sheet_data.primary_persona,
            ],
            vague=[self.second.sheet_data.primary_persona],
            effect_only=[],
        )

        with patch(
            "world.magic.services.cast_observation.resolve_cast_audience",
            autospec=True,
            return_value=audience,
        ):
            self.cast_a_reading(reveals_weakness=True, grants_insight=True)

        self.assertShownRow(self.watcher, "finding cracks")
        self.assertShownRow(self.watcher, "shares a vision with")
        self.assertShownRow(self.second, "you cannot tell by whom")
        self.assertNotReadBy(self.second, "Isolde")
        self.assertEqual(self.kindled(self.watcher), WEAKNESS_FOUND)
        self.assertEqual(self.kindled(self.second), {})

    def test_an_insight_in_a_fight_kindles_everyone_in_the_room_alike(self) -> None:
        InsightTableEntryFactory(
            target_kind=InsightTargetKind.SELF, prose="{caster} shares a vision with {target}!"
        )
        self.watch(self.second)

        self.cast_a_reading(grants_insight=True)

        self.assertShownRow(self.second, "shares a vision with")
        self.assertEqual(self.kindled(self.watcher), INSIGHT_CAME)
        self.assertEqual(self.kindled(self.second), INSIGHT_CAME)
        self.assertEqual(self.kindled(self.finder), {})

    def swear_to_assessing(self) -> None:
        CharacterCovenantRoleFactory(
            character_sheet=self.finder.sheet_data,
            covenant_role=CovenantRoleFactory(enhances_assessment=True),
            engaged=True,
        )

    def face_two_foes(self) -> None:
        encounter = self.fight()
        CombatParticipantFactory(
            encounter=encounter,
            character_sheet=self.finder.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        CombatOpponentFactory(encounter=encounter, name="Captain")
        CombatOpponentFactory(encounter=encounter, name="Sergeant")

    def size_up(self, foe: str) -> None:
        with force_every_check_outcome(self.success()):
            self.assertIn(f"The {foe} is", self.told(self.finder, f"consider {foe}"))

    def test_a_vow_that_sizes_up_a_foe_kindles_its_reader_alone(self) -> None:
        self.give_medita(self.finder)
        self.swear_to_assessing()
        self.face_two_foes()

        self.size_up("Captain")

        self.assertEqual(self.kindled(self.finder), FOE_SIZED_UP)
        self.assertEqual(self.kindled(self.watcher), {})

    def test_an_ordinary_look_and_a_second_look_size_nothing_up(self) -> None:
        self.give_medita(self.finder)
        self.face_two_foes()

        self.size_up("Captain")
        self.assertEqual(self.kindled(self.finder), {})

        # With the vow, the reading already made is told again and is not made anew.
        self.swear_to_assessing()
        self.size_up("Captain")
        self.assertEqual(self.kindled(self.finder), {})

        # A foe read for the first time is.
        self.size_up("Sergeant")
        self.assertEqual(self.kindled(self.finder), FOE_SIZED_UP)
        self.assertEqual(self.kindled(self.watcher), {})

    def parley(self) -> None:
        """Isolde and Ansel face the Roadside Toughs; Brida looks on from outside the party."""
        config = StandoffConfig.load()
        config.read_check_type = CheckTypeFactory()
        config.terms_check_type = CheckTypeFactory()
        config.save()
        toughs = CreatureTemplateFactory(name="Roadside Toughs")
        CreatureDriveFactory(creature_template=toughs, property=PropertyFactory(name="Greedy"))
        # A standoff is before the first round.
        encounter = self.fight(status=RoundStatus.BETWEEN_ROUNDS, round_number=0)
        for member in (self.finder, self.watcher):
            CombatParticipantFactory(encounter=encounter, character_sheet=member.sheet_data)
        CombatOpponentFactory(encounter=encounter, creature_template=toughs, name="a tough")
        open_standoff(encounter)

    def test_a_group_read_kindles_the_party_and_no_bystander(self) -> None:
        self.parley()

        with force_check_outcome(self.success()):
            told = self.told(self.finder, "standoff read Roadside Toughs")

        self.assertIn("You study them", told)
        self.assertEqual(self.kindled(self.watcher), GROUP_READ)
        self.assertEqual(self.kindled(self.second), {})
        self.assertEqual(self.kindled(self.finder), {})

    def test_a_read_that_learns_nothing_kindles_nobody(self) -> None:
        self.parley()

        with force_check_outcome(CheckOutcomeFactory(name="<read miss>", success_level=-1)):
            told = self.told(self.finder, "standoff read Roadside Toughs")

        self.assertIn("You learn nothing.", told)
        self.assertNobodyKindled()

    # -- studying a person -------------------------------------------------------

    def test_a_hidden_condition_studied_out_kindles_the_one_who_found_it(self) -> None:
        self.give_medita(self.finder)
        hold = ConditionTemplateFactory(
            name="<hold>",
            category=ConditionCategoryFactory(name="<holds>", alters_behavior=True),
            is_visible_to_others=False,
            default_duration_type=DurationType.PERMANENT,
            default_duration_value=0,
            sight_text="{name} is not wholly their own.",
        )
        apply_condition(self.guest, hold)

        with force_every_check_outcome(self.success()):
            self.assertIn("1. ", self.told(self.finder, "study Corvin"))
            answer = self.told(self.finder, "study Corvin for 1")

        self.assertIn("Corvin is not wholly their own.", answer)
        self.assertEqual(self.kindled(self.finder), CONDITION_FOUND)
        self.assertEqual(self.kindled(self.watcher), {})

        # Only the first study of it kindles: with that kindling gone, another read of the
        # same condition brings nothing back.
        for kindling in Kindling.objects.all():
            kindling.delete()
        again = self.told(self.finder, "study Corvin for 1")

        self.assertIn("Corvin is not wholly their own.", again)
        self.assertEqual(self.kindled(self.finder), {})

    def name_the_mask(self, viewer: ObjectDB, success_level: int, **guess: str) -> tuple[bool, str]:
        """``viewer`` studies the mask for who is under it, from the web persona menu."""
        outcome = CheckOutcomeFactory(name=f"<naming {success_level}>", success_level=success_level)
        mask = Persona.objects.get(name="Grey Fox")
        with force_every_check_outcome(outcome), self.captureOnCommitCallbacks(execute=True):
            result = self.web(
                viewer, "study", target_persona_id=mask.pk, purpose="identity", **guess
            )
        return result.detail.success, result.detail.message

    def test_a_wrong_name_and_a_right_one_kindle_alike(self) -> None:
        FunctionaryFactory(room=self.room.room_profile)
        self.told(self.guest, "persona mask Grey Fox")

        right_flag, right = self.name_the_mask(self.watcher, 5)
        wrong_flag, wrong = self.name_the_mask(self.second, -3)

        self.assertEqual(right, "That is Corvin.")
        self.assertRegex(wrong, r"^That is .+\.$")
        self.assertNotIn("Corvin", wrong)
        self.assertEqual((right_flag, wrong_flag), (True, True))
        self.assertEqual(self.kindled(self.watcher), FACE_NAMED)
        self.assertEqual(self.kindled(self.second), FACE_NAMED)
        self.assertEqual(self.kindled(self.finder), {})

        # Neither name kindles again: she knows the one, and the other is not given twice.
        for kindling in Kindling.objects.all():
            kindling.delete()
        self.assertEqual(self.name_the_mask(self.watcher, 5)[1], "You already know this face.")
        self.assertEqual(
            self.name_the_mask(self.second, -3)[1], "You can't place who is underneath."
        )
        self.assertNobodyKindled()

    def test_a_name_worked_out_on_a_later_study_kindles(self) -> None:
        self.told(self.guest, "persona mask Grey Fox")
        _flag, unsure = self.name_the_mask(self.watcher, -1)
        self.assertEqual(unsure, "You can't place who is underneath.")
        self.assertNobodyKindled()

        _flag, named = self.name_the_mask(self.watcher, -1, guess="Corvin")

        self.assertEqual(named, "That is Corvin.")
        self.assertEqual(self.kindled(self.watcher), FACE_NAMED)
        self.assertEqual(self.kindled(self.second), {})

    def test_a_mask_that_gives_no_name_kindles_nobody(self) -> None:
        self.told(self.guest, "persona mask Grey Fox")

        _flag, answer = self.name_the_mask(self.watcher, -1)

        self.assertNotIn("That is ", answer)
        self.assertNobodyKindled()

    # -- clues, rumors and the codex ---------------------------------------------

    def ready_to_search(self) -> None:
        seed_investigation_check_content()
        pool = ActionPointPool.get_or_create_for_character(self.finder)
        pool.current = 200
        pool.save()

    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_a_clue_found_by_search_kindles_the_searcher_alone(self) -> None:
        self.give_medita(self.finder)
        self.ready_to_search()
        RoomClueFactory(
            room_profile=self.room.room_profile,
            clue=ClueFactory(resolution_mode=ClueResolution.RESEARCH),
            detect_difficulty_level=1,
        )

        told = self.search_at_long_odds(success_level=1)

        self.assertIn("You uncover something:", told)
        # Once she finds it the roll is no secret, so its long odds count too.
        self.assertEqual(self.kindled(self.finder), {**CLUE_FOUND, **LONG_ODDS})
        self.assertEqual(self.kindled(self.watcher), {})

    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_someone_hidden_spotted_by_search_is_no_revelation(self) -> None:
        self.give_medita(self.finder)
        self.ready_to_search()
        self.hide_corvin()

        self.search_at_long_odds(success_level=1)

        self.assertTrue(can_perceive(self.finder, self.guest))
        # Her Medita is not reached; the long odds of the roll that spotted him are.
        self.assertEqual(self.kindled(self.finder), LONG_ODDS)
        self.assertEqual(self.kindled(self.watcher), {})

    def search_at_long_odds(self, *, success_level: int) -> str:
        """Isolde, whose Audax is kindled by any roll at long odds she sees made, searches."""
        audax = ResonanceFactory(name="Audax")
        KindlingSituationFactory(
            resonance=audax,
            situation=Situation.ROLL_AT_LONG_ODDS,
            strength=1,
            threshold_percent=100,
        )
        CharacterResonanceFactory(character_sheet=self.finder.sheet_data, resonance=audax)
        outcome = CheckOutcomeFactory(name=f"<search {success_level}>", success_level=success_level)
        with force_every_check_outcome(outcome) as capture:
            told = self.told(self.finder, "search")
        self.assertTrue(capture.calls, "nothing was rolled")
        return told

    def hide_corvin(self) -> None:
        CheckTypeFactory(name="Stealth")
        ConditionTemplateFactory(
            name="Concealed",
            category=ConditionCategoryFactory(name="Concealed", conceals_from_perception=True),
        )
        with force_check_outcome(self.success()):
            self.told(self.guest, "sneak")
        self.assertFalse(can_perceive(self.finder, self.guest))

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_a_search_that_misses_a_clue_shows_no_sign_of_a_roll(self) -> None:
        """Regression for #5618. A failed roll to find a clue kindled the searcher at long
        odds, and nothing is rolled in a room that hides nothing."""
        self.ready_to_search()
        RoomClueFactory(
            room_profile=self.room.room_profile,
            clue=ClueFactory(resolution_mode=ClueResolution.RESEARCH),
            detect_difficulty_level=1,
        )

        told = self.search_at_long_odds(success_level=-1)

        self.assertIn("turn up nothing", told)
        self.assertEqual(self.kindled(self.finder), {})

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_a_search_that_misses_a_trap_shows_no_sign_of_a_roll(self) -> None:
        """Regression for #5618. A failed roll to spot a trap kindled the searcher at long
        odds, and nothing is rolled in a room that hides nothing."""
        self.ready_to_search()
        TrapFactory(room_profile=self.room.room_profile)

        told = self.search_at_long_odds(success_level=-1)

        self.assertIn("turn up nothing", told)
        self.assertEqual(self.kindled(self.finder), {})

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_a_search_that_misses_someone_hidden_shows_no_sign_of_a_roll(self) -> None:
        """Regression for #5618. A failed roll to spot someone hidden kindled the searcher at
        long odds, and nothing is rolled in a room where nobody hides."""
        self.ready_to_search()
        self.hide_corvin()

        told = self.search_at_long_odds(success_level=-1)

        self.assertIn("turn up nothing", told)
        self.assertEqual(self.kindled(self.finder), {})

    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
    def test_a_search_that_finds_something_counts_as_the_roll_it_was(self) -> None:
        """Once she finds what was hidden the roll is no secret: its long odds kindle her, it
        counts toward Legend where something is at stake, and its once-only help is used up."""
        self.ready_to_search()
        beat = BeatFactory()
        scene = Scene.objects.get(pk=self.scene_pk)
        scene.running_beat = beat
        scene.save()
        StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=1,
            declared_risk=RenownRisk.EXTREME,
            effective_risk=RenownRisk.EXTREME,
            is_ready=True,
        )
        TrapFactory(room_profile=self.room.room_profile)
        steadied = ConditionInstanceFactory(
            target=self.finder,
            condition=ConditionTemplateFactory(default_duration_type=DurationType.UNTIL_USED),
        )
        ConditionCheckModifierFactory(
            condition=steadied.condition,
            check_type=Trap.objects.get().detect_check_type,
            modifier_value=3,
        )

        told = self.search_at_long_odds(success_level=1)

        self.assertIn("You spot a trap:", told)
        self.assertFalse(ConditionInstance.objects.filter(pk=steadied.pk).exists())
        self.assertEqual(
            LegendContribution.objects.get().character_sheet_id, self.finder.sheet_data.pk
        )
        self.assertEqual(self.kindled(self.finder), LONG_ODDS)

    def test_clues_that_surface_on_walking_in_kindle_the_one_who_walked_in(self) -> None:
        self.give_medita(self.finder)
        for _ in range(2):
            ClueTriggerFactory(
                room_profile=self.room.room_profile,
                clue=ClueFactory(resolution_mode=ClueResolution.RESEARCH),
            )
        away = self.make_room("The Yard")

        with self.captureOnCommitCallbacks(execute=True):
            self.finder.move_to(away, quiet=True)
            self.finder.move_to(self.room, quiet=True)

        self.assertEqual(
            CharacterClue.objects.filter(roster_entry=self.finder.sheet_data.roster_entry).count(),
            2,
        )
        self.assertEqual(self.kindled(self.finder), CLUE_FOUND)
        self.assertEqual(self.kindled(self.watcher), {})

    @override_settings(SEED_SAMPLE_CONTENT=True)  # the Gossip check's content gates on it
    def test_a_rumor_overheard_kindles_the_seeker_alone(self) -> None:
        self.give_medita(self.finder)
        seed_social_check_content()
        realm = RealmFactory()
        SocietyFactory(realm=realm)
        ward = AreaFactory(name="Low Ward", level=AreaLevel.WARD, realm=realm)
        profile = self.room.room_profile
        profile.area = AreaFactory(
            name="Lantern Street", level=AreaLevel.NEIGHBORHOOD, parent=ward, realm=realm
        )
        profile.is_social_hub = True
        profile.save()
        CharacterSpecializationValueFactory(
            character=self.finder.sheet_data,
            specialization=Specialization.objects.get(
                name="Gossip", parent_skill__name="Persuasion"
            ),
            value=10,
        )
        secret = SecretFactory(
            subject_sheet=self.guest.sheet_data, level=SecretLevel.UNCOMMON_KNOWLEDGE
        )
        SecretGossip.objects.create(secret=secret, area=ward, heat=3)

        with force_check_outcome(self.success()):
            told = self.told(self.finder, "gossip seek")

        self.assertIn("You overhear a rumor", told)
        self.assertEqual(self.kindled(self.finder), SECRET_LEARNED)
        self.assertEqual(self.kindled(self.watcher), {})

    def grant(self, character: ObjectDB, effect_type: str, **fields: object) -> None:
        """A consequence lands on ``character``, as a resolved act applies it."""
        effect = ConsequenceEffectFactory(effect_type=effect_type, **fields)
        with self.captureOnCommitCallbacks(execute=True):
            applied = apply_effect(effect, ResolutionContext(character=character))
        self.assertTrue(applied.applied, applied.skip_reason)

    def test_a_codex_entry_made_known_kindles_its_learner_alone(self) -> None:
        self.grant(
            self.watcher,
            EffectType.GRANT_CODEX,
            codex_entry=CodexEntryFactory(),
            grants_known=True,
        )

        self.assertEqual(self.kindled(self.watcher), SECRET_LEARNED)
        self.assertEqual(self.kindled(self.second), {})

    def test_a_secret_or_a_lead_stored_without_telling_kindles_nobody(self) -> None:
        secret = SecretFactory(subject_sheet=self.guest.sheet_data)

        self.grant(self.watcher, EffectType.GRANT_SECRET, secret=secret)
        self.grant(
            self.watcher,
            EffectType.GRANT_CODEX,
            codex_entry=CodexEntryFactory(),
            grants_known=False,
        )

        self.assertTrue(
            SecretKnowledge.objects.filter(
                roster_entry=self.watcher.sheet_data.roster_entry, secret=secret
            ).exists()
        )
        self.assertNobodyKindled()


#: The design's starting strength of each kind of spectacle.
SPECTACLES = {
    Situation.GREAT_DISPLAY: 2,
    Situation.EXTREME_BOTCH: 2,
    Situation.UNLIKELY_CRITICAL: 2,
    Situation.MAGIC_GOT_AWAY: 2,
    Situation.SOMEONE_SENT_FLYING: 1,
    Situation.VISION_CAME: 2,
}

DISPLAY = {"Vola": ("Strong", ["Your Vola is kindled by a spectacle"])}
BOTCH = {"Vola": ("Strong", ["Your Vola is kindled by a spectacle"])}
AGAINST_THE_ODDS = {"Vola": ("Strong", ["Your Vola is kindled by a spectacle"])}
GOT_AWAY = {"Vola": ("Strong", ["Your Vola is kindled by a spectacle"])}
SENT_FLYING = {"Vola": ("Faint", ["Your Vola is kindled by a spectacle"])}
VISION = {"Vola": ("Strong", ["Your Vola is kindled by a spectacle"])}

CAST_URL = "/api/action-requests/cast/"


class SpectacleKindles(PrimalMomentsScenario):
    """Something huge, chaotic or absurd happened, and everyone it reached is kindled, the
    one who did it included. Isolde, Ansel and Brida have Vola in their aura, as does Wren,
    who is elsewhere. Corvin, in the room, does not."""

    away_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        vola = ResonanceFactory(name="Vola", affinity=primal)
        for situation, strength in SPECTACLES.items():
            threshold = 10 if situation == Situation.UNLIKELY_CRITICAL else None
            KindlingSituationFactory(
                resonance=vola,
                situation=situation,
                strength=strength,
                threshold_percent=threshold,
            )
        yard = cls.make_room("The Yard")
        away = cls.make_player("Wren", room=yard)
        for pk in (cls.finder_pk, cls.watcher_pk, cls.second_pk):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterResonanceFactory(character_sheet=sheet, resonance=vola)
        CharacterResonanceFactory(character_sheet=away.sheet_data, resonance=vola)
        cls.away_pk = away.pk
        flush_cache()

    @property
    def away(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.away_pk)

    def spectacle(self, character: ObjectDB) -> dict[str, tuple[str, list[str]]]:
        """The Vola part of ``character``'s panel; a find would be Medita's, another story."""
        return {name: row for name, row in self.kindled(character).items() if name == "Vola"}

    def assertKindled(  # noqa: N802 - unittest style
        self, expected: dict, *characters: ObjectDB
    ) -> None:
        for character in characters:
            self.assertEqual(self.spectacle(character), expected, character.key)

    # -- displays --------------------------------------------------------------

    def test_an_audere_outside_a_fight_kindles_those_present(self) -> None:
        gate = build_audere_gate_fixture(tier_suffix="spectacle")
        character = self.finder
        sheet = character.sheet_data
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterEngagement.objects.create(
            character=sheet,
            engagement_type=EngagementType.COMBAT,
            source_content_type=ContentType.objects.get_for_model(ObjectDB),
            source_id=character.pk,
        )
        ConditionInstanceFactory(
            target=character,
            condition=gate.soulfray_template,
            current_stage=gate.soulfray_stage,
        )
        PendingAudereOffer.objects.create(
            character_sheet=sheet,
            fired_intensity=20,
            soulfray_stage_order=gate.soulfray_stage.stage_order,
        )

        told = self.told(self.finder, "accept surge")

        self.assertIn("The surge takes hold.", told)
        self.assertKindled(DISPLAY, self.finder, self.watcher, self.second)
        self.assertKindled({}, self.guest, self.away)

    def test_a_display_by_a_hidden_caster_kindles_those_who_noticed_the_cast(self) -> None:
        config = SpectacleConfig.load()
        config.critical_technique_min_intensity = 1
        config.critical_technique_min_success_level = 1
        config.save()
        audience = CastAudience(
            concealed=True,
            full=[self.finder.sheet_data.primary_persona],
            vague=[self.watcher.sheet_data.primary_persona],
            effect_only=[self.second.sheet_data.primary_persona],
        )
        self.watch(self.finder, self.watcher, self.second)

        with patch(
            "world.magic.services.cast_observation.resolve_cast_audience",
            autospec=True,
            return_value=audience,
        ):
            self.cast_a_reading()

        self.assertKindled(DISPLAY, self.finder, self.watcher)
        self.assertKindled({}, self.second)
        # The display's own line names the caster and the technique.
        self.assertShownRow(self.finder, "is shaken by Isolde's Long Look")
        self.assertShownRow(self.watcher, "you cannot tell by whom")
        self.assertShownRow(self.second, "Wyrm")
        for onlooker in (self.watcher, self.second):
            self.assertNotReadBy(onlooker, "Isolde", "Long Look")

    def test_a_hidden_strike_that_botches_in_a_fight_kindles_those_who_noticed(self) -> None:
        """A fight's cast tells its own spectacle: its stored roll must not reach the room
        before the line is hidden."""
        CharacterResonanceFactory(
            character_sheet=self.guest.sheet_data,
            resonance=Resonance.objects.get(name="Vola"),
        )
        CheckOutcomeFactory(name="<disaster>", success_level=-2)
        # The double stands in for the dice: who noticed the cast.
        audience = CastAudience(
            concealed=True,
            full=[
                self.finder.sheet_data.primary_persona,
                self.watcher.sheet_data.primary_persona,
            ],
            vague=[self.second.sheet_data.primary_persona],
            effect_only=[self.guest.sheet_data.primary_persona],
        )

        with patch(
            "world.magic.services.cast_observation.resolve_cast_audience",
            autospec=True,
            return_value=audience,
        ):
            self.cast_a_reading(outcome_name="<disaster>")

        self.assertKindled(BOTCH, self.finder, self.watcher, self.second)
        self.assertKindled({}, self.guest, self.away)

    def test_a_botch_in_a_scene_that_stores_nothing_kindles_the_room(self) -> None:
        # An unstored scene cannot be held in a publicly listed room.
        profile = self.room.room_profile
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        scene = Scene.objects.get(pk=self.scene_pk)
        scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        scene.save(update_fields=["privacy_mode"])
        CheckTypeFactory(name="Climbing")
        botch = CheckOutcomeFactory(name="<disaster>", success_level=-2)

        with force_check_outcome(botch):
            self.told(self.finder, "check Climbing band=trivial")

        self.assertFalse(Interaction.objects.exists())
        self.assertKindled(BOTCH, self.finder, self.watcher, self.second)
        self.assertKindled({}, self.guest, self.away)

    # -- a hidden cast goes wrong -------------------------------------------------

    def hidden_cast(self, outcome: CheckOutcome, **technique_fields: object) -> None:
        """Isolde casts on Corvin. Ansel notices a working and not whose. Brida sees only what
        it does, and a panel that named magic would tell her what she failed to notice."""
        sheet = self.finder.sheet_data
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        technique = TechniqueFactory(
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
            **technique_fields,
        )
        # A condition for an ally, so the technique may be cast on someone else.
        TechniqueAppliedConditionFactory(
            technique=technique, target_kind=ConditionTargetKind.ALLY, minimum_success_level=1
        )
        grant_technique(sheet.primary_persona, technique)
        # The double stands in for the dice: who noticed the cast.
        audience = CastAudience(
            concealed=True,
            full=[sheet.primary_persona],
            vague=[self.watcher.sheet_data.primary_persona],
            effect_only=[self.second.sheet_data.primary_persona],
        )
        self.watch(self.watcher, self.second)
        with (
            patch(
                "world.magic.services.cast_observation.resolve_cast_audience",
                autospec=True,
                return_value=audience,
            ),
            force_every_check_outcome(outcome),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(self.finder)).post(
                CAST_URL,
                {
                    "scene": self.scene_pk,
                    "initiator_persona": sheet.primary_persona.pk,
                    "technique_id": technique.pk,
                    "target_persona": self.guest.sheet_data.primary_persona.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)

    def assert_only_the_noticer_is_kindled(self, expected: dict) -> None:
        self.assertKindled(expected, self.finder, self.watcher)
        self.assertKindled({}, self.second)
        # Each onlooker was sent her line, so the checks below are not true of silence.
        self.assertShownRow(self.watcher, "you cannot tell by whom")
        self.assertShownRow(self.second, "Something takes hold of Corvin.")
        for onlooker in (self.watcher, self.second):
            self.assertNotReadBy(onlooker, "Isolde")

    def test_a_hidden_cast_that_botches_kindles_only_those_who_noticed(self) -> None:
        botch = CheckOutcomeFactory(name="<disaster>", success_level=-2)

        self.hidden_cast(botch, intensity=1, control=40)

        self.assert_only_the_noticer_is_kindled(BOTCH)

    def test_hidden_magic_that_gets_away_kindles_only_those_who_noticed(self) -> None:
        pool = ConsequencePoolFactory(name="<wild>")
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(outcome_tier=self.success(), label="<sparks>"),
        )
        MishapPoolTierFactory(min_deficit=1, max_deficit=None, consequence_pool=pool)

        # Far more power than control: the cast mishaps even when its roll succeeds.
        self.hidden_cast(self.success(), intensity=60, control=1)

        self.assert_only_the_noticer_is_kindled(GOT_AWAY)

    # -- rolls ------------------------------------------------------------------

    @staticmethod
    def move_band(chart: ResultChart, outcome: CheckOutcome, **ends: int) -> None:
        band = ResultChartOutcome.objects.get(chart=chart, outcome=outcome)
        for field, value in ends.items():
            setattr(band, field, value)
        band.save(update_fields=list(ends))

    def widen_the_criticals(self) -> None:
        """A 5 percent critical on the hard charts and a 50 percent one on the easy charts."""
        critical = CheckOutcome.objects.get(name="Critical Success")
        for chart in ResultChart.objects.filter(rank_difference__in=(-2, -1)):
            self.move_band(chart, self.success(), max_roll=95)
            ResultChartOutcome.objects.create(
                chart=chart, outcome=critical, min_roll=96, max_roll=100
            )
        for chart in ResultChart.objects.filter(rank_difference__in=(1, 2)):
            self.move_band(chart, self.success(), max_roll=50)
            self.move_band(chart, critical, min_roll=51)
        flush_cache()
        ResultChart.clear_cache()

    def test_only_a_critical_against_the_odds_is_a_spectacle(self) -> None:
        self.widen_the_criticals()
        self.addCleanup(ResultChart.clear_cache)
        CheckTypeFactory(name="Climbing")
        critical = CheckOutcome.objects.get(name="Critical Success")

        with force_check_outcome(critical):
            self.told(self.finder, "check Climbing band=trivial")
        self.assertKindled({}, self.finder, self.watcher, self.second)

        with force_check_outcome(critical):
            self.told(self.finder, "check Climbing band=harrowing")
        self.assertKindled(AGAINST_THE_ODDS, self.finder, self.watcher, self.second)
        self.assertKindled({}, self.guest, self.away)

    def test_a_whispered_botch_kindles_only_those_who_read_its_line(self) -> None:
        self.seed_social_engagement()
        template = ActionTemplateFactory(
            name="Persuade",
            category=SocialActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="<Persuasion>"),
            consent_category=SocialConsentCategoryFactory(key="antagonism", name="<Antagonism>"),
        )
        template.category = SocialActionCategory.SOCIAL
        template.save(update_fields=["category"])
        botch = CheckOutcomeFactory(name="<disaster>", success_level=-2)
        asked = self.api(self.account_of(self.finder)).post(
            "/api/action-requests/",
            {
                "scene": self.scene_pk,
                "initiator_persona": self.finder.sheet_data.primary_persona.pk,
                "target_persona": self.watcher.sheet_data.primary_persona.pk,
                "action_key": "persuade",
                "delivery": "whisper",
            },
            format="json",
        )
        self.assertEqual(asked.status_code, 201, asked.content)
        self.watch(self.second)

        with force_every_check_outcome(botch), self.captureOnCommitCallbacks(execute=True):
            answered = self.api(self.account_of(self.watcher)).post(
                f"/api/action-requests/{asked.json()['id']}/respond/",
                {"decision": "accept"},
                format="json",
            )

        self.assertEqual(answered.status_code, 200, answered.content)
        self.assertNotShownRow(self.second, "attempts to persuade")
        self.assertKindled(BOTCH, self.finder, self.watcher)
        self.assertKindled({}, self.second)

    # -- sent flying and visions -----------------------------------------------

    @override_settings(SEED_SAMPLE_CONTENT=True)  # the sent-flying content is sample content
    def test_someone_sent_flying_kindles_a_bystander_too(self) -> None:
        ensure_sent_flying_content()
        sheet = self.finder.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=1000, max_health=1000, base_max_health=1000
        )
        encounter = self.fight()
        participant = CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        ogre = CombatOpponentFactory(encounter=encounter, name="Ogre")
        blow = CombatOpponentActionFactory(
            opponent=ogre,
            round_number=1,
            threat_entry=ThreatPoolEntryFactory(sends_flying=True),
        )
        blow.targets.set([participant])
        failure = CheckOutcome.objects.get(name="Failure")

        with force_every_check_outcome(failure), self.captureOnCommitCallbacks(execute=True):
            resolve_round(encounter)

        # Brida and Ansel are not in the fight; they are in the room.
        self.assertKindled(SENT_FLYING, self.finder, self.watcher, self.second)
        self.assertKindled({}, self.guest, self.away)

    def test_a_vision_kindles_its_recipient_alone_and_names_no_deity(self) -> None:
        marrow = self.make_player("Marrow", room=self.away.location)
        account = self.account_of(marrow)
        account.is_staff = True
        account.save(update_fields=["is_staff"])
        account.permissions.add("Admin")
        WorshippedBeingFactory(name="The Shepherd", resonance_pool=100)

        told = self.told(marrow, "vision/reveal Ansel from The Shepherd=The road bends.")

        self.assertIn("A vision from The Shepherd reaches Ansel.", told)
        self.assertKindled(VISION, self.watcher)
        self.assertKindled({}, self.finder, self.second, self.away)


VICTORY_TRIED = ("Faint", ["Your Civitas is kindled by a goal"])
VICTORY_WON = ("Blazing", ["Your Civitas is kindled by a goal"])
GOAL_DONE = ("Strong", ["Your Civitas is kindled by a goal"])
JOY = ("Faint", ["Your Arderi is kindled by joy"])
TRIED_AGAIN = ("Faint", ["Your Firma is kindled by determination"])
DUG_DEEP = ("Blazing", ["Your Firma is kindled by determination"])
KINDLED_POWER = 7
CIVITAS_LINE = "kindled cast power"


class StrivingKindles(PrimalMomentsScenario):
    """Rolls about a goal or a like, another try, a finished goal and digging deep."""

    civitas_pk: int
    goal_pk: int
    like_pk: int
    check_pk: int
    gift_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        KindledStrengthTierFactory(rank=1, name="Faint", cast_power=KINDLED_POWER)
        civitas = ResonanceFactory(name="Civitas", affinity=primal)
        arderi = ResonanceFactory(name="Arderi", affinity=primal)
        firma = ResonanceFactory(name="Firma", affinity=primal)
        for resonance, situation, strength in (
            (civitas, Situation.GOAL_ROLL, 1),
            (civitas, Situation.GOAL_COMPLETED, 2),
            (arderi, Situation.LIKE_SUCCEEDED, 1),
            (firma, Situation.TRIED_AGAIN, 1),
            (firma, Situation.DUG_DEEP, 1),
        ):
            KindlingSituationFactory(resonance=resonance, situation=situation, strength=strength)
        finder = ObjectDB.objects.get(pk=cls.finder_pk)
        watcher = ObjectDB.objects.get(pk=cls.watcher_pk)
        for holder in (finder, watcher):
            for resonance in (civitas, arderi, firma):
                CharacterResonanceFactory(character_sheet=holder.sheet_data, resonance=resonance)
        sheet = finder.sheet_data
        CharacterAnimaFactory(character=sheet, current=40, maximum=40)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        gift = GiftFactory()
        gift.resonances.add(civitas)
        cls.civitas_pk = civitas.pk
        cls.gift_pk = gift.pk
        cls.goal_pk = CharacterGoalFactory(character=sheet, title="Take the council seat").pk
        cls.like_pk = QuirkFactory(character=sheet, kind=QuirkKind.LIKE, name="A good argument").pk
        cls.check_pk = CheckTypeFactory(name="<Striving check>").pk
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.seed_social_engagement()
        # The room's memory outlives a test's rollback.
        self.room.line_cooldowns.forget_kind(FAILED_TRY)
        accrue = patch("world.scenes.action_services.accrue")
        accrue.start()
        self.addCleanup(accrue.stop)

    def roll(self, result: str, **tags: int) -> None:
        """Isolde rolls a check on herself on the web, forced to ``result``."""
        with (
            force_check_outcome(CheckOutcome.objects.get(name=result)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            dispatched = self.web(
                self.finder,
                "scene_self_check",
                check_type_ref=self.check_pk,
                difficulty="normal",
                **tags,
            )
        self.assertTrue(dispatched.detail.success, dispatched.detail.message)

    def fail_a_roll(self, **tags: int) -> None:
        CheckOutcomeFactory(name="Failure", success_level=-1)
        self.roll("Failure", **tags)

    def cast_on_the_web(self, technique, **fields: object) -> dict:
        response = self.api(self.account_of(self.finder)).post(
            "/api/action-requests/cast/",
            {
                "scene": self.scene_pk,
                "initiator_persona": self.finder.sheet_data.primary_persona.pk,
                "technique_id": technique.pk,
                **fields,
            },
            format="json",
        )
        self.assertLess(response.status_code, 300, response.content)
        return response.json()

    def own_technique(self):
        technique = make_benign_castable_technique()
        technique.gift_id = self.gift_pk
        technique.save()
        grant_technique(self.finder.sheet_data.primary_persona, technique)
        return technique

    @staticmethod
    def kindled_lines(entries: list[dict]) -> list[int]:
        return [row["amount"] for row in entries if row["source_label"] == CIVITAS_LINE]

    def declare_strike(self) -> tuple[CombatEncounter, CombatRoundAction]:
        """Isolde declares a strike about her goal at a foe, from the web."""
        sheet = self.finder.sheet_data
        strike = TechniqueFactory(
            name="Ember Lash",
            gift_id=self.gift_pk,
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Ember Lash effect", base_power=5),
            action_category=ActionCategory.PHYSICAL,
            action_template=ensure_technique_cast_content(),
        )
        grant_technique(sheet.primary_persona, strike)
        encounter = self.fight()
        CombatParticipantFactory(
            encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        foe = CombatOpponentFactory(encounter=encounter, name="Gristle", health=5000)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.account_of(self.finder)).post(
                f"/api/actions/characters/{self.finder.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "combat",
                        "technique_id": strike.pk,
                        "action_slot": "focused",
                    },
                    "kwargs": {
                        "effort_level": "medium",
                        "focused_opponent_target_id": foe.pk,
                        "tag_goal_id": self.goal_pk,
                    },
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        return encounter, CombatRoundAction.objects.get(participant__character_sheet=sheet)

    def resolve_strike(self, encounter: CombatEncounter) -> None:
        with (
            force_every_check_outcome(self.success()),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(encounter)

    def test_a_cast_about_a_goal_has_the_power_of_it(self) -> None:
        technique = self.own_technique()
        with force_check_outcome(self.success()), self.captureOnCommitCallbacks(execute=True):
            plain = self.cast_on_the_web(technique)["result"]["power_ledger"]
        self.assertEqual(self.kindled_lines(plain["entries"]), [])

        with force_check_outcome(self.success()), self.captureOnCommitCallbacks(execute=True):
            tagged = self.cast_on_the_web(technique, tag_goal_id=self.goal_pk)["result"][
                "power_ledger"
            ]

        self.assertEqual(self.kindled_lines(tagged["entries"]), [KINDLED_POWER])
        self.assertEqual(tagged["total"], plain["total"] + KINDLED_POWER)
        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_TRIED})
        self.assertEqual(self.kindled(self.watcher), {})

    def test_a_strike_about_a_goal_has_the_power_of_it(self) -> None:
        encounter, action = self.declare_strike()
        # Nothing kindles when it is declared.
        self.assertEqual(self.kindled(self.finder), {})

        self.resolve_strike(encounter)

        action = CombatRoundAction.objects.get(pk=action.pk)
        response = self.api(self.account_of(self.finder)).get(
            "/api/combat/action-outcome-details/",
            {"action_interaction_ids": str(action.interaction_id)},
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            self.kindled_lines(response.data[0]["power_ledger"]["entries"]), [KINDLED_POWER]
        )
        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_TRIED})
        self.assertEqual(self.kindled(self.watcher), {})

    def test_a_strike_stopped_in_the_round_leaves_the_panel(self) -> None:
        encounter, _action = self.declare_strike()
        _soulfray_warning_up(self.finder)
        self.watch(self.finder)

        self.resolve_strike(encounter)

        self.assertTold(self.finder, "stopped the cast")
        self.assertFalse(TaggedCheck.objects.exists())
        self.assertEqual(self.kindled(self.finder), {})
        # A stopped cast is no failure: her next try is not another try.
        self.roll("Success", tag_goal_id=self.goal_pk)
        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_TRIED})

    def test_a_second_try_after_a_failure_kindles_determination(self) -> None:
        self.fail_a_roll(tag_goal_id=self.goal_pk)
        self.assertEqual(self.kindled(self.finder), {})

        self.fail_a_roll(tag_goal_id=self.goal_pk)

        self.assertEqual(self.kindled(self.finder), {"Firma": TRIED_AGAIN})
        self.assertEqual(self.kindled(self.watcher), {})

    def test_a_failure_takes_back_only_its_own_victory(self) -> None:
        self.roll(TRIUMPH, tag_goal_id=self.goal_pk)
        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_WON})

        self.fail_a_roll(tag_goal_id=self.goal_pk)

        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_WON})
        self.assertEqual(self.kindled(self.watcher), {})

    def test_a_new_scene_forgets_the_failure(self) -> None:
        self.fail_a_roll(tag_goal_id=self.goal_pk)
        Scene.objects.get(pk=self.scene_pk).finish_scene()
        SceneFactory(room=self.room, name="The next night")

        self.roll("Success", tag_goal_id=self.goal_pk)

        self.assertEqual(self.kindled(self.finder), {"Civitas": VICTORY_TRIED})

    def test_joy_comes_from_a_success(self) -> None:
        self.roll("Success", tag_quirk_id=self.like_pk)

        self.assertEqual(self.kindled(self.finder), {"Arderi": JOY})
        self.assertEqual(self.kindled(self.watcher), {})

        # A failure at it afterwards takes nothing back: the joy was for the success.
        self.fail_a_roll(tag_quirk_id=self.like_pk)

        self.assertEqual(self.kindled(self.finder), {"Arderi": JOY})

    def test_a_failed_roll_about_a_like_kindles_no_joy(self) -> None:
        self.fail_a_roll(tag_quirk_id=self.like_pk)

        self.assertEqual(self.kindled(self.finder), {})

    def test_a_goal_completed_from_telnet_kindles_victory(self) -> None:
        told = self.told(self.finder, "goal complete Take the council seat")

        self.assertEqual(self.kindled(self.finder), {"Civitas": GOAL_DONE}, told)
        self.assertEqual(self.kindled(self.watcher), {})
        # A goal is completed once.
        again = self.told(self.finder, "goal complete Take the council seat")
        self.assertIn("'Take the council seat' not found.", again)
        self.assertEqual(self.kindled(self.finder), {"Civitas": GOAL_DONE})

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_digging_deep_kindles_as_strongly_as_her_roll(self) -> None:
        encounter = self.fight(escalation_curve=EscalationCurveFactory(start_round=50))
        CombatParticipantFactory(
            encounter=encounter,
            character_sheet=self.finder.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        begin_engagement(self.finder, EngagementType.COMBAT, source=encounter)
        tuning = SurgeTuningFactory(
            trigger_kind=SurgeTriggerKind.DUG_DEEP, check_type=CheckTypeFactory()
        )
        triumph = CheckOutcome.objects.get(name=TRIUMPH)
        SurgeDegreeBandFactory(tuning=tuning, outcome=triumph, intensity=2)

        with force_check_outcome(triumph):
            told = self.told(self.finder, "combat digdeep")

        self.assertIn("You dig deep.", told)
        self.assertEqual(self.kindled(self.finder), {"Firma": DUG_DEEP})
        self.assertEqual(self.kindled(self.watcher), {})


class TheGMsReveal(PrimalMomentsScenario):
    """A GM reveals something big and kindles a resonance for everyone here at once.

    Ysmay GMs the scene and has Medita too. Ansel and Brida have it, Isolde and Corvin do not,
    and Wren has it elsewhere. Fury is held by nobody here.
    """

    gm_pk: int
    away_pk: int

    REPLY = "Medita is kindled, {}, for everyone here who has it in their aura."
    BY_GM = "The GM has kindled it"

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDB.objects.get(pk=cls.room_pk)
        gm = cls.make_player("Ysmay", room=room)
        SceneGMParticipationFactory(
            scene=Scene.objects.get(pk=cls.scene_pk), account=cls.account_of(gm)
        )
        away = cls.make_player("Wren", room=cls.make_room("The Yard"))
        medita = Resonance.objects.get(pk=cls.medita_pk)
        for holder in (gm, away):
            CharacterResonanceFactory(character_sheet=holder.sheet_data, resonance=medita)
        ResonanceFactory(name="Fury")
        cls.gm_pk = gm.pk
        cls.away_pk = away.pk
        flush_cache()

    @property
    def gm(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.gm_pk)

    @property
    def away(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.away_pk)

    def assertRoomKindled(self, word: str) -> None:  # noqa: N802 - unittest style
        for character in (self.watcher, self.second):
            self.assertEqual(
                self.kindled(character), {"Medita": (word, [self.BY_GM])}, character.key
            )
        for character in (self.finder, self.guest, self.gm, self.away):
            self.assertEqual(self.kindled(character), {}, character.key)

    def test_the_form_kindles_everyone_here_who_has_it(self) -> None:
        listed = self.web(self.gm, "gm_list_kindling")
        self.assertEqual(
            listed.detail.data["resonances"], [{"id": self.medita_pk, "name": "Medita"}]
        )

        done = self.web(self.gm, "stage_kindle", resonance=str(self.medita_pk), strength="2")

        self.assertEqual(done.detail.message, self.REPLY.format("strong"))
        self.assertRoomKindled("Strong")
        again = self.web(self.gm, "gm_list_kindling")
        self.assertEqual(again.detail.data["kindled"], [])

    def test_the_typed_line_kindles_everyone_here_who_has_it(self) -> None:
        told = self.told(self.gm, "stage kindle here=Medita:Strong")

        self.assertIn(self.REPLY.format("strong"), told)
        self.assertRoomKindled("Strong")

    def test_a_stronger_kindling_stays_and_one_character_can_still_be_lowered(self) -> None:
        self.told(self.gm, "stage kindle Ansel=Medita:Blazing")

        self.told(self.gm, "stage kindle here=Medita:Faint")

        self.assertEqual(self.kindled(self.watcher), {"Medita": ("Blazing", [self.BY_GM])})
        self.assertEqual(self.kindled(self.second), {"Medita": ("Faint", [self.BY_GM])})

        told = self.told(self.gm, "stage kindle Ansel=Medita:Faint")

        self.assertIn("Ansel's Medita is kindled, faint, for this scene.", told)
        self.assertEqual(self.kindled(self.watcher), {"Medita": ("Faint", [self.BY_GM])})

    def test_nobody_here_holding_it_is_refused_as_for_one_character(self) -> None:
        told = self.told(self.gm, "stage kindle here=Fury")

        self.assertIn("'Fury' not found.", told)
        self.assertNobodyKindled()

    @tag("regression")
    def test_a_second_gm_reads_nothing_of_a_hidden_characters_aura(self) -> None:
        """Regression for #5618. The list for one character answered for someone hidden from
        the GM who asked, by her id; the new list for the whole room leaves her out as well."""
        SceneGMParticipationFactory(
            scene=Scene.objects.get(pk=self.scene_pk), account=self.account_of(self.guest)
        )
        CharacterResonanceFactory(
            character_sheet=self.second.sheet_data,
            resonance=Resonance.objects.get(name="Fury"),
        )
        apply_condition(
            self.second,
            ConditionTemplateFactory(
                name="Concealed",
                category=ConditionCategoryFactory(name="Concealed", conceals_from_perception=True),
            ),
        )
        self.assertFalse(can_perceive(self.guest, self.second))

        named = self.web(self.guest, "gm_list_kindling", target_id=self.second_pk)

        self.assertFalse(named.detail.success, named.detail.data)
        listed = self.web(self.guest, "gm_list_kindling")
        self.assertEqual(
            listed.detail.data["resonances"], [{"id": self.medita_pk, "name": "Medita"}]
        )
        told = self.told(self.guest, "stage kindle here=Fury")
        self.assertIn("'Fury' not found.", told)
        self.assertEqual(told.count("Fury"), 1, told)
        # The kindling still reaches the one the list left out.
        done = self.web(self.guest, "stage_kindle", resonance=str(self.medita_pk), strength="2")
        self.assertEqual(done.detail.message, self.REPLY.format("strong"))
        self.assertEqual(self.kindled(self.second), {"Medita": ("Strong", [self.BY_GM])})

    def test_a_player_who_is_not_the_gm_learns_nothing_about_who_holds_what(self) -> None:
        """Medita is held here and Fury is not; both are refused with the same line."""
        for line in (
            "stage kindle here=Medita",
            "stage kindle here=Fury",
            "stage kindle Ansel=Medita",
            "stage kindle Ansel=Fury",
        ):
            told = self.told(self.guest, line)
            self.assertIn("Only the scene's GM or staff can do that.", told, line)
            self.assertNotIn("not found", told, line)
        for kwargs in ({}, {"target_id": self.watcher_pk}):
            listed = self.web(self.guest, "gm_list_kindling", **kwargs)
            done = self.web(self.guest, "stage_kindle", resonance=str(self.medita_pk), **kwargs)
            for refused in (listed, done):
                self.assertFalse(refused.detail.success)
                self.assertEqual(
                    refused.detail.message, "Only the scene's GM or staff can do that."
                )
        self.assertNobodyKindled()
