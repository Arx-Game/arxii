"""Journeys for distinctions and scene surroundings on checks (#4638, slice 5 of #4551).

Corvin is a factor who haggles in the river market. Staff gave his distinctions' haggling
effects a size, and the market scene's surroundings a level and a size. He gains each
distinction through ``grant_distinction`` (the one acquisition seam every grant uses);
his next check, through ``perform_check_with_modifiers``, reads each sized distinction
from the modifier value table at HIS level and the effect's size, and the market's
surroundings at their authored level and size. The CHARACTER pile tapers lightly (each
extra at 7/8 of the one before, never below 2/3). The size fractions, level baselines and
taper rows are the example seed, so these journeys also prove the seed is coherent. On the
check lane a size is a fraction of one level's width of 8 points: Minor 1, Moderate 2, Large 4,
Exceptional 6, Paramount 8, at every level unless staff override a level's row.

- One distinction adds the table's number for its holder's level and its size; a staff
  override at a higher holder's level shows in what that holder adds.
- Rank steps a sized effect up the size ladder through its authored rank sizes, and a
  rank with no size of its own keeps the nearest lower one (#4660); a sized effect with
  no rank sizes adds the same table number at every rank. An unsized effect still adds
  its authored per-rank value. One distinction can step one effect and keep another as is.
- Three distinctions on one check add the tapered total.
- An unsized distinction, and an achievement reward on the same path, add their authored
  values and still taper with the others.
- A sized penalty stays a penalty, in its own pile.
- Without a level (no class) or a size fraction, a sized distinction adds its authored tenths.
- The market's surroundings add their table value at their own level, whoever rolls;
  unsized surroundings add their authored tenths of a rank.
- Staff set an effect's size and a scene's level and size on the admin pages; Paramount
  and a half-sized surroundings row are refused. Staff author an effect's rank sizes on
  the effect's page; rank 1, a rank past the maximum, Paramount and a rank size on an
  unsized effect are refused.

These journeys read the check through ``perform_check_with_modifiers``, the seam every roll
uses since #4629, including the player's own ``check <name>``.
"""

from __future__ import annotations

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from evennia.objects.models import ObjectDB

from integration_tests.harness import JourneyCase
from world.checks.constants import (
    VOW_ONLY_SIZE_REFUSAL,
    ModifierLane,
    ModifierSize,
    ModifierSourceKind,
)
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.modifier_models import ModifierSizeFraction, ModifierValue
from world.checks.modifier_values import load_value_table
from world.checks.services import collect_check_modifiers, perform_check_with_modifiers
from world.checks.types import CheckResult, ModifierContribution
from world.classes.factories import CharacterClassLevelFactory
from world.distinctions.admin import DistinctionEffectInline, DistinctionEffectRankSizeInline
from world.distinctions.factories import (
    DistinctionEffectFactory,
    DistinctionEffectRankSizeFactory,
    DistinctionFactory,
)
from world.distinctions.models import Distinction, DistinctionEffect
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier, ModifierSource
from world.scenes.admin import SceneCheckModifierInline
from world.scenes.factories import SceneFactory
from world.scenes.models import Scene, SceneCheckModifier
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import StatTraitFactory

# What each effect authors per rank, in tenths of a rank, and the points that makes at 8 points
# a rank; a sized effect must NOT add it.
AUTHORED_TENTHS = 6
AUTHORED_POINTS = 5


class DistinctionsOnChecks(JourneyCase):
    """Corvin's distinctions at the haggling table."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        self.room = self.make_room("The River Market")
        self.haggling = CheckTypeFactory(name="Haggling")
        self.stat = StatTraitFactory()
        CheckTypeTraitFactory(check_type=self.haggling, trait=self.stat, weight=1)
        self.target = ModifierTargetFactory(
            name="haggling_check",
            category=ModifierCategoryFactory(name="check"),
            target_check_type=self.haggling,
        )
        self.corvin = self.factor("Corvin", level=6)
        self.table = load_value_table(ModifierLane.CHECK)

    # -- setup helpers ----------------------------------------------------------

    def factor(self, name: str, *, level: int | None) -> ObjectDB:
        character = self.make_player(name, room=self.room)
        character.traits.set_trait_value(self.stat.name, 20)
        if level is not None:
            CharacterClassLevelFactory(character=character.sheet_data, level=level, is_primary=True)
            character.sheet_data.invalidate_class_level_cache()
        return character

    def distinction(
        self,
        name: str,
        *,
        per_rank: int = AUTHORED_TENTHS,
        size: int | None = ModifierSize.LARGE,
        max_rank: int = 1,
    ) -> Distinction:
        """A distinction whose haggling effect staff authored at ``size``."""
        distinction = DistinctionFactory(name=name, slug=name.lower().replace(" ", "-"))
        distinction.max_rank = max_rank
        distinction.save(update_fields=["max_rank"])
        DistinctionEffectFactory(
            distinction=distinction,
            target=self.target,
            value_per_rank=per_rank,
            modifier_size=size,
        )
        return distinction

    def grant(self, character: ObjectDB, distinction: Distinction) -> None:
        grant_distinction(character.sheet_data, distinction, origin=DistinctionOrigin.GM_AWARD)

    def haggle(self, character: ObjectDB) -> CheckResult:
        return perform_check_with_modifiers(character, self.haggling, target_difficulty=50)

    def gain(self, character: ObjectDB, before: CheckResult) -> int:
        return self.haggle(character).total_points - before.total_points

    def contributions(self, character: ObjectDB) -> list[ModifierContribution]:
        return collect_check_modifiers(character.sheet_data, self.haggling).contributions

    # -- journeys -----------------------------------------------------------------

    def test_one_distinction_adds_its_table_number_at_its_holders_level(self) -> None:
        silver_tongue = self.distinction("Silver Tongue")
        before = self.haggle(self.corvin)

        self.grant(self.corvin, silver_tongue)

        # The seed's Large modifier is half of an 8-point level, 4 at level 6, not the authored 5.
        self.assertEqual(self.table.value(6, ModifierSize.LARGE), 4)
        self.assertEqual(self.gain(self.corvin, before), 4)
        (row,) = self.contributions(self.corvin)
        self.assertEqual(
            (row.source_kind, row.source_label, row.value, row.level, row.size),
            (ModifierSourceKind.CHARACTER, "Silver Tongue", 4, 6, ModifierSize.LARGE),
        )

        # A level-11 factor with the same distinction reads level 11's row: staff's override
        # makes Large worth 6 there.
        ModifierValue.objects.create(
            lane=ModifierLane.CHECK, level=11, size=ModifierSize.LARGE, value=6
        )
        maren = self.factor("Maren", level=11)
        maren_before = self.haggle(maren)
        self.grant(maren, silver_tongue)
        self.assertEqual(self.gain(maren, maren_before), 6)

    def step(self, distinction: Distinction, *sizes: tuple[int, int]) -> None:
        """Author the distinction's haggling effect's size at each ``(rank, size)``."""
        effect = distinction.effects.get(target=self.target)
        for rank, size in sizes:
            DistinctionEffectRankSizeFactory(effect=effect, rank=rank, size=size)

    def gains_by_rank(self, distinction: Distinction, check_type=None) -> list[int]:
        """Corvin's gain on the check at each rank, granting one rank at a time."""
        check_type = check_type or self.haggling
        before = perform_check_with_modifiers(self.corvin, check_type, target_difficulty=50)
        gains = []
        for _rank in range(distinction.max_rank):
            self.grant(self.corvin, distinction)
            after = perform_check_with_modifiers(self.corvin, check_type, target_difficulty=50)
            gains.append(after.total_points - before.total_points)
        return gains

    def test_rank_steps_the_size_up_the_ladder(self) -> None:
        # The seed at level 6: Minor 1, Moderate 2, Large 4.
        sizes = (ModifierSize.MINOR, ModifierSize.MODERATE, ModifierSize.LARGE)
        self.assertEqual([self.table.value(6, size) for size in sizes], [1, 2, 4])
        fluent = self.distinction("Market Fluency", size=ModifierSize.MINOR, max_rank=3)
        self.step(fluent, (2, ModifierSize.MODERATE), (3, ModifierSize.LARGE))

        # Rank 1 is the effect's own Minor; ranks 2 and 3 take their authored sizes.
        self.assertEqual(self.gains_by_rank(fluent), [1, 2, 4])
        (row,) = self.contributions(self.corvin)
        self.assertEqual((row.value, row.level, row.size), (4, 6, ModifierSize.LARGE))

    def test_a_rank_with_no_size_keeps_the_nearest_lower_one(self) -> None:
        # Minor, Minor, Large, Large: staff only authored rank 3.
        fluent = self.distinction("Market Fluency", size=ModifierSize.MINOR, max_rank=4)
        self.step(fluent, (3, ModifierSize.LARGE))

        self.assertEqual(self.gains_by_rank(fluent), [1, 1, 4, 4])

    def test_a_sized_effect_with_no_rank_sizes_is_the_same_at_every_rank(self) -> None:
        fluent = self.distinction("Market Fluency", max_rank=3)

        # Large at level 6 is 4, and rank never multiplies it (#4660).
        self.assertEqual(self.gains_by_rank(fluent), [4, 4, 4])

    def test_an_unsized_effect_still_follows_its_per_rank_value(self) -> None:
        old_habits = self.distinction("Old Habits", size=None, max_rank=3)

        # 6, 12 and 18 tenths of an 8-point rank.
        self.assertEqual(self.gains_by_rank(old_habits), [5, 10, 14])

    def test_one_distinction_steps_one_effect_and_keeps_another_unsized(self) -> None:
        appraisal = CheckTypeFactory(name="Appraisal")
        CheckTypeTraitFactory(check_type=appraisal, trait=self.stat, weight=1)
        appraisal_target = ModifierTargetFactory(
            name="appraisal_check",
            category=ModifierCategoryFactory(name="check"),
            target_check_type=appraisal,
        )
        trader = self.distinction("Born Trader", size=ModifierSize.MINOR, max_rank=2)
        self.step(trader, (2, ModifierSize.LARGE))
        DistinctionEffectFactory(
            distinction=trader,
            target=appraisal_target,
            value_per_rank=AUTHORED_TENTHS,
            modifier_size=ModifierSize.MODERATE,
        )
        haggle_before = self.haggle(self.corvin)
        appraise_before = perform_check_with_modifiers(self.corvin, appraisal, target_difficulty=50)

        def appraise_gain() -> int:
            after = perform_check_with_modifiers(self.corvin, appraisal, target_difficulty=50)
            return after.total_points - appraise_before.total_points

        self.grant(self.corvin, trader)
        self.assertEqual((self.gain(self.corvin, haggle_before), appraise_gain()), (1, 2))

        # Rank 2: haggling steps from Minor to Large; appraisal stays Moderate.
        self.grant(self.corvin, trader)
        self.assertEqual((self.gain(self.corvin, haggle_before), appraise_gain()), (4, 2))
        (appraise_row,) = collect_check_modifiers(self.corvin.sheet_data, appraisal).contributions
        self.assertEqual((appraise_row.value, appraise_row.size), (2, ModifierSize.MODERATE))

    def test_three_distinctions_taper(self) -> None:
        before = self.haggle(self.corvin)

        for name in ("Silver Tongue", "Ledger Mind", "Patient Eye"):
            self.grant(self.corvin, self.distinction(name))

        # 4 + 4 x 7/8 + 4 x (7/8)^2 = 10.56, rounded once.
        self.assertEqual(self.gain(self.corvin, before), 11)
        self.assertEqual(sorted(c.value for c in self.contributions(self.corvin)), [4, 4, 4])

    def test_unsized_rows_are_a_share_of_a_rank_and_taper(self) -> None:
        before = self.haggle(self.corvin)
        self.grant(self.corvin, self.distinction("Old Habits", size=None))
        self.assertEqual(self.gain(self.corvin, before), AUTHORED_POINTS)

        for name in ("Silver Tongue", "Ledger Mind", "Patient Eye"):
            self.grant(self.corvin, self.distinction(name))
        # The unsized 5 outweighs each 4, so it leads the pile: 5 + 4 x (7/8 + (7/8)^2 +
        # (7/8)^3) = 14.24, not the plain 11 + 5.
        self.assertEqual(self.gain(self.corvin, before), 14)
        old_habits = next(
            c for c in self.contributions(self.corvin) if c.source_label == "Old Habits"
        )
        self.assertEqual((old_habits.value, old_habits.level, old_habits.size), (5, None, None))

        # An achievement reward reaches checks on the same CharacterModifier path: unsized,
        # and second in the same CHARACTER pile (5, 5, 4, 4, 4 at 1, 7/8, (7/8)^2, (7/8)^3 and
        # the 2/3 floor): 5 + 4.375 + 3.06 + 2.68 + 2.67 = 17.78.
        CharacterModifier.objects.create(
            character=self.corvin.sheet_data,
            source=ModifierSource.objects.create(achievement_reward=True),
            target=self.target,
            value=AUTHORED_TENTHS,
        )
        self.assertEqual(self.gain(self.corvin, before), 18)
        reward = next(
            c for c in self.contributions(self.corvin) if c.source_label == "Achievement reward"
        )
        self.assertEqual(
            (reward.source_kind, reward.value, reward.level),
            (ModifierSourceKind.CHARACTER, 5, None),
        )

    def test_a_sized_penalty_stays_a_penalty_in_its_own_pile(self) -> None:
        before = self.haggle(self.corvin)

        self.grant(self.corvin, self.distinction("Silver Tongue"))
        self.grant(self.corvin, self.distinction("Known Cheat", per_rank=-3))

        # +4 and -4 sit in separate piles, so neither tapers the other.
        self.assertEqual(self.gain(self.corvin, before), 0)
        self.assertEqual(sorted(c.value for c in self.contributions(self.corvin)), [-4, 4])

    def test_without_a_level_or_a_size_fraction_the_authored_tenths_stay(self) -> None:
        silver_tongue = self.distinction("Silver Tongue")
        drifter = self.factor("Drifter", level=None)
        drifter_before = self.haggle(drifter)
        self.grant(drifter, silver_tongue)
        # No class level: no level to read the table at.
        self.assertEqual(self.gain(drifter, drifter_before), AUTHORED_POINTS)

        ModifierSizeFraction.objects.filter(lane=ModifierLane.CHECK).delete()
        before = self.haggle(self.corvin)
        self.grant(self.corvin, silver_tongue)
        self.assertEqual(self.gain(self.corvin, before), AUTHORED_POINTS)
        (row,) = self.contributions(self.corvin)
        self.assertEqual((row.value, row.level, row.size), (AUTHORED_POINTS, None, None))

    def test_the_distinction_list_names_the_size_not_the_flat_number(self) -> None:
        for distinction in (
            self.distinction("Silver Tongue"),
            self.distinction("Old Habits", size=None),
        ):
            # No authored description, so the list writes the effect's own line.
            for effect in distinction.effects.all():
                effect.description = ""
                effect.save(update_fields=["description"])

        response = self.api(self.account_of(self.corvin)).get("/api/distinctions/distinctions/")

        self.assertEqual(response.status_code, 200)
        summaries = {row["name"]: row["effects_summary"] for row in response.json()}
        # A sized check effect is worth its holder's level, so the list names its size.
        self.assertEqual(summaries["Silver Tongue"], [{"text": "+Large haggling_check"}])
        self.assertEqual(summaries["Old Habits"], [{"text": "+6 haggling_check"}])


class SurroundingsOnChecks(JourneyCase):
    """The river market's surroundings help whoever haggles there."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        self.room = self.make_room("The River Market")
        self.haggling = CheckTypeFactory(name="Haggling")
        stat = StatTraitFactory()
        CheckTypeTraitFactory(check_type=self.haggling, trait=stat, weight=1)
        self.corvin = self.make_player("Corvin", room=self.room)
        self.corvin.traits.set_trait_value(stat.name, 20)
        CharacterClassLevelFactory(character=self.corvin.sheet_data, level=6, is_primary=True)
        self.corvin.sheet_data.invalidate_class_level_cache()
        self.market = SceneFactory(name="Market Day")

    def haggle(self, scene: Scene | None) -> CheckResult:
        return perform_check_with_modifiers(
            self.corvin, self.haggling, target_difficulty=50, scene=scene
        )

    def test_sized_surroundings_add_their_table_value_at_their_own_level(self) -> None:
        SceneCheckModifier.objects.create(
            scene=self.market,
            check_type=self.haggling,
            modifier_value=AUTHORED_TENTHS,
            modifier_level=11,
            modifier_size=ModifierSize.LARGE,
        )

        # Large at level 11 is 4; Corvin's own level (6) is never read.
        self.assertEqual(self.haggle(self.market).total_points - self.haggle(None).total_points, 4)
        (row,) = collect_check_modifiers(
            self.corvin.sheet_data, self.haggling, scene=self.market
        ).contributions
        self.assertEqual(
            (row.source_kind, row.source_label, row.value, row.level, row.size),
            (
                ModifierSourceKind.SCENE,
                "Scene surroundings: Market Day",
                4,
                11,
                ModifierSize.LARGE,
            ),
        )

    def test_unsized_surroundings_are_a_share_of_a_rank(self) -> None:
        SceneCheckModifier.objects.create(
            scene=self.market, check_type=self.haggling, modifier_value=-5
        )

        self.assertEqual(self.haggle(self.market).total_points - self.haggle(None).total_points, -4)


class StaffSizeDistinctionsAndSurroundings(JourneyCase):
    """Staff author an effect's size and a scene's level and size on the admin pages."""

    def setUp(self) -> None:
        super().setUp()
        self.staff = get_user_model().objects.create_superuser("tuner", "t@example.com", "pw-12345")
        self.client.force_login(self.staff)
        self.haggling = CheckTypeFactory(name="Haggling")
        self.target = ModifierTargetFactory(
            name="haggling_check",
            category=ModifierCategoryFactory(name="check"),
            target_check_type=self.haggling,
        )
        self.request = RequestFactory().post("/")
        self.request.user = self.staff

    def test_the_distinction_page_offers_the_size_and_paramount_is_refused(self) -> None:
        distinction = DistinctionFactory(name="Silver Tongue", slug="silver-tongue")
        body = self.client.get(f"/admin/arxii/distinction/{distinction.pk}/change/").content
        self.assertIn(b"effects-0-modifier_size", body)
        self.assertIn(b"Major", body)

        inline = DistinctionEffectInline(Distinction, admin.site)
        formset_class = inline.get_formset(self.request, distinction)
        prefix = formset_class.get_default_prefix()
        posted = {
            f"{prefix}-TOTAL_FORMS": "1",
            f"{prefix}-INITIAL_FORMS": "0",
            f"{prefix}-0-target": str(self.target.pk),
            f"{prefix}-0-value_per_rank": "5",
            f"{prefix}-0-modifier_size": str(ModifierSize.FULL),
            f"{prefix}-0-amount_per": "1",  # the form's pre-filled step (#4878)
            f"{prefix}-0-description": "Talks a price down.",
        }
        refused = formset_class(posted, instance=distinction, prefix=prefix)
        self.assertFalse(refused.is_valid())
        self.assertIn(
            VOW_ONLY_SIZE_REFUSAL,
            refused.forms[0].errors["modifier_size"],
        )
        posted[f"{prefix}-0-modifier_size"] = str(ModifierSize.LARGE)
        accepted = formset_class(posted, instance=distinction, prefix=prefix)
        self.assertTrue(accepted.is_valid(), accepted.errors)

    def test_the_effect_page_authors_rank_sizes_and_refuses_bad_rows(self) -> None:
        distinction = DistinctionFactory(name="Market Fluency", slug="market-fluency")
        distinction.max_rank = 3
        distinction.save(update_fields=["max_rank"])
        effect = DistinctionEffectFactory(
            distinction=distinction, target=self.target, modifier_size=ModifierSize.MINOR
        )
        body = self.client.get(f"/admin/arxii/distinctioneffect/{effect.pk}/change/").content
        self.assertIn(b"rank_sizes-__prefix__-rank", body)
        self.assertIn(b"rank_sizes-__prefix__-size", body)

        inline = DistinctionEffectRankSizeInline(DistinctionEffect, admin.site)
        formset_class = inline.get_formset(self.request, effect)
        prefix = formset_class.get_default_prefix()

        def submit(rank: int, size: int, instance: DistinctionEffect = effect):
            posted = {
                f"{prefix}-TOTAL_FORMS": "1",
                f"{prefix}-INITIAL_FORMS": "0",
                f"{prefix}-0-rank": str(rank),
                f"{prefix}-0-size": str(size),
            }
            return formset_class(posted, instance=instance, prefix=prefix)

        past_max = submit(4, ModifierSize.LARGE)
        self.assertFalse(past_max.is_valid())
        self.assertIn("This distinction's maximum rank is 3.", past_max.forms[0].errors["rank"])

        paramount = submit(2, ModifierSize.FULL)
        self.assertFalse(paramount.is_valid())
        self.assertIn(
            VOW_ONLY_SIZE_REFUSAL,
            paramount.forms[0].errors["size"],
        )

        # Rank 1 is the effect's own size, refused in words, not by constraint name.
        rank_one = submit(1, ModifierSize.LARGE)
        self.assertFalse(rank_one.is_valid())
        self.assertEqual(
            ["Rank 1 is the effect's own size. Rank sizes start at rank 2."],
            rank_one.forms[0].errors["rank"],
        )

        unsized = DistinctionEffectFactory(
            distinction=DistinctionFactory(name="Old Habits", slug="old-habits", max_rank=3),
            target=self.target,
            modifier_size=None,
        )
        refused = submit(2, ModifierSize.LARGE, unsized)
        self.assertFalse(refused.is_valid())
        # Form-wide, where the tabular inline shows it; the effect field is hidden there.
        self.assertEqual(
            ["This effect has no size, so it has no rank sizes. Give it a rank-1 size first."],
            refused.forms[0].non_field_errors(),
        )

        accepted = submit(3, ModifierSize.LARGE)
        self.assertTrue(accepted.is_valid(), accepted.errors)
        accepted.save()
        self.assertEqual(effect.size_at_rank(3), ModifierSize.LARGE)
        self.assertEqual(effect.size_at_rank(2), ModifierSize.MINOR)

    def test_the_scene_page_offers_level_and_size_and_refuses_half_a_pair(self) -> None:
        scene = SceneFactory(name="Market Day")
        body = self.client.get(f"/admin/arxii/scene/{scene.pk}/change/").content
        self.assertIn(b"check_modifiers-__prefix__-modifier_level", body)
        self.assertIn(b"check_modifiers-__prefix__-modifier_size", body)

        inline = SceneCheckModifierInline(Scene, admin.site)
        formset_class = inline.get_formset(self.request, scene)
        prefix = formset_class.get_default_prefix()
        posted = {
            f"{prefix}-TOTAL_FORMS": "1",
            f"{prefix}-INITIAL_FORMS": "0",
            f"{prefix}-0-check_type": str(self.haggling.pk),
            f"{prefix}-0-modifier_value": "5",
            f"{prefix}-0-modifier_level": "11",
        }
        half = formset_class(posted, instance=scene, prefix=prefix)
        self.assertFalse(half.is_valid())
        self.assertIn("modifier_size", half.forms[0].errors)

        posted[f"{prefix}-0-modifier_size"] = str(ModifierSize.FULL)
        paramount = formset_class(posted, instance=scene, prefix=prefix)
        self.assertFalse(paramount.is_valid())

        posted[f"{prefix}-0-modifier_size"] = str(ModifierSize.LARGE)
        accepted = formset_class(posted, instance=scene, prefix=prefix)
        self.assertTrue(accepted.is_valid(), accepted.errors)
