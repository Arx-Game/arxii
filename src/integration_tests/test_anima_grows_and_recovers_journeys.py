"""Journeys for how much anima a character has and how it comes back (#5664).

The spec's numbers, worked out by hand. A level 1 character has a maximum of 100 anima and a
level 6 character 1,000. The daily tick recovers 1 percent of the maximum, rounded up: 1 and 10.
A successful anima ritual restores 50 percent: 50 and 500. It eases Soulfray first, at 8 anima
of that share for each point, so a level 1 success has 50 to spend, eases 6 points and restores
the other 2. A dying character has no anima, and an unconscious character's ward lapses when they
cannot pay for it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

from django.test import override_settings

from integration_tests.harness import JourneyCase
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from integration_tests.test_path_magic_check_journeys import WRENS_STATS, _TwoPaths
from integration_tests.test_performing_the_anima_ritual_journeys import (
    _AnAnimaRitual,
    anima_of,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassFactory
from world.classes.services import set_primary_class_level
from world.combat.services import resolve_round
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
    UnconsciousConditionFactory,
)
from world.conditions.models import ConditionInstance, ConditionModifierEffect
from world.conditions.services import apply_condition
from world.distinctions.factories import CharacterDistinctionFactory
from world.magic.audere import PendingAudereOffer, end_audere, offer_audere
from world.magic.factories import (
    AudereThresholdFactory,
    CharacterAnimaFactory,
    SoulfrayConfigFactory,
)
from world.magic.models import CharacterAnima, SoulfrayConfig
from world.magic.models.anima import AnimaConfig
from world.magic.models.soulfray import AnimaRitualBudgetAward
from world.magic.services.anima import anima_regen_tick
from world.magic.services.feeding import FeedMode
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import CharacterEngagementFactory, max_health_modifier_target
from world.progression.services.advancement import apply_class_level_advance
from world.seeds.modifier_values import seed_modifier_value_tables, seed_pool_and_cap_lanes
from world.species.factories import SpeciesFactory, ensure_appetite_distinctions
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome
from world.vitals.aging import AGING_CHECK_TYPE_NAME, FRAILTY_CONDITION_NAME, run_decline_checks
from world.vitals.models import CharacterVitals


def anima_row(character) -> tuple[int, int, int]:
    """(current, maximum, glut) as the database holds them."""
    return (
        CharacterAnima.objects.filter(character_id=character.pk)
        .values_list("current", "maximum", "glut")
        .get()
    )


def open_dying_window(sheet) -> None:
    """Run the aging check on an elder whose next failed roll crosses the dying floor."""
    species = SpeciesFactory(name="Human (dying journey)")
    sheet.species = species
    sheet.matured_years = 70
    sheet.withered_years = 0
    sheet.save()
    CharacterVitals.objects.update_or_create(
        character_sheet=sheet,
        defaults={"base_max_health": 10, "max_health": 10, "health": 10},
    )
    CheckTypeFactory(name=AGING_CHECK_TYPE_NAME)
    frailty = ConditionTemplateFactory(name=FRAILTY_CONDITION_NAME)
    ConditionModifierEffect.objects.create(
        condition=frailty,
        modifier_target=max_health_modifier_target(),
        value=-1,
        scales_with_severity=True,
    )
    ConditionInstance.objects.create(target=sheet.character, condition=frailty, severity=7)
    failure = CheckOutcomeFactory(name="Failure (dying journey)", success_level=-1)
    with force_check_outcome(failure):
        run_decline_checks(ic_now=datetime(1020, 1, 1, tzinfo=UTC))


class TheRitualAndTheDayGrowWithLevel(_AnAnimaRitual):
    """Ysmay's daily recovery and her ritual are shares of her maximum."""

    def setUp(self) -> None:
        super().setUp()
        self.seed_social_engagement()
        seed_pool_and_cap_lanes()
        for name, percent in (("Success", 50), ("Partial Success", 25)):
            outcome = self.success if name == "Success" else CheckOutcomeFactory(name=name)
            AnimaRitualBudgetAward.objects.update_or_create(
                outcome_tier=outcome, defaults={"budget": percent}
            )
        config = SoulfrayConfig.objects.get()
        config.ritual_severity_cost_per_point = 8
        config.save()
        self.character_class = CharacterClassFactory()
        self.tobin = self.make_player("Tobin", room=self.room)

    def at_level(self, level: int) -> None:
        """Ysmay at ``level`` with an empty pool of that level's size."""
        set_primary_class_level(self.ysmay, self.character_class, level)
        anima = CharacterAnima.objects.get(character=self.sheet)
        anima.current = 0
        anima.save(update_fields=["current"])

    def perform(self) -> None:
        self.telnet(self.ysmay, "ritual anima Tobin")
        with force_check_outcome(self.success):
            self.telnet(self.tobin, "accept")

    def test_level_one_recovers_one_a_day_and_fifty_from_a_ritual(self) -> None:
        self.at_level(1)
        anima_regen_tick()
        self.assertEqual(anima_row(self.ysmay), (1, 100, 0))

        self.perform()
        self.assertEqual(anima_of(self.ysmay), 51)

    def test_level_six_recovers_ten_a_day_and_five_hundred_from_a_ritual(self) -> None:
        self.at_level(6)
        anima_regen_tick()
        self.assertEqual(anima_row(self.ysmay), (10, 1000, 0))

        self.perform()
        self.assertEqual(anima_of(self.ysmay), 510)

    def test_the_ritual_eases_soulfray_before_it_restores_anima(self) -> None:
        self.at_level(1)
        template = SoulfrayTemplateFactory()
        config = SoulfrayConfig.objects.get()
        config.condition = template
        config.save()
        stage = ConditionStageFactory(condition=template, stage_order=1, severity_threshold=1)
        soulfray = ConditionInstanceFactory(
            target=self.ysmay, condition=template, current_stage=stage, severity=10
        )

        self.perform()

        soulfray.refresh_from_db()
        self.assertEqual(soulfray.severity, 4)
        self.assertEqual(anima_of(self.ysmay), 2)


class TheDailyTickRecalculatesMaximums(JourneyCase):
    """Who gets a new maximum from the tick, and who recovers nothing."""

    def setUp(self) -> None:
        super().setUp()
        seed_pool_and_cap_lanes()
        self.character_class = CharacterClassFactory()

    def levelled(self, level: int, *, current: int, maximum: int):
        sheet = CharacterSheetFactory()
        set_primary_class_level(sheet.character, self.character_class, level)
        CharacterAnimaFactory(character=sheet, current=current, maximum=maximum)
        return sheet

    def test_a_stale_maximum_is_raised_or_lowered_and_current_is_never_raised_above_it(
        self,
    ) -> None:
        low = self.levelled(6, current=5, maximum=600)
        high = self.levelled(1, current=400, maximum=500)

        anima_regen_tick()

        self.assertEqual(anima_row(low), (15, 1000, 0))
        self.assertEqual(anima_row(high), (100, 100, 0))

    def test_an_npc_with_no_class_level_keeps_its_pool_of_two(self) -> None:
        npc = CharacterSheetFactory()
        CharacterAnimaFactory(character=npc, current=2, maximum=2)

        anima_regen_tick()

        self.assertEqual(anima_row(npc), (2, 2, 0))

    def test_zero_percent_recovers_nothing(self) -> None:
        config = AnimaConfig.get_singleton()
        config.daily_regen_percent = 0
        config.save()
        sheet = self.levelled(1, current=3, maximum=100)

        summary = anima_regen_tick()

        self.assertEqual(anima_row(sheet), (3, 100, 0))
        self.assertEqual(summary.regenerated, 0)

    def test_a_maximum_of_zero_recovers_nothing(self) -> None:
        npc = CharacterSheetFactory()
        CharacterAnimaFactory(character=npc, current=0, maximum=0)

        summary = anima_regen_tick()

        self.assertEqual(anima_row(npc), (0, 0, 0))
        self.assertEqual(summary.regenerated, 0)


class ATierReachedDuringAudere(JourneyCase):
    def test_the_new_tiers_maximum_stays_when_audere_ends(self) -> None:
        seed_pool_and_cap_lanes()
        template = ConditionTemplateFactory(name="Audere (journey)")
        threshold = AudereThresholdFactory(audere_condition=template, anima_pool_bonus=30)
        hero = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        sheet = hero.sheet_data
        set_primary_class_level(hero, CharacterClassFactory(), 5)
        CharacterAnimaFactory(character=sheet, current=40, maximum=500)
        CharacterEngagementFactory(character=sheet)

        offer_audere(hero, accept=True)
        self.assertEqual(anima_row(hero)[1], 500 + threshold.anima_pool_bonus)
        apply_class_level_advance(sheet, level_after=6)
        self.assertEqual(anima_row(hero)[:2], (40, 1030))
        # The tick skips an engaged character, so the engagement ends first.
        CharacterEngagement.objects.filter(character=sheet).delete()
        anima_regen_tick()
        # 1 percent of the 1,030 the character has during Audere, rounded up.
        self.assertEqual(anima_row(hero)[:2], (51, 1030))
        end_audere(hero)

        self.assertEqual(anima_row(hero)[:2], (51, 1000))


class ANewCharacterAndTheirLastDays(_TwoPaths):
    """Wren is made full. Later, dying of old age, Wren has no anima, and a cast frays them."""

    def made(self):
        """Wren, submitted and approved, with the anima creation gave."""
        account = self.wren_account = self.new_player("wren_player")
        draft = self.start_draft(account, "Wren", WRENS_STATS)
        picked = self.api(account).patch(
            f"/api/character-creation/drafts/{draft.pk}/",
            {"selected_path_id": self.steel.pk},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        seed_pool_and_cap_lanes()
        return self.approve_keeping_anima(account, draft)

    def approve_keeping_anima(self, account, draft):
        """``approved`` without the anima it hands the character afterwards."""
        with patch.object(CharacterAnima.objects, "update_or_create"):
            return self.approved(account, draft)

    def offered_anima_bonus(self) -> int:
        """The anima the web client's pending Audere offer promises Wren's player."""
        read = self.api(self.wren_account).get("/api/magic/audere/pending/")
        self.assertEqual(read.status_code, 200, read.content)
        (offer,) = read.data["results"]
        return offer["anima_pool_bonus"]

    def test_a_new_character_starts_full(self) -> None:
        wren = self.made()

        self.assertEqual(anima_row(wren), (100, 100, 0))

    def test_a_dying_character_has_no_anima_and_a_cast_puts_them_into_soulfray(self) -> None:
        template = SoulfrayTemplateFactory()
        ConditionStageFactory(condition=template, stage_order=1, severity_threshold=1)
        SoulfrayConfigFactory(condition=template, social_safety_bonus=0)
        self.technique.intensity = 20
        self.technique.control = 1
        self.technique.anima_cost = 5
        self.technique.save()
        wren = self.made()
        sheet = wren.sheet_data
        audere = ConditionTemplateFactory(name="Audere (journey)")
        threshold = AudereThresholdFactory(audere_condition=audere)
        blood, _essence = ensure_appetite_distinctions()
        CharacterDistinctionFactory(character=sheet, distinction=blood)
        stranger = CharacterSheetFactory(character__location=wren.location)
        CharacterAnimaFactory(character=stranger, current=9, maximum=9)
        CharacterEngagementFactory(character=sheet)
        anima = CharacterAnima.objects.get(character=sheet)
        anima.glut = 7
        anima.save(update_fields=["glut"])
        self.assertEqual(anima_row(wren), (100, 100, 7))
        PendingAudereOffer.objects.create(
            character_sheet=sheet, fired_intensity=20, soulfray_stage_order=1
        )
        self.assertEqual(self.offered_anima_bonus(), threshold.anima_pool_bonus)

        open_dying_window(sheet)
        self.assertEqual(self.offered_anima_bonus(), 0)
        self.assertEqual(anima_row(wren), (0, 0, 0))
        anima_regen_tick()
        self.assertEqual(anima_row(wren), (0, 0, 0))
        apply_class_level_advance(sheet, level_after=6)
        self.assertEqual(anima_row(wren), (0, 0, 0))
        result = offer_audere(wren, accept=True)
        self.assertEqual(result.anima_pool_expanded_by, 0)
        self.assertEqual(anima_row(wren), (0, 0, 0))
        end_audere(wren)
        self.assertEqual(anima_row(wren), (0, 0, 0))
        fed = self.web(wren, "feed", target_character=stranger.character, amount_mode=FeedMode.SIP)
        self.assertEqual((fed.detail.data["taken"], fed.detail.data["glut_gained"]), (1, 0))
        self.assertEqual(anima_row(wren), (0, 0, 0))

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            warned = self.web(wren, "cast_technique", technique_id=self.technique.pk)
            # The pool is empty, so the whole cost is short and the cast asks them first.
            self.assertIn("5 more anima than you have", warned.detail.message)
            self.web(
                wren, "cast_technique", technique_id=self.technique.pk, confirm_soulfray_risk=True
            )

        self.assertTrue(ConditionInstance.objects.filter(target=wren, condition=template).exists())


@override_settings(SEED_SAMPLE_CONTENT=True)  # Unconscious is authored content
class AnUnconsciousCharactersWard(BossFightScenarioCase):
    """A ward its payer accepted Soulfray for still lapses when they cannot act."""

    def knock_out(self, character) -> None:
        awareness = CapabilityTypeFactory(
            name=FoundationalCapability.AWARENESS, innate_level_tenths=10
        )
        unconscious = UnconsciousConditionFactory()
        ConditionCapabilityEffectFactory(
            condition=unconscious, capability=awareness, level_tenths=-200
        )
        apply_condition(character, unconscious)

    def ward(self, bearer, source=None):
        template = ConditionTemplateFactory(upkeep_anima_per_round=5)
        return ConditionInstanceFactory(
            condition=template,
            target=bearer,
            source_character=source,
            soulfray_consented=True,
        )

    def test_their_own_ward_and_their_allys_lapse_and_no_soulfray_follows(self) -> None:
        seed_modifier_value_tables()  # the boss strikes in the round that follows
        soulfray = SoulfrayTemplateFactory()
        SoulfrayConfigFactory(condition=soulfray)
        caster, tank = self.caster(), self.tank("evasion")
        anima = CharacterAnima.objects.get_or_create(
            character=caster.sheet_data, defaults={"maximum": 100, "current": 0}
        )[0]
        anima.current = 0
        anima.glut = 0
        anima.save(update_fields=["current", "glut"])
        own = self.ward(caster)
        ally = self.ward(tank, source=caster)
        self.knock_out(caster)
        self.open_fight()

        resolve_round(self.encounter())

        self.assertFalse(ConditionInstance.objects.filter(pk__in=[own.pk, ally.pk]).exists())
        self.assertFalse(
            ConditionInstance.objects.filter(target=caster, condition=soulfray).exists()
        )
