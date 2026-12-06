"""Soulfray variations of the shared boss scenario (#5424, Verification 9).

A Soulfray outcome that can lose the character no longer kills outright. It rolls the one death
check, a failure draws from the staff failure pool (a coma she can be roused from, or death),
and the warning that asks her to accept the risk shows the chance of losing the character. Each
test is a variation of ``BossFightScenarioCase``: the scenario's caster is the frayed character
and her Soulfray ladder is built here, once, from ``<placeholder>`` rows.

The ladder: Fraying holds no pool. Tearing's pool is a quarter kill rows and three quarters safe
rows at every result, and Ripping's is three quarters kill rows. Fatal holds a kill row at every
result, so a draw there always reaches the death check whatever the roll was.
"""

from __future__ import annotations

from django.test import override_settings
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.services import difficulty_points
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import RiskLevel
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    SoulfrayTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionStage
from world.magic.factories import SoulfrayConfigFactory
from world.magic.models import CharacterAnima, CharacterTechnique, SoulfrayConfig
from world.magic.services.soulfray import accumulate_soulfray, get_soulfray_warning
from world.traits.models import CheckOutcome
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals
from world.vitals.seeds import (
    ensure_soulfray_death_failure_pool,
    ensure_unconscious_condition,
)

FRAYING_SEVERITY = 1
TEARING_SEVERITY = 10
RIPPING_SEVERITY = 20
FATAL_SEVERITY = 30
#: Severity a cast adds per point of anima it lacks.
DEFICIT_SCALE = 4


def _pool_of(name: str, rows: list[tuple[CheckOutcome, str, bool, int]]):
    """A consequence pool of ``(tier, label, character_loss, weight)`` rows."""
    pool = ConsequencePoolFactory(name=name)
    for tier, label, character_loss, weight in rows:
        consequence = ConsequenceFactory(
            outcome_tier=tier, label=label, character_loss=character_loss, weight=weight
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    return pool


@override_settings(SEED_SAMPLE_CONTENT=True)  # the death check and Unconscious are authored content
class SoulfrayVariations(BossFightScenarioCase):
    """The scenario's caster, her Soulfray ladder, and the death check behind it."""

    config_pk: int
    stage_pks: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        tiers = list(CheckOutcome.objects.all())
        template = SoulfrayTemplateFactory(has_progression=True)

        def mixed(name: str, kill_weight: int, safe_weight: int):
            rows = []
            for tier in tiers:
                rows.append((tier, f"<placeholder> {name} loss {tier.name}", True, kill_weight))
                rows.append((tier, f"<placeholder> {name} safe {tier.name}", False, safe_weight))
            return _pool_of(f"<placeholder> {name} pool", rows)

        fatal_rows = [(tier, f"<placeholder> fatal loss {tier.name}", True, 1) for tier in tiers]
        ladder = {
            "fraying": (FRAYING_SEVERITY, None),
            "tearing": (TEARING_SEVERITY, mixed("tearing", 1, 3)),
            "ripping": (RIPPING_SEVERITY, mixed("ripping", 3, 1)),
            "fatal": (FATAL_SEVERITY, _pool_of("<placeholder> fatal pool", fatal_rows)),
        }
        stages = {
            name: ConditionStageFactory(
                condition=template,
                name=f"<placeholder> {name}",
                stage_order=order,
                severity_threshold=severity,
                consequence_pool=pool,
            )
            for order, (name, (severity, pool)) in enumerate(ladder.items(), start=1)
        }
        config = SoulfrayConfigFactory(
            deficit_scale=DEFICIT_SCALE,
            resilience_check_type=CheckTypeFactory(name="<placeholder> Soulfray resilience"),
            condition=template,
            death_failure_pool=ensure_soulfray_death_failure_pool(ensure_unconscious_condition()),
        )
        cls.config_pk = config.pk
        cls.stage_pks = {name: stage.pk for name, stage in stages.items()}
        flush_cache()

    # -- the frayed caster ----------------------------------------------------

    def frayed_at(self, stage_name: str):
        """The caster, carrying Soulfray at ``stage_name``'s threshold."""
        stage = ConditionStage.objects.get(pk=self.stage_pks[stage_name])
        ConditionInstanceFactory(
            target=self.caster(),
            condition=stage.condition,
            current_stage=stage,
            severity=stage.severity_threshold,
            rounds_remaining=None,
        )
        return self.caster()

    def config(self) -> SoulfrayConfig:
        return SoulfrayConfig.objects.get(pk=self.config_pk)

    def lethal_fight(self) -> None:
        """Make the boss fight lethal, so Soulfray in it can lose a character."""
        encounter = self.encounter()
        encounter.risk_level = RiskLevel.LETHAL
        encounter.save(update_fields=["risk_level"])

    def push_into_fatal_stage(self, outcome_name: str) -> list:
        """The caster, frayed at Ripping, casts herself past anima 0 into the Fatal stage.

        Every roll lands as ``outcome_name``: the stage draw, which reaches a kill row at any
        result, and then the death check. Returns the checks that were rolled.
        """
        caster = self.frayed_at("ripping")
        anima = CharacterAnima.objects.get(character=caster.sheet_data)
        anima.current = 0
        anima.save(update_fields=["current"])
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome_name)) as rolled:
            accumulate_soulfray(
                character=caster,
                anima=anima,
                deficit=3,
                soulfray_config=self.config(),
                check_result=None,
            )
        return rolled.calls

    def life_state(self) -> str:
        return CharacterVitals.objects.get(character_sheet=self.caster().sheet_data).life_state

    def is_unconscious(self) -> bool:
        return ConditionInstance.objects.filter(
            target=self.caster(), condition__name=UNCONSCIOUS_CONDITION_NAME
        ).exists()

    # -- the warning ------------------------------------------------------------

    def test_soulfray_warning_shows_loss_chance(self) -> None:
        """A deep push shows a loss chance that matches the stage (Verification 9).

        The failure pool is first made a death row at every result, so a kill row of the
        stage draw is the whole loss. Tearing's pool is a quarter kill rows and Ripping's
        three quarters, at every result the roll can land on, so the chances are 25 and 75
        whatever the caster rolls. A stage with no pool shows no chance. The seeded failure
        pool loses her only on a failed death check, so its chance is smaller.
        """
        config = self.config()
        config.death_failure_pool = _pool_of(
            "<placeholder> death at every result",
            [
                (tier, f"<placeholder> lost at {tier.name}", True, 1)
                for tier in CheckOutcome.objects.all()
            ],
        )
        config.save(update_fields=["death_failure_pool"])

        chances = {}
        for name in ("fraying", "tearing", "ripping"):
            ConditionInstance.objects.filter(target=self.caster()).delete()
            self.frayed_at(name)
            chances[name] = get_soulfray_warning(self.caster())

        self.assertEqual(chances["fraying"].loss_chance_line, "")
        self.assertEqual(chances["tearing"].loss_chance_percent, 25)
        self.assertEqual(chances["ripping"].loss_chance_percent, 75)
        self.assertTrue(chances["ripping"].has_death_risk)

    def test_soulfray_warning_with_the_seeded_pool_is_lower(self) -> None:
        """With the seeded failure pool the warning is lower than the draw's own chance: a
        passing death check loses nothing. Ripping's pool is three kill rows in four at every
        result, so a draw reaches the death check 75 times in 100. The seeded pool draws
        death on a Failure or a Critical Failure, which the Hard, Steep, Very Hard, Dire and
        Hopeless result charts all give 45 times in 100 (2 and 43, 3 and 42, 5 and 40, 7 and
        38), so the chance is 75 percent of 45, 33.75, shown as 34."""
        self.frayed_at("ripping")

        warning = get_soulfray_warning(self.caster())

        self.assertEqual(warning.loss_chance_percent, 34)

    def test_the_cast_prompt_names_the_chance(self) -> None:
        """A lethal cast that overspends her anima asks her to accept the risk, and the
        prompt she reads through the cast command carries the chance."""
        self.lethal_fight()
        caster = self.frayed_at("tearing")
        anima = CharacterAnima.objects.get(character=caster.sheet_data)
        anima.current = 0
        anima.glut = 0
        anima.save(update_fields=["current", "glut"])
        self.open_fight()
        technique = CharacterTechnique.objects.filter(character=caster.sheet_data).first().technique

        told = self.telnet(caster, f"cast {technique.name} at {self.boss().name}")

        # Tearing's pool is a quarter kill rows at every result, and the seeded failure pool
        # then loses her on 45 in 100 death checks: 25 percent of 45 is 11.25, shown as 11.
        self.assertIn("Chance of losing the character: 11%", told)
        self.assertIn("accept soulfray", told)

    # -- the death check ----------------------------------------------------------

    def test_failed_death_check_draws_pool(self) -> None:
        """A failed death check draws from the failure pool (Verification 9).

        The caster pushes into the Fatal stage, whose pool holds a kill row at every result.
        Every roll is a Failure, so the death check fails and the pool's death row is drawn.
        """
        self.lethal_fight()

        calls = self.push_into_fatal_stage("Failure")

        self.assertEqual(self.life_state(), CharacterLifeState.DEAD)
        self.assertGreaterEqual(len(calls), 2, "The stage draw and the death check both roll.")

    def test_a_partial_death_check_draws_a_coma(self) -> None:
        """A partial result draws the coma row: she is alive and unconscious."""
        self.lethal_fight()

        self.push_into_fatal_stage("Partial Success")

        self.assertEqual(self.life_state(), CharacterLifeState.ALIVE)
        self.assertTrue(self.is_unconscious())

    def test_a_passed_death_check_loses_nothing(self) -> None:
        """Previously a kill row was a certain death. Now a passed death check leaves her
        alive and awake, because the failure pool has no row for a success."""
        self.lethal_fight()

        self.push_into_fatal_stage("Success")

        self.assertEqual(self.life_state(), CharacterLifeState.ALIVE)
        self.assertFalse(self.is_unconscious())

    def test_the_kill_row_sets_the_death_check_difficulty(self) -> None:
        """The death check meets the level its kill row names, and the vitals base when the
        row names none."""
        self.lethal_fight()
        fatal = ConditionStage.objects.get(pk=self.stage_pks["fatal"])
        for entry in fatal.consequence_pool.entries.select_related("consequence"):
            entry.consequence.death_check_difficulty_level = 3
            entry.consequence.save(update_fields=["death_check_difficulty_level"])

        calls = self.push_into_fatal_stage("Success")

        self.assertEqual(calls[-1].target_difficulty, difficulty_points(3))
