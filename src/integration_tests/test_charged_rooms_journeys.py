"""Journeys for Abyssal places (#3771): the ten behaviours of the spec's verification list.

The Drowned Reliquary is charged with Dread (Abyssal) at 60, which reads as the third charge
step. Staff have written the step's numbers as the demo draws them: a resist difficulty, the
kindled strength Strong, an added Abyssal share of 20, harm severity 10 on a failure and 20
on a Critical Failure. The Celestial pairing names a harm condition whose trigger deals that
severity as damage. A Primal caster there carries "Pulled Instincts" (Uneasy, then Overrun;
casting penalties 5 and 12) and a Celestial caster "Beset Grace" (Uneasy, then Besieged;
penalties 7 and 15). Sefa is mostly Primal with an Abyssal side, Orrin Celestial and Primal,
Hollis only Primal and Vesna only Abyssal. Names are invented.

Results are forced through difficulty, never by editing an outcome. Each result chart here
holds exactly one outcome, so the roller's rank against the difficulty decides the roll, and
``force`` writes the difficulty level on the charge step that gives the wanted result. Spies
read what the check engine was handed (the resist rolls, the penalty on a cast) and call the
real function through.

Expected lines and numbers come from the spec, its demo page and the rulings recorded in the
plan ("Decisions applied"), never from what the code returns.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from unittest.mock import PropertyMock, patch

from django.test import override_settings, tag
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from actions.constants import ActionCategory as FatigueCategory
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import FlowDefinitionFactory, FlowStepDefinitionFactory
from flows.models import Trigger
from integration_tests.harness import AdminJourneyCase, JourneyCase
from integration_tests.test_blinking_journeys import _TheCellar as _HedgedCellar
from integration_tests.test_cast_resonance_journeys import (
    _author_a_tier_one_pull,
    _clean_cast,
    _corruption_template,
    _soulfray_warning_up,
    _strand_on,
)
from integration_tests.test_dodging_journeys import RecordingRoll, _TheCellar
from integration_tests.test_thrown_and_enchanted_strike_journeys import _ThrowingField
from typeclasses.characters import Character as PlayedCharacter
from world.battles.constants import BattleActionKind, BattleSideRole
from world.battles.resolution import resolve_battle_technique
from world.battles.services import (
    add_side,
    begin_battle_round,
    create_battle,
    declare_battle_action,
    enlist_participant,
)
from world.checks import services as check_services
from world.checks.constants import EffectType, PrimumRevealScope
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import (
    ActionCategory,
    OpponentTier,
    PaceMode,
    RiskLevel,
    SurgeTriggerKind,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    SocialManeuverConfigFactory,
    SurgeDegreeBandFactory,
    SurgeTuningFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatOpponent, CombatPull, CombatRoundAction, StrainBurnReach
from world.combat.services import (
    add_participant,
    begin_declaration_phase,
    movement_use,
    resolve_round,
)
from world.combat.services.encounter.config import get_strain_config
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import (
    BLEED_OUT_SEED_TEMPLATE_NAME,
    UNCONSCIOUS_CONDITION_NAME,
    BreakFreeMode,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    DurationType,
    TreatmentTargetKind,
)
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionConditionInteractionFactory,
    ConditionDamageOverTimeFactory,
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionStageFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
    HarmConditionFactory,
    ReactiveConditionFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.covenants.perks.constants import Situation
from world.fatigue.services import get_fatigue_penalty, get_or_create_fatigue_pool
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    PowerStage,
    ResonanceValence,
    TargetKind,
)
from world.magic.factories import (
    AffinityInteractionFactory,
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    EffectTypeFactory,
    GiftFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
    author_compulsion_condition,
    ensure_canonical_affinities,
    seed_resonance_charge_tuning,
)
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    CharacterAnima,
    CharacterResonance,
    PrimumSighting,
    ResonanceChargeStep,
    SceneConditionStage,
    TechniqueTreatment,
)
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.seeds_cast import ensure_technique_cast_content
from world.magic.services.gain import tag_room_resonance
from world.magic.services.resonance_environment import (
    ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME,
    get_resonance_environment_config,
)
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.mechanics import effect_handlers
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneActionRequest
from world.scenes.tests.cast_test_helpers import grant_technique, make_benign_castable_technique
from world.skills.factories import MagicSkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
    ensure_level_ladder,
)
from world.traits.models import ResultChart, ResultChartOutcome
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import get_vitals_consequence_config

#: Read at import, before any cellar patches it.
REAL_TECHNIQUE_ROLL = movement_use.roll_technique
CAST_URL = "/api/action-requests/cast/"
CASTABLE_URL = "/api/action-requests/castable-techniques/"
CONDITIONS_URL = "/api/conditions/character/"
KINDLED_URL = "/api/magic/kindled-resonances/"

# Staff-written words: the demo's example text.
PRIMAL_WARNING = "Primal casting is dangerous in this place."
CELESTIAL_WARNING = "Celestial casting is dangerous in this place."
STILL_FORTIFIED = "You are still Fortified against this place."
KINDLED_REASON = "This place is charged with the Abyss"

# Player copy from the demo, as the plan's Global Constraints list it.
CARD_DANGEROUS = "This place is dangerous to Primal casting."
CARD_SECOND = "Primal casting has grown even more dangerous here."
CARD_ADDS = "You may be touched by the Abyss if you persist."
CARD_HARMS = "You may be devoured by the Abyss if you persist."
CARD_FORTIFIED = "You are Fortified: this place does not test this cast."
UNCHANGED = "Pulled Instincts is unchanged."
UNCHANGED_GRACE = "Beset Grace is unchanged."
NO_PENALTY = "This cast has no penalty."
FORTIFIED_LINE = "You are Fortified against Pulled Instincts for the rest of the scene."
WORSE_ADDS = "The Abyss is seeping into your magic. Persist at your peril."
NOTHING_ADDED = "Nothing is added to this cast."
#: What a failed second-stage resist forces into the cast (#5347): the place's resonance as a
#: burn part, all of it past the safe margin, told as every forced burn is, naming it.
FORCED = "You fail to resist. Dread floods into your cast."
PUSHED = "You pushed the Abyss past the safe margin. You roll to contain it."
#: The place condition's own struggle rows: the share of her burn reach a failed second-stage
#: resist forces, of a ceiling of 10 (intensity 20 at the default 0.50 a point).
FORCED_PERCENT = {"Failure": 50, "Critical Failure": 100}
HARMED_BY = "The Abyssal resonance here has attempted to devour you:"
HARMED = f"{HARMED_BY} 10 damage."
#: A Critical Failure at 14 health: the harm stops at 1, so 13 health is lost.
HARMED_TO_ONE = f"{HARMED_BY} 13 damage."
UNCONSCIOUS = "You fall unconscious."
FATIGUE = "Mental fatigue +3."
BREAK_FREE_SPENT = (
    r"^That cannot be done now\. Break Free is still on cooldown for (59|60) seconds\.$"
)
BREAK_FREE_SPENT_THIS_TURN = "That cannot be done now. Break Free has already been tried this turn."
WORSENS = "Pulled Instincts worsens to Overrun."
EASES = "Pulled Instincts eases to Uneasy."
RALLY_SPENT = r"^That cannot be done now\. Rally is still on cooldown for (59|60) seconds\.$"
RALLY_MISSED = "Your words don't seem to reach them."

#: How each line a place writes begins (demo screen 3).
_PLACE_LINE_STARTS = (
    "Resist:",
    "This cast has",
    "The Abyssal resonance here",
    "Mental fatigue",
    "Nothing is added",
    "The Abyss is seeping",
    "The Abyss has begun",
    "From now on",
    "You are Fortified against",
    "You fall unconscious",
)


def is_place_line(line: str) -> bool:
    """Whether a told line is one a place writes about a roll or a change of stage."""
    if line.startswith(_PLACE_LINE_STARTS):
        return True
    return line.endswith(" is unchanged.") or " eases to " in line or " worsens to " in line


def resisted(result: str, *lines: str) -> list[str]:
    """One cast roll's lines as demo screen 3 draws them: the result, what it did, the
    fatigue. A Partial Success reads as a Success (assumption 29)."""
    name = "Success" if result == "Partial Success" else result
    return [f"Resist: {name}", *lines, FATIGUE]


def broke_free(result: str, line: str) -> str:
    """What Break Free answers: the demo's result name, then what happened to the stage."""
    name = "Success" if result == "Partial Success" else result
    return f"Break Free: {name}. {line}"


#: The result a roll comes out at, as the roller's rank above the difficulty's rank.
_RANKS_ABOVE = {
    "Critical Success": 2,
    "Success": 1,
    "Partial Success": 0,
    "Failure": -1,
    "Critical Failure": -2,
}


def author_certain_charts() -> None:
    """Replace the result charts with ones that hold one outcome each.

    A roll then depends only on the roller's rank against the difficulty: two or more ranks
    above is a Critical Success, one a Success, level a Partial Success, one below a Failure,
    two or more below a Critical Failure.
    """
    ResultChartOutcome.objects.all().delete()
    ResultChart.objects.all().delete()
    for name, difference in _RANKS_ABOVE.items():
        chart = ResultChartFactory(rank_difference=difference, name=f"Certain {name}")
        ResultChartOutcomeFactory(
            chart=chart, outcome=ensure_canonical_check_outcome(name), min_roll=1, max_roll=100
        )
    ResultChart.clear_cache()


def seed_damage_tables_only() -> None:
    """The damage, toughness, impact and mitigation tables, without the check ladder.

    ``seed_damage_levels`` also writes the check lane's level baselines, which moves every
    difficulty these journeys force to a chosen result (``force``), so a fight here seeds
    only what a landed blow reads (#5424).
    """
    from evennia.utils.idmapper.models import flush_cache

    from world.seeds.modifier_values import seed_level_seam_tables

    seed_level_seam_tables()
    flush_cache()


@dataclass(frozen=True)
class Roll:
    """What the check engine was handed for one roll."""

    roller: int
    check_type: int
    extra_modifiers: int
    skills: tuple[str, ...]


class _PlaceWorld:
    """Everything staff author for an Abyssal place, and the readers the journeys share.

    Mixed into a journey base: call ``author_place_world`` from ``setUp``.
    """

    def author_place_world(self) -> None:
        ensure_level_ladder()
        author_certain_charts()
        self.addCleanup(ResultChart.clear_cache)
        Affinity.objects.clear_cache()
        AffinityInteraction.objects.clear_cache()
        ResonanceAlignmentBoonTier.objects.clear_cache()
        self.celestial, self.primal, self.abyssal = ensure_canonical_affinities()
        # The affinity skills a resist adds (spec: Reflection for Primal, Heroism for
        # Celestial).
        self.reflection = MagicSkillFactory(name="Reflection")
        self.heroism = MagicSkillFactory(name="Heroism")
        for affinity, skill in ((self.primal, self.reflection), (self.celestial, self.heroism)):
            affinity.skill = skill
            affinity.save(update_fields=["skill"])
        self.dread = ResonanceFactory(name="Dread", affinity=self.abyssal)
        self.yearning = ResonanceFactory(name="Yearning", affinity=self.primal)
        self.lantern_light = ResonanceFactory(name="Lantern", affinity=self.celestial)
        _corruption_template(self.dread)

        self.faint = KindledStrengthTierFactory(rank=1, name="Faint", cast_power=20)
        self.strong = KindledStrengthTierFactory(rank=2, name="Strong", cast_power=40)
        self.blazing = KindledStrengthTierFactory(rank=3, name="Blazing", cast_power=80)
        seed_resonance_charge_tuning()
        for rank, tier, share, failure, botch in (
            (1, self.faint, 5, 3, 6),
            (2, self.faint, 10, 6, 12),
            (3, self.strong, 20, 10, 20),
            (4, self.blazing, 30, 16, 30),
        ):
            step = ResonanceChargeStep.objects.get(rank=rank)
            step.resist_difficulty_level = rank
            step.kindled_strength = tier
            step.added_share = share
            step.failure_harm = failure
            step.botch_harm = botch
            step.save()

        self.resist_check = CheckTypeFactory(name="Hold Your Ground")
        config = get_resonance_environment_config()
        config.resist_check_type = self.resist_check
        config.resist_fatigue_cost = 3
        config.save()
        # A place's forced burn rides the burn's strain roll (#5347); every outcome reaches all.
        strain = get_strain_config()
        strain.strain_check_type = CheckTypeFactory(name="Push Hard")
        strain.save()
        for name in CANONICAL_OUTCOME_LEVELS:
            StrainBurnReach.objects.update_or_create(
                outcome_tier=ensure_canonical_check_outcome(name),
                defaults={"reach_percent": 100},
            )

        self.pulled, self.fortified_instincts = self.place_condition(
            "Pulled Instincts", "Overrun", PRIMAL_WARNING, "Fortified Instincts"
        )
        self.beset, self.fortified_grace = self.place_condition(
            "Beset Grace", "Besieged", CELESTIAL_WARNING, "Fortified Grace"
        )
        self.primal_pairing = self.pairing(
            self.primal, AffinityInteractionKind.CORRUPT, self.pulled, self.fortified_instincts
        )
        # Staff's struggle rows for the corrupting place's condition: what a failed resist at
        # its second stage forces. No Break Free result, so its own rule moves the stage.
        for outcome_name, percent in FORCED_PERCENT.items():
            ConditionStruggleBandFactory(
                condition=self.pulled,
                outcome=ensure_canonical_check_outcome(outcome_name),
                forced_burn_percent=percent,
            )
        self.devoured = HarmConditionFactory(
            name="Devoured Grace",
            damage_type_name=DamageTypeFactory(name="Spirit").name,
        )
        self.celestial_pairing = self.pairing(
            self.celestial, AffinityInteractionKind.REJECT, self.beset, self.fortified_grace
        )
        self.celestial_pairing.harm_condition = self.devoured
        self.celestial_pairing.save()
        self.abyssal_pairing = AffinityInteractionFactory(
            source_affinity=self.abyssal,
            environment_affinity=self.abyssal,
            valence=ResonanceValence.ALIGNED,
            kind=AffinityInteractionKind.AMPLIFY,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
        )
        KindlingSituationFactory(
            resonance=None,
            for_affinity=self.abyssal,
            situation=Situation.PLACE_CHARGED,
            strength=None,
            reason_text=KINDLED_REASON,
        )

    def place_condition(self, name: str, worse: str, warning: str, fortified_name: str):
        """A two-stage place condition and the Fortified condition earned against it."""
        template = ConditionTemplateFactory(
            name=name,
            category=ConditionCategoryFactory(
                name="Place pressure", self_shakeable=True, alters_behavior=False
            ),
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            player_description=warning,
        )
        for order, stage_name in ((1, "Uneasy"), (2, worse)):
            ConditionStageFactory(
                condition=template,
                stage_order=order,
                name=stage_name,
                severity_threshold=order,
                rounds_to_next=None,
                severity_multiplier=Decimal(1),
            )
        fortified = ConditionTemplateFactory(
            name=fortified_name,
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
            player_description=STILL_FORTIFIED,
        )
        for trigger, outcome in (
            (ConditionInteractionTrigger.ON_SELF_APPLIED, ConditionInteractionOutcome.REMOVE_OTHER),
            (
                ConditionInteractionTrigger.ON_OTHER_APPLIED,
                ConditionInteractionOutcome.PREVENT_OTHER,
            ),
        ):
            ConditionConditionInteractionFactory(
                condition=fortified, other_condition=template, trigger=trigger, outcome=outcome
            )
        return template, fortified

    def pairing(self, source, kind, place, fortified):
        return AffinityInteractionFactory(
            source_affinity=source,
            environment_affinity=self.abyssal,
            valence=ResonanceValence.OPPOSED,
            kind=kind,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
            place_condition=place,
            fortified_condition=fortified,
        )

    def penalise(self, check_type) -> None:
        """Staff's casting penalties on each stage, naming ``check_type``."""
        for template, penalties in ((self.pulled, (-5, -12)), (self.beset, (-7, -15))):
            for order, value in enumerate(penalties, start=1):
                ConditionCheckModifierFactory(
                    condition=None,
                    stage=template.stages.get(stage_order=order),
                    check_type=check_type,
                    modifier_value=value,
                )

    # -- the seams, with what a commit sends --------------------------------------------

    _committing = False

    @contextmanager
    def captureOnCommitCallbacks(self, **kwargs) -> Iterator[list]:  # noqa: N802
        """Django's own, safe to nest: only the outermost block runs the callbacks, so a
        helper that commits inside another sends each line once."""
        if self._committing:
            yield []
            return
        self._committing = True
        try:
            with super().captureOnCommitCallbacks(**kwargs) as callbacks:
                yield callbacks
        finally:
            self._committing = False

    def telnet(self, character, line: str) -> str:
        """``JourneyCase.telnet``, with what the command's commit sends included."""
        since = self.listen(character)
        with self.captureOnCommitCallbacks(execute=True):
            super().telnet(character, line)
        return "\n".join(self.heard(character, since))

    def web(self, character, key: str, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            return super().web(character, key, **kwargs)

    # -- what the game told them --------------------------------------------------------

    def listen(self, who) -> int:
        """Where ``who``'s told lines stand now, to read what comes after."""
        return len(self.mailbox(who).lines)

    def heard(self, who, since: int) -> list[str]:
        return self.mailbox(who).lines[since:]

    def assertHeard(self, who, since: int, *expected: str) -> None:  # noqa: N802
        """``who`` has read each of ``expected`` since ``since``, in that order."""
        told = self.heard(who, since)
        self.assertEqual([line for line in told if line in expected], list(expected), told)

    def assertPlaceLines(self, who, since: int, expected: list[str]) -> None:  # noqa: N802
        """The place lines ``who`` has read since ``since`` are exactly ``expected``."""
        told = self.heard(who, since)
        self.assertEqual([line for line in told if is_place_line(line)], expected, told)

    # -- places and people ------------------------------------------------------------

    @staticmethod
    def charge(room, resonance, value: int) -> None:
        row = tag_room_resonance(room.room_profile, resonance)
        row.value = value
        row.save(update_fields=["value"])

    @staticmethod
    def give_aura(character, *, celestial: int, primal: int, abyssal: int) -> None:
        CharacterAuraFactory(
            character=character.sheet_data,
            celestial=Decimal(celestial),
            primal=Decimal(primal),
            abyssal=Decimal(abyssal),
        )

    @staticmethod
    def raise_to_level(character, level: int) -> None:
        CharacterClassLevelFactory(character=character.sheet_data, level=level, is_primary=True)

    def force(self, character, result: str) -> None:
        """Write the difficulty on the third charge step that makes ``character``'s next resist come
        out ``result``. The rank read here counts the mental fatigue they carry now."""
        wanted = _RANKS_ABOVE[result]
        penalty = get_fatigue_penalty(character.sheet_data, FatigueCategory.MENTAL)
        for level in range(1, 31):
            above = check_services.preview_check_difficulty(
                character,
                self.resist_check,
                check_services.difficulty_points(level),
                extra_modifiers=penalty,
            )
            if above == wanted:
                step = ResonanceChargeStep.objects.get(rank=3)
                step.resist_difficulty_level = level
                step.save(update_fields=["resist_difficulty_level"])
                return
        self.fail(f"No difficulty level gives {character.key} a {result}.")

    @contextmanager
    def rolls(self) -> Iterator[list[Roll]]:
        """Every roll the check engine makes inside the block, with what it was handed."""
        seen: list[Roll] = []
        real = check_services._compute_check_breakdown

        def record(character, check_type, **kwargs):
            seen.append(
                Roll(
                    roller=character.pk,
                    check_type=check_type.pk,
                    extra_modifiers=kwargs["extra_modifiers"],
                    skills=tuple(term.trait.name for term in kwargs.get("extra_traits", ())),
                )
            )
            return real(character, check_type, **kwargs)

        with patch.object(check_services, "_compute_check_breakdown", side_effect=record):
            yield seen

    def resists(self, seen: list[Roll]) -> list[Roll]:
        return [roll for roll in seen if roll.check_type == self.resist_check.pk]

    # -- what they carry ----------------------------------------------------------------

    @staticmethod
    def instance(character, template) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(
            target=character, condition=template, resolved_at__isnull=True
        ).first()

    def stage_of(self, character, template) -> int | None:
        """1 or 2 for the stage of a place condition carried, None when it is not carried."""
        held = self.instance(character, template)
        return None if held is None else held.severity

    @staticmethod
    def carried(character) -> set[str]:
        return set(
            ConditionInstance.objects.filter(
                target=character, resolved_at__isnull=True
            ).values_list("condition__name", flat=True)
        )

    @staticmethod
    def fatigue(character) -> int:
        return get_or_create_fatigue_pool(character.sheet_data).mental_current

    @staticmethod
    def anima_of(character) -> int:
        return (
            CharacterAnima.objects.filter(character=character.sheet_data)
            .values_list("current", flat=True)
            .get()
        )

    @staticmethod
    def health(character) -> int:
        return (
            CharacterVitals.objects.filter(character_sheet=character.sheet_data)
            .values_list("health", flat=True)
            .get()
        )

    def corruption(self, character) -> int:
        row = CharacterResonance.objects.filter(
            character_sheet=character.sheet_data, resonance=self.dread
        ).first()
        return row.corruption_current if row is not None else 0


class _AbyssalPlace(ResonanceCacheIsolationMixin, _PlaceWorld, JourneyCase):
    """The Reliquary, the yard outside it, and four casters."""

    def setUp(self) -> None:
        super().setUp()
        # The typed-cast waiting room and its spam clock are kept per sheet id in the process.
        for kept in (pending_actions._PENDING, pending_actions._LAST_ACTED):
            kept.clear()
            self.addCleanup(kept.clear)
        self.author_place_world()
        self.cast_check = CheckTypeFactory(name="Casting")
        self.penalise(self.cast_check)
        self.template = ActionTemplateFactory(check_type=self.cast_check)
        self.reliquary = self.make_room("The Drowned Reliquary")
        self.yard = self.make_room("The Yard")
        self.exit_between("reliquary", self.yard, self.reliquary)
        self.exit_between("yard", self.reliquary, self.yard)
        self.charge(self.reliquary, self.dread, 60)
        self.briar = self.technique("Briar Snare", self.yearning)
        self.rebuke = self.technique("Lantern Rebuke", self.lantern_light)
        self.grip = self.technique("Grave Grip", self.dread)

    @staticmethod
    def exit_between(name: str, room, destination) -> None:
        exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = destination
        exit_obj.save()

    def technique(self, name: str, resonance):
        gift = GiftFactory(name=f"{name} gift")
        gift.resonances.add(resonance)
        return TechniqueFactory(
            name=name,
            gift=gift,
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.template,
        )

    def caster(  # noqa: PLR0913 - a name, an aura and where they stand
        self,
        name: str,
        *,
        celestial: int = 0,
        primal: int = 0,
        abyssal: int = 0,
        room=None,
        level: int = 20,
        health: int = 50,
    ):
        """A watched caster with the three techniques, in ``room`` (the yard by default)."""
        character = self.make_player(name, room=room or self.yard)
        sheet = character.sheet_data
        self.give_aura(character, celestial=celestial, primal=primal, abyssal=abyssal)
        self.raise_to_level(character, level)
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=health, max_health=100, base_max_health=100
        )
        for technique in (self.briar, self.rebuke, self.grip):
            grant_technique(sheet.primary_persona, technique)
        self.watch(character)
        return character

    def sefa(self, name: str = "Sefa", **kwargs):
        return self.caster(name, primal=70, abyssal=30, **kwargs)

    def orrin(self, name: str = "Orrin", **kwargs):
        return self.caster(name, celestial=70, primal=30, **kwargs)

    def hollis(self, name: str = "Hollis", **kwargs):
        return self.caster(name, primal=100, **kwargs)

    def vesna(self, name: str = "Vesna", **kwargs):
        return self.caster(name, abyssal=100, **kwargs)

    def enter(self, who, room=None) -> None:
        """Move ``who`` through the real move, as walking through an exit does."""
        with self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(who.move_to(room or self.reliquary, quiet=True))

    def run_a_scene(self, room=None):
        return SceneFactory(room=room or self.reliquary)

    def cast(self, who, technique, **body) -> dict:
        """Cast through the web cast endpoint; the ``result`` the cast card shows."""
        return self.post_cast(who, technique, **body)["result"]

    def post_cast(self, who, technique, **body) -> dict:
        """What the web cast endpoint answers."""
        with self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.account_of(who)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": who.sheet_data.primary_persona.pk,
                    "technique_id": technique.pk,
                    **body,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()

    def cast_resisting(self, who, technique, result: str, **body) -> dict:
        self.force(who, result)
        return self.cast(who, technique, **body)

    @staticmethod
    def place_lines(result: dict) -> list[str]:
        return [line["text"] for line in result["technique_result"]["place_lines"]]

    @staticmethod
    def card_styles(result: dict) -> list[str]:
        return [line["card_style"] for line in result["technique_result"]["place_lines"]]

    @staticmethod
    def power_rows(cast: dict) -> list[str]:
        return [row["label"] for row in cast["technique_result"]["power_parts"]]

    def card_lines(self, who, technique) -> list[str]:
        """The lines the cast card shows under ``technique``."""
        response = self.api(self.account_of(who)).get(
            CASTABLE_URL, {"initiator_persona": who.sheet_data.primary_persona.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        row = next(row for row in response.json() if row["id"] == technique.pk)
        return [line["text"] for line in row["cast_preview"]["surroundings"]]

    def conditions_listed(self, who) -> list[dict]:
        response = self.api(self.account_of(who)).get(
            CONDITIONS_URL, HTTP_X_CHARACTER_ID=str(who.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def break_free(self, who, condition: str = "Pulled Instincts") -> str:
        """The web's Break Free button beside ``condition``; the line it answers with."""
        with self.captureOnCommitCallbacks(execute=True):
            result = self.web(who, "break_free", condition_name=condition)
        return result.detail.message

    def break_free_resisting(self, who, result: str) -> str:
        self.force(who, result)
        return self.break_free(who)

    @contextmanager
    def minutes_later(self, minutes: int):
        """The clock reads ``minutes`` later than now."""
        later = timezone.now() + timedelta(minutes=minutes)
        with patch("django.utils.timezone.now", return_value=later):
            yield


# 1 -----------------------------------------------------------------------------------


class ArrivingInAnAbyssalPlace(_AbyssalPlace):
    """Verification 1: a warning for each tested affinity, no name, no harm, no corruption."""

    def walk_in(self, who) -> None:
        self.telnet(who, "reliquary")
        self.assertEqual(who.location, self.reliquary)

    def test_a_primal_caster_reads_the_primal_warning_and_is_harmed_by_nothing(self) -> None:
        sefa = self.sefa()

        self.walk_in(sefa)

        self.assertTold(sefa, PRIMAL_WARNING)
        # #5560: the place tells its own line, so the line a condition tells when it lands
        # is not sent as well. She reads the warning once.
        self.assertEqual(self.mailbox(sefa).lines.count(PRIMAL_WARNING), 1)
        self.assertNotTold(sefa, CELESTIAL_WARNING)
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertIsNone(self.stage_of(sefa, self.beset))
        self.assertEqual(self.health(sefa), 50)
        self.assertEqual(self.corruption(sefa), 0)
        (row,) = self.conditions_listed(sefa)
        self.assertEqual(
            (row["name"], row["stage_name"], row["can_break_free"]),
            ("Pulled Instincts", "Uneasy", True),
        )

    def test_a_mixed_caster_reads_both_warnings_and_no_resonance_name(self) -> None:
        orrin = self.orrin()

        self.walk_in(orrin)

        self.assertTold(orrin, PRIMAL_WARNING)
        self.assertTold(orrin, CELESTIAL_WARNING)
        self.assertEqual(
            (self.stage_of(orrin, self.pulled), self.stage_of(orrin, self.beset)), (1, 1)
        )
        self.assertNotTold(orrin, "Dread")
        self.assertEqual(self.corruption(orrin), 0)

    def test_a_wholly_abyssal_character_gets_no_warning_and_no_condition(self) -> None:
        vesna = self.vesna()

        self.walk_in(vesna)

        self.assertNotTold(vesna, PRIMAL_WARNING)
        self.assertNotTold(vesna, CELESTIAL_WARNING)
        self.assertEqual(self.carried(vesna), set())
        self.assertEqual(self.card_lines(vesna, self.grip), [])

    def test_the_cast_card_warns_a_primal_cast_and_not_an_abyssal_one(self) -> None:
        sefa = self.sefa()
        self.walk_in(sefa)

        self.assertIn(CARD_DANGEROUS, self.card_lines(sefa, self.briar))
        self.assertEqual(self.card_lines(sefa, self.grip), [])
        for line in self.card_lines(sefa, self.briar):
            self.assertNotIn("Dread", line)

    def test_leaving_takes_the_condition_away(self) -> None:
        hollis = self.hollis()
        self.walk_in(hollis)

        self.telnet(hollis, "yard")

        self.assertEqual(self.carried(hollis), set())
        self.assertNotTold(hollis, "Dread")


# 2 -----------------------------------------------------------------------------------


class ResistingInBothStages(_AbyssalPlace):
    """Verification 2: every row of the result table in both stages, the mental fatigue, and
    no roll on an unconfirmed Soulfray cast. Also Review Focus 1, 2 and 4."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()

    def arrive(self, name: str, maker=None):
        who = (maker or self.sefa)(name)
        self.enter(who)
        return who

    def test_the_first_stage_row_of_each_result(self) -> None:
        rows = (
            ("Critical Success", [NO_PENALTY, FORTIFIED_LINE], None),
            ("Success", [UNCHANGED], 1),
            ("Partial Success", [UNCHANGED], 1),
            ("Failure", [UNCHANGED], 1),
            ("Critical Failure", [WORSENS, WORSE_ADDS], 2),
        )
        for index, (result, lines, stage_after) in enumerate(rows):
            with self.subTest(result=result):
                who = self.arrive(f"First{index}")

                cast = self.cast_resisting(who, self.briar, result)

                expected = resisted(result, *lines)
                self.assertEqual(self.place_lines(cast), expected)
                self.assertEqual(
                    self.card_styles(cast), ["plain"] * (len(expected) - 1) + ["muted"]
                )
                for line in expected:
                    self.assertTold(who, line)
                self.assertEqual(self.stage_of(who, self.pulled), stage_after)
                self.assertEqual(
                    self.instance(who, self.fortified_instincts) is not None,
                    result == "Critical Success",
                )
                self.assertEqual(self.fatigue(who), 3)
                # Assumption 12: the roll that worsens draws and harms nothing.
                self.assertEqual(self.corruption(who), 0)
                self.assertEqual(self.health(who), 50)

    def test_the_second_stage_row_of_each_result(self) -> None:
        """A failed second-stage resist forces the place's own resonance into the cast as a burn
        part (#5347): she is told it was forced, it is past the safe margin, and it corrupts."""
        rows = (
            ("Critical Success", [NO_PENALTY, EASES], 1),
            ("Success", [NOTHING_ADDED], 2),
            ("Partial Success", [NOTHING_ADDED], 2),
            ("Failure", [], 2),
            ("Critical Failure", [], 2),
        )
        for index, (result, lines, stage_after) in enumerate(rows):
            with self.subTest(result=result):
                who = self.arrive(f"Second{index}")
                self.cast_resisting(who, self.briar, "Critical Failure")
                since = self.listen(who)

                cast = self.cast_resisting(who, self.briar, result)

                forced = result in FORCED_PERCENT
                self.assertEqual(self.place_lines(cast), resisted(result, *lines))
                self.assertEqual(self.card_styles(cast), ["plain"] * (len(lines) + 1) + ["muted"])
                self.assertEqual(self.stage_of(who, self.pulled), stage_after)
                self.assertEqual(self.fatigue(who), 6)
                told = self.heard(who, since)
                self.assertEqual(FORCED in told, forced, told)
                self.assertEqual(PUSHED in told, forced, told)
                if forced:
                    self.assertIn(PUSHED, cast["technique_result"]["containment_lines"])
                    self.assertIn("Burned Dread", self.power_rows(cast))
                self.assertEqual(self.corruption(who) > 0, forced)

    def test_a_typed_cast_reads_the_result_lines(self) -> None:
        """The resist lines arrive together after the cast's own line, each in the tone the
        web draws it in: harm red, the rest a plain warning."""
        sefa = self.arrive("Sefa")
        self.connect_telnet(sefa)
        self.force(sefa, "Critical Failure")
        since = len(self.mailbox(sefa).calls)

        told = self.telnet(sefa, "cast Briar Snare")

        expected = ["Resist: Critical Failure", WORSENS, WORSE_ADDS, FATIGUE]
        after_cast = told[told.index("casts Briar Snare") :].splitlines()[1:]
        self.assertEqual(after_cast[: len(expected)], expected, told)
        tones = [
            text[1].get("tone")
            for (text, *_), _kwargs in self.mailbox(sefa).calls[since:]
            if isinstance(text, tuple) and text[0] in expected
        ]
        self.assertEqual(tones, ["bad", "bad", "bad", None])

    def test_the_resist_adds_the_affinity_skill_of_the_cast(self) -> None:
        orrin = self.arrive("Orrin", self.orrin)

        for technique, skill in ((self.briar, "Reflection"), (self.rebuke, "Heroism")):
            with self.subTest(skill=skill):
                self.force(orrin, "Success")
                with self.rolls() as seen:
                    self.cast(orrin, technique)

                (resist,) = self.resists(seen)
                self.assertEqual(resist.skills, (skill,))

    def test_the_card_follows_the_stage_and_says_what_a_failure_does(self) -> None:
        orrin = self.arrive("Orrin", self.orrin)
        self.cast_resisting(orrin, self.briar, "Critical Failure")
        self.cast_resisting(orrin, self.rebuke, "Critical Failure")

        self.assertEqual(self.card_lines(orrin, self.briar), [CARD_SECOND, CARD_ADDS])
        self.assertEqual(
            self.card_lines(orrin, self.rebuke),
            ["Celestial casting has grown even more dangerous here.", CARD_HARMS],
        )

    def test_an_unconfirmed_soulfray_cast_rolls_nothing(self) -> None:
        sefa = self.arrive("Sefa")
        _soulfray_warning_up(sefa)
        self.force(sefa, "Critical Failure")

        with self.rolls() as seen:
            told = self.telnet(sefa, "cast Briar Snare")

        # She is stopped at the warning, and nothing has been rolled yet.
        self.assertIn("soulfray", told.lower())
        self.assertEqual(self.resists(seen), [])
        self.assertEqual(self.fatigue(sefa), 0)
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)

        with self.rolls() as seen:
            told = self.telnet(sefa, "accept soulfray")

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertIn(WORSENS, told)
        self.assertEqual(self.fatigue(sefa), 3)

    def test_a_cast_stopped_by_a_reaction_keeps_the_stage_and_the_fatigue(self) -> None:
        """Review Focus 4, assumption 13."""
        sefa = self.arrive("Sefa")
        _stop_every_cast(sefa)
        anima = self.anima_of(sefa)
        self.force(sefa, "Critical Failure")
        since = self.listen(sefa)

        self.post_cast(sefa, self.briar)

        self.assertEqual(self.anima_of(sefa), anima, "the cast was stopped, so it cost nothing")
        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.assertEqual(self.fatigue(sefa), 3)
        # She reads the roll, the stage it moved her to and the fatigue, with no cast result.
        self.assertHeard(sefa, since, "Resist: Critical Failure", WORSENS, FATIGUE)

    def test_a_stopped_second_stage_cast_draws_and_harms_nothing(self) -> None:
        """Assumption 13: a Failure that would draw the Abyss, and a Critical Failure that
        would harm, do neither when a reaction stops the cast."""
        orrin = self.arrive("Orrin", self.orrin)
        self.cast_resisting(orrin, self.briar, "Critical Failure")
        self.cast_resisting(orrin, self.rebuke, "Critical Failure")
        _stop_every_cast(orrin)
        since = self.listen(orrin)

        for technique, result in ((self.briar, "Failure"), (self.rebuke, "Critical Failure")):
            self.force(orrin, result)
            self.post_cast(orrin, technique)

        self.assertEqual(self.fatigue(orrin), 12)
        self.assertEqual(self.health(orrin), 50)
        self.assertEqual(self.corruption(orrin), 0)
        self.assertHeard(
            orrin, since, "Resist: Failure", FATIGUE, "Resist: Critical Failure", FATIGUE
        )
        told = "\n".join(self.heard(orrin, since))
        for drawn_or_dealt in (FORCED, PUSHED, HARMED_BY, "burn"):
            self.assertNotIn(drawn_or_dealt, told)

    def test_a_caster_with_both_conditions_rolls_once_for_each_affinity(self) -> None:
        """Review Focus 1: a Primal cast with a pull paid in Celestial moves each condition
        on its own roll."""
        orrin = self.arrive("Orrin", self.orrin)
        self.cast_resisting(orrin, self.rebuke, "Critical Failure")
        _author_a_tier_one_pull(self.lantern_light)
        strand = _strand_on(orrin.sheet_data, self.lantern_light, self.briar)
        CharacterResonanceFactory(
            character_sheet=orrin.sheet_data, resonance=self.lantern_light, balance=10
        )
        before = self.fatigue(orrin)
        self.force(orrin, "Critical Success")
        since = self.listen(orrin)

        with self.rolls() as seen:
            cast = self.cast(orrin, self.briar, pull={"tier": 1, "thread_ids": [strand.pk]})

        self.assertEqual(
            sorted(roll.skills for roll in self.resists(seen)),
            [("Heroism",), ("Reflection",)],
        )
        self.assertEqual(self.fatigue(orrin) - before, 6)
        # Primal was at the first stage and is now Fortified; Celestial was at the second
        # and moved one level, to the first.
        self.assertIsNotNone(self.instance(orrin, self.fortified_instincts))
        self.assertEqual(self.stage_of(orrin, self.beset), 1)
        self.assertIn(FORTIFIED_LINE, self.place_lines(cast))
        self.assertIn("Beset Grace eases to Uneasy.", self.place_lines(cast))
        told = self.heard(orrin, since)
        self.assertEqual(told.count("Resist: Critical Success"), 2, told)
        self.assertIn(FORTIFIED_LINE, told)
        self.assertIn("Beset Grace eases to Uneasy.", told)

    def test_a_cast_and_a_pull_in_one_affinity_share_one_roll(self) -> None:
        sefa = self.arrive("Sefa")
        _author_a_tier_one_pull(self.yearning)
        strand = _strand_on(sefa.sheet_data, self.yearning, self.briar)
        CharacterResonanceFactory(
            character_sheet=sefa.sheet_data, resonance=self.yearning, balance=10
        )
        self.force(sefa, "Success")
        since = self.listen(sefa)

        with self.rolls() as seen:
            cast = self.cast(sefa, self.briar, pull={"tier": 1, "thread_ids": [strand.pk]})

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertEqual(self.fatigue(sefa), 3)
        expected = resisted("Success", UNCHANGED)
        self.assertEqual(self.place_lines(cast), expected)
        self.assertPlaceLines(sefa, since, expected)

    def test_a_step_with_no_resist_difficulty_tests_nothing_and_still_kindles(self) -> None:
        """Review Focus 2."""
        step = ResonanceChargeStep.objects.get(rank=3)
        step.resist_difficulty_level = None
        step.save(update_fields=["resist_difficulty_level"])
        sefa = self.arrive("Sefa")
        CharacterResonanceFactory(character_sheet=sefa.sheet_data, resonance=self.dread)
        sefa.sheet_data.__dict__.pop("cached_resonances", None)

        with self.rolls() as seen:
            cast = self.cast(sefa, self.briar)

        self.assertEqual(self.carried(sefa), set())
        self.assertNotTold(sefa, PRIMAL_WARNING)
        self.assertEqual(self.card_lines(sefa, self.briar), [])
        self.assertEqual(self.resists(seen), [])
        self.assertEqual(self.place_lines(cast), [])
        self.assertEqual(self.fatigue(sefa), 0)
        panel = self.api(self.account_of(sefa)).get(
            KINDLED_URL, {"character_sheet": sefa.sheet_data.pk}
        )
        dread = next(row for row in panel.json()["results"] if row["name"] == "Dread")
        self.assertEqual(dread["strength_name"], "Strong")


def _stop_every_cast(character) -> None:
    """A reaction on ``character`` that stops each of their casts before it resolves."""
    flow = FlowDefinitionFactory()
    FlowStepDefinitionFactory(
        flow=flow, parent_id=None, action=FlowActionChoices.CANCEL_EVENT, parameters={}
    )
    ReactiveConditionFactory(
        event_name=EventName.TECHNIQUE_PRE_CAST,
        filter_condition={"path": "caster", "op": "==", "value": "self"},
        flow_definition=flow,
        target=character,
    )
    # A trigger save refreshes the handler on commit, which a test never reaches.
    character.trigger_handler.refresh()


# 3 -----------------------------------------------------------------------------------


class PenaltyReach(_AbyssalPlace):
    """Verification 3: the roll of a Primal cast, a Celestial cast and an ordinary check."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()
        self.orrin_here = self.orrin(room=self.reliquary)
        # The same rolls in a yard with no charge give the number to compare with.
        self.outside = self.orrin("Outside")
        self.yard_scene = self.run_a_scene(self.yard)

    def cast_modifier(self, who, technique, scene) -> int:
        self.scene = scene
        with self.rolls() as seen:
            self.cast(who, technique)
        (roll,) = [r for r in seen if r.check_type == self.cast_check.pk]
        return roll.extra_modifiers

    def test_each_cast_takes_only_its_own_affinitys_penalty(self) -> None:
        room_scene = self.scene
        primal = resisted("Success", UNCHANGED)
        celestial = resisted("Success", UNCHANGED_GRACE)
        rows = ((self.briar, -5, primal), (self.rebuke, -7, celestial), (self.grip, 0, []))
        for technique, penalty, lines in rows:
            with self.subTest(technique=technique.name):
                plain = self.cast_modifier(self.outside, technique, self.yard_scene)
                self.force(self.orrin_here, "Success")
                since = self.listen(self.orrin_here)

                here = self.cast_modifier(self.orrin_here, technique, room_scene)

                self.assertEqual(here - plain, penalty)
                self.assertPlaceLines(self.orrin_here, since, lines)

    def test_the_second_stage_penalty_reaches_the_cast_that_worsened_it(self) -> None:
        room_scene = self.scene
        plain = self.cast_modifier(self.outside, self.briar, self.yard_scene)
        self.force(self.orrin_here, "Critical Failure")
        since = self.listen(self.orrin_here)

        here = self.cast_modifier(self.orrin_here, self.briar, room_scene)

        self.assertEqual(here - plain, -12)
        self.assertPlaceLines(
            self.orrin_here, since, resisted("Critical Failure", WORSENS, WORSE_ADDS)
        )

    def test_a_critical_success_leaves_that_cast_without_the_penalty(self) -> None:
        room_scene = self.scene
        plain = self.cast_modifier(self.outside, self.briar, self.yard_scene)
        self.force(self.orrin_here, "Critical Failure")
        self.cast_modifier(self.orrin_here, self.briar, room_scene)
        self.force(self.orrin_here, "Critical Success")
        since = self.listen(self.orrin_here)

        here = self.cast_modifier(self.orrin_here, self.briar, room_scene)

        self.assertEqual(here, plain)
        self.assertEqual(self.stage_of(self.orrin_here, self.pulled), 1)
        self.assertPlaceLines(
            self.orrin_here, since, resisted("Critical Success", NO_PENALTY, EASES)
        )

    def test_an_ordinary_check_takes_no_place_penalty(self) -> None:
        snare = ConditionTemplateFactory(
            name="Snared",
            category=ConditionCategoryFactory(self_shakeable=True),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.cast_check,
        )
        modifiers = []
        for who in (self.outside, self.orrin_here):
            ConditionInstanceFactory(target=who, condition=snare)
            who.conditions.invalidate()
        self.enter(self.orrin_here, self.yard)
        self.enter(self.orrin_here)
        self.assertEqual(self.stage_of(self.orrin_here, self.pulled), 1)

        since = self.listen(self.orrin_here)
        for who in (self.outside, self.orrin_here):
            with self.rolls() as seen:
                self.telnet(who, "breakfree Snared")
            (roll,) = [r for r in seen if r.check_type == self.cast_check.pk]
            modifiers.append(roll.extra_modifiers)

        self.assertEqual(modifiers[1], modifiers[0])
        self.assertPlaceLines(self.orrin_here, since, [])


# 4 -----------------------------------------------------------------------------------


class TheSecondStage(_AbyssalPlace):
    """Verification 4: the Abyss added with its power and corruption, Celestial harm, and a
    knockout at low health with no death."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()

    def at_the_second_stage(self, who, technique) -> None:
        self.enter(who)
        self.cast_resisting(who, technique, "Critical Failure")

    @staticmethod
    def damage_dealt():
        """A spy on the damage a harm condition's trigger deals; the real damage lands."""
        return patch.object(
            effect_handlers, "apply_resolved_damage", wraps=effect_handlers.apply_resolved_damage
        )

    @staticmethod
    def abyss_row(cast: dict) -> int:
        """The power the place's forced part added, as the cast result's own row shows it."""
        (value,) = [
            row["value"]
            for row in cast["technique_result"]["power_parts"]
            if row["label"] == "Burned Dread"
        ]
        return value

    def held_dread(self, character) -> int:
        """Her balance of the room's Dread: the place supplies what it forces, so none is spent."""
        row = CharacterResonance.objects.filter(
            character_sheet=character.sheet_data, resonance=self.dread
        ).first()
        return row.balance if row is not None else 0

    def test_a_failed_primal_cast_forces_the_place_resonance_into_one_with_no_abyss_in_her(
        self,
    ) -> None:
        """Rules 5 and 19, and the ruling of 2026-11-30 ("the place supplies it"): the place
        forces its own Dread into the cast as a burn part though she holds none, and corrupts
        her. Nothing is debited from her."""
        hollis = self.hollis()
        self.at_the_second_stage(hollis, self.briar)
        since = self.listen(hollis)
        steady = self.cast_resisting(hollis, self.briar, "Success")
        self.assertNotIn(FORCED, self.heard(hollis, since))
        self.assertEqual(self.corruption(hollis), 0)
        since = self.listen(hollis)

        failed = self.cast_resisting(hollis, self.briar, "Failure")

        told = self.heard(hollis, since)
        self.assertIn(FORCED, told)
        self.assertIn(PUSHED, told)
        self.assertIn("Burned Dread", self.power_rows(failed))
        self.assertGreater(failed["power_ledger"]["total"], steady["power_ledger"]["total"])
        self.assertGreater(self.corruption(hollis), 0)
        self.assertIn("You burn 5 of 5 Dread resonance.", told)
        self.assertEqual(self.held_dread(hollis), 0)

    def test_a_critical_failure_forces_more(self) -> None:
        """Assumption 27: a second-stage Critical Failure differs from a Failure in amount: the
        place condition's rows force 50 and 100 percent of a ceiling of 10."""
        sefa = self.sefa()
        self.at_the_second_stage(sefa, self.briar)
        failed = self.cast_resisting(sefa, self.briar, "Failure")
        after_failure = self.corruption(sefa)

        botched = self.cast_resisting(sefa, self.briar, "Critical Failure")

        self.assertGreater(self.abyss_row(botched), self.abyss_row(failed))
        self.assertGreater(self.corruption(sefa) - after_failure, after_failure)

    def test_the_share_the_room_adds_makes_an_abyssal_cast_corrupt_in_full(self) -> None:
        """Rules 19 and 20: 30 percent Abyssal is light elsewhere and full with 20 added.
        The numbers are the cast corruption rule's (#5347) on a tick of 20: below the line of
        50 she takes the larger of 10 percent and half her share, 15 percent of 20 (3); at 50
        she takes her share itself, 50 percent of 20 (10)."""
        sefa = self.sefa()
        yard_scene, room_scene = self.run_a_scene(self.yard), self.scene
        self.scene = yard_scene
        self.cast(sefa, self.grip)
        elsewhere = self.corruption(sefa)
        self.enter(sefa)
        self.scene = room_scene

        self.cast(sefa, self.grip)
        chosen = self.corruption(sefa) - elsewhere

        self.assertEqual((elsewhere, chosen), (3, 10))

    def test_a_failed_celestial_cast_harms_and_never_corrupts(self) -> None:
        orrin = self.orrin()
        self.at_the_second_stage(orrin, self.rebuke)
        self.assertEqual(self.health(orrin), 50)

        with self.damage_dealt() as dealt:
            failed = self.cast_resisting(orrin, self.rebuke, "Failure")

        self.assertEqual(self.place_lines(failed), resisted("Failure", HARMED))
        self.assertEqual(dealt.call_count, 1)
        self.assertEqual(self.health(orrin), 40)
        # The harm condition is spent, with its trigger, as soon as it has fired.
        self.assertNotIn("Devoured Grace", self.carried(orrin))
        self.assertFalse(Trigger.objects.filter(obj=orrin).exists())
        # The cast still happens.
        self.assertTrue(failed["power_ledger"]["entries"])

        with self.damage_dealt() as dealt:
            self.cast_resisting(orrin, self.rebuke, "Critical Failure")

        self.assertEqual(dealt.call_count, 1)
        self.assertEqual(self.health(orrin), 20)
        self.assertNotIn("Devoured Grace", self.carried(orrin))
        self.assertEqual(self.corruption(orrin), 0)

    def test_a_pairing_with_no_harm_condition_harms_nobody_and_warns_of_none(self) -> None:
        self.celestial_pairing.harm_condition = None
        self.celestial_pairing.save()
        orrin = self.orrin()
        self.at_the_second_stage(orrin, self.rebuke)

        cast = self.cast_resisting(orrin, self.rebuke, "Failure")

        self.assertFalse(any(line.startswith(HARMED_BY) for line in self.place_lines(cast)))
        self.assertEqual(self.health(orrin), 50)
        self.assertEqual(
            self.card_lines(orrin, self.rebuke),
            ["Celestial casting has grown even more dangerous here."],
        )

    @tag("regression")
    def test_worsening_warns_of_no_harm_when_no_harm_condition_is_set(self) -> None:
        """Regression for #3771. The roll that moved a character to the second stage said
        the place would harm them with no harm condition on the pairing."""
        self.celestial_pairing.harm_condition = None
        self.celestial_pairing.save()
        orrin = self.orrin()
        self.enter(orrin)

        cast = self.cast_resisting(orrin, self.rebuke, "Critical Failure")

        self.assertEqual(self.stage_of(orrin, self.beset), 2)
        self.assertNotIn("devour your magic", "\n".join(self.place_lines(cast)))

    @tag("regression")
    def test_worsening_warns_of_the_abyss_only_where_a_failure_forces_it(self) -> None:
        """Regression for #3771. The roll that moved a character to the second stage said
        the Abyss was seeping in where a failed resist adds nothing. Since #5347 a failed
        second-stage resist forces the place's resonance into the cast whatever the charge
        step kindles, so at a step that kindles none the warning stays, and is true: the next
        failed resist forces the Abyss in."""
        for step in ResonanceChargeStep.objects.all():
            step.kindled_strength = None
            step.save()
        sefa = self.sefa()
        self.enter(sefa)

        cast = self.cast_resisting(sefa, self.briar, "Critical Failure")

        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.assertIn(WORSE_ADDS, self.place_lines(cast))
        since = self.listen(sefa)
        self.cast_resisting(sefa, self.briar, "Failure")
        self.assertIn(FORCED, self.heard(sefa, since))

    def test_a_celestial_success_does_no_harm(self) -> None:
        orrin = self.orrin()
        self.at_the_second_stage(orrin, self.rebuke)

        cast = self.cast_resisting(orrin, self.rebuke, "Success")

        self.assertFalse(any(line.startswith(HARMED_BY) for line in self.place_lines(cast)))
        self.assertEqual(self.health(orrin), 50)

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_at_low_health_the_harm_knocks_out_and_never_kills(self) -> None:
        seed_survivability_content()
        # The normal knockout roll fails too (demo screen 3), forced through its difficulty.
        vitals_config = get_vitals_consequence_config()
        # Level 1 against one rank higher is a Failure on these charts. 0 is the scene's own
        # level, which is 1 with none declared (#5405).
        vitals_config.knockout_base_difficulty_level = 0
        vitals_config.knockout_scaling_per_percent_tenths = 0
        vitals_config.save(
            update_fields=["knockout_base_difficulty_level", "knockout_scaling_per_percent_tenths"]
        )
        orrin = self.orrin(level=1, health=14)
        self.at_the_second_stage(orrin, self.rebuke)

        since = self.listen(orrin)

        cast = self.cast_resisting(orrin, self.rebuke, "Critical Failure")

        expected = resisted("Critical Failure", HARMED_TO_ONE, UNCONSCIOUS)
        self.assertEqual(self.place_lines(cast), expected)
        self.assertEqual(self.card_styles(cast), ["plain", "harm", "strong", "muted"])
        self.assertPlaceLines(orrin, since, expected)
        self.assertEqual(self.health(orrin), 1)
        vitals = CharacterVitals.objects.get(character_sheet=orrin.sheet_data)
        self.assertEqual(vitals.life_state, CharacterLifeState.ALIVE)
        self.assertIsNone(vitals.died_at)
        self.assertIn(UNCONSCIOUS_CONDITION_NAME, self.carried(orrin))
        self.assertNotIn(BLEED_OUT_SEED_TEMPLATE_NAME, self.carried(orrin))
        self.assertNotIn("Devoured Grace", self.carried(orrin))


# 5 -----------------------------------------------------------------------------------


class ReflexiveAndDeliberate(_PlaceWorld, _TheCellar):
    """Verification 5 in a charged cellar: an automatic dodge and the automatic defensive pull
    roll nothing; a chosen move and a declared pull roll."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        AffinityInteraction.objects.clear_cache()
        self.author_place_world()
        self.charge(self.room, self.dread, 60)
        self.cast_check = self.blink_step.action_template.check_type
        self.penalise(self.cast_check)
        self.blink_step.gift.resonances.add(self.yearning)
        self.ondrelle = self.fighter("Ondrelle", at=self.doorway, blinks=True)
        self.give_aura(self.ondrelle, celestial=0, primal=100, abyssal=0)
        self.raise_to_level(self.ondrelle, 20)

    def strand(self):
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
        ThreadPullEffectFactory(
            target_kind=TargetKind.TECHNIQUE,
            resonance=self.yearning,
            tier=1,
            min_thread_level=0,
            as_flat_bonus=True,
            flat_bonus_amount=2,
        )
        CharacterResonanceFactory(
            character_sheet=self.ondrelle.sheet_data, resonance=self.yearning, balance=10
        )
        return ThreadFactory(
            owner=self.ondrelle.sheet_data,
            resonance=self.yearning,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.blink_step,
            level=10,
            name="Step Strand",
        )

    def technique_modifiers(self, seen: list[Roll]) -> list[int]:
        return [r.extra_modifiers for r in seen if r.check_type == self.cast_check.pk]

    def test_an_automatic_dodge_rolls_nothing_and_takes_no_penalty(self) -> None:
        self.blade("Archer", at=self.gallery)
        self.force(self.ondrelle, "Critical Failure")
        since = self.listen(self.ondrelle)

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            resolve_round(
                self.encounter,
                defense_check_fn=RecordingRoll(2),
                offense_check_fn=_clean_cast,
            )

        self.assertEqual(self.resists(seen), [])
        self.assertEqual(self.technique_modifiers(seen), [0])
        self.assertEqual(self.fatigue(self.ondrelle), 0)
        self.assertPlaceLines(self.ondrelle, since, [])

    def test_a_declared_pull_rolls_when_it_is_paid(self) -> None:
        strand = self.strand()
        self.force(self.ondrelle, "Success")
        since = self.listen(self.ondrelle)

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            result = self.web(
                self.ondrelle, "combat_pull", pull_tier=1, pull_thread_ids=[strand.pk]
            )

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(len(self.resists(seen)), 1)
        self.assertEqual(self.fatigue(self.ondrelle), 3)
        # A pull with no cast of its own reads the result, the stage and the fatigue.
        self.assertPlaceLines(self.ondrelle, since, resisted("Success", UNCHANGED))

    def test_the_automatic_defensive_pull_rolls_nothing(self) -> None:
        self.strand()
        told = self.web(self.ondrelle, "dodge_settings", auto_pull=True, pull_tier=1)
        self.assertTrue(told.detail.success, told.detail.message)
        self.blade("Archer", at=self.gallery)
        self.force(self.ondrelle, "Critical Failure")
        since = self.listen(self.ondrelle)

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            resolve_round(
                self.encounter,
                defense_check_fn=RecordingRoll(2),
                offense_check_fn=_clean_cast,
            )

        self.assertTrue(CombatPull.objects.filter(round_number=1).exists())
        self.assertEqual(self.resists(seen), [])
        self.assertEqual(self.fatigue(self.ondrelle), 0)
        self.assertPlaceLines(self.ondrelle, since, [])


class AChosenMoveIsDeliberate(_PlaceWorld, _HedgedCellar):
    """Verification 5: a blink she chooses on her turn rolls the resist, and its technique
    roll takes the place penalty (assumption 16)."""

    def setUp(self) -> None:
        super().setUp()
        AffinityInteraction.objects.clear_cache()
        self.author_place_world()
        self.charge(self.room, self.dread, 60)
        self.cast_check = self.blink_step.action_template.check_type
        self.penalise(self.cast_check)
        self.blink_step.gift.resonances.add(self.yearning)

    def test_the_blink_rolls_the_resist_and_takes_the_penalty(self) -> None:
        ondrelle = self.fighter("Ondrelle", at=self.doorway)
        self.give_aura(ondrelle, celestial=0, primal=100, abyssal=0)
        self.raise_to_level(ondrelle, 20)
        self.force(ondrelle, "Success")
        since = self.listen(ondrelle)

        # The hedged cellar stands in for the technique roll; this journey reads the real one.
        with (
            patch.object(movement_use, "roll_technique", REAL_TECHNIQUE_ROLL),
            self.rolls() as seen,
            self.captureOnCommitCallbacks(execute=True),
        ):
            result = self.web(ondrelle, "move_to_position", position_id=self.stage.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(len(self.resists(seen)), 1)
        self.assertEqual(
            [r.extra_modifiers for r in seen if r.check_type == self.cast_check.pk], [-5]
        )
        self.assertEqual(self.fatigue(ondrelle), 3)
        self.assertPlaceLines(ondrelle, since, resisted("Success", UNCHANGED))


class AnEnchantedStrikeIsDeliberate(_PlaceWorld, _ThrowingField):
    """Verification 5: a declared enchanted strike rolls the resist, and its technique roll
    takes the place penalty (assumption 16)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_tables_only()  # the landed strike is read off the level tables (#5424)

    def setUp(self) -> None:
        super().setUp()
        self.author_place_world()
        self.charge(self.steading, self.dread, 60)
        self.technique = self.wreathe_the_blade()
        self.technique.gift.resonances.add(self.yearning)
        self.cast_check = self.technique.action_template.check_type
        self.penalise(self.cast_check)
        self.give_aura(self.hobb, celestial=0, primal=100, abyssal=0)
        self.raise_to_level(self.hobb, 20)

    def test_the_strike_rolls_the_resist_and_its_technique_roll_is_penalised(self) -> None:
        self.telnet(
            self.hobb, "strike/thrown Bandit archer with parrying dagger using wreathe the blade"
        )
        self.force(self.hobb, "Success")
        since = self.listen(self.hobb)

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter)

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertEqual(
            [r.extra_modifiers for r in seen if r.check_type == self.cast_check.pk], [-5]
        )
        self.assertEqual(self.fatigue(self.hobb), 3)
        self.assertPlaceLines(self.hobb, since, resisted("Success", UNCHANGED))


# 6 -----------------------------------------------------------------------------------


class TheSceneRemembers(_AbyssalPlace):
    """Verification 6: leaving and returning, logging out and in, a new scene starting over,
    and Review Focus 3."""

    def arrive_and_start_a_scene(self, who) -> None:
        # Vesna stays throughout, so the scene is still running when ``who`` comes back.
        self.enter(self.vesna())
        self.enter(who)
        self.assertIn("A scene begins.", self.telnet(who, "scene start"))

    def worsen(self, who) -> None:
        self.assertIn(WORSENS, self.break_free_resisting(who, "Critical Failure"))

    def test_the_stage_stays_through_leaving_and_logging_out(self) -> None:
        sefa = self.sefa()
        self.arrive_and_start_a_scene(sefa)
        self.worsen(sefa)

        self.telnet(sefa, "yard")
        self.assertEqual(self.carried(sefa), set())
        self.telnet(sefa, "reliquary")
        self.assertEqual(self.stage_of(sefa, self.pulled), 2)

        sefa.at_post_unpuppet()
        self.assertIsNone(sefa.location)
        sefa.at_pre_puppet(self.account_of(sefa))
        sefa.at_post_puppet()

        self.assertEqual(sefa.location, self.reliquary)
        self.assertEqual(self.stage_of(sefa, self.pulled), 2)

    def test_a_new_scene_starts_over_for_one_who_stayed(self) -> None:
        sefa = self.sefa()
        self.arrive_and_start_a_scene(sefa)
        self.worsen(sefa)
        remembered = list(
            SceneConditionStage.objects.filter(character_sheet=sefa.sheet_data).values_list(
                "scene_id", flat=True
            )
        )
        self.assertEqual(len(remembered), 1)

        self.assertIn("The scene comes to a close.", self.telnet(sefa, "scene finish"))
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        # The finished scene's rows go with it.
        self.assertFalse(SceneConditionStage.objects.filter(scene_id__in=remembered).exists())
        self.telnet(sefa, "scene start")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1)

    def test_fortified_is_kept_for_the_scene_and_cleared_by_a_new_one(self) -> None:
        hollis = self.hollis()
        self.arrive_and_start_a_scene(hollis)
        self.assertIn(FORTIFIED_LINE, self.break_free_resisting(hollis, "Critical Success"))
        self.assertEqual(self.carried(hollis), {"Fortified Instincts"})
        # #5560: Fortified is the place's to announce. Landing it tells no line of its own.
        self.assertNotTold(hollis, STILL_FORTIFIED)
        self.assertIn(CARD_FORTIFIED, self.card_lines(hollis, self.briar))

        self.telnet(hollis, "yard")
        self.mailbox(hollis).lines.clear()
        self.telnet(hollis, "reliquary")

        self.assertTold(hollis, STILL_FORTIFIED)
        self.assertEqual(self.mailbox(hollis).lines.count(STILL_FORTIFIED), 1)
        self.assertEqual(self.carried(hollis), {"Fortified Instincts"})
        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            self.telnet(hollis, "cast Briar Snare")
        self.assertEqual(self.resists(seen), [])

        self.mailbox(hollis).lines.clear()
        self.telnet(hollis, "scene finish")

        self.assertEqual(self.carried(hollis), {"Pulled Instincts"})
        self.assertEqual(self.stage_of(hollis, self.pulled), 1)
        self.assertTold(hollis, PRIMAL_WARNING)
        self.telnet(hollis, "scene start")
        self.assertEqual(self.carried(hollis), {"Pulled Instincts"})

    def test_with_no_scene_nobody_is_fortified_and_leaving_forgets_the_stage(self) -> None:
        """Review Focus 3, decision 8."""
        sefa = self.sefa()
        self.enter(sefa)

        self.break_free_resisting(sefa, "Critical Success")
        self.assertEqual(self.carried(sefa), {"Pulled Instincts"})
        with self.minutes_later(2):
            self.worsen(sefa)
        with self.minutes_later(4):
            self.assertIn(EASES, self.break_free_resisting(sefa, "Critical Success"))
        with self.minutes_later(6):
            self.worsen(sefa)
        self.assertFalse(SceneConditionStage.objects.exists())

        self.telnet(sefa, "yard")
        self.telnet(sefa, "reliquary")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1)

    def test_a_large_battle_cast_cannot_earn_fortified(self) -> None:
        """Review Focus 3: the battle's own backing scene is not the room's scene."""
        sefa = self.sefa()
        self.enter(sefa)
        self.force(sefa, "Critical Success")
        since = self.listen(sefa)

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            _cast_in_a_battle(sefa, self.briar)

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertHeard(sefa, since, "Resist: Critical Success", NO_PENALTY, FATIGUE)
        self.assertNotIn(FORTIFIED_LINE, self.heard(sefa, since))
        self.assertEqual(self.carried(sefa) & {"Fortified Instincts"}, set())
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertFalse(SceneConditionStage.objects.exists())


def _cast_in_a_battle(character, technique) -> None:
    """``character`` declares ``technique`` in a large battle and the battle resolves it."""
    sheet = character.sheet_data
    battle = create_battle(name="The Siege")
    side = add_side(battle=battle, role=BattleSideRole.ATTACKER)
    participant = enlist_participant(battle=battle, character_sheet=sheet, side=side)
    begin_battle_round(battle=battle)
    declaration = declare_battle_action(
        participant=participant, action_kind=BattleActionKind.SUPPORT, technique=technique
    )
    resolve_battle_technique(declaration=declaration)


# 7 -----------------------------------------------------------------------------------


class _GettingClearCase(_AbyssalPlace):
    """Sefa at the second stage in a running scene, under a worse Resonance Conflict too."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()
        self.conflict_check = CheckTypeFactory(name="Keeping Focus")
        self.conflict = ConditionTemplateFactory(
            name="Resonance Conflict",
            category=ConditionCategoryFactory(self_shakeable=True),
            default_duration_type=DurationType.SCENE,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.conflict_check,
        )

    def in_conflict(self, who) -> None:
        ConditionInstanceFactory(target=who, condition=self.conflict, severity=5)
        who.conditions.invalidate()

    def conflicted_at_the_second_stage(self, who) -> None:
        self.enter(who)
        self.cast_resisting(who, self.briar, "Critical Failure")
        self.in_conflict(who)

    def assertConflictUntouched(self, who) -> None:  # noqa: N802 - unittest style
        self.assertEqual(self.instance(who, self.conflict).severity, 5)


class BreakingFree(_GettingClearCase):
    def test_a_critical_success_moves_one_level_at_a_time(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        before = self.fatigue(sefa)

        self.assertEqual(
            self.break_free_resisting(sefa, "Critical Success"),
            broke_free("Critical Success", EASES),
        )

        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertEqual(self.fatigue(sefa) - before, 3)
        self.assertConflictUntouched(sefa)
        self.assertRegex(self.break_free(sefa), BREAK_FREE_SPENT)
        with self.minutes_later(2):
            self.assertEqual(
                self.break_free_resisting(sefa, "Critical Success"),
                broke_free("Critical Success", FORTIFIED_LINE),
            )
        self.assertIsNone(self.stage_of(sefa, self.pulled))
        self.assertIsNotNone(self.instance(sefa, self.fortified_instincts))

    def test_a_success_or_a_failure_holds_and_a_critical_failure_worsens(self) -> None:
        for index, result in enumerate(("Success", "Partial Success", "Failure")):
            with self.subTest(result=result):
                who = self.sefa(f"Holder{index}")
                self.conflicted_at_the_second_stage(who)

                self.assertEqual(
                    self.break_free_resisting(who, result), broke_free(result, UNCHANGED)
                )

                self.assertEqual(self.stage_of(who, self.pulled), 2)
                self.assertConflictUntouched(who)
        sefa = self.sefa()
        self.enter(sefa)

        self.force(sefa, "Critical Failure")
        with self.captureOnCommitCallbacks(execute=True):
            outcome = self.web(sefa, "break_free", condition_name="Pulled Instincts")

        # A Critical Failure reaches the web as a failure, with its result name.
        self.assertFalse(outcome.detail.success)
        self.assertEqual(outcome.detail.message, broke_free("Critical Failure", WORSENS))
        self.assertEqual(outcome.detail.data["result_name"], "Critical Failure")
        self.assertEqual(outcome.detail.data["lines"], [WORSENS])
        self.assertEqual(self.stage_of(sefa, self.pulled), 2)

    def test_the_typed_break_free_reaches_the_named_condition(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.force(sefa, "Critical Success")

        told = self.telnet(sefa, "breakfree Pulled Instincts")

        self.assertIn(EASES, told)
        self.assertConflictUntouched(sefa)


class RallyingOutOfAFight(_GettingClearCase):
    def setUp(self) -> None:
        super().setUp()
        self.helper = self.vesna("Orrin", room=self.reliquary)

    def rally(self, ally, result: str, condition=None):
        self.force(self.helper, result)
        with self.captureOnCommitCallbacks(execute=True):
            return self.web(
                self.helper,
                "rally",
                target_persona_id=ally.sheet_data.primary_persona.pk,
                condition_id=(condition or self.pulled).pk,
            )

    def test_the_menu_offers_each_condition_and_a_landed_rally_moves_the_one_chosen(
        self,
    ) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        menu = self.api(self.account_of(self.helper)).get(
            f"/api/actions/characters/{self.helper.pk}/personas/"
            f"{sefa.sheet_data.primary_persona.pk}/menu/"
        )
        self.assertEqual(menu.status_code, 200, menu.content)
        item = next(item for item in menu.json()["items"] if item["key"] == "rally")
        self.assertCountEqual(
            [(row["name"], row["stage_name"]) for row in item["conditions"]],
            [("Pulled Instincts", "Overrun"), ("Resonance Conflict", None)],
        )

        result = self.rally(sefa, "Success")

        # One Rally eases every hold (owner ruling 2026-11-30): the conflict by its row too.
        self.assertEqual(
            result.detail.message,
            "Your Rally succeeds. Sefa is readier to break free of Resonance Conflict. "
            "Sefa's Pulled Instincts eases to Uneasy.",
        )
        self.assertTold(sefa, "Orrin rallies you. Pulled Instincts eases to Uneasy.")
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertConflictUntouched(sefa)
        # Once a minute outside turns, and apart from her own Break Free (rule 21).
        again = self.rally(sefa, "Success")
        self.assertFalse(again.detail.success)
        self.assertRegex(again.detail.message, RALLY_SPENT)
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertEqual(
            self.break_free_resisting(sefa, "Failure"), broke_free("Failure", UNCHANGED)
        )
        with self.minutes_later(2):
            result = self.rally(sefa, "Success")
        self.assertEqual(
            result.detail.message,
            "Your Rally succeeds. Sefa is readier to break free of Resonance Conflict. "
            "Sefa is Fortified against Pulled Instincts for the rest of the scene.",
        )
        self.assertTold(
            sefa,
            "Orrin rallies you. You are Fortified against Pulled Instincts "
            "for the rest of the scene.",
        )
        self.assertIsNotNone(self.instance(sefa, self.fortified_instincts))

    def test_a_failed_rally_moves_nothing_and_never_worsens(self) -> None:
        for index, result in enumerate(("Failure", "Critical Failure")):
            with self.subTest(result=result):
                who = self.sefa(f"Ally{index}")
                self.enter(who)

                failed = self.rally(who, result)

                self.assertFalse(failed.detail.success)
                self.assertEqual(failed.detail.message, RALLY_MISSED)
                self.assertEqual(self.stage_of(who, self.pulled), 1)
                self.assertNotTold(who, "rallies you")


class _PlaceFightCase(_GettingClearCase):
    """A fight in the Reliquary: Hollis, who knows Grave Lash, and Gristle to hit."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_tables_only()  # Gristle's blow is read off the level tables (#5424)

    def setUp(self) -> None:
        super().setUp()
        self.strike = TechniqueFactory(
            name="Grave Lash",
            gift=self.grip.gift,
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Grave Lash effect", base_power=5),
            action_category=ActionCategory.PHYSICAL,
            action_template=ensure_technique_cast_content(),
        )
        self.helper = self.vesna("Hollis", room=self.reliquary)
        grant_technique(self.helper.sheet_data.primary_persona, self.strike)
        tuning = SurgeTuningFactory(
            trigger_kind=SurgeTriggerKind.RALLIED, check_type=self.resist_check
        )
        for outcome in ("Partial Success", "Success"):
            SurgeDegreeBandFactory(
                tuning=tuning, outcome=ensure_canonical_check_outcome(outcome), intensity=1
            )
        SocialManeuverConfigFactory(
            rally_success_condition=ConditionTemplateFactory(name="Heartened")
        )

    def fight(self, *fighters) -> None:
        # The fight runs in the room's scene, as every encounter a player or GM starts does;
        # the factory's default would open a second active scene in the room (#5403).
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            risk_level=RiskLevel.MODERATE,
            room=self.reliquary,
            scene=self.scene,
            pace_mode=PaceMode.MANUAL,
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        self.gristle = CombatOpponentFactory(
            encounter=self.encounter,
            name="Gristle",
            tier=OpponentTier.MOOK,
            health=5000,
            max_health=5000,
            threat_pool=pool,
        )
        for fighter in fighters:
            add_participant(self.encounter, fighter.sheet_data)
        self.next_round()

    def next_round(self) -> None:
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def resolve(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter, offense_check_fn=_clean_cast)

    def declare_main_action_and_rally(self, result: str):
        self.telnet(self.helper, "cast Grave Lash at Gristle")
        self.force(self.helper, result)
        self.telnet(self.helper, "combat rally Sefa")
        return CombatRoundAction.objects.get(
            participant__character_sheet=self.helper.sheet_data,
            round_number=self.encounter.round_number,
        )

    def gristle_health(self) -> int:
        return CombatOpponent.objects.filter(pk=self.gristle.pk).values_list("health", flat=True)[0]


class RallyingInAFight(_PlaceFightCase):
    """The combat Rally takes only the social action (rule 11)."""

    def test_a_landed_rally_moves_the_worse_condition_and_the_main_action_still_resolves(
        self,
    ) -> None:
        """One Rally eases every hold on her (owner ruling 2026-11-30): each place condition
        one level, and the conflict by the Rally row (a bonus to her next Break Free)."""
        sefa = self.caster("Sefa", celestial=40, primal=40, abyssal=20)
        self.enter(sefa)
        self.cast_resisting(sefa, self.rebuke, "Critical Failure")
        self.in_conflict(sefa)
        self.fight(sefa, self.helper)

        action = self.declare_main_action_and_rally("Success")
        self.assertEqual(action.focused_action, self.strike)
        self.assertIsNotNone(action.rally_target)
        self.resolve()

        self.assertEqual(self.stage_of(sefa, self.beset), 1)
        self.assertIsNotNone(self.instance(sefa, self.fortified_instincts))
        self.assertConflictUntouched(sefa)
        self.assertTold(
            sefa,
            "Hollis rallies you. Beset Grace eases to Uneasy. You are Fortified against "
            "Pulled Instincts for the rest of the scene.",
        )
        self.assertTold(
            self.helper,
            "Your Rally succeeds. Sefa is readier to break free of Resonance Conflict. Sefa's "
            "Beset Grace eases to Uneasy. Sefa is Fortified against Pulled Instincts for the "
            "rest of the scene.",
        )
        self.assertLess(self.gristle_health(), 5000)

    def test_a_failed_rally_moves_nothing_and_the_main_action_still_resolves(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa, self.helper)

        self.declare_main_action_and_rally("Failure")
        self.resolve()

        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.assertNotTold(sefa, "rallies you")
        self.assertTold(self.helper, RALLY_MISSED)
        self.assertLess(self.gristle_health(), 5000)

    def test_break_free_in_a_fight_is_once_a_turn_and_costs_no_turn(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa, self.helper)

        self.assertEqual(
            self.break_free_resisting(sefa, "Critical Success"),
            broke_free("Critical Success", EASES),
        )
        self.assertEqual(self.break_free(sefa), BREAK_FREE_SPENT_THIS_TURN)
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.force(sefa, "Success")
        told = self.telnet(sefa, "cast Briar Snare")
        self.assertTrue(
            CombatRoundAction.objects.filter(
                participant__character_sheet=sefa.sheet_data, focused_action=self.briar
            ).exists(),
            told,
        )
        self.resolve()
        self.next_round()

        self.assertEqual(
            self.break_free_resisting(sefa, "Critical Success"),
            broke_free("Critical Success", FORTIFIED_LINE),
        )


class TreatingAPlaceCondition(_GettingClearCase):
    """A healing technique or a treatment moves one level, at the place's difficulty."""

    def setUp(self) -> None:
        super().setUp()
        self.treatment = TreatmentTemplateFactory(
            name="Quiet Hearth",
            target_condition=self.pulled,
            target_kind=TreatmentTargetKind.PRIMARY,
            check_type=self.resist_check,
            target_difficulty_level=0,
            reduction_on_crit=5,
            reduction_on_success=5,
            reduction_on_partial=5,
            once_per_scene_per_helper=False,
        )
        self.healer = self.vesna("Hollis", room=self.reliquary)
        self.hearth = TechniqueFactory(
            name="Quiet Hearth",
            gift=self.grip.gift,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.template,
        )
        TechniqueTreatment.objects.create(
            technique=self.hearth,
            treatment_template=self.treatment,
            target_kind="ally",
            minimum_success_level=1,
        )
        grant_technique(self.healer.sheet_data.primary_persona, self.hearth)

    def join_the_scene(self, *characters) -> None:
        for who in characters:
            self.scene.participations.get_or_create(account=self.account_of(who))

    def heal(self, patient, result: str) -> str:
        """Hollis casts the healing technique at ``patient``, both already in the scene; what
        Hollis was told."""
        self.join_the_scene(patient, self.healer)
        return self.cast_the_hearth(patient, result)

    def cast_the_hearth(self, patient, result: str) -> str:
        """Hollis casts the healing technique at ``patient``; what Hollis was told."""
        self.force(self.healer, result)
        self.mailbox(self.healer).lines.clear()
        with self.captureOnCommitCallbacks(execute=True):
            outcome = self.web(
                self.healer,
                "cast_technique",
                technique_id=self.hearth.pk,
                target_persona_id=patient.sheet_data.primary_persona.pk,
            )
        self.assertTrue(outcome.detail.success, outcome.detail.message)
        return f"{outcome.detail.message}\n{self.said(self.healer)}"

    def test_a_healing_technique_moves_one_level_however_much_it_offers(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)

        self.heal(sefa, "Success")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertIsNone(self.instance(sefa, self.fortified_instincts))
        self.assertConflictUntouched(sefa)

        self.heal(sefa, "Success")

        self.assertIsNone(self.stage_of(sefa, self.pulled))
        self.assertIsNotNone(self.instance(sefa, self.fortified_instincts))

    def test_a_healing_that_misses_the_places_difficulty_moves_nothing(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)

        since = self.listen(sefa)
        told = self.heal(sefa, "Failure")

        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.assertConflictUntouched(sefa)
        # Neither is told that anything eased.
        self.assertNotIn("Your treatment succeeds.", told)
        self.assertNotIn(" eases", told)
        # The patient is told the treatment failed (#5363), and nothing says it eased.
        theirs = "\n".join(self.heard(sefa, since))
        self.assertIn("Hollis treats you with Quiet Hearth. The treatment fails.", theirs)
        self.assertNotIn(" eases", theirs)

    def test_the_healing_tells_both_of_them_what_it_eased(self) -> None:
        """Demo screen 4: "Hollis uses a healing technique on Sefa"."""
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)

        told = self.heal(sefa, "Success")

        self.assertIn("Your treatment succeeds. Sefa's Pulled Instincts eases to Uneasy.", told)
        self.assertTold(
            sefa, "Hollis treats you with Quiet Hearth. Pulled Instincts eases to Uneasy."
        )

    @tag("regression")
    def test_healing_works_between_two_characters_who_have_cast_and_never_posed(self) -> None:
        """Regression for #3771. A cast takes part in the scene, so a healer and a patient who
        have only cast are healer and patient."""
        sefa = self.sefa()
        # Sefa's own cast is the only thing she does in the scene, and the healing cast is
        # the only thing Hollis does.
        self.conflicted_at_the_second_stage(sefa)

        told = self.cast_the_hearth(sefa, "Success")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1, told)
        self.assertIn("Your treatment succeeds. Sefa's Pulled Instincts eases to Uneasy.", told)
        self.assertTold(
            sefa, "Hollis treats you with Quiet Hearth. Pulled Instincts eases to Uneasy."
        )

    @tag("regression")
    def test_healing_a_patient_who_has_taken_no_part_tells_the_healer(self) -> None:
        """Regression for #3771. Arriving takes no part in a scene: the healing is refused,
        and the healer is told."""
        sefa = self.sefa()
        self.enter(sefa)
        since = self.listen(sefa)

        told = self.cast_the_hearth(sefa, "Success")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1, told)
        self.assertIsNone(self.instance(sefa, self.fortified_instincts))
        self.assertIn("You cannot attempt this treatment right now.", told)
        self.assertNotIn(
            "You cannot attempt this treatment right now.", "\n".join(self.heard(sefa, since))
        )
        self.assertFalse(self.scene.participations.filter(account=self.account_of(sefa)).exists())

    def test_a_cast_from_outside_the_room_is_refused_and_takes_no_part(self) -> None:
        """A caster names a running scene only from its room."""
        outsider = self.vesna("Wren", room=self.yard)

        response = self.api(self.account_of(outsider)).post(
            CAST_URL,
            {
                "scene": self.scene.pk,
                "initiator_persona": outsider.sheet_data.primary_persona.pk,
                "technique_id": self.grip.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 404, response.data)
        self.assertFalse(
            self.scene.participations.filter(account=self.account_of(outsider)).exists()
        )

    def test_a_treat_offer_moves_one_level(self) -> None:
        self.seed_social_engagement()
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.join_the_scene(sefa, self.healer)
        self.assertIn("You offer to treat Sefa for", self.telnet(self.healer, "treat Sefa=1"))
        self.force(self.healer, "Success")
        healer_since, patient_since = self.listen(self.healer), self.listen(sefa)

        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(sefa, "accept")

        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        self.assertConflictUntouched(sefa)
        self.assertHeard(
            self.healer,
            healer_since,
            "Your treatment succeeds. Sefa's Pulled Instincts eases to Uneasy.",
        )
        self.assertHeard(
            sefa,
            patient_since,
            "Hollis treats you with Quiet Hearth. Pulled Instincts eases to Uneasy.",
        )

    @tag("regression")
    def test_a_treat_offer_that_earns_fortified_is_accepted_on_the_web(self) -> None:
        """Regression for #3771. Becoming Fortified deletes the place condition, and the
        offer that earned it still resolves."""
        self.seed_social_engagement()
        sefa = self.sefa()
        self.enter(sefa)
        self.join_the_scene(sefa, self.healer)
        self.assertIn("You offer to treat Sefa for", self.telnet(self.healer, "treat Sefa=1"))
        offer = SceneActionRequest.objects.get(
            initiator_persona__character_sheet=self.healer.sheet_data
        )
        self.force(self.healer, "Success")

        with self.captureOnCommitCallbacks(execute=True):
            accepted = self.api(self.account_of(sefa)).post(
                reverse("sceneactionrequest-respond", args=[offer.pk]),
                {"decision": "accept"},
                format="json",
                headers={"X-Character-ID": str(sefa.pk)},
            )

        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertIsNone(self.instance(sefa, self.pulled))
        self.assertIsNotNone(self.instance(sefa, self.fortified_instincts))
        offer = SceneActionRequest.objects.get(pk=offer.pk)
        self.assertEqual(offer.status, ActionRequestStatus.RESOLVED)
        self.assertIsNone(offer.target_condition_instance_id)
        self.assertEqual(offer.target_condition_name, self.pulled.name)
        # The deletion settled this very offer; it is not another healer's lapsed one (#5363).
        self.assertNotTold(self.healer, "has ended")

    def test_a_treat_offer_that_misses_tells_nobody_it_eased(self) -> None:
        self.seed_social_engagement()
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.join_the_scene(sefa, self.healer)
        self.telnet(self.healer, "treat Sefa=1")
        self.force(self.healer, "Failure")
        healer_since, patient_since = self.listen(self.healer), self.listen(sefa)

        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(sefa, "accept")

        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.assertConflictUntouched(sefa)
        for who, since in ((self.healer, healer_since), (sefa, patient_since)):
            told = "\n".join(self.heard(who, since) + self.mailbox(who).rows)
            self.assertNotIn(" eases", told)
            self.assertIn("The treatment has no effect.", told)


# 8 -----------------------------------------------------------------------------------


class KindlingInAPlace(_AbyssalPlace):
    """Verification 8: the panel, the kinds of source, and a Compulsion after a pose."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()
        self.faint_room = self.make_room("The Side Chapel")
        self.charge(self.faint_room, self.dread, 1)
        self.sefa_here = self.sefa()
        CharacterResonanceFactory(character_sheet=self.sefa_here.sheet_data, resonance=self.dread)
        self.sefa_here.sheet_data.__dict__.pop("cached_resonances", None)

    def dread_row(self) -> dict:
        response = self.api(self.account_of(self.sefa_here)).get(
            KINDLED_URL, {"character_sheet": self.sefa_here.sheet_data.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return next(row for row in response.json()["results"] if row["name"] == "Dread")

    def somebody_badly_hurt(self, name: str, room) -> None:
        self.caster(name, abyssal=100, room=room, health=10)

    def test_a_stronger_room_kindles_more_strongly(self) -> None:
        self.assertFalse(self.dread_row()["kindled"])

        self.enter(self.sefa_here, self.faint_room)
        faint = self.dread_row()
        self.enter(self.sefa_here, self.reliquary)
        heavy = self.dread_row()

        self.assertEqual((faint["strength_name"], heavy["strength_name"]), ("Faint", "Strong"))
        self.assertEqual(heavy["reasons"], [KINDLED_REASON])

    def test_a_second_kind_of_source_adds_and_a_second_source_of_one_kind_does_not(
        self,
    ) -> None:
        KindlingSituationFactory(
            resonance=self.dread, situation=Situation.SOMEONE_IN_TROUBLE, strength=1
        )
        self.enter(self.sefa_here, self.faint_room)
        self.assertEqual(self.dread_row()["strength_name"], "Faint")

        self.somebody_badly_hurt("Brannoc", self.faint_room)
        one = self.dread_row()
        self.somebody_badly_hurt("Ysolt", self.faint_room)
        two = self.dread_row()

        self.assertEqual((one["strength_name"], two["strength_name"]), ("Strong", "Strong"))
        self.assertIn(KINDLED_REASON, one["reasons"])
        self.assertEqual(len(one["reasons"]), 2)

    def test_a_compulsion_shows_after_a_pose_in_the_place(self) -> None:
        compulsion = author_compulsion_condition(self.cast_check, penalty=-3)
        self.dread.impulse_text = "You want to use Dread here."
        self.dread.save(update_fields=["impulse_text"])
        sefa = self.sefa_here
        # The impulse's words reach only a character somebody is connected to.
        self.connect_telnet(sefa)
        stage_two = self.dread.corruption_condition_templates.get().stages.get(stage_order=2)
        held = CharacterResonance.objects.get(character_sheet=sefa.sheet_data, resonance=self.dread)
        held.corruption_current = stage_two.severity_threshold
        held.save(update_fields=["corruption_current"])
        ConditionInstanceFactory(
            target=sefa,
            condition=stage_two.condition,
            current_stage=stage_two,
            severity=stage_two.severity_threshold,
        )
        sefa.conditions.invalidate()
        pull = "Your Dread pulls at you. Until you give in to it here, it clouds what you do."
        told = self.telnet(sefa, "pose waits outside.")
        self.assertNotIn(pull, told)
        self.assertIsNone(self.instance(sefa, compulsion))
        self.enter(sefa, self.reliquary)

        told = self.telnet(sefa, "pose steadies herself.")

        self.assertIn(pull, told)
        self.assertIsNotNone(self.instance(sefa, compulsion))
        self.assertIn("Compulsion: Dread", [row["name"] for row in self.conditions_listed(sefa)])


# 9 -----------------------------------------------------------------------------------


class ReplacedBehaviour(_AbyssalPlace):
    """Verification 9: the battle penalty, no aligned line or boon, no backfire, and a
    Celestial place as on main."""

    def setUp(self) -> None:
        super().setUp()
        self.shrine = self.make_room("The Quiet Shrine")
        self.charge(self.shrine, self.lantern_light, 60)
        CheckTypeFactory(name=ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME)
        # A backfire staff wrote before the place conditions existed, on the pairing that
        # now has one.
        self.celestial_pairing.consequence_pool = self.backfire("Hallowed Burn")
        self.celestial_pairing.save()
        # The Celestial place: aligned for its own, hostile to the Abyss, no place condition.
        celestial_home = AffinityInteractionFactory(
            source_affinity=self.celestial,
            environment_affinity=self.celestial,
            valence=ResonanceValence.ALIGNED,
            kind=AffinityInteractionKind.AMPLIFY,
        )
        AffinityInteractionFactory(
            source_affinity=self.abyssal,
            environment_affinity=self.celestial,
            valence=ResonanceValence.OPPOSED,
            kind=AffinityInteractionKind.REJECT,
            consequence_pool=self.backfire("Shrine Burn"),
        )
        for pairing, name in ((self.abyssal_pairing, "Gloom Boon"), (celestial_home, "Grace Boon")):
            ResonanceAlignmentBoonTier.objects.create(
                affinity_interaction=pairing,
                min_magnitude=1,
                condition_template=ConditionTemplateFactory(name=name),
            )
        AffinityInteraction.objects.clear_cache()
        ResonanceAlignmentBoonTier.objects.clear_cache()

    @staticmethod
    def backfire(condition_name: str):
        """A pool in which every result lays ``condition_name`` on the caster."""
        pool = ConsequencePoolFactory(name=condition_name)
        burn = ConditionTemplateFactory(name=condition_name)
        for result in _RANKS_ABOVE:
            consequence = ConsequenceFactory(
                outcome_tier=ensure_canonical_check_outcome(result),
                label=f"{condition_name} {result}",
            )
            ConsequenceEffectFactory(
                consequence=consequence,
                effect_type=EffectType.APPLY_CONDITION,
                condition_template=burn,
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        return pool

    @staticmethod
    def environment_lines(cast: dict) -> list[dict]:
        return [
            entry
            for entry in cast["power_ledger"]["entries"]
            if entry["stage"] == PowerStage.ENVIRONMENT
        ]

    def test_an_abyssal_cast_there_has_no_aligned_line_and_no_aligned_boon(self) -> None:
        self.scene = self.run_a_scene()
        vesna = self.vesna()
        self.enter(vesna)

        cast = self.cast(vesna, self.grip)

        self.assertEqual(self.environment_lines(cast), [])
        self.assertNotIn("Gloom Boon", self.carried(vesna))

    def test_a_celestial_cast_there_is_not_followed_by_a_backfire(self) -> None:
        self.scene = self.run_a_scene()
        orrin = self.orrin()
        self.enter(orrin)

        self.cast_resisting(orrin, self.rebuke, "Success")

        self.assertNotIn("Hallowed Burn", self.carried(orrin))

    def test_a_celestial_place_keeps_its_aligned_line_boon_and_backfire(self) -> None:
        self.scene = self.run_a_scene(self.shrine)
        orrin = self.caster("Orrin", celestial=100)
        vesna = self.vesna()
        self.enter(orrin, self.shrine)
        self.enter(vesna, self.shrine)
        self.assertIn("Grace Boon", self.carried(orrin))
        self.assertEqual(self.carried(vesna), set())

        blessed = self.cast(orrin, self.rebuke)
        self.cast(vesna, self.grip)

        self.assertEqual(len(self.environment_lines(blessed)), 1)
        self.assertIn("Shrine Burn", self.carried(vesna))

    def test_a_battle_cast_roll_takes_the_place_penalty(self) -> None:
        orrin = self.orrin()
        plain_caster = self.orrin("Outside")
        self.enter(orrin)
        modifiers = []
        told = []
        for who in (plain_caster, orrin):
            self.force(who, "Success")
            since = self.listen(who)
            with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
                _cast_in_a_battle(who, self.briar)
            (roll,) = [r for r in seen if r.check_type == self.cast_check.pk]
            modifiers.append(roll.extra_modifiers)
            told.append([line for line in self.heard(who, since) if is_place_line(line)])

        self.assertEqual(modifiers[1] - modifiers[0], -5)
        self.assertEqual(told, [[], resisted("Success", UNCHANGED)])


# 10 ----------------------------------------------------------------------------------


class ReadingARoomsCharge(ResonanceCacheIsolationMixin, JourneyCase):
    """Maren holds Dread; Tobias holds nothing the chapel is charged with until Magesight."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        _celestial, _primal, abyssal = ensure_canonical_affinities()
        seed_resonance_charge_tuning()
        self.dread = ResonanceFactory(name="Dread", affinity=abyssal)
        self.chapel = self.make_room("The Ashen Chapel")
        _PlaceWorld.charge(self.chapel, self.dread, 100)
        self.yard = self.make_room("The Yard")
        self.maren = self.visitor("Maren")
        self.tobias = self.visitor("Tobias")
        CharacterResonanceFactory(
            character_sheet=self.maren.sheet_data,
            resonance=self.dread,
            balance=5,
            lifetime_earned=5,
        )
        CharacterAnimaFactory(character=self.tobias.sheet_data, current=40, maximum=40)
        CharacterVitals.objects.create(
            character_sheet=self.tobias.sheet_data, health=50, max_health=50, base_max_health=50
        )
        self.scene = SceneFactory(room=self.chapel)
        self.magesight = self._magesight_technique()
        self.enter(self.maren, self.chapel)
        self.enter(self.tobias, self.chapel)

    def visitor(self, name: str):
        character = self.make_player(name, room=self.yard)
        _PlaceWorld.give_aura(character, celestial=40, primal=40, abyssal=20)
        self.watch(character)
        return character

    def enter(self, who, room) -> None:
        self.assertTrue(who.move_to(room, quiet=True))

    @contextmanager
    def sockets_open(self):
        """Every character is on a web session while the block runs, so room frames are sent."""
        with patch.object(PlayedCharacter, "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            with self.captureOnCommitCallbacks(execute=True):
                yield

    def charge_block(self, who) -> dict:
        """The ``charge`` block of a fresh ``room_state`` frame sent to ``who`` now."""
        with self.sockets_open():
            who.send_room_state()
        frames = [
            kwargs["room_state"] for _a, kwargs in self.mailbox(who).calls if "room_state" in kwargs
        ]
        _args, payload = frames[-1]
        return payload["charge"]

    def _magesight_technique(self):
        pool = ConsequencePoolFactory(name="Magesight")
        tier = CheckOutcomeFactory(name="Success", success_level=1)
        consequence = ConsequenceFactory(outcome_tier=tier, label="Sense one")
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.REVEAL_PRIMUM,
            primum_reveal=PrimumRevealScope.STRONGEST,
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        technique = make_benign_castable_technique()
        technique.name = "Magesight"
        technique.anima_cost = 1
        technique.save()
        template = technique.action_template
        template.consequence_pool = pool
        template.save(update_fields=["consequence_pool"])
        grant_technique(self.tobias.sheet_data.primary_persona, technique)
        return technique

    def cast_magesight(self) -> None:
        with force_check_outcome(CheckOutcomeFactory(name="Success")):
            response = self.api(self.account_of(self.tobias)).post(
                reverse("sceneactionrequest-cast"),
                {
                    "scene": self.scene.pk,
                    "initiator_persona": self.tobias.sheet_data.primary_persona.pk,
                    "technique_id": self.magesight.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)

    def test_look_lists_every_sensed_resonance_in_one_sentence(self) -> None:
        ruin = ResonanceFactory(name="Ruin", affinity=self.dread.affinity)
        _PlaceWorld.charge(self.chapel, ruin, 1)
        CharacterResonanceFactory(
            character_sheet=self.maren.sheet_data, resonance=ruin, balance=5, lifetime_earned=5
        )

        self.assertIn(
            "You sense Resonance here: Dread ([PLACEHOLDER] charge step 4), "
            "Ruin ([PLACEHOLDER] charge step 1)",
            self.telnet(self.maren, "look"),
        )

    def test_a_character_who_holds_the_resonance_reads_a_band_word_and_no_number(self) -> None:
        block = self.charge_block(self.maren)

        self.assertEqual(
            block["line"], "You sense Resonance here: Dread ([PLACEHOLDER] charge step 4)"
        )
        (row,) = block["sensed"]
        self.assertEqual(row["step_name"], "[PLACEHOLDER] charge step 4")
        # The charge itself (100) is never shown. The resonance's id is a row id, which can
        # be 100 by chance on a fresh database, so it is left out of the check.
        self.assertNotIn("100", str({**block, "sensed": [{**row, "resonance_id": None}]}))
        self.assertIn(
            "You sense Resonance here: Dread ([PLACEHOLDER] charge step 4)",
            self.telnet(self.maren, "look"),
        )

    def test_a_character_who_holds_nothing_reads_no_line_and_no_heading(self) -> None:
        self.assertEqual(self.charge_block(self.tobias), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(self.tobias, "look"))

    def test_a_magesight_check_shows_it_until_she_leaves(self) -> None:
        wick = self.make_player("Wick", room=self.chapel)
        self.watch(wick)
        self.cast_magesight()

        self.assertEqual(
            self.charge_block(self.tobias)["line"],
            "You sense Resonance here: Dread ([PLACEHOLDER] charge step 4)",
        )
        self.assertTrue(self.charge_block(self.tobias)["sensed"][0]["from_sighting"])
        # What Tobias's check showed him is his alone: Wick, in the same room, reads nothing.
        self.assertEqual(self.charge_block(wick), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(wick, "look"))
        self.enter(self.tobias, self.yard)
        self.enter(self.tobias, self.chapel)
        self.assertEqual(self.charge_block(self.tobias)["sensed"], [])
        self.assertFalse(PrimumSighting.objects.filter(resonance__isnull=False).exists())

    def test_renaming_a_band_changes_the_word_on_the_next_look(self) -> None:
        step = ResonanceChargeStep.objects.get(rank=4)
        step.name = "Smothering"
        step.save(update_fields=["name"])

        self.assertEqual(
            self.charge_block(self.maren)["line"], "You sense Resonance here: Dread (Smothering)"
        )


class StaffForms(_PlaceWorld, AdminJourneyCase):
    """Verification 10: the pairing form refuses a condition a place cannot lay."""

    def setUp(self) -> None:
        super().setUp()
        self.author_place_world()
        self.url = reverse("admin:arxii_affinityinteraction_change", args=[self.primal_pairing.pk])

    def save_pairing(self, place, fortified):
        data = self.change_post(self.url)
        data["place_condition"] = str(place.pk)
        data["fortified_condition"] = str(fortified.pk)
        return self.client.post(self.url, data)

    def stored_place(self) -> int:
        return AffinityInteraction.objects.filter(pk=self.primal_pairing.pk).values_list(
            "place_condition_id", flat=True
        )[0]

    def test_a_dispellable_one_stage_power_condition_is_refused(self) -> None:
        dazed = ConditionTemplateFactory(name="Dazed Faith", can_be_dispelled=True)
        ConditionStageFactory(
            condition=dazed, stage_order=1, severity_threshold=1, rounds_to_next=None
        )
        ConditionModifierEffectFactory(condition=dazed)

        response = self.save_pairing(dazed, self.fortified_grace)

        self.assertContains(
            response,
            "Dazed Faith cannot be a place condition: it can be dispelled, it has one stage, "
            "and it changes a power value.",
        )
        self.assertEqual(self.stored_place(), self.pulled.pk)
        sefa = self.make_player("Sefa", room=self.make_room("The Yard"))
        self.give_aura(sefa, celestial=0, primal=100, abyssal=0)
        reliquary = self.make_room("The Reliquary")
        self.charge(reliquary, self.dread, 60)
        sefa.move_to(reliquary, quiet=True)
        self.assertEqual(self.carried(sefa), {"Pulled Instincts"})

    def save_harm(self, harm):
        url = reverse("admin:arxii_affinityinteraction_change", args=[self.celestial_pairing.pk])
        data = self.change_post(url)
        data["harm_condition"] = str(harm.pk)
        return self.client.post(url, data)

    def stored_harm(self) -> int:
        return AffinityInteraction.objects.filter(pk=self.celestial_pairing.pk).values_list(
            "harm_condition_id", flat=True
        )[0]

    def test_a_condition_that_would_not_harm_when_applied_is_refused(self) -> None:
        slow = ConditionTemplateFactory(
            name="Slow Dread",
            default_duration_type=DurationType.ROUNDS,
            resist_check_type=self.resist_check,
        )
        ConditionDamageOverTimeFactory(condition=slow)

        response = self.save_harm(slow)

        for sentence in (
            "Slow Dread cannot be a harm condition: it must last Until Used.",
            "Slow Dread cannot be a harm condition: it has a resist check.",
            "Slow Dread cannot be a harm condition: it has damage-over-time rows.",
            "Slow Dread cannot be a harm condition: it has no trigger on Condition Applied.",
        ):
            self.assertContains(response, sentence)
        self.assertEqual(self.stored_harm(), self.devoured.pk)

    def test_a_sound_harm_condition_saves(self) -> None:
        other = HarmConditionFactory(name="Gnawed Grace")

        response = self.save_harm(other)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.stored_harm(), other.pk)

    def test_required_content_names_a_harming_pairing_with_no_harm_condition(self) -> None:
        detail = "No harm condition on the pairing for Celestial casters in Abyssal places."
        url = reverse("admin_ops_required_content")
        self.assertNotContains(self.client.get(url), detail)
        self.celestial_pairing.harm_condition = None
        self.celestial_pairing.save()

        self.assertContains(self.client.get(url), detail)

    def test_a_sound_condition_pair_saves(self) -> None:
        place, fortified = self.place_condition(
            "Stirred Blood", "Raging", PRIMAL_WARNING, "Fortified Blood"
        )

        response = self.save_pairing(place, fortified)

        self.assertEqual(response.status_code, 302, response.content)
        self.assertEqual(self.stored_place(), place.pk)
