"""Burning resonance when she strains (#4736, slice 7 of #4672).

Ysmay pulls a thread on her technique skill and burns resonance from it to push harder.
The ceiling is half her runtime intensity (StrainConfig.burn_per_intensity 0.50, a
technique of intensity 20, so 10); a strain check picks how much of the request she
reaches (StrainBurnReach: Critical Failure 0%, Failure 25%, Partial 50%, Success 75%,
Critical Success 100%); she is debited only what she reached, and is told so.

Hand-worked numbers used below (StrainConfig curve 10 per point for the first 5 points,
then 9): 4 strain units give 40 power, 6 give 59, 10 give 95. The technique channels 20
intensity before strain, so a scene cast's "channeled intensity" is 20 plus that. A pull
costs 1 resonance. Corruption
(tier 1 coefficient 10, Abyssal coefficient 10, Primal 0, Celestial 0; a caster whose aura
has less than 50 percent Abyssal takes the light 10 percent of an Abyssal tick, rounded up
once, #5231):
- a hasty fall of 4 Celestial points at the 1.50 Fall rate is valued 6 Abyssal; the
  tick is ceil(6 x 1.0 x 1.0 x 2.0 hasty) = 12 on the burned Celestial resonance;
- a Celestial caster (no Abyssal share) burning 4 Abyssal raw beside a 1-point pull spends 5,
  and takes the light 10 percent of it: ceil(5 x 1.0 x 10 / 100) = 1.

A burn names each resonance it burns, ``stoke=<resonance>:<points>``, and may name several
(#5347): the parts share one ceiling and one strain roll. The journeys for the Abyss in a cast,
what is past safe and a Compulsion's forced burn are in ``test_adding_the_abyss_journeys`` and
``test_the_abyss_wants_to_be_used_journeys``.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from actions.factories import ActionTemplateFactory
from commands import pending_actions
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.classes.factories import PathFactory
from world.combat.constants import (
    ActionCategory,
    ClashActionSlot,
    ClashStatus,
    OpponentTier,
    PullBurnAction,
)
from world.combat.factories import (
    ClashConfigFactory,
    ClashFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import ClashContribution, CombatPull, StrainBurnReach
from world.combat.services import resolve_round
from world.combat.services.encounter.config import get_strain_config
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageSuccessLevelMultiplierFactory
from world.fatigue.constants import EffortLevel
from world.magic.constants import EffectKind, PowerStage, TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    CharacterThreadWeavingUnlockFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
    ThreadWeavingUnlockFactory,
    ensure_conversion_pairs,
)
from world.magic.models import CharacterResonance, PullBurnPart, ThreadPullEffect
from world.magic.services.strain import strain_to_intensity
from world.magic.services.threads import weave_thread
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import CharacterEngagementFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import InteractionPowerLedgerEntry, Scene
from world.skills.factories import SkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, CheckOutcome, PointConversionRange, TraitType
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

REACH = {
    "Critical Failure": 0,
    "Failure": 25,
    "Partial Success": 50,
    "Success": 75,
    "Critical Success": 100,
}


class _BurningResonance(JourneyCase):
    """The world every burn journey shares: a Path technique, a strain check, reach rows."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.SKILL,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        self.celestial, self.primal, self.abyssal = ensure_conversion_pairs()
        self.skill = SkillFactory()
        self.path = PathFactory(style=TechniqueStyleFactory(skill=self.skill))
        self.lantern = self.make_room("The Lantern")
        SceneFactory(room=self.lantern)

        cast_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=cast_check, trait=StatTraitFactory(), weight=1)
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=cast_check),
            clash_capable=True,
        )

        self.strain_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.strain_check, trait=StatTraitFactory(), weight=1)
        config = get_strain_config()
        config.strain_check_type = self.strain_check
        config.save()
        for name in CANONICAL_OUTCOME_LEVELS:
            StrainBurnReach.objects.create(
                outcome_tier=ensure_canonical_check_outcome(name), reach_percent=REACH[name]
            )
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
        self.skill_unlock = ThreadWeavingUnlockFactory(
            target_kind=TargetKind.TRAIT, unlock_trait=self.skill
        )
        # The scene's anti-spam memory is process-wide and keyed by sheet pk.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)

    def caster(self, name: str, *, aura: str | None = None):
        """A caster on the Path who knows the technique; ``aura`` is her dominant affinity."""
        character = self.make_player(name, room=self.lantern)
        sheet = character.sheet_data
        CharacterPathHistoryFactory(character=sheet, path=self.path)
        CharacterTechniqueFactory(character=sheet, technique=self.technique)
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterTraitValue.objects.create(character=sheet, trait=self.skill, value=10)
        if aura is not None:
            percents = {"celestial": "0", "primal": "0", "abyssal": "0", aura: "100"}
            CharacterAuraFactory(character=sheet, **percents)
        return character

    def thread_for(self, character, resonance, *, balance: int = 10):
        """A thread on her technique skill at ``resonance``, with ``balance`` to spend."""
        sheet = character.sheet_data
        CharacterResonanceFactory(
            character_sheet=sheet, resonance=resonance, balance=balance, lifetime_earned=balance
        )
        # One pull effect per resonance: a second caster's thread at the same resonance reads it.
        if not ThreadPullEffect.objects.filter(
            target_kind=TargetKind.TRAIT, resonance=resonance, tier=1, min_thread_level=0
        ).exists():
            ThreadPullEffectFactory(
                target_kind=TargetKind.TRAIT,
                resonance=resonance,
                tier=1,
                flat_bonus_amount=2,
                effect_kind=EffectKind.FLAT_BONUS,
            )
        # One thread per anchor (#5123): a second resonance's thread takes a skill of its own.
        skill, unlock = self.skill, self.skill_unlock
        if sheet.character.threads.threads_of_kind(TargetKind.TRAIT):
            skill = SkillFactory()
            unlock = ThreadWeavingUnlockFactory(target_kind=TargetKind.TRAIT, unlock_trait=skill)
            CharacterTraitValue.objects.create(character=sheet, trait=skill, value=10)
        if not sheet.thread_weaving_unlocks.filter(unlock=unlock).exists():
            CharacterThreadWeavingUnlockFactory(character=sheet, unlock=unlock)
            sheet.character.weaving_unlocks.invalidate()
        return weave_thread(
            sheet, TargetKind.TRAIT, skill, resonance, name=f"{resonance.name} Strand"
        )

    @staticmethod
    def burn_of(resonance, points: int) -> list[dict]:
        """The wire shape of a one-part burn: ``pull_burn`` and the scene cast's ``burn``."""
        return [{"resonance_id": resonance.pk, "points": points}]

    @staticmethod
    def balance(character, resonance) -> int:
        return CharacterResonance.objects.get(
            character_sheet=character.sheet_data, resonance=resonance
        ).balance

    @staticmethod
    def corruption(character, resonance) -> int:
        return CharacterResonance.objects.get(
            character_sheet=character.sheet_data, resonance=resonance
        ).corruption_current

    def cast_line(self, thread, burn: int) -> str:
        return f"cast {self.technique.name} pull={thread.name} stoke={thread.resonance.name}:{burn}"

    def cast_with_outcome(self, character, line: str, outcome_name: str) -> tuple[str, int]:
        """Type ``line`` with the strain check forced to ``outcome_name``.

        The strain check is the cast's first roll, so it takes the forced outcome.

        Returns what she was told and the channeled intensity her cast's power ledger
        recorded (the technique's 20 plus what strain bought).
        """
        outcome = CheckOutcome.objects.get(name=outcome_name)
        with force_check_outcome(outcome), self.captureOnCommitCallbacks(execute=True):
            self.telnet(character, line)
        # The burn line is sent on commit, after the command's own reply.
        return self.said(character), self.channeled_intensity(character)

    @staticmethod
    def channeled_intensity(character) -> int:
        """The channeled intensity on her latest cast's persisted power ledger."""
        entry = (
            InteractionPowerLedgerEntry.objects.filter(
                interaction__persona=character.sheet_data.primary_persona,
                stage=PowerStage.BASE,
            )
            .order_by("-pk")
            .first()
        )
        return entry.amount if entry is not None else 0


class BurningResonanceOutOfCombat(_BurningResonance):
    """Review focus 1-4 on the scene cast, typed by telnet."""

    def test_burn_reaches_a_share_and_strains_harder_with_no_engagement(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        told, channeled = self.cast_with_outcome(ysmay, self.cast_line(thread, 6), "Success")

        self.assertIn(f"You stoke 4 of 6 {resonance.name} resonance.", told)
        self.assertEqual(self.balance(ysmay, resonance), 10 - 1 - 4)
        self.assertEqual(channeled, 20 + 40)
        self.assertFalse(CharacterEngagement.objects.filter(character=ysmay.sheet_data).exists())

    def test_burn_is_capped_by_the_intensity_ceiling(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance, balance=30)

        told, channeled = self.cast_with_outcome(
            ysmay, self.cast_line(thread, 50), "Critical Success"
        )

        self.assertIn(f"You stoke 10 of 50 {resonance.name} resonance.", told)
        self.assertEqual(self.balance(ysmay, resonance), 30 - 1 - 10)
        self.assertEqual(channeled, 20 + 95)

    def test_burn_never_overdraws_the_balance(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance, balance=5)

        told, _units = self.cast_with_outcome(ysmay, self.cast_line(thread, 50), "Critical Success")

        self.assertIn(f"You stoke 4 of 50 {resonance.name} resonance.", told)
        self.assertEqual(self.balance(ysmay, resonance), 0)

    def test_a_worse_roll_never_reaches_more(self) -> None:
        reached = {}
        told = {}
        for index, outcome in enumerate(("Critical Failure", "Failure", "Success")):
            caster = self.caster(f"Caster{index}")
            resonance = ResonanceFactory(affinity=self.primal)
            thread = self.thread_for(caster, resonance)
            told[outcome], _channeled = self.cast_with_outcome(
                caster, self.cast_line(thread, 8), outcome
            )
            reached[outcome] = 10 - 1 - self.balance(caster, resonance)
            told[outcome] = told[outcome].replace(resonance.name, "<resonance>")

        self.assertEqual(reached, {"Critical Failure": 0, "Failure": 2, "Success": 6})
        self.assertIn(
            "You stoke none of the 8 <resonance> resonance you asked for: "
            "your strain check reached none of it.",
            told["Critical Failure"],
        )
        self.assertIn("You stoke 2 of 8 <resonance> resonance.", told["Failure"])
        self.assertIn("You stoke 6 of 8 <resonance> resonance.", told["Success"])

    def test_a_botch_burns_nothing_and_says_so(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        told, channeled = self.cast_with_outcome(
            ysmay, self.cast_line(thread, 6), "Critical Failure"
        )

        self.assertIn(
            f"You stoke none of the 6 {resonance.name} resonance you asked for: "
            "your strain check reached none of it.",
            told,
        )
        self.assertEqual(self.balance(ysmay, resonance), 9)
        self.assertEqual(channeled, 20)

    def test_burn_without_a_pull_is_refused(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        self.thread_for(ysmay, resonance)

        told = self.telnet(ysmay, f"cast {self.technique.name} stoke={resonance.name}:3")

        self.assertIn("Stoking resonance needs a thread pull in the same action.", told)
        self.assertEqual(self.balance(ysmay, resonance), 10)

    def test_burn_with_no_strain_check_designated_is_refused(self) -> None:
        config = get_strain_config()
        config.strain_check_type = None
        config.save()
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        told = self.telnet(ysmay, self.cast_line(thread, 3))

        self.assertIn("No check is set up for pushing hard yet", told)
        self.assertEqual(self.balance(ysmay, resonance), 10)

    def test_abyssal_caster_burning_celestial_falls_hastily(self) -> None:
        ysmay = self.caster("Ysmay", aura="abyssal")
        resonance = ResonanceFactory(affinity=self.celestial)
        thread = self.thread_for(ysmay, resonance)

        told, channeled = self.cast_with_outcome(ysmay, self.cast_line(thread, 6), "Success")

        self.assertIn(
            f"You stoke 4 of 6 {resonance.name} resonance; it falls at the pair rate to 6.", told
        )
        self.assertEqual(channeled, 20 + 59)
        self.assertEqual(self.balance(ysmay, resonance), 5)
        self.assertEqual(self.corruption(ysmay, resonance), 12)

    def test_celestial_caster_burning_abyssal_burns_raw(self) -> None:
        ysmay = self.caster("Ysmay", aura="celestial")
        resonance = ResonanceFactory(affinity=self.abyssal)
        thread = self.thread_for(ysmay, resonance)

        told, channeled = self.cast_with_outcome(ysmay, self.cast_line(thread, 6), "Success")

        self.assertIn(f"You stoke 4 of 6 {resonance.name} resonance.", told)
        self.assertNotIn("pair rate", told)
        self.assertEqual(channeled, 20 + 40)
        self.assertEqual(self.corruption(ysmay, resonance), 1)

    def test_celestial_burning_its_own_resonance_costs_only_the_resonance(self) -> None:
        ysmay = self.caster("Ysmay", aura="celestial")
        resonance = ResonanceFactory(affinity=self.celestial)
        thread = self.thread_for(ysmay, resonance)

        self.cast_with_outcome(ysmay, self.cast_line(thread, 6), "Success")

        self.assertEqual(self.balance(ysmay, resonance), 5)
        self.assertEqual(self.corruption(ysmay, resonance), 0)

    def test_a_burn_names_several_resonances_and_each_part_is_told_what_it_reached(self) -> None:
        """A burn of several resonances shares one ceiling and one strain roll (#5347).

        Burning Devotion:3 and Cruelty:7 asks for 10, the whole ceiling, so each part keeps
        what it asked. A Success reaches 75 percent of each part, floored: 2 of 3 and 5 of 7.
        The 7 reached points are worth 7 strain units, which give 50 + 2 x 9 = 68 power on the
        curve (10 a point for the first 5, then 9), channeled on top of the technique's 20.
        """
        ysmay = self.caster("Ysmay")
        devotion = ResonanceFactory(name="Devotion", affinity=self.primal)
        cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)
        thread = self.thread_for(ysmay, devotion)
        CharacterResonanceFactory(
            character_sheet=ysmay.sheet_data, resonance=cruelty, balance=10, lifetime_earned=10
        )
        line = f"cast {self.technique.name} pull={thread.name} stoke=Devotion:3,Cruelty:7"

        told, channeled = self.cast_with_outcome(ysmay, line, "Success")

        self.assertIn("You stoke 2 of 3 Devotion resonance.", told)
        self.assertIn("You stoke 5 of 7 Cruelty resonance.", told)
        self.assertEqual(self.balance(ysmay, devotion), 10 - 1 - 2)
        self.assertEqual(self.balance(ysmay, cruelty), 10 - 5)
        self.assertEqual(channeled, 20 + 68)

    def test_a_bare_burn_number_and_resonance_keyword_are_refused_with_the_usage(self) -> None:
        """stoke=<resonance>:<points> is the one way to ask for a burn (#5347)."""
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        bare = self.telnet(ysmay, f"cast {self.technique.name} pull={thread.name} stoke=5")
        keyword = self.telnet(
            ysmay,
            f"cast {self.technique.name} pull={thread.name} "
            f"resonance={resonance.name} stoke={resonance.name}:3",
        )

        self.assertIn("stoke=<resonance>:<points>", bare)
        self.assertIn(
            "A cast does not take resonance=. Write stoke=<resonance>:<points>, "
            "with a whole number of points, 0 or more.",
            keyword,
        )
        self.assertEqual(self.balance(ysmay, resonance), 10)


class BurningResonanceOnTheWeb(_BurningResonance):
    """The web cast endpoint, the pull preview, and the combat declaration kwargs."""

    def test_web_cast_burns_with_the_pull(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        scene = Scene.objects.get(location_id=self.lantern.pk, is_active=True)
        self.watch(ysmay)

        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(ysmay)).post(
                "/api/action-requests/cast/",
                {
                    "scene": scene.pk,
                    "initiator_persona": ysmay.sheet_data.primary_persona.pk,
                    "technique_id": self.technique.pk,
                    "pull": {
                        "resonance_id": resonance.pk,
                        "tier": 1,
                        "thread_ids": [thread.pk],
                        "burn": self.burn_of(resonance, 6),
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.balance(ysmay, resonance), 5)
        self.assertTold(ysmay, f"You stoke 4 of 6 {resonance.name} resonance.")

    def test_pull_preview_shows_the_burn_ceiling_and_value(self) -> None:
        ysmay = self.caster("Ysmay", aura="abyssal")
        resonance = ResonanceFactory(affinity=self.celestial)
        thread = self.thread_for(ysmay, resonance, balance=8)

        response = self.api(self.account_of(ysmay)).post(
            "/api/magic/thread-pull-preview/",
            {
                "character_sheet_id": ysmay.sheet_data.pk,
                "resonance_id": resonance.pk,
                "tier": 1,
                "thread_ids": [thread.pk],
                "technique_id": self.technique.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        burn = response.data["burn"]
        self.assertTrue(burn["available"])
        self.assertEqual(burn["ceiling"], 10)
        (part,) = burn["parts"]
        # Ceiling 10 from intensity, capped by the 7 left after the pull's cost.
        self.assertEqual(part["ceiling"], 7)
        self.assertEqual(Decimal(part["strain_units_per_point"]), Decimal("1.50"))
        self.assertTrue(part["hasty_fall"])
        # The labels the Strain area shows: hers or not, and whose corruption it leaves.
        self.assertEqual(part["resonance_name"], resonance.name)
        self.assertTrue(part["off_affinity"])
        self.assertEqual(part["corruption_affinity_name"], self.abyssal.name)

    def test_pull_preview_names_raw_off_affinity_corruption_and_own_resonance(self) -> None:
        ysmay = self.caster("Ysmay", aura="celestial")
        ruin = ResonanceFactory(affinity=self.abyssal)
        dawn = ResonanceFactory(affinity=self.celestial)
        ruin_thread = self.thread_for(ysmay, ruin)
        dawn_thread = self.thread_for(ysmay, dawn)
        client = self.api(self.account_of(ysmay))

        def preview(resonance, thread) -> dict:
            response = client.post(
                "/api/magic/thread-pull-preview/",
                {
                    "character_sheet_id": ysmay.sheet_data.pk,
                    "resonance_id": resonance.pk,
                    "tier": 1,
                    "thread_ids": [thread.pk],
                    "technique_id": self.technique.pk,
                },
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            (part,) = response.data["burn"]["parts"]
            return part

        raw = preview(ruin, ruin_thread)
        self.assertEqual((raw["off_affinity"], raw["hasty_fall"]), (True, False))
        self.assertEqual(raw["corruption_affinity_name"], self.abyssal.name)
        own = preview(dawn, dawn_thread)
        # Celestial burning its own: hers, and it leaves no corruption.
        self.assertEqual((own["off_affinity"], own["corruption_affinity_name"]), (False, None))

    def test_pull_preview_refuses_a_technique_she_does_not_know(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        stranger = TechniqueFactory(gift=GiftFactory(), intensity=90)

        response = self.api(self.account_of(ysmay)).post(
            "/api/magic/thread-pull-preview/",
            {
                "character_sheet_id": ysmay.sheet_data.pk,
                "resonance_id": resonance.pk,
                "tier": 1,
                "thread_ids": [thread.pk],
                "technique_id": stranger.pk,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 404, response.data)

    def test_scene_cast_refuses_a_bad_burn_cleanly(self) -> None:
        ysmay = self.caster("Ysmay")
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        scene = Scene.objects.get(location_id=self.lantern.pk, is_active=True)
        client = self.api(self.account_of(ysmay))

        rid = resonance.pk
        for bad in (
            -1,
            "lots",
            True,
            [3],
            [{"resonance_id": rid, "points": -1}],
            [{"resonance_id": rid, "points": 2**31}],
            [{"resonance_id": rid, "points": "lots"}],
            [{"resonance_id": rid, "points": 1}, {"resonance_id": rid, "points": 2}],
        ):
            response = client.post(
                "/api/action-requests/cast/",
                {
                    "scene": scene.pk,
                    "initiator_persona": ysmay.sheet_data.primary_persona.pk,
                    "technique_id": self.technique.pk,
                    "pull": {
                        "resonance_id": resonance.pk,
                        "tier": 1,
                        "thread_ids": [thread.pk],
                        "burn": bad,
                    },
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400, (bad, response.data))
            # The refusal names the burn field and says what is wrong with it.
            message = str(response.data["pull"])
            self.assertRegex(
                message,
                r"list|valid|integer|less than or equal|greater than or equal|whole number",
                str(bad),
            )
        self.assertEqual(self.balance(ysmay, resonance), 10)


class BurningResonanceInCombat(_BurningResonance):
    """Review focus 5 and the one-action ruling, by telnet and the web dispatch endpoint."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        ClashConfigFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.lantern
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool, base_damage=1)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )
        self.clash = ClashFactory(
            encounter=self.encounter,
            npc_opponent=self.opponent,
            status=ClashStatus.ACTIVE,
            started_round=1,
        )

    def fighter(self, name: str = "Ysmay"):
        character = self.caster(name)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=character.sheet_data)
        engagement = CharacterEngagementFactory(character=character.sheet_data)
        return character, engagement

    def dispatch(self, character, ref: dict, kwargs: dict):
        """POST a declaration through the web dispatch endpoint, as the client does."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.api(self.account_of(character)).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {"ref": ref, "kwargs": kwargs},
                format="json",
            )

    def focused_ref(self) -> dict:
        return {"backend": "combat", "technique_id": self.technique.pk, "action_slot": "focused"}

    def focused_kwargs(self, thread=None, **extra) -> dict:
        kwargs = {
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target_id": self.opponent.pk,
        }
        if thread is not None:
            kwargs |= {
                "pull_resonance_id": thread.resonance.pk,
                "pull_tier": 1,
                "pull_thread_ids": [thread.pk],
            }
        return kwargs | extra

    def resolve_watching_the_curve(self) -> list[int]:
        """Resolve the round with every roll a Success; return each curve call's units."""
        rolled = make_check_result(2, outcome=CheckOutcome.objects.get(name="Success"))
        units: list[int] = []

        def curve(*, strain_commitment: int, config) -> int:
            units.append(strain_commitment)
            return strain_to_intensity(strain_commitment=strain_commitment, config=config)

        with (
            patch("world.checks.services.perform_check", return_value=rolled),
            patch("world.magic.services.techniques.strain_to_intensity", side_effect=curve),
        ):
            resolve_round(self.encounter)
        return units

    def test_web_combat_refuses_a_bad_or_lone_burn_cleanly(self) -> None:
        ysmay, _engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        rid = resonance.pk
        for bad in (
            "3",
            [3],
            1.5,
            True,
            -1,
            self.burn_of(resonance, -1),
            self.burn_of(resonance, 2**31),
            [{"resonance_id": rid, "points": "3"}],
            [{"resonance_id": rid, "points": 1}, {"resonance_id": rid, "points": 2}],
        ):
            response = self.dispatch(
                ysmay, self.focused_ref(), self.focused_kwargs(thread, pull_burn=bad)
            )
            self.assertEqual(response.status_code, 400, (bad, response.data))
            self.assertEqual(
                response.data["detail"],
                "What you stoke must be a whole number of resonance, 0 or more.",
            )
        lone = self.dispatch(
            ysmay, self.focused_ref(), self.focused_kwargs(pull_burn=self.burn_of(resonance, 3))
        )
        self.assertEqual(lone.status_code, 400, lone.data)
        self.assertEqual(
            lone.data["detail"], "Stoking resonance needs a thread pull in the same action."
        )
        self.assertEqual(self.balance(ysmay, resonance), 10)
        self.assertFalse(CombatPull.objects.exists())

    def test_web_focused_cast_records_at_declaration_and_burns_at_resolution(self) -> None:
        """A fight's burn strains once, at resolution, as a scene cast's does (#5347): the
        declaration records what she asked and pays only the pull."""
        ysmay, engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        self.watch(ysmay)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            response = self.dispatch(
                ysmay,
                self.focused_ref(),
                self.focused_kwargs(thread, pull_burn=self.burn_of(resonance, 6)),
            )

        self.assertEqual(response.status_code, 200, response.data)
        pull = CombatPull.objects.get(participant__character_sheet=ysmay.sheet_data)
        part = pull.burn_parts.get()
        self.assertEqual((part.resonance, part.requested, part.reached), (resonance, 6, 0))
        self.assertEqual(self.balance(ysmay, resonance), 9)
        self.assertNotTold(ysmay, "You stoke")

        before = engagement.intensity_modifier
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.resolve_watching_the_curve(), [4])
        part = PullBurnPart.objects.get(combat_pull=pull)
        self.assertEqual((part.reached, part.strain_units), (4, 4))
        self.assertEqual(self.balance(ysmay, resonance), 5)
        self.assertTold(ysmay, f"You stoke 4 of 6 {resonance.name} resonance.")
        engagement.refresh_from_db()
        # Half of the 40 power the 4 burned units bought feeds her engagement.
        self.assertEqual(engagement.intensity_modifier - before, 20)

    def test_a_burn_strains_only_the_action_it_was_declared_with(self) -> None:
        """A focused cast's burn never strains her clash contribution in the same round."""
        ysmay, engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        self.watch(ysmay)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            cast = self.dispatch(
                ysmay,
                self.focused_ref(),
                self.focused_kwargs(thread, pull_burn=self.burn_of(resonance, 6)),
            )
        self.assertEqual(cast.status_code, 200, cast.data)
        clash = self.dispatch(
            ysmay,
            {
                "backend": "combat",
                "clash_id": self.clash.pk,
                "clash_action_slot": ClashActionSlot.FOCUSED,
            },
            {"technique_id": self.technique.pk},
        )
        self.assertEqual(clash.status_code, 200, clash.data)

        before = engagement.intensity_modifier
        with self.captureOnCommitCallbacks(execute=True):
            units = self.resolve_watching_the_curve()

        self.assertTold(ysmay, f"You stoke 4 of 6 {resonance.name} resonance.")
        # Both resolved through the cast pipeline; the burn's 4 units reached one of them.
        contribution = ClashContribution.objects.get(character=ysmay.sheet_data)
        self.assertEqual(contribution.anima_committed, 0)
        self.assertEqual(units, [4])
        engagement.refresh_from_db()
        self.assertEqual(engagement.intensity_modifier - before, 20)

    def test_clash_burn_is_debited_at_resolution_and_strains_the_contribution(self) -> None:
        ysmay, engagement = self.fighter()
        sheet = ysmay.sheet_data
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        line = (
            f"clash {self.opponent.name} with {self.technique.name} pull={thread.name} "
            f"stoke={resonance.name}:6"
        )

        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            told = self.telnet(ysmay, line)

        self.assertNotIn("You stoke", self.said(ysmay))
        pull = CombatPull.objects.get(participant__character_sheet=sheet)
        self.assertEqual(pull.burn_parts.get().reached, 0)
        self.assertEqual(self.balance(ysmay, resonance), 9)
        self.assertIn("You ready your action for this round.", told)

        before = engagement.intensity_modifier
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.resolve_watching_the_curve(), [4])
        self.assertIn(f"You stoke 4 of 6 {resonance.name} resonance.", self.said(ysmay))
        self.assertEqual(PullBurnPart.objects.get(combat_pull=pull).reached, 4)
        self.assertEqual(self.balance(ysmay, resonance), 5)
        engagement.refresh_from_db()
        self.assertEqual(engagement.intensity_modifier - before, 20)

    def test_a_clash_with_the_resonance_keyword_is_refused_with_the_usage(self) -> None:
        """resonance= is not a way to name a burn on a clash either (#5347)."""
        ysmay, _engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)

        told = self.telnet(
            ysmay,
            f"clash {self.opponent.name} with {self.technique.name} "
            f"pull={thread.name} resonance={resonance.name}",
        )

        self.assertIn("A cast does not take resonance=. Write stoke=<resonance>:<points>", told)
        self.assertEqual(self.balance(ysmay, resonance), 10)
        self.assertFalse(CombatPull.objects.filter(participant__character_sheet=ysmay.sheet_data))

    def clash_ref(self) -> dict:
        return {
            "backend": "combat",
            "clash_id": self.clash.pk,
            "clash_action_slot": ClashActionSlot.FOCUSED,
        }

    def test_web_focused_cast_and_clash_with_one_pull_both_succeed(self) -> None:
        """The web client sends a cast and a clash; the pull and burn ride the clash alone.

        Both jobs go through the real dispatch endpoint exactly as YourTurn builds them
        when a clash is chosen: the focused cast without pull kwargs, then the clash
        carrying the pull and its burn. Both succeed and the burn strains the clash.
        """
        ysmay, engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        self.watch(ysmay)

        cast = self.dispatch(ysmay, self.focused_ref(), self.focused_kwargs())
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            clash = self.dispatch(
                ysmay,
                self.clash_ref(),
                {
                    "technique_id": self.technique.pk,
                    "strain_commitment": 0,
                    "pull_resonance_id": resonance.pk,
                    "pull_tier": 1,
                    "pull_thread_ids": [thread.pk],
                    "pull_burn": self.burn_of(resonance, 6),
                },
            )

        self.assertEqual(cast.status_code, 200, cast.data)
        self.assertEqual(clash.status_code, 200, clash.data)
        pull = CombatPull.objects.get(participant__character_sheet=ysmay.sheet_data)
        self.assertEqual(
            (pull.burned_for, pull.burn_parts.get().reached), (PullBurnAction.CLASH, 0)
        )
        self.assertEqual(self.balance(ysmay, resonance), 10 - 1)

        before = engagement.intensity_modifier
        # Two actions resolve through the cast pipeline; only one of them was strained.
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.resolve_watching_the_curve(), [4])
        self.assertEqual(self.balance(ysmay, resonance), 10 - 1 - 4)
        self.assertTold(ysmay, f"You stoke 4 of 6 {resonance.name} resonance.")
        self.assertTrue(ClashContribution.objects.filter(character=ysmay.sheet_data).exists())
        engagement.refresh_from_db()
        self.assertEqual(engagement.intensity_modifier - before, 20)

    def test_resubmitting_a_focused_cast_does_not_charge_its_pull_twice(self) -> None:
        """A submit that failed after the cast's pull committed can be sent again."""
        ysmay, _engagement = self.fighter()
        resonance = ResonanceFactory(affinity=self.primal)
        thread = self.thread_for(ysmay, resonance)
        other = ResonanceFactory(affinity=self.primal)
        other_thread = self.thread_for(ysmay, other)
        self.watch(ysmay)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            first = self.dispatch(
                ysmay,
                self.focused_ref(),
                self.focused_kwargs(thread, pull_burn=self.burn_of(resonance, 6)),
            )
        self.assertEqual(first.status_code, 200, first.data)
        # A later job in the same submit fails, so the client sends the whole submit again.
        later = self.dispatch(
            ysmay, self.clash_ref(), {"technique_id": self.technique.pk, "pull_burn": "lots"}
        )
        self.assertEqual(later.status_code, 400, later.data)

        again = self.dispatch(
            ysmay,
            self.focused_ref(),
            self.focused_kwargs(thread, pull_burn=self.burn_of(resonance, 6)),
        )

        self.assertEqual(again.status_code, 200, again.data)
        pull = CombatPull.objects.get(threads__resonance=resonance)
        # The declaration pays the pull once and records the stoke once; nothing is stoked
        # until the cast resolves (#5347).
        self.assertEqual(pull.burn_parts.count(), 1)
        self.assertEqual(self.balance(ysmay, resonance), 10 - 1)
        self.assertNotTold(ysmay, "You stoke")

        # A different pull this round is still refused, and charges nothing.
        different = self.dispatch(ysmay, self.focused_ref(), self.focused_kwargs(other_thread))
        self.assertEqual(different.status_code, 400, different.data)
        self.assertEqual(different.data["detail"], "You have already pulled a thread this round.")
        self.assertEqual(self.balance(ysmay, other), 10)

        # The round resolves the stoke once.
        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_watching_the_curve()
        self.assertEqual(self.balance(ysmay, resonance), 10 - 1 - 4)
        self.assertEqual(self.said(ysmay).count("You stoke 4 of 6"), 1)
