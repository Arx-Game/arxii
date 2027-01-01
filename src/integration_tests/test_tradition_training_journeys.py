"""Journeys for Tradition Training teaching the Magic skills at character creation.

A living Tradition offers three schooling stances, an orphaned one the first two, a
self-taught one none (#4457); the stance a player pays for gives Magic training points
(its distinction's ``magic_training_points`` effect at the stance's rank, slice 2 of
#4659) that the player spends on Magic skills, and CG skill points can never buy a Magic
skill or one of its specializations. Driven over the REST seam the browser uses: the
Tradition list, the distinctions sync, the draft PATCH and detail, and staff adding the
draft to the roster. A finalized character's cast then rolls her Path's Magic skill at 10
plus what she allocated (the Path's skill starts at 10, #5394), through
``dispatch_player_action`` on ``cast_technique`` as the web client casts.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from integration_tests.tradition_teaching_helpers import (
    author_the_three_skills,
    tradition_teaching,
)
from world.character_creation.constants import (
    CG_MODIFIER_CATEGORY,
    MAGIC_SKILL_POINTS_REFUSAL,
    MAGIC_TRAINING_POINTS_TARGET,
    ApplicationStatus,
    OfferChapter,
    TraditionState,
)
from world.character_creation.factories import (
    BeginningTraditionFactory,
    CharacterDraftFactory,
    DistinctionOfferFactory,
    DraftApplicationFactory,
    SchoolingLineFactory,
    single_resonance_weights,
)
from world.character_creation.models import CharacterDraft, DistinctionOffer
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult, ExtraTraitTerm
from world.classes.factories import PathFactory
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    GiftFactory,
    PathGiftGrantFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    TraditionFactory,
    TraditionGiftGrantFactory,
    primal_resonance,
)
from world.magic.models import CharacterAnima, Resonance
from world.magic.seeds_cast import get_standalone_cast_template
from world.magic.services.teaching_fit import get_teaching_config
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.skills.factories import (
    SkillFactory,
    SkillPointBudgetFactory,
    SpecializationFactory,
)
from world.skills.models import SkillPointBudget
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    CheckOutcome,
    PointConversionRange,
    TraitCategory,
    TraitChangeSource,
    TraitType,
)
from world.vitals.models import CharacterVitals

#: Magic training points per rank of Tradition Training: rank 1 gives 20, rank 2 gives 40.
POINTS_PER_RANK = 20


class _StanceDrafts:
    """The Tradition Training stances and the REST calls that drive a draft through them.

    A mixin ahead of ``FinalizationTestMixin`` and ``JourneyCase``. ``_author_the_stances``
    runs in ``setUpTestData``: one Tradition Training distinction, and for each stance a
    line that grants it and an offer that opens it at the Tradition step.
    """

    @classmethod
    def _author_the_stances(cls) -> None:
        cls.training = DistinctionFactory(name="Tradition Training", cost_per_rank=1, max_rank=2)
        # Each rank of Tradition Training also adds Magic training points to spend (#4659).
        pool_target = ModifierTargetFactory(
            name=MAGIC_TRAINING_POINTS_TARGET,
            category=ModifierCategoryFactory(name=CG_MODIFIER_CATEGORY),
        )
        DistinctionEffectFactory(
            distinction=cls.training, target=pool_target, value_per_rank=POINTS_PER_RANK
        )
        SkillPointBudgetFactory(pk=1)
        cls.offers = {}
        for rank in (0, 1, 2):
            line = SchoolingLineFactory(
                rank=rank,
                name=f"Stance {rank}",
                player_line="Years of it.",
                grants=cls.training,
            )
            cls.offers[rank] = DistinctionOfferFactory(
                distinction=cls.training,
                chapter=OfferChapter.TRADITION_STEP,
                schooling_line=line,
            )

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        # Staff own the drafts: add-to-roster is staff-only and a draft is owner-scoped.
        self.account = AccountFactory(is_staff=True)
        self.client = self.api(self.account)

    def _draft_url(self, draft) -> str:
        return f"/api/character-creation/drafts/{draft.pk}/"

    def _select(self, draft, tradition) -> None:
        response = self.client.post(
            f"{self._draft_url(draft)}select-tradition/",
            {"tradition_id": tradition.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)

    def _sync(self, draft, rank: int):
        return self.client.put(
            f"/api/distinctions/drafts/{draft.pk}/distinctions/sync/",
            {
                "distinctions": [
                    {"id": self.training.pk, "rank": rank, "offer_id": self.offers[rank].pk}
                ]
            },
            format="json",
        )


class TraditionTrainingCGJourney(_StanceDrafts, FinalizationTestMixin, JourneyCase):
    """A Beginning with a living Tradition, an orphaned one and a self-taught one."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls._setup_finalization_base(
            cls, prefix="Tradition Training", height_min=1600, height_max=1700
        )
        cls.living = TraditionFactory()
        cls.orphaned = TraditionFactory()
        cls.self_taught = TraditionFactory()
        for tradition, state in (
            (cls.living, TraditionState.LIVING_MASTERS),
            (cls.orphaned, TraditionState.TEACHERS_GONE),
            (cls.self_taught, TraditionState.SELF_TAUGHT),
        ):
            BeginningTraditionFactory(beginning=cls.beginnings, tradition=tradition, state=state)
            TraditionGiftGrantFactory(tradition=tradition, gift=cls.gift)

        cls._author_the_stances()

        cls.thaumaturgy = SkillFactory(name="Thaumaturgy", category=TraitCategory.MAGIC)
        cls.geomancy = SkillFactory(name="Geomancy", category=TraitCategory.MAGIC)
        cls.hermetics = SkillFactory(name="Hermetics", category=TraitCategory.MAGIC)
        cls.lapsed = SkillFactory(name="Lapsed Lore", category=TraitCategory.MAGIC, is_active=False)
        cls.active_magic = (cls.thaumaturgy, cls.geomancy, cls.hermetics)
        cls.swordplay = SkillFactory(name="Swordplay", category=TraitCategory.COMBAT)
        cls.parrying = SpecializationFactory(name="Parrying", parent_skill=cls.swordplay)
        cls.wards = SpecializationFactory(name="Wards", parent_skill=cls.thaumaturgy)

    def _training_base(self, draft) -> int:
        """The draft's Magic training points from its distinctions, before fit bonuses."""
        response = self.client.get(self._draft_url(draft))
        self.assertEqual(response.status_code, 200, response.content)
        return sum(source["points"] for source in response.json()["magic_training"]["base_sources"])

    def _finalize(self, draft):
        """Staff add the draft to the roster; returns the new character's sheet."""
        response = self.client.post(f"{self._draft_url(draft)}add-to-roster/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return ObjectDB.objects.get(pk=response.json()["character_id"]).sheet_data

    def test_stance_rows_show_training_points_and_rank_cap(self) -> None:
        response = self.client.get(
            f"/api/character-creation/traditions/?beginning_id={self.beginnings.pk}"
        )
        self.assertEqual(response.status_code, 200, response.content)
        rows = {row["id"]: row for row in response.json()}
        living = rows[self.living.pk]["schooling"]
        self.assertEqual([s["rank"] for s in living], [0, 1, 2])
        self.assertEqual([s["training_points"] for s in living], [0, 20, 40])
        self.assertNotIn("magic_skill_floor", living[0])
        self.assertEqual([s["rank"] for s in rows[self.orphaned.pk]["schooling"]], [0, 1])
        self.assertEqual(rows[self.self_taught.pk]["schooling"], [])

    def _allocate_pool(self, draft, skill, *, room: int | None = None) -> int:
        """Put the draft's whole Magic training pool on ``skill`` (the Gift stage's PATCH).

        ``room`` is what ``skill`` can still take when it does not start at 0: the Path's
        own skill starts at 10 (#5394), so it takes 10 less than the others.
        """
        draft.refresh_from_db()
        total = draft.magic_training_pool.total
        # Past one skill's ceiling the rest goes on a second Magic skill.
        cap = SkillPointBudget.get_active_budget().max_skill_value if room is None else room
        spread = {str(skill.pk): min(total, cap)}
        if total > cap:
            spread[str(self.hermetics.pk)] = total - cap
        response = self.client.patch(
            self._draft_url(draft),
            {"draft_data": {"magic_skills": spread}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return total

    def test_rank_two_pick_finalizes_the_allocation(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.living)
        self.assertEqual(self._sync(draft, 2).status_code, 200)
        self.assertEqual(self._training_base(draft), 40)
        # The breakdown line names the rank held: "Tradition Training, rank 2" (#4659).
        sources = self.client.get(self._draft_url(draft)).json()["magic_training"]["base_sources"]
        self.assertEqual(
            [(s["name"], s["rank"], s["points"], s["show_rank"]) for s in sources],
            [(self.training.name, 2, 40, True)],
        )

        total = self._allocate_pool(draft, self.thaumaturgy)
        self.assertGreater(total, 0)

        sheet = self._finalize(draft)

        held = dict(
            CharacterTraitValue.objects.filter(
                character=sheet, trait__trait_type=TraitType.SKILL
            ).values_list("trait", "value")
        )
        self.assertEqual(sum(held.values()), total)
        self.assertIn(held[self.thaumaturgy.pk], range(1, total + 1))
        skill = self.thaumaturgy
        self.assertEqual(
            CharacterTraitValue.objects.get(character=sheet, trait=skill).value,
            held[skill.pk],
        )
        change = CharacterTraitChange.objects.get(character_sheet=sheet, trait=skill)
        self.assertEqual(change.source, TraitChangeSource.CHARACTER_CREATION)
        # Only allocated Magic skills are written; nothing lifts the rest.
        self.assertFalse(
            CharacterTraitValue.objects.filter(
                character=sheet, trait__in=[self.geomancy, self.lapsed]
            )
        )

    def test_orphaned_rank_one_finalizes_the_allocation_and_rank_two_refused(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.orphaned)

        refused = self._sync(draft, 2)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("is not offered to you here", refused.json()["detail"])

        self.assertEqual(self._sync(draft, 1).status_code, 200)
        self.assertEqual(self._training_base(draft), 20)
        total = self._allocate_pool(draft, self.geomancy)
        sheet = self._finalize(draft)
        self.assertEqual(
            CharacterTraitValue.objects.get(character=sheet, trait=self.geomancy).value,
            total,
        )

    def test_switching_tradition_drops_training(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.living)
        self.assertEqual(self._sync(draft, 2).status_code, 200)
        self.assertEqual(self._training_base(draft), 40)

        self._select(draft, self.orphaned)
        draft.refresh_from_db()
        self.assertEqual(self._training_base(draft), 0)
        self.assertNotIn(self.offers[2].pk, self._picked_offer_ids(draft))

        self._select(draft, self.living)
        self.assertEqual(self._sync(draft, 2).status_code, 200)
        self.assertEqual(self._training_base(draft), 40)
        self._select(draft, self.self_taught)
        self.assertEqual(self._training_base(draft), 0)

    @staticmethod
    def _picked_offer_ids(draft) -> set[int]:
        draft.refresh_from_db()
        return {
            offer_id
            for entry in draft.draft_data.get("distinctions", [])
            for offer_id in entry.get("offer_ids", [])
            if isinstance(offer_id, int)
        }

    def test_self_taught_writes_no_magic_rows(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.self_taught)
        self.assertEqual(self._training_base(draft), 0)

        sheet = self._finalize(draft)

        magic_ids = [skill.pk for skill in (*self.active_magic, self.lapsed)]
        self.assertFalse(CharacterTraitValue.objects.filter(character=sheet, trait__in=magic_ids))

    def test_magic_points_refused_with_names(self) -> None:
        draft = self._create_base_draft()
        ordinary = {
            "skills": {str(self.swordplay.pk): 30},
            "specializations": {str(self.parrying.pk): 10},
        }
        response = self.client.patch(
            self._draft_url(draft), {"draft_data": ordinary}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        errors = response.json()["stage_errors"][str(draft.Stage.ATTRIBUTES)]
        self.assertFalse([e for e in errors if e.startswith(MAGIC_SKILL_POINTS_REFUSAL)])

        magic = {
            "skills": {str(self.swordplay.pk): 30, str(self.thaumaturgy.pk): 30},
            "specializations": {str(self.parrying.pk): 10, str(self.wards.pk): 10},
        }
        response = self.client.patch(self._draft_url(draft), {"draft_data": magic}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        errors = response.json()["stage_errors"][str(draft.Stage.ATTRIBUTES)]
        self.assertIn(f"{MAGIC_SKILL_POINTS_REFUSAL}Thaumaturgy, Wards.", errors)

    def _cast_and_read_the_roll(
        self, character: ObjectDB, technique
    ) -> tuple[tuple[ExtraTraitTerm, ...], CheckResult]:
        """Cast ``technique`` on the web seam; return the terms its roll carried and the roll."""
        rolled: list[CheckResult] = []

        def spy(*args, **kwargs) -> CheckResult:
            result = perform_check(*args, **kwargs)
            rolled.append(result)
            return result

        success = CheckOutcome.objects.get(name="Success")
        with (
            force_check_outcome(success) as capture,
            patch("actions.services.perform_check", side_effect=spy),
        ):
            outcome = self.web(character, "cast_technique", technique_id=technique.pk)
        self.assertTrue(outcome.detail.success, outcome.detail.message)
        self.assertEqual(len(rolled), 1)
        return capture.extra_traits, rolled[0]

    def test_a_schooled_cast_rolls_its_magic_skill_at_the_allocated_value(self) -> None:
        # The CG Path's style skill is a Magic skill, so a cast on it adds that skill.
        CheckSystemSetupFactory.create()
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.SKILL,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        self.path.style = TechniqueStyleFactory(skill=self.thaumaturgy)
        self.path.save(update_fields=["style"])
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        lantern = self.make_room("The Lantern")
        SceneFactory(room=lantern)

        schooled_draft = self._create_base_draft(first_name="Ysmay")
        self._select(schooled_draft, self.living)
        self.assertEqual(self._sync(schooled_draft, 1).status_code, 200)
        self_taught_draft = self._create_base_draft(first_name="Hobb")
        self._select(self_taught_draft, self.self_taught)

        # Thaumaturgy is her Path's skill, so it starts at 10 of a possible 30 and takes 20
        # of her training; the rest of the pool goes on Hermetics.
        total = self._allocate_pool(schooled_draft, self.thaumaturgy, room=20)
        allocated = min(total, 20)
        casters = []
        for draft in (schooled_draft, self_taught_draft):
            sheet = self._finalize(draft)
            character = sheet.character
            character.location = lantern
            character.save()
            grant_technique(sheet.primary_persona, technique)
            CharacterAnima.objects.update_or_create(
                character=sheet, defaults={"current": 20, "maximum": 30}
            )
            CharacterVitals.objects.update_or_create(
                character_sheet=sheet,
                defaults={"health": 50, "max_health": 50, "base_max_health": 50},
            )
            casters.append(character)
        schooled, self_taught = casters

        term = ExtraTraitTerm(trait=self.thaumaturgy, weight=Decimal("1.00"))
        terms, schooled_roll = self._cast_and_read_the_roll(schooled, technique)
        self.assertEqual(terms, (term,))
        terms, self_taught_roll = self._cast_and_read_the_roll(self_taught, technique)
        self.assertEqual(terms, (term,))
        # The Path's skill starts at 10 for both (#5394): he spent nothing on it and holds
        # 10, and she holds 10 plus what she allocated.
        held = {
            caster: CharacterTraitValue.objects.get(
                character=caster.sheet_data, trait=self.thaumaturgy
            ).value
            for caster in casters
        }
        self.assertEqual(held, {self_taught: 10, schooled: 10 + allocated})
        self.assertEqual(schooled_roll.trait_points - self_taught_roll.trait_points, allocated)

    def test_a_stance_offer_saved_without_its_stance_is_not_offered(self) -> None:
        # Nothing in the database requires a Tradition Step offer to name a stance, so a
        # row saved without full_clean must not break the offers read for every draft.
        stranded = DistinctionOffer.objects.create(
            distinction=DistinctionFactory(name="Stranded Stance", max_rank=1),
            chapter=OfferChapter.TRADITION_STEP,
        )
        draft = self._create_base_draft()
        self._select(draft, self.living)

        response = self.client.get(f"{self._draft_url(draft)}offers/?chapter=tradition_step")

        self.assertEqual(response.status_code, 200, response.content)
        offered = {row["offer_id"] for row in response.json()["offers"]}
        self.assertEqual(offered, {offer.pk for offer in self.offers.values()})
        self.assertNotIn(stranded.pk, offered)
        listing = self.client.get(
            f"/api/character-creation/traditions/?beginning_id={self.beginnings.pk}"
        )
        self.assertEqual(listing.status_code, 200, listing.content)

        # A legacy pick of that offer, written before the offers read refused it, still
        # opens the draft, and gives no Magic training points.
        draft.refresh_from_db()
        draft.draft_data["distinctions"] = [
            {"distinction_id": stranded.distinction_id, "rank": 1, "offer_ids": [stranded.pk]}
        ]
        draft.save(update_fields=["draft_data"])
        self.assertEqual(self._training_base(draft), 0)


class TraditionsTeachCGJourney(_StanceDrafts, FinalizationTestMixin, JourneyCase):
    """The Gift stage offers a draft only the affinity skills its own Tradition teaches (#5326).

    The only Magic skills in this world are the three the affinities own, so the list a draft
    sees is exactly what its Tradition teaches: every Tradition teaches Reflection, and
    Heroism or Villainy only when staff ticked it. Rank 2 of Tradition Training gives a living
    Tradition's draft 40 points to spend, and one skill holds at most 30.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls._setup_finalization_base(
            cls, prefix="Traditions Teach", height_min=1700, height_max=1800
        )
        skills = author_the_three_skills()
        cls.evil = tradition_teaching("Ashen Court", skills["Villainy"])
        cls.good = tradition_teaching("Dawn Vigil", skills["Heroism"])
        cls.both = tradition_teaching("Twin Lamps", skills["Heroism"], skills["Villainy"])
        cls.plain = tradition_teaching("Grey Hall")
        cls.self_taught = tradition_teaching("Lone Road")
        for tradition, state in (
            (cls.evil, TraditionState.LIVING_MASTERS),
            (cls.good, TraditionState.LIVING_MASTERS),
            (cls.both, TraditionState.LIVING_MASTERS),
            (cls.plain, TraditionState.LIVING_MASTERS),
            (cls.self_taught, TraditionState.SELF_TAUGHT),
        ):
            BeginningTraditionFactory(beginning=cls.beginnings, tradition=tradition, state=state)
            TraditionGiftGrantFactory(tradition=tradition, gift=cls.gift)
        cls._author_the_stances()

    def setUp(self) -> None:
        super().setUp()
        # No fit bonus, so rank 2 is exactly the 40 points the stance gives.
        config = get_teaching_config()
        config.gift_fit_training_bonus = 0
        config.affinity_fit_training_bonus = 0
        config.save()

    def _payload(self, draft) -> dict:
        response = self.client.get(self._draft_url(draft))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _offered(self, draft) -> list[str]:
        return [skill["name"] for skill in self._payload(draft)["magic_training"]["skills"]]

    def _gift_errors(self, draft) -> list[str]:
        return self._payload(draft)["stage_errors"][str(draft.Stage.GIFT)]

    def _spend(self, draft, allocation: dict[str, int]) -> None:
        response = self.client.patch(
            self._draft_url(draft), {"draft_data": {"magic_skills": allocation}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_the_draft_says_what_a_match_is_worth_as_staff_set_it(self) -> None:
        config = get_teaching_config()
        config.gift_fit_training_bonus = 20
        config.affinity_fit_training_bonus = 30
        config.save()
        draft = self._create_base_draft()
        training = self._payload(draft)["magic_training"]
        self.assertEqual(training["gift_match_points"], 20)
        self.assertEqual(training["affinity_match_points"], 30)

    def test_the_tradition_list_names_the_skills_each_one_teaches(self) -> None:
        """The server sends the names; the web card composes "Teaches Reflection and Heroism".

        The sentence itself is joined in `TraditionPicker.tsx` and asserted by the component
        test `GiftStage.test.tsx` ("Teaches Reflection", "Teaches Reflection and Heroism",
        "Teaches Reflection, Heroism, and Villainy"); this journey asserts the exact names it
        is composed from, in order, for a Tradition that teaches Heroism, one that teaches
        both, one that teaches neither, and the self-taught one.
        """
        response = self.client.get(
            f"/api/character-creation/traditions/?beginning_id={self.beginnings.pk}"
        )
        self.assertEqual(response.status_code, 200, response.content)
        rows = {row["id"]: row for row in response.json()}
        self.assertEqual(rows[self.evil.pk]["taught_skill_names"], ["Reflection", "Villainy"])
        self.assertEqual(rows[self.good.pk]["taught_skill_names"], ["Reflection", "Heroism"])
        self.assertEqual(
            rows[self.both.pk]["taught_skill_names"], ["Reflection", "Heroism", "Villainy"]
        )
        self.assertEqual(rows[self.plain.pk]["taught_skill_names"], ["Reflection"])
        self.assertEqual(rows[self.self_taught.pk]["taught_skill_names"], ["Reflection"])

    def test_an_evil_traditions_draft_is_offered_reflection_and_villainy_not_heroism(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.evil)

        self.assertEqual(self._offered(draft), ["Reflection", "Villainy"])

        self._select(draft, self.good)
        self.assertEqual(self._offered(draft), ["Heroism", "Reflection"])

    def test_a_narrowed_list_still_lets_the_draft_be_finished(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.plain)
        self.assertEqual(self._sync(draft, 2).status_code, 200)

        magic = self._payload(draft)["magic_training"]
        self.assertEqual([skill["name"] for skill in magic["skills"]], ["Reflection"])
        # 40 points to spend, but one skill holds 30, so 30 is all she is asked to spend.
        self.assertEqual((magic["total"], magic["required_spend"]), (40, 30))
        self.assertIn("Spend all of your magical training: 30 left", self._gift_errors(draft))

        reflection = str(magic["skills"][0]["id"])
        self._spend(draft, {reflection: 30})

        self.assertFalse(
            [e for e in self._gift_errors(draft) if e.startswith("Spend all of your magical")]
        )

    def test_switching_tradition_drops_the_points_the_new_one_does_not_teach(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.evil)
        self.assertEqual(self._sync(draft, 2).status_code, 200)
        by_name = {
            skill["name"]: str(skill["id"])
            for skill in self._payload(draft)["magic_training"]["skills"]
        }
        self._spend(draft, {by_name["Reflection"]: 20, by_name["Villainy"]: 20})
        self.assertEqual(self._payload(draft)["magic_training"]["allocated"], 40)

        self._select(draft, self.good)

        magic = self._payload(draft)["magic_training"]
        held = {skill["name"]: skill["value"] for skill in magic["skills"]}
        self.assertEqual(held, {"Heroism": 0, "Reflection": 20})
        self.assertEqual(magic["allocated"], 20)
        draft.refresh_from_db()
        self.assertEqual(draft.draft_data["magic_skills"], {by_name["Reflection"]: 20})
        # She now has 20 left to spend on what her new Tradition teaches.
        self.assertIn("Spend all of your magical training: 20 left", self._gift_errors(draft))

    def test_the_self_taught_draft_is_offered_reflection_with_a_pool_of_zero(self) -> None:
        draft = self._create_base_draft()
        self._select(draft, self.self_taught)

        magic = self._payload(draft)["magic_training"]

        self.assertEqual([skill["name"] for skill in magic["skills"]], ["Reflection"])
        self.assertEqual((magic["total"], magic["required_spend"]), (0, 0))
        # A self-taught Tradition opens no schooling stance, so nothing adds to the pool.
        refused = self._sync(draft, 2)
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn("is not offered to you here", refused.json()["detail"])

    def test_a_draft_with_no_tradition_is_offered_none_of_the_affinity_skills(self) -> None:
        draft = self._create_base_draft()
        response = self.client.post(
            f"{self._draft_url(draft)}select-tradition/", {"tradition_id": None}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

        self.assertEqual(self._offered(draft), [])


class MagicTrainingAllocationJourney(JourneyCase):
    """A player spends the Magic training pool on the Gift stage over the draft API."""

    @classmethod
    def setUpTestData(cls) -> None:
        category = ModifierCategoryFactory(name=CG_MODIFIER_CATEGORY)
        target = ModifierTargetFactory(name=MAGIC_TRAINING_POINTS_TARGET, category=category)
        SkillPointBudgetFactory(pk=1)
        training = DistinctionFactory(name="Tradition Training")
        DistinctionEffectFactory(distinction=training, target=target, value_per_rank=30)
        path = PathFactory()
        gift = GiftFactory()
        tradition = TraditionFactory()
        PathGiftGrantFactory(path=path, gift=gift).starter_techniques.set(
            [TechniqueFactory(gift=gift, action_template=get_standalone_cast_template())]
        )
        technique = gift.techniques.first()
        cls.skills = [SkillFactory(category=TraitCategory.MAGIC) for _ in range(3)]
        cls.account = AccountFactory()
        cls.resonance = primal_resonance()
        cls.path, cls.tradition = path, tradition
        cls.draft_data = {
            "distinctions": [{"distinction_id": training.pk, "rank": 1}],
            "selected_gift_id": gift.pk,
            "selected_technique_ids": [technique.pk],
            "gift_resonance_weights": single_resonance_weights(cls.resonance),
        }
        cls.draft = cls._new_draft()

    @classmethod
    def _new_draft(cls, **drop: bool) -> CharacterDraft:
        data = {key: value for key, value in cls.draft_data.items() if key not in drop}
        return CharacterDraftFactory(
            account=cls.account,
            selected_path=cls.path,
            selected_tradition=cls.tradition,
            draft_data=data,
        )

    def _patch(self, magic_skills: dict[str, int]) -> dict:
        client = self.api(self.account)
        url = f"/api/character-creation/drafts/{self.draft.pk}/"
        response = client.patch(url, {"draft_data": {"magic_skills": magic_skills}}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return client.get(url).json()

    def test_allocation_shows_in_payload_and_gates_the_gift_stage(self) -> None:
        first, second, _third = (str(skill.pk) for skill in self.skills)
        stage = str(CharacterDraft.Stage.GIFT)

        body = self._patch({first: 20})
        self.assertEqual(body["magic_training"]["total"], 30)
        # The block steps by the active budget's tier, never a hard-coded 10.
        self.assertEqual(body["magic_training"]["step"], 10)
        # A one-rank distinction is named without its rank ("Tradition Training").
        self.assertEqual([s["show_rank"] for s in body["magic_training"]["base_sources"]], [False])
        self.assertEqual(body["magic_training"]["allocated"], 20)
        self.assertEqual(
            body["stage_errors"][stage], ["Spend all of your magical training: 10 left"]
        )

        body = self._patch({first: 20, second: 10})
        self.assertEqual(body["magic_training"]["allocated"], 30)
        self.assertEqual(body["stage_errors"][stage], [])
        values = {s["id"]: s["value"] for s in body["magic_training"]["skills"]}
        self.assertEqual(values[self.skills[0].pk], 20)
        self.assertEqual(values[self.skills[2].pk], 0)

    def test_resonance_picker_lists_rows_a_player_can_save(self) -> None:
        """The Gift stage's Resonance step: list resonances, save one, the error clears."""
        draft = self._new_draft(gift_resonance_weights=True)
        client = self.api(self.account)
        url = f"/api/character-creation/drafts/{draft.pk}/"
        stage = str(CharacterDraft.Stage.GIFT)
        self.assertIn(
            "Pick the feeling that gives you strength.",
            client.get(url).json()["stage_errors"][stage],
        )

        listed = client.get("/api/magic/resonances/")
        self.assertEqual(listed.status_code, 200, listed.content)
        rows = {row["id"]: row for row in listed.json()}
        self.assertEqual(set(rows), set(Resonance.objects.values_list("pk", flat=True)))
        self.assertEqual(rows[self.resonance.pk]["affinity_name"], self.resonance.affinity.name)

        response = client.patch(
            url,
            {"draft_data": {"gift_resonance_weights": single_resonance_weights(self.resonance)}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        errors = client.get(url).json()["stage_errors"][stage]
        self.assertNotIn("Pick the feeling that gives you strength.", errors)

    def test_resubmit_refuses_a_draft_that_cannot_submit(self) -> None:
        """Revisions that leave the training pool unspent cannot be resubmitted."""
        draft = self._new_draft()
        application = DraftApplicationFactory(
            draft=draft, status=ApplicationStatus.REVISIONS_REQUESTED
        )
        client = self.api(self.account)
        url = f"/api/character-creation/drafts/{draft.pk}/"
        stage = str(CharacterDraft.Stage.GIFT)
        self.assertEqual(
            client.get(url).json()["stage_errors"][stage],
            ["Spend all of your magical training: 30 left"],
        )

        response = client.post(f"{url}resubmit/", {}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], "Draft is not complete enough to submit.")
        application.refresh_from_db()
        self.assertEqual(application.status, ApplicationStatus.REVISIONS_REQUESTED)
