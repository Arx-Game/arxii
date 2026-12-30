"""Journeys for sized technique buffs on checks (#4594, slice c1 of #4551).

Maren casts buff techniques on Corin the way the web client does (``cast_technique``
through dispatch). Each technique authors its applied condition at a size; the cast's
power and outcome resolve the buff's level from the cast-level rows; the buffed
character's next check reads the value table through ``collect_check_modifiers``, and a
pile of buffs tapers lightly (each extra at 7/8, never below 2/3). The rows are the
example seed (size fractions and level baselines), so these journeys also prove the seed is
coherent.

- One Large buff adds the value table's number for its level, not its flat authored value.
- Ten Large buffs add the tapered total, less than ten times one buff.
- The same buff is the same number on a lower- and a higher-level character, and the same
  share of a level's width at either (the seeded ladder is 8 points a level, and a Large
  buff is half a level, 4 points). Nothing reads the bearer's level.
- Staff saving a two-effect technique whose buff is sized Large see the size warning.
"""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory, ConsequencePoolFactory
from integration_tests.harness import JourneyCase, untouched_post
from web.admin.tuning.checks_analytics import compute_chart_distributions
from world.checks.constants import ModifierLane, ModifierSize, ModifierSourceKind
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory, ConsequenceFactory
from world.checks.modifier_models import ModifierSizeFraction, ModifierValue
from world.checks.modifier_values import (
    level_baseline,
    load_taper_rules,
    load_value_table,
    rank_band_share,
)
from world.checks.outcome_models import ConsequenceOutcomeModifier
from world.checks.services import (
    bonus_points,
    collect_check_modifiers,
    perform_check_with_modifiers,
    record_consequence_outcome,
)
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.conditions.factories import ConditionCheckModifierFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import opponent_condition_opposition
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.models import Technique
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

# What each buff condition authors, in tenths of a rank; a sized buff must NOT add this.
AUTHORED_TENTHS = 5
WARD_DIFFICULTY = 74  # rank 8: a level-6 character with 21 stat points rolls on the even chart


class SizedBuffsOnChecks(JourneyCase):
    """Maren buffs Corin (level 6), Pell (level 1) and Hale (level 16)."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        self.room = self.make_room("The Watch Hall")
        SceneFactory(room=self.room)
        self.ward_reading = CheckTypeFactory(name="Ward Reading")
        self.stat = StatTraitFactory()
        CheckTypeTraitFactory(check_type=self.ward_reading, trait=self.stat, weight=1)
        self.template = ActionTemplateFactory(check_type=CheckTypeFactory(name="Casting"))
        self.character_class = CharacterClassFactory()

        self.buffs = [self.buff_technique(index) for index in range(10)]
        self.maren = self.player("Maren", level=6)
        self.corin = self.player("Corin", level=6)
        self.pell = self.player("Pell", level=1)
        self.hale = self.player("Hale", level=16)

    # -- setup helpers ----------------------------------------------------------

    def buff_technique(self, index: int) -> Technique:
        """A castable technique whose whole effect is one Large ally buff to Ward Reading."""
        technique = TechniqueFactory(
            name=f"Ward Sight {index + 1}",
            gift=GiftFactory(),
            intensity=20,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.template,
        )
        condition = ConditionTemplateFactory(name=f"Ward Sight {index + 1}")
        ConditionCheckModifierFactory(
            condition=condition, check_type=self.ward_reading, modifier_value=AUTHORED_TENTHS
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=condition,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
            modifier_size=ModifierSize.LARGE,
        )
        return technique

    def player(self, name: str, *, level: int) -> ObjectDB:
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterClassLevelFactory(
            character=sheet, character_class=self.character_class, level=level, is_primary=True
        )
        for technique in self.buffs:
            grant_technique(sheet.primary_persona, technique)
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        # 21 stat points plus the level term (half the level's baseline of 58 plus the level-6
        # tier's 24 points) put a level-6 character at 21 + 53 = 74, the start of rank 8.
        character.traits.set_trait_value(self.stat.name, 21)
        return character

    # -- the cast and the check -------------------------------------------------

    def cast(
        self, caster: ObjectDB, target: ObjectDB, technique: Technique, *, outcome: str = "Success"
    ) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name=outcome)):
            result = self.web(
                caster,
                "cast_technique",
                technique_id=technique.pk,
                target_persona_id=target.sheet_data.primary_persona.pk,
            )
        self.assertTrue(result.detail.success, result.detail.message)

    def ward_check(self, character: ObjectDB) -> CheckResult:
        return perform_check_with_modifiers(
            character, self.ward_reading, target_difficulty=WARD_DIFFICULTY
        )

    def landed(self, character: ObjectDB) -> list[ConditionInstance]:
        return list(
            ConditionInstance.objects.filter(
                target=character, condition__name__startswith="Ward Sight"
            )
        )

    # -- journeys -----------------------------------------------------------------

    def test_one_large_buff_adds_its_value_table_number(self) -> None:
        before = self.ward_check(self.corin)

        self.cast(self.maren, self.corin, self.buffs[0])

        (instance,) = self.landed(self.corin)
        self.assertEqual(instance.modifier_size, ModifierSize.LARGE)
        expected = load_value_table().value(instance.modifier_level, ModifierSize.LARGE)
        self.assertIsNotNone(expected)
        self.assertNotEqual(expected, AUTHORED_TENTHS)
        after = self.ward_check(self.corin)
        self.assertEqual(after.total_points - before.total_points, expected)

    def test_ten_large_buffs_taper(self) -> None:
        before = self.ward_check(self.corin)

        for technique in self.buffs:
            self.cast(self.maren, self.corin, technique)

        self.assertEqual(len(self.landed(self.corin)), 10)
        breakdown = collect_check_modifiers(self.corin.sheet_data, self.ward_reading)
        one = breakdown.contributions[0].value
        self.assertTrue(all(c.value == one for c in breakdown.contributions))
        # 1 + 7/8 + (7/8)^2 + (7/8)^3 + six at the 2/3 floor = 7.31 buffs' worth.
        self.assertEqual(breakdown.total, round(one * 7.3107))
        self.assertLess(breakdown.total, one * 10)
        after = self.ward_check(self.corin)
        self.assertEqual(after.total_points - before.total_points, breakdown.total)
        self.assertGreater(after.roller_rank.rank, before.roller_rank.rank)

    def test_the_same_buff_is_the_same_share_of_a_level_for_any_bearer(self) -> None:
        pell_before = self.ward_check(self.pell)
        hale_before = self.ward_check(self.hale)

        self.cast(self.maren, self.pell, self.buffs[0])
        self.cast(self.maren, self.hale, self.buffs[0])

        (pell_buff,) = self.landed(self.pell)
        (hale_buff,) = self.landed(self.hale)
        # The buff's level comes from Maren's cast, never from who carries it.
        self.assertEqual(pell_buff.modifier_level, hale_buff.modifier_level)
        pell_gain = self.ward_check(self.pell).total_points - pell_before.total_points
        hale_gain = self.ward_check(self.hale).total_points - hale_before.total_points
        self.assertEqual(pell_gain, hale_gain)
        # The seeded ladder is 8 points a level everywhere, so a Large buff's 4 points are half
        # a level's width on Pell (21 + 9 = 30, rank 2) and on Hale (a level-16 character: 21 +
        # half of 138 + the three tiers' 72 = 162, rank 13).
        self.assertEqual(pell_gain, 4)
        self.assertEqual(rank_band_share(pell_gain, pell_before.total_points), Decimal("0.50"))
        self.assertEqual(rank_band_share(hale_gain, hale_before.total_points), Decimal("0.50"))

    def test_without_a_size_fraction_the_buff_keeps_its_authored_share(self) -> None:
        ModifierSizeFraction.objects.filter(lane=ModifierLane.CHECK).delete()
        before = self.ward_check(self.corin)

        self.cast(self.maren, self.corin, self.buffs[0])

        self.assertEqual(self.ward_check(self.corin).total_points - before.total_points, 4)

    def test_totals_ranks_and_charts_through_the_check(self) -> None:
        """Own totals are the stat's 21 points plus the level term: half the level's baseline
        and the level's tier bonus.

        Rank N starts at 18 + 8 x (N - 1), and 24 more from level 6: rank 5 runs from 50 to 82,
        so 74 is rank 5 three quarters through and 78 (a Large buff is 4 points) seven eighths.
        103 is rank 8 (starts at 98) five eighths through. The check is made against 74.
        """
        corin = self.ward_check(self.corin)
        self.assertEqual((corin.total_points, corin.roller_rank.name), (74, "Rank 5"))
        self.assertEqual(corin.rank_difference, 0)

        self.cast(self.maren, self.corin, self.buffs[0])
        (instance,) = self.landed(self.corin)
        # Intensity 20 at Success sits in the seed's 16-29 power row: level 6, Large = 4.
        self.assertEqual(instance.modifier_level, 6)
        one = self.ward_check(self.corin)
        self.assertEqual((one.total_points, one.roller_rank.name), (78, "Rank 5"))
        # 5.875 against the target's 5.75: chart 0 slid an eighth of the way toward +1.
        self.assertEqual(one.chart.rank_difference, 0)

        for technique in self.buffs[1:]:
            self.cast(self.maren, self.corin, technique)
        ten = self.ward_check(self.corin)
        self.assertEqual((ten.total_points, ten.roller_rank.name), (103, "Rank 8"))
        # 8.625 against 5.75 is chart +2 slid seven eighths toward +3.
        self.assertEqual(ten.chart.rank_difference, 2)

        odds = {d.rank_difference: d for d in compute_chart_distributions()}
        # Success or better on the seeded charts: 40% at difference 0, 75% at difference +2.
        self.assertEqual(round(odds[one.chart.rank_difference].success_probability, 2), 0.40)
        self.assertEqual(round(odds[ten.chart.rank_difference].success_probability, 2), 0.75)

        breakdown = collect_check_modifiers(self.corin.sheet_data, self.ward_reading)
        # The recorded provenance rows, read back, add up to the tapered total.
        recorded = record_consequence_outcome(
            character_sheet=self.corin.sheet_data,
            check_type=self.ward_reading,
            pool=ConsequencePoolFactory(),
            selected_consequence=ConsequenceFactory(),
            breakdown=breakdown,
            action_interaction=InteractionFactory(),
        )
        rows = list(ConsequenceOutcomeModifier.objects.filter(outcome=recorded))
        self.assertEqual(len(rows), 10)
        # Ten buffs of 4 taper to 4 x 7.3107 = 29.24.
        self.assertEqual(recorded.modifier_total, 29)
        self.assertEqual(sum(row.value for row in rows), 29)
        self.assertEqual(max(row.value for row in rows), 4)
        # An opponent carrying the same pile presents the same tapered total.
        self.assertEqual(opponent_condition_opposition(self.corin, self.ward_reading, level=1), 29)

        self.assertEqual(self.ward_check(self.pell).total_points, 30)
        self.assertEqual(self.ward_check(self.hale).total_points, 162)

    def test_the_cast_outcome_shifts_the_level(self) -> None:
        self.cast(self.maren, self.corin, self.buffs[0], outcome="Critical Success")
        _set_rows(self.buffs[1], minimum_success_level=0)
        self.cast(self.maren, self.pell, self.buffs[1], outcome="Partial Success")

        (critical,) = self.landed(self.corin)
        (partial,) = self.landed(self.pell)
        # The seed's outcome rows: Critical Success +2, Partial Success -1.
        self.assertEqual(critical.modifier_level, 8)
        self.assertEqual(partial.modifier_level, 5)

    def test_an_unsized_buff_is_worth_its_authored_share_of_a_rank(self) -> None:
        _set_rows(self.buffs[0], modifier_size=None)
        before = self.ward_check(self.corin)

        self.cast(self.maren, self.corin, self.buffs[0])

        (instance,) = self.landed(self.corin)
        self.assertIsNone(instance.modifier_level)
        self.assertIsNone(instance.modifier_size)
        self.assertEqual(
            self.ward_check(self.corin).total_points - before.total_points,
            bonus_points(AUTHORED_TENTHS, self.corin),
        )


class StaffSeeTheSizeCheck(JourneyCase):
    """Staff saving a technique in admin see the size warning (#4551 section 5.3)."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff("tuner")
        ward_reading = CheckTypeFactory(name="Ward Reading")
        self.buff = ConditionTemplateFactory(name="Ward Sight")
        ConditionCheckModifierFactory(
            condition=self.buff, check_type=ward_reading, modifier_value=5
        )

    def technique(self, *, with_damage: bool) -> Technique:
        technique = TechniqueFactory(name="Searing Ward", damage_profile=False)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=self.buff,
            target_kind=ConditionTargetKind.ALLY,
            modifier_size=ModifierSize.LARGE,
        )
        if with_damage:
            TechniqueDamageProfileFactory(technique=technique)
        return technique

    def resave(self, technique: Technique) -> list[str]:
        """Post the technique's change page back unchanged, as staff pressing Save."""
        url = reverse("admin:arxii_technique_change", args=[technique.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        data = untouched_post(page)
        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)
        errors = page.context["adminform"].form.errors
        self.assertFalse(errors, errors)
        return [str(message) for message in response.context["messages"]]

    def test_a_two_effect_technique_sized_large_warns_on_save(self) -> None:
        messages = self.resave(self.technique(with_damage=True))

        self.assertIn(
            "Ward Sight is sized Large, but Searing Ward does 1 other thing as well, so this "
            "buff shares the cast's power: at most Moderate.",
            messages,
        )

    def test_a_buff_only_technique_sized_large_saves_quietly(self) -> None:
        messages = self.resave(self.technique(with_damage=False))

        self.assertFalse([m for m in messages if "is sized" in m], messages)

    def test_narrow_use_allows_one_step_more(self) -> None:
        technique = self.technique(with_damage=True)
        _set_rows(technique, narrow_use=True)

        messages = self.resave(technique)

        self.assertFalse([m for m in messages if "is sized" in m], messages)

    def test_a_sized_condition_that_changes_no_check_warns(self) -> None:
        technique = TechniqueFactory(name="Empty Gesture", damage_profile=False)
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=ConditionTemplateFactory(name="Hollow"),
            target_kind=ConditionTargetKind.ALLY,
            modifier_size=ModifierSize.LARGE,
        )

        messages = self.resave(technique)

        self.assertIn(
            "Hollow is sized Large, but it changes no check or stat, so its size has nothing "
            "to act on yet.",
            messages,
        )


class StaffTuneTheValueTable(JourneyCase):
    """Staff author fractions, overrides, baselines and tapers, and read a pile (#4594, #5093)."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        self.sign_in_staff("tuner")

    def test_every_new_table_has_an_admin_page(self) -> None:
        for name in (
            "modifiersizefraction",
            "modifiervalue",
            "modifierlevelbaseline",
            "modifiertaper",
            "castpowerlevel",
            "castoutcomelevelshift",
        ):
            response = self.client.get(reverse(f"admin:arxii_{name}_changelist"))
            self.assertEqual(response.status_code, 200, name)

    def test_staff_add_an_override_row_and_read_it_in_ranks(self) -> None:
        response = self.client.post(
            reverse("admin:arxii_modifiervalue_add"),
            {
                "lane": ModifierLane.CHECK,
                "level": "7",
                "size": str(ModifierSize.LARGE),
                "value": "15",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        row = ModifierValue.objects.get(level=7, size=ModifierSize.LARGE)
        self.assertEqual(row.value, 15)

        page = self.client.get(reverse("admin:arxii_modifiervalue_change", args=[row.pk]))

        # Level 7's baseline is 66 and the level-6 tier adds 24, so her typical total is 90
        # (rank 10, a level 8 points wide): 15 is 17% of the total and 1.88 ranks
        # (15 / 8 = 1.875, rounded half to even).
        self.assertContains(
            page,
            "A level-7 character&#x27;s typical total is 90: this value is 17% of it; "
            "1.88 of a rank band at that total.",
        )

    def test_staff_add_a_baseline_and_a_taper_row(self) -> None:
        self.client.post(
            reverse("admin:arxii_modifierlevelbaseline_add"),
            {"lane": ModifierLane.CHECK, "level": "31", "baseline": "258"},
        )
        self.client.post(
            reverse("admin:arxii_modifiertaper_add"),
            {
                "lane": ModifierLane.CHECK,
                "source_kind": ModifierSourceKind.STRAIN,
                "ratio": "0.5000",
                "floor": "0.2500",
            },
        )

        self.assertEqual(level_baseline(31), 258)
        self.assertEqual(level_baseline(5), 50)
        rule = load_taper_rules()[ModifierSourceKind.STRAIN]
        self.assertEqual((rule.ratio, rule.floor), (Decimal("0.5000"), Decimal("0.2500")))
        page = self.client.get(reverse("admin:arxii_modifiertaper_changelist"))
        self.assertContains(page, "Strain")

    def test_the_dashboard_shows_a_tapered_pile(self) -> None:
        response = self.client.get(
            reverse("admin_tuning_checks"),
            {
                "pile_character_level": "6",
                "pile_modifier_level": "6",
                "pile_size": str(ModifierSize.LARGE),
                "pile_count": "10",
            },
        )

        self.assertEqual(response.status_code, 200)
        pile = response.context["pile"]
        self.assertEqual(
            (pile.baseline, pile.modifier_value, pile.plain_total, pile.tapered_total),
            (82, 4, 40, 29),
        )
        # A level-6 character's typical total is 58 plus the tier's 24 = 82, the start of rank
        # 6; 82 + 29 = 111 is rank 9 (starts at 106).
        self.assertEqual(pile.rank_before, "Expert (rank 6)")
        self.assertEqual(pile.rank_after, "Rank 9")
        self.assertContains(response, "+29: Rank 9")


def _set_rows(technique: Technique, **fields: object) -> None:
    """Edit a technique's applied-condition rows the way an admin save does (one save each)."""
    for row in technique.condition_applications.all():
        for name, value in fields.items():
            setattr(row, name, value)
        row.save()
