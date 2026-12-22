"""Staff create the default rows the code reads with a button (#5607).

The owner's words, 2026-12-19: "I just don't want to spend a few hours doing data entry that
requires no taste nor discernment", and "I just want to be *very* sure that it never
overwrites existing data once we alter it".

The issue: "The button only ever creates rows. A row that exists is left exactly as it is,
even when its values differ from the defaults." "Pressing it again creates nothing." "Every
row created is credited to the superuser who pressed." "A staff account that is not a
superuser gets 403 and nothing is created."

Each test goes through the admin pages with a signed-in account, as staff would. The expected
rows are ``DEFAULT_ROWS``, the list the page and the writer both read, and the numbers the
issue's table gives, written out below so a wrong number in the list is caught.

#5609 adds two more kinds of write: filling a column that is blank and adding a many-to-many
link that is missing. The owner's words, 2026-12-19: "non-destructive associations of
populating a blank field or creating a relationship that doesn't exist, just not replacing any
populated FK". The issue: "It never changes a value that is filled in, never removes a link,
and never deletes a row." "A fill or link whose target row is missing is listed as blocked."
"After a press the page says how many rows it created, how many fields it filled and how many
links it added." "A second press must create, fill and link nothing." "Edit one created row's
name and one filled field. Press again, and check the edited values are untouched."

Two scenarios, each built once in ``setUpTestData``. ``BeforeAnyPress`` holds what staff
authored before any press, which the press finds and leaves: the three affinities, two
Abyssal resonances and six Primal ones, conditions, a Path staff wired themselves, a Gift
staff renamed, a Gift with a substance of its own, the Fury config, and a superuser; none of
it is a default row. ``AfterOnePress`` is that plus one press by the superuser, and each of
its tests varies one piece of the result. Both classes keep only primary keys and flush the
idmapper on the last line of ``setUpTestData``. This is a plain ``TestCase`` and not
``JourneyCase`` because ``JourneyCase`` is tagged ``postgres``, which keeps it off the
SQLite fast tier these tests are meant to run on.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.db import DatabaseError, models
from django.test import Client, TestCase, tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from actions.models import ConsequencePool
from evennia_extensions.factories import RoomProfileFactory
from web.admin.tuning import required_content as rc
from world.achievements.models import StatDefinition
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierTaper
from world.classes.factories import PathFactory
from world.classes.models import Path
from world.combat.models import OpponentTierTemplate
from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.conditions.models import CapabilityType, ConditionTemplate, DamageType
from world.contributors.models import CreditedContent
from world.covenants.perks.constants import MOMENT_SITUATIONS, Situation
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AFFINITY_PRIMAL,
    GiftKind,
)
from world.magic.factories import (
    AffinityFactory,
    CharacterResonanceFactory,
    FuryConfigFactory,
    FuryDegreeShareFactory,
    GiftFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    SubstanceFactory,
)
from world.magic.models import (
    Affinity,
    AuraPowerConfig,
    CorruptionConfig,
    FuryConfig,
    FuryDegreeShare,
    FuryTier,
    Gift,
    KindledDeedAward,
    Kindling,
    KindlingConfig,
    KindlingSituation,
    LessonOutcomeAward,
    Resonance,
    ResonanceCheckAward,
    SineatingOutcomeAward,
    Substance,
    SubstanceRelation,
)
from world.magic.services.kindling_moments import kindle_situation
from world.mechanics.constants import STAT_CATEGORY_NAME
from world.mechanics.factories import (
    ModifierCategoryFactory,
    ModifierTargetFactory,
    PropertyCategoryFactory,
    PropertyFactory,
)
from world.mechanics.models import (
    ModifierTarget,
    Property,
    PropertyCategory,
    PropertyDurability,
)
from world.missions.models import MissionTheme
from world.quirks.models import QuirkConfig
from world.scenes.factories import SceneFactory
from world.seeds import default_rows
from world.seeds.default_rows import (
    DEFAULT_ROWS,
    FillSpec,
    LinkSpec,
    RowSpec,
    missing_default_rows,
)
from world.skills.models import Skill
from world.stories.models import RiskCalibration
from world.traits.factories import CheckOutcomeFactory, StatTraitFactory
from world.traits.models import CheckOutcome

#: #5618's table: each clear moment with its resonance, strength and chance in percent.
MOMENT_ROWS = {
    "weakness_found": ("Medita", 2, None),
    "insight_in_fight": ("Medita", 2, None),
    "foe_sized_up": ("Medita", 1, None),
    "group_read": ("Medita", 2, None),
    "hidden_condition_found": ("Medita", 2, None),
    "masked_face_named": ("Medita", 2, None),
    "clue_found": ("Medita", 2, None),
    "secret_learned": ("Medita", 2, None),
    "great_display": ("Vola", 2, None),
    "extreme_botch": ("Vola", 2, None),
    "unlikely_critical": ("Vola", 2, 10),
    "magic_got_away": ("Vola", 2, None),
    "someone_sent_flying": ("Vola", 1, None),
    "vision_came": ("Vola", 2, None),
    "goal_roll": ("Civitas", 1, None),
    "goal_completed": ("Civitas", 2, None),
    "like_succeeded": ("Arderi", 1, None),
    "tried_again": ("Firma", 1, None),
    "dug_deep": ("Firma", 1, None),
}
PAGE = "admin_default_rows"
PANEL = "admin_ops_required_content"
#: What the press does to the authored world in ``BeforeAnyPress``, pinned so a spec added or
#: dropped by accident shows here. The rows are the check outcomes, tiers and the rest, the
#: new groups and the bonus rows of the three skills; the fills are the columns the scenario
#: leaves blank; the links are the feelings on the conditions the scenario holds.
ROWS_MADE = 186
COLUMNS_FILLED = 9
LINKS_ADDED = 9
#: What the scenario leaves waiting, each for a row staff have not written: conditions, three
#: Gifts, a resonance, four Paths and the Dismay condition.
BLOCKED_GROUPS = {
    "Feeling properties",
    "Gifts with -mancy names",
    "Feelings on resonances",
    "Path wiring",
    "Fury, Dismay and damage types",
}


def models_in_play() -> list[type[models.Model]]:
    """The model of every spec, and the table of every many-to-many link a spec adds."""
    found = [spec.model for spec in DEFAULT_ROWS]
    found += [
        spec.model._meta.get_field(spec.target.field).remote_field.through
        for spec in DEFAULT_ROWS
        if isinstance(spec, LinkSpec)
    ]
    return list(dict.fromkeys(found))


def snapshot() -> dict[type[models.Model], dict[object, dict[str, object]]]:
    """Every row of every model the list names, as the database holds it."""
    return {
        model: {row[model._meta.pk.attname]: row for row in model.objects.values()}
        for model in models_in_play()
    }


def row_of(spec: RowSpec | FillSpec | LinkSpec) -> models.Model:
    """The row a spec is about, in whichever order a pair is stored."""
    lookup = dict(spec.lookup)
    if isinstance(spec, RowSpec) and spec.mirrored:
        first, second = lookup
        reverse = {first: lookup[second], second: lookup[first]}
        return spec.model.objects.filter(**lookup).first() or spec.model.objects.get(**reverse)
    return spec.model.objects.get(**lookup)


def different_value(model: type[models.Model], column: str, value: object) -> object:
    """A real value for ``column`` that is not ``value``, of the column's own kind."""
    field = model._meta.get_field(column)
    if value is None:
        # A nullable number column the default leaves blank: staff gave it a number.
        return 7
    if isinstance(value, bool):
        return not value
    if isinstance(value, int | Decimal):
        return value + 1
    if isinstance(value, str):
        return f"{value}*"[: field.max_length]
    msg = f"No other value for {model.__name__}.{column}: {value!r}"
    raise AssertionError(msg)


#: Columns the database or the model's manager reads to find the row, so an edit to another
#: value would not save (the Gift check constraint) or would hide the row (a skill's type).
NOT_EDITED = {(Gift, "kind"), (Skill, "trait_type")}


class BeforeAnyPress(TestCase):
    """What staff authored before the press, and a superuser. None of it is a default row."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        abyssal = AffinityFactory(name=AFFINITY_ABYSSAL)
        cls.abyssal_pk = abyssal.pk
        celestial = AffinityFactory(name=AFFINITY_CELESTIAL)
        primal = AffinityFactory(name=AFFINITY_PRIMAL)
        cls.warden_pk = (
            get_user_model()
            .objects.create_user(username="warden", password="pw", is_staff=True, is_superuser=True)
            .pk
        )
        # Resonances: two Abyssal ones the kindling rows are made for, Fera with a feeling
        # staff chose, and Arderi and a Celestial one with none.
        mood = PropertyFactory(
            name="tempted by staff", category=PropertyCategoryFactory(name="Mood")
        )
        ResonanceFactory(name="Praedari", affinity=abyssal)
        ResonanceFactory(name="Saevus", affinity=abyssal)
        cls.fera_pk = ResonanceFactory(name="Fera", affinity=primal, feeling=mood).pk
        cls.arderi_pk = ResonanceFactory(name="Arderi", affinity=primal).pk
        # The other resonances the clear moments kindle.
        for name in ("Medita", "Vola", "Civitas", "Firma"):
            ResonanceFactory(name=name, affinity=primal)
        ResonanceFactory(name="Bene", affinity=celestial)
        # Conditions the feelings link to. Frightened already has the fearful property and one
        # more of staff's own; Dismay and the rest are not written yet.
        fearful = PropertyFactory(name="fearful", category=PropertyCategoryFactory(name="Mood"))
        ring = PropertyFactory(name="mood ring", category=PropertyCategoryFactory(name="Mood"))
        frightened = ConditionTemplateFactory(name="Frightened")
        frightened.properties.add(fearful, ring)
        cls.frightened_pk = frightened.pk
        for name in ("Angry", "Berserk", "Smitten", "Bleeding"):
            ConditionTemplateFactory(name=name)
        # The room-condition categories the elemental properties go in, and a substance staff
        # made and a Gift they renamed that holds it.
        PropertyCategoryFactory(name="Elemental")
        light = SubstanceFactory(name="light")
        cls.light_pk = light.pk
        SubstanceFactory(name="shadow")
        cls.lightcraft_pk = GiftFactory(name="Lightcraft", substance=light).pk
        # Pyromancy has no substance; Necromancy has one of its own; Geomancy is not written.
        cls.pyromancy_pk = GiftFactory(name="Pyromancy").pk
        cls.necromancy_pk = GiftFactory(
            name="Necromancy", substance=SubstanceFactory(name="ash")
        ).pk
        # Paths: Steel has no arena and no stat; Voice has an arena staff chose and its one
        # stat, which is all a Prospect Path may hold.
        StatTraitFactory(name="stamina")
        StatTraitFactory(name="charm")
        presence = StatTraitFactory(name="presence")
        cls.steel_pk = PathFactory(name="Path of Steel", action_category=None).pk
        cls.voice_pk = PathFactory(
            name="Path of the Voice", action_category="mental", stats=[presence]
        ).pk
        # Berserk is Fury's to name; the Quirk config has no Dismay to point at.
        FuryConfigFactory()
        QuirkConfig.objects.create(pk=1)
        wound = ConsequencePool.objects.create(name="Physical wounds")
        death = ConsequencePool.objects.create(name="Physical deaths")
        cls.physical_pk = DamageTypeFactory(name="Physical", wound_pool=wound, death_pool=death).pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.get(pk=self.warden_pk))

    def press(self, *, follow: bool = False):
        return self.client.post(reverse(PAGE), follow=follow)


class AfterOnePress(BeforeAnyPress):
    """The same, after the superuser pressed the button once."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        client = Client()
        client.force_login(get_user_model().objects.get(pk=cls.warden_pk))
        pressed = client.post(reverse(PAGE), follow=True)
        cls.first_report = " ".join(str(m) for m in pressed.context["messages"])
        flush_cache()


class CreateTheMissingDefaultRows(BeforeAnyPress):
    def test_the_page_lists_every_write_and_one_press_makes_them_all(self) -> None:
        page = self.client.get(reverse(PAGE))

        listed = page.context["missing"]
        # The submit row's rules are in forms.css, which only a change form links (#3667).
        self.assertContains(page, "admin/css/forms.css")
        self.assertContains(page, "Check outcomes (7)")
        self.assertContains(page, "Fill blank")
        self.assertContains(page, "Add link")
        self.assertFalse(CheckOutcome.objects.exists())
        creatable = [row for row in listed if not row.blocked_by]
        self.assertEqual(page.context["creatable"], len(creatable))
        self.assertEqual({row.spec.group for row in listed if row.blocked_by}, BLOCKED_GROUPS)

        pressed = self.press(follow=True)

        self.assertContains(
            pressed,
            f"Created {ROWS_MADE} rows, filled {COLUMNS_FILLED} fields and "
            f"added {LINKS_ADDED} links",
        )
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])

    def test_a_row_waiting_on_a_missing_affinity_is_listed_and_reported_not_created(self) -> None:
        # A resonance holds its affinity, so the resonances go first.
        Resonance.objects.all().delete()
        Affinity.objects.filter(name=AFFINITY_ABYSSAL).delete()

        page = self.client.get(reverse(PAGE))
        (waiting,) = [
            row for row in page.context["missing"] if row.spec.label == "place_charged (Abyssal)"
        ]
        self.assertEqual(waiting.blocked_by, "needs the affinity Abyssal row first")
        self.assertContains(page, "needs the affinity Abyssal row first")

        pressed = self.press(follow=True)

        self.assertContains(
            pressed,
            "Not done: Kindling situations, 1 waiting on a row that is missing. "
            "The first is place_charged (Abyssal), which needs the affinity Abyssal row first.",
        )
        self.assertFalse(KindlingSituation.objects.filter(situation="place_charged"))
        self.assertTrue(KindlingSituation.objects.filter(situation="thread_tie_in_danger"))

    def test_properties_waiting_on_a_missing_elemental_category_block_the_substances(self) -> None:
        PropertyCategory.objects.filter(name="Elemental").delete()

        page = self.client.get(reverse(PAGE))
        waiting = {row.spec.label: row.blocked_by for row in page.context["missing"]}
        self.assertEqual(
            waiting["fiery (property)"], "needs the property category Elemental row first"
        )
        # A substance waits on its property, which waits on the category, so it is blocked too.
        self.assertEqual(
            waiting["fire (heat exposure, rising)"], "needs the property fiery row first"
        )

        self.press()

        self.assertFalse(Substance.objects.filter(name__in=["fire", "ice", "venom"]))
        self.assertFalse(Property.objects.filter(name="fiery"))
        self.assertTrue(Substance.objects.filter(name="light"))

    def test_a_row_the_model_refuses_is_reported_and_the_rest_are_still_created(self) -> None:
        """A Fury share may not sit below a worse tier's: the new row is not written."""
        partial = CheckOutcomeFactory(name="Partial Success", success_level=0)
        FuryDegreeShareFactory(outcome_tier=partial, intensity_percent=120)

        pressed = self.press(follow=True)

        self.assertContains(pressed, "A better outcome must buy at least as much")
        self.assertFalse(FuryDegreeShare.objects.filter(outcome_tier__name="Success"))
        self.assertEqual(FuryDegreeShare.objects.get(outcome_tier=partial).intensity_percent, 120)
        self.assertTrue(KindledDeedAward.objects.filter(outcome_tier__name="Success"))

    @tag("regression")
    def test_a_press_that_creates_nothing_because_a_row_is_refused_says_so(self) -> None:
        """Regression for #5607: a press that made no row, with a row still refused, said
        "Every default row exists." beside its "Not created" line."""
        partial = CheckOutcomeFactory(name="Partial Success", success_level=0)
        FuryDegreeShareFactory(outcome_tier=partial, intensity_percent=120)
        self.press()

        again = self.press(follow=True)

        self.assertContains(again, "A better outcome must buy at least as much")
        self.assertContains(again, "Nothing was created, filled or linked.")
        self.assertNotContains(again, "Every default row exists.")


class ARowThatExistsIsNeverWrittenTo(BeforeAnyPress):
    def test_a_tier_staff_set_at_another_level_keeps_its_level_and_gets_its_awards(self) -> None:
        listed_before = len(missing_default_rows())
        success = CheckOutcomeFactory(
            name="Success", success_level=7, description="Dan's words", display_template="x"
        )
        physical = PropertyCategoryFactory(name="Physical", description="Dan's words")

        # Both rows are ones the press would have created, so the list is two shorter.
        self.assertEqual(len(missing_default_rows()), listed_before - 2)
        self.press()

        success.refresh_from_db()
        physical.refresh_from_db()
        self.assertEqual(
            (success.success_level, success.description, success.display_template),
            (7, "Dan's words", "x"),
        )
        self.assertEqual(physical.description, "Dan's words")
        self.assertIsNone(physical.written_by)
        self.assertEqual(CheckOutcome.objects.filter(name="Success").count(), 1)
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier=success).amount, 4)

    def test_a_tier_spelled_in_another_case_counts_as_present_and_gets_its_awards(self) -> None:
        """The readers of the outcome names match them with the case ignored."""
        spectacular = CheckOutcomeFactory(name="Spectacular success", success_level=3)
        partial = CheckOutcomeFactory(name="partial success", success_level=0)

        self.press()

        names = CheckOutcome.objects.values_list("name", flat=True)
        self.assertEqual(len([n for n in names if n.casefold() == "spectacular success"]), 1)
        self.assertEqual(len([n for n in names if n.casefold() == "partial success"]), 1)
        spectacular.refresh_from_db()
        self.assertEqual(spectacular.name, "Spectacular success")
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier=partial).amount, 2)

    def test_a_charged_place_row_for_another_affinity_does_not_hide_the_abyssal_one(self) -> None:
        """``place_kindles`` reads the row of the caster's affinity."""
        celestial = AffinityFactory(name="Celestial")
        KindlingSituationFactory(
            resonance=None, for_affinity=celestial, situation="place_charged", strength=3
        )

        self.press()

        abyssal = KindlingSituation.objects.get(
            situation="place_charged", for_affinity__name=AFFINITY_ABYSSAL
        )
        self.assertIsNone(abyssal.strength)
        other = KindlingSituation.objects.get(situation="place_charged", for_affinity=celestial)
        self.assertEqual(other.strength, 3)

    def test_a_press_that_fails_after_taking_over_a_bonus_row_gives_it_back_to_the_cache(
        self,
    ) -> None:
        """The Villainy skill takes over the unattached ``villainy`` bonus row; the press then
        fails and rolls the skill back, so the cached row must not still name that skill."""
        stat = ModifierCategoryFactory(name=STAT_CATEGORY_NAME)
        bonus_pk = ModifierTargetFactory(name="villainy", category=stat, target_trait=None).pk
        link = default_rows._link

        def fail_on_a_path(spec, created):
            if spec.model is Path:
                msg = "broken"
                raise DatabaseError(msg)
            return link(spec, created)

        with (
            patch.object(default_rows, "_link", fail_on_a_path),
            self.assertRaises(DatabaseError),
        ):
            self.press()

        self.assertFalse(Skill.objects.filter(name="Villainy").exists())
        self.assertIsNone(ModifierTarget.objects.get(pk=bonus_pk).target_trait_id)

    def test_a_corruption_config_staff_made_is_left_and_no_second_is_made(self) -> None:
        CorruptionConfig.objects.create(pk=1, full_corruption_from_share=33)

        self.press()

        self.assertEqual(
            list(CorruptionConfig.objects.values_list("pk", "full_corruption_from_share")),
            [(1, 33)],
        )


class AfterThePress(AfterOnePress):
    def test_the_numbers_are_the_ones_the_issue_gives(self) -> None:
        def by_tier(model: type[models.Model], column: str) -> dict[str, object]:
            return {row.outcome_tier.name: getattr(row, column) for row in model.objects.all()}

        self.assertIn(
            f"Created {ROWS_MADE} rows, filled {COLUMNS_FILLED} fields and "
            f"added {LINKS_ADDED} links",
            self.first_report,
        )
        self.assertEqual(
            dict(CheckOutcome.objects.values_list("name", "success_level")),
            {
                "Critical Failure": -2,
                "Failure": -1,
                "Partial Success": 0,
                "Success": 1,
                "Critical Success": 2,
                "Spectacular Success": 3,
                "Inhumanly Successful": 4,
            },
        )
        self.assertEqual(
            by_tier(KindledDeedAward, "amount"),
            {"Partial Success": 2, "Success": 4, "Critical Success": 6},
        )
        self.assertEqual(
            by_tier(FuryDegreeShare, "intensity_percent"),
            {"Partial Success": 50, "Success": 100, "Critical Success": 150},
        )
        self.assertEqual(
            by_tier(SineatingOutcomeAward, "earned_share"),
            {
                "Critical Failure": Decimal("0.00"),
                "Failure": Decimal("0.25"),
                "Partial Success": Decimal("0.50"),
                "Success": Decimal("1.00"),
                "Critical Success": Decimal("1.50"),
            },
        )
        self.assertEqual(
            by_tier(LessonOutcomeAward, "bonus_development_points"),
            {
                "Critical Failure": 0,
                "Failure": 0,
                "Partial Success": 0,
                "Success": 12,
                "Critical Success": 20,
            },
        )
        resonance = {
            row.outcome_tier.name: (row.gain_bonus_percent, row.spend_worth_percent)
            for row in ResonanceCheckAward.objects.all()
        }
        self.assertEqual(resonance["Critical Success"], (50, 160))
        self.assertEqual(resonance["Success"], (25, 130))
        self.assertEqual(resonance["Failure"], (0, 100))
        self.assertEqual(ModifierTaper.objects.count(), 19)
        self.assertEqual(
            set(ModifierTaper.objects.values_list("ratio", "floor")),
            {(Decimal("0.8750"), Decimal("0.6667"))},
        )
        self.assertEqual(ModifierTaper.objects.filter(lane=ModifierLane.CHECK).count(), 7)
        self.assertEqual(
            dict(RiskCalibration.objects.values_list("risk", "legend_award")),
            {"low": 0, "moderate": 0, "high": 0, "extreme": 0},
        )
        self.assertEqual(
            set(OpponentTierTemplate.objects.values_list("tier", flat=True)),
            {"swarm", "mook", "elite", "boss", "hero_killer"},
        )
        mortal = CapabilityType.objects.filter(innate_level_tenths=10)
        self.assertEqual(mortal.count(), 6)
        self.assertEqual(CapabilityType.objects.filter(innate_level_tenths=0).count(), 5)
        self.assertEqual(CorruptionConfig.objects.get().full_corruption_from_share, 60)
        self.assertEqual(CorruptionConfig.objects.get().pk, 1)
        self.assertEqual(AuraPowerConfig.objects.get(pk=1).affinity_edge_percent, 25)
        self.assertEqual(StatDefinition.objects.count(), 3)
        self.assertEqual(
            PropertyDurability.objects.get(property__name="Unreinforced Thing").default_level, 1
        )
        self.assertTrue(PropertyDurability.objects.filter(property__name="Conjured Barrier"))
        self.assertEqual(
            set(
                Property.objects.filter(
                    name__in=["Unreinforced Thing", "Conjured Barrier"]
                ).values_list("category__name", flat=True)
            ),
            {"Physical"},
        )
        self.assertFalse(Property.objects.filter(name="opens_dreamside"))
        thread = KindlingSituation.objects.get(situation="thread_tie_in_danger")
        self.assertIsNone(thread.resonance)
        self.assertIsNone(thread.for_affinity)
        place = KindlingSituation.objects.get(situation="place_charged")
        self.assertEqual(place.for_affinity.name, AFFINITY_ABYSSAL)
        self.assertIsNone(place.strength)
        self.assertEqual(place.reason_text, "")

    def test_rows_are_credited_and_logged_under_whoever_pressed(self) -> None:
        additions = LogEntry.objects.filter(user_id=self.warden_pk, action_flag=ADDITION)
        self.assertEqual(additions.count(), ROWS_MADE)
        credited = 0
        for entry in additions:
            row = entry.get_edited_object()
            if isinstance(row, CreditedContent):
                self.assertEqual(row.written_by.name, "warden", str(row))
                credited += 1
        self.assertGreater(credited, 80)
        # A filled column and an added link are changes to a row staff made: the row keeps its
        # writer, and the log says what the press did.
        changes = LogEntry.objects.filter(user_id=self.warden_pk, action_flag=CHANGE)
        self.assertEqual(changes.count(), COLUMNS_FILLED + LINKS_ADDED)
        self.assertEqual(Path.objects.get(pk=self.steel_pk).written_by, None)

    def test_a_second_press_does_nothing(self) -> None:
        before = snapshot()
        logged = LogEntry.objects.filter(user_id=self.warden_pk).count()

        again = self.press(follow=True)

        self.assertEqual(snapshot(), before)
        self.assertEqual(LogEntry.objects.filter(user_id=self.warden_pk).count(), logged)
        self.assertContains(again, "Nothing was created, filled or linked.")
        self.assertNotContains(again, "Created ")
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])

    def test_the_three_skills_and_their_styleable_bonus_rows(self) -> None:
        skills = {
            name: Skill.objects.get(name=name) for name in ("Villainy", "Heroism", "Reflection")
        }

        for name, skill in skills.items():
            self.assertEqual(skill.category, "magic", name)
            target = ModifierTarget.objects.get(target_trait=skill)
            self.assertTrue(target.is_styleable, name)
            self.assertEqual(target.written_by.name, "warden", name)
        self.assertEqual(
            {a.name: a.skill and a.skill.name for a in Affinity.objects.select_related("skill")},
            {"Abyssal": "Villainy", "Celestial": "Heroism", "Primal": "Reflection"},
        )
        # Only the bonus rows this press made are flagged.
        self.assertEqual(ModifierTarget.objects.filter(is_styleable=True).count(), 3)

    def test_the_feelings_substances_and_gifts_are_made_as_the_issue_lists_them(self) -> None:
        feelings = Property.objects.filter(category__name="Feelings")
        self.assertEqual(feelings.count(), 12)  # fearful was staff's own and stays in Mood
        self.assertEqual(Property.objects.get(name="fearful").category.name, "Mood")
        self.assertEqual(
            set(
                ConditionTemplate.objects.get(name="Smitten").properties.values_list(
                    "name", flat=True
                )
            ),
            {"enthralled", "delighted"},
        )
        self.assertEqual(
            set(
                ConditionTemplate.objects.get(name="Frightened").properties.values_list(
                    "name", flat=True
                )
            ),
            {"fearful", "mood ring", "harmful"},
        )
        fire = Substance.objects.get(name="fire")
        self.assertEqual(
            (fire.stat_key, fire.direction, fire.property.name), ("heat", "rising", "fiery")
        )
        venom = Substance.objects.get(name="venom")
        self.assertEqual(
            (venom.stat_key, venom.direction, venom.property.name), ("", "", "venomous")
        )
        self.assertEqual(Property.objects.get(name="fiery").category.name, "Elemental")
        pairs = {
            (r.substance_a.name, r.substance_b.name, r.kind)
            for r in SubstanceRelation.objects.select_related("substance_a", "substance_b")
        }
        self.assertEqual(len(pairs), 9)
        self.assertIn(("shadow", "light", "opposed"), pairs | {(b, a, k) for a, b, k in pairs})
        self.assertEqual(Gift.objects.get(name="Pyromancy").substance.name, "fire")
        umbra = Gift.objects.get(name="Umbramancy")
        self.assertEqual(
            (umbra.substance.name, umbra.kind, umbra.description), ("shadow", GiftKind.MAJOR, "")
        )
        self.assertFalse(Gift.objects.filter(name="Lucimancy"))

    def test_the_kindling_fury_damage_and_theme_rows(self) -> None:
        situations = KindlingSituation.objects.filter(situation="target_in_state_they_caused")
        self.assertEqual(
            set(situations.values_list("resonance__name", flat=True)), {"Praedari", "Saevus"}
        )
        self.assertEqual(set(situations.values_list("strength", flat=True)), {None})
        self.assertEqual(KindlingConfig.objects.get(pk=1).harm_property.name, "harmful")
        self.assertEqual(
            list(
                FuryTier.objects.values_list(
                    "name",
                    "depth",
                    "control_surrendered",
                    "base_check_difficulty_level",
                    "berserk_severity",
                )
            ),
            [
                ("PLACEHOLDER 1", 1, 3, 0, 0),
                ("PLACEHOLDER 2", 2, 6, 1, 0),
                ("PLACEHOLDER 3", 3, 10, 2, 1),
            ],
        )
        self.assertEqual(FuryConfig.objects.get(pk=1).berserk_condition.name, "Berserk")
        physical = DamageType.objects.get(name="Physical")
        for name in ("Water", "Blood", "Deathly"):
            made = DamageType.objects.get(name=name)
            self.assertEqual(
                (made.wound_pool_id, made.death_pool_id),
                (physical.wound_pool_id, physical.death_pool_id),
            )
        self.assertEqual(
            set(MissionTheme.objects.values_list("name", flat=True)),
            {
                "Oppression",
                "Captivity",
                "Revelry",
                "A crown at stake",
                "Hidden knowledge",
                "Deception",
            },
        )

    def test_a_fill_or_link_waiting_on_a_missing_row_is_listed_blocked_and_skipped(self) -> None:
        page = self.client.get(reverse(PAGE))
        waiting = {
            row.spec.label: row.blocked_by for row in page.context["missing"] if row.blocked_by
        }

        self.assertEqual(
            waiting["Quirk config Dismay condition: Dismay"],
            "needs the condition template Dismay row first",
        )
        self.assertEqual(
            waiting["Geomancy works through stone"], "needs the gift Geomancy row first"
        )
        self.assertEqual(
            waiting["furious on Enraged"], "needs the condition template Enraged row first"
        )
        self.assertContains(page, "needs the condition template Dismay row first")
        self.assertIsNone(QuirkConfig.objects.get(pk=1).dismay_condition)

        self.press()
        self.assertFalse(Gift.objects.filter(name="Geomancy"))
        self.assertFalse(ConditionTemplate.objects.filter(name="Enraged"))
        self.assertFalse(
            Property.objects.get(name="furious").condition_templates.filter(name="Enraged")
        )

        # The row arrives; the next press does what waited.
        dismay = ConditionTemplateFactory(name="Dismay")
        self.press()
        self.assertEqual(QuirkConfig.objects.get(pk=1).dismay_condition, dismay)

    def test_a_fury_config_that_exists_is_not_rewritten(
        self,
    ) -> None:
        config = FuryConfig.objects.get(pk=1)
        self.assertEqual(config.berserk_condition.name, "Berserk")
        # Staff change a number and point Berserk at another condition: the press leaves both.
        config.default_berserk_duration_rounds = 9
        config.berserk_condition = ConditionTemplate.objects.get(name="Angry")
        config.save()

        self.press()

        config = FuryConfig.objects.get(pk=1)
        self.assertEqual(
            (config.default_berserk_duration_rounds, config.berserk_condition.name), (9, "Angry")
        )

    def test_a_fury_config_that_production_lacks_is_created_naming_berserk(self) -> None:
        FuryConfig.objects.get(pk=1).delete()
        listed = [r for r in missing_default_rows() if r.spec.model is FuryConfig]
        self.assertEqual([(r.action, bool(r.blocked_by)) for r in listed], [("Create", False)])

        self.press()
        created = FuryConfig.objects.get(pk=1)
        self.assertEqual(created.berserk_condition.name, "Berserk")
        self.assertEqual(created.default_berserk_duration_rounds, 3)

        self.assertEqual([r for r in missing_default_rows() if r.spec.model is FuryConfig], [])

    def test_a_missing_fury_config_waits_while_there_is_no_berserk_condition(self) -> None:
        FuryConfig.objects.get(pk=1).delete()
        ConditionTemplate.objects.get(name="Berserk").delete()

        (waiting,) = [
            r for r in missing_default_rows() if r.spec.model is FuryConfig and r.action == "Create"
        ]

        self.assertEqual(waiting.blocked_by, "needs the condition template Berserk row first")
        self.press()
        self.assertFalse(FuryConfig.objects.exists())

    def test_a_filled_column_an_existing_link_and_a_renamed_row_stay_as_they_are(self) -> None:
        fera = Resonance.objects.get(pk=self.fera_pk)
        self.assertEqual(fera.feeling.name, "tempted by staff")
        self.assertEqual(Path.objects.get(pk=self.voice_pk).action_category, "mental")
        self.assertEqual(
            list(Path.objects.get(pk=self.voice_pk).stats.values_list("name", flat=True)),
            ["presence"],
        )
        self.assertEqual(Gift.objects.get(pk=self.necromancy_pk).substance.name, "ash")
        self.assertEqual(Gift.objects.get(pk=self.lightcraft_pk).name, "Lightcraft")
        self.assertEqual(Substance.objects.get(pk=self.light_pk).property, None)
        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "delighted")
        self.assertEqual(
            list(Path.objects.get(pk=self.steel_pk).stats.values_list("name", flat=True)),
            ["stamina"],
        )
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "physical")

    def test_a_link_staff_removed_comes_back_and_a_second_link_is_never_doubled(self) -> None:
        frightened = ConditionTemplate.objects.get(pk=self.frightened_pk)
        frightened.properties.remove(Property.objects.get(name="harmful"))

        self.press()
        self.press()

        names = list(frightened.properties.order_by("name").values_list("name", flat=True))
        self.assertEqual(names, ["fearful", "harmful", "mood ring"])

    def test_blank_columns_staff_clear_are_filled_again_and_filled_ones_are_not(self) -> None:
        arderi = Resonance.objects.get(pk=self.arderi_pk)
        arderi.feeling = None
        arderi.save()
        voice = Path.objects.get(pk=self.voice_pk)
        voice.action_category = "social"
        voice.save()

        self.press()

        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "delighted")
        self.assertEqual(Path.objects.get(pk=self.voice_pk).action_category, "social")

    def test_a_row_staff_renamed_and_a_column_staff_changed_after_the_press_stay(self) -> None:
        """The issue's check: edit a created row's name and a filled field, press again."""
        umbra = Gift.objects.get(name="Umbramancy")
        umbra.name = "Dusk"
        umbra.save()
        tier = FuryTier.objects.get(depth=2)
        tier.name = "Ire"
        tier.save()
        steel = Path.objects.get(pk=self.steel_pk)
        steel.action_category = "social"
        steel.save()
        fera_like = Resonance.objects.get(pk=self.arderi_pk)
        fera_like.feeling = Property.objects.get(name="tempted by staff")
        fera_like.save()

        self.press()
        self.press()

        self.assertEqual(Gift.objects.filter(substance__name="shadow").count(), 1)
        self.assertEqual(Gift.objects.get(substance__name="shadow").name, "Dusk")
        self.assertFalse(Gift.objects.filter(name="Umbramancy"))
        self.assertEqual(
            list(FuryTier.objects.filter(depth=2).values_list("name", flat=True)), ["Ire"]
        )
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "social")
        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "tempted by staff")

    def test_a_press_that_fails_part_way_leaves_the_cached_rows_as_the_table_has_them(self) -> None:
        """The rows the press filled before the failure read blank again, and the next press
        fills them (a stale filled copy would make it skip them and say they were done)."""
        # The first press already filled these; staff blank them and the table says so.
        arderi = Resonance.objects.get(pk=self.arderi_pk)
        arderi.feeling = None
        arderi.save()
        steel = Path.objects.get(pk=self.steel_pk)
        steel.action_category = None
        steel.save()
        steel.stats.clear()

        link = default_rows._link

        def fail_on_a_path(spec, created):
            if spec.model is Path:
                msg = "broken"
                raise DatabaseError(msg)
            return link(spec, created)

        # Arderi's feeling and Steel's arena are filled before the first Path link fails.
        with (
            patch.object(default_rows, "_link", fail_on_a_path),
            self.assertRaises(DatabaseError),
        ):
            self.press()

        self.assertIsNone(Resonance.objects.get(pk=self.arderi_pk).feeling)
        self.assertIsNone(Path.objects.get(pk=self.steel_pk).action_category)

        self.press()

        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "delighted")
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "physical")
        self.assertEqual(
            list(Path.objects.get(pk=self.steel_pk).stats.values_list("name", flat=True)),
            ["stamina"],
        )

    def edit_every_row(self) -> None:
        """Give each row a real other value in every column its spec writes."""
        for spec in DEFAULT_ROWS:
            if not isinstance(spec, RowSpec):
                continue
            row = row_of(spec)
            keys = {name.split("__")[0] for name in spec.lookup}
            edits = {
                column: different_value(spec.model, column, getattr(row, column))
                for column in spec.fields
                if column not in keys and (spec.model, column) not in NOT_EDITED
            }
            for column, value in edits.items():
                setattr(row, column, value)
            row.save()
            row.refresh_from_db()
            for column, value in edits.items():
                self.assertEqual(getattr(row, column), value, f"{spec.label}: {column}")

    def delete_all_but_the_last(self) -> None:
        """Delete the row of every spec but the last of its model."""
        # What the others point at stays: a row in these tables is found, not rebuilt.
        targets = {CheckOutcome, PropertyCategory, Property, Substance}
        last = {spec.model: spec for spec in DEFAULT_ROWS if isinstance(spec, RowSpec)}
        for spec in DEFAULT_ROWS:
            if (
                isinstance(spec, RowSpec)
                and spec.model not in targets
                and last[spec.model] is not spec
            ):
                # The last of a tier table is its best tier, whose edited share only goes up,
                # so no recreated worse tier is refused for sitting below it.
                row_of(spec).delete()

    def test_every_row_staff_edited_reads_back_unchanged_field_by_field(self) -> None:
        """The key safety test, over the whole list so a new group is covered by itself.

        Every row with columns gets a real other value, then every row but the last of its
        model is deleted so some of each group are missing and some edited. The press must
        recreate the missing ones and leave every edited one as staff left it. Only a column
        that was blank may differ afterwards, and only because a fill wrote it.
        """
        self.edit_every_row()
        self.delete_all_but_the_last()
        before = snapshot()

        self.press()

        after = snapshot()
        fillable = {
            (spec.model, spec.column) for spec in DEFAULT_ROWS if isinstance(spec, FillSpec)
        }
        for model, rows in before.items():
            for key, row in rows.items():
                for column, value in row.items():
                    held = after[model][key][column]
                    column_name = column.removesuffix("_id")
                    if value in (None, "") and (model, column_name) in fillable:
                        continue
                    self.assertEqual(held, value, f"{model.__name__} {key} {column} was changed")
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])
        for spec in DEFAULT_ROWS:
            if isinstance(spec, RowSpec):
                self.assertIsNotNone(row_of(spec))


def moment_rows() -> models.QuerySet[KindlingSituation]:
    return KindlingSituation.objects.filter(situation__in=MOMENT_ROWS)


class TheClearMoments(BeforeAnyPress):
    """#5618: the press turns the clear moments on, and leaves what staff did with them."""

    def test_two_presses_make_one_valid_row_for_each_moment(self) -> None:
        self.press()
        self.press()

        rows = list(moment_rows().select_related("resonance"))
        self.assertEqual(len(rows), 19)
        self.assertEqual(
            {
                row.situation: (row.resonance.name, row.strength, row.threshold_percent)
                for row in rows
            },
            MOMENT_ROWS,
        )
        # A moment added to the code later needs a row on the button too.
        self.assertEqual(set(MOMENT_ROWS), MOMENT_SITUATIONS - {Situation.ROLL_AT_LONG_ODDS})
        for row in rows:
            with self.subTest(situation=row.situation):
                self.assertEqual((row.reason_text, row.is_active), ("", True))
                row.full_clean()

    def test_staff_read_which_moments_are_off_and_a_change_of_theirs_stands(self) -> None:
        def probe() -> rc.ProbeResult:
            (dependency,) = [d for d in rc._declarations() if d.key == "primal-moment-rows"]
            return dependency.probe.resolve(None)

        labels = {Situation(situation).label for situation in MOMENT_ROWS}
        self.assertEqual(set(probe().missing), labels)

        self.press()
        self.assertTrue(probe().present)
        row = moment_rows().get(situation=Situation.CLUE_FOUND)
        row.is_active = False
        row.strength = 3
        row.save()
        self.press()

        row.refresh_from_db()
        self.assertEqual((row.is_active, row.strength), (False, 3))
        self.assertEqual(probe().missing, (Situation.CLUE_FOUND.label,))
        self.assertContains(self.client.get(reverse(PANEL)), "No active kindling situation for:")

    def test_a_moment_staff_moved_and_switched_off_is_left_and_gets_no_second_row(self) -> None:
        theirs = KindlingSituationFactory(
            resonance=Resonance.objects.get(name="Fera"),
            situation=Situation.CLUE_FOUND,
            strength=3,
            is_active=False,
            reason_text="Staff words",
        )
        before = KindlingSituation.objects.filter(pk=theirs.pk).values().get()

        self.press()

        self.assertEqual(
            list(KindlingSituation.objects.filter(situation=Situation.CLUE_FOUND).values()),
            [before],
        )
        self.assertEqual(moment_rows().count(), 19)

    def test_a_moment_whose_resonance_is_not_written_waits_for_it(self) -> None:
        Resonance.objects.get(name="Firma").delete()

        page = self.client.get(reverse(PAGE))
        report = self.press(follow=True)

        waiting = {
            row.spec.label: row.blocked_by
            for row in page.context["missing"]
            if row.spec.group == "Moment kindling" and row.blocked_by
        }
        self.assertEqual(
            waiting,
            {
                "tried_again on Firma": "needs the resonance Firma row first",
                "dug_deep on Firma": "needs the resonance Firma row first",
            },
        )
        self.assertContains(report, "Not done: Moment kindling, 2 waiting")
        self.assertFalse(Resonance.objects.filter(name="Firma").exists())
        self.assertEqual(moment_rows().count(), 17)

    def test_a_moment_kindles_straight_after_the_press(self) -> None:
        for rank in (1, 2, 3):
            KindledStrengthTierFactory(rank=rank)
        medita = Resonance.objects.get(name="Medita")
        sheet = CharacterSheetFactory()
        room = RoomProfileFactory()
        sheet.character.location = room.objectdb
        SceneFactory(location=room)
        CharacterResonanceFactory(character_sheet=sheet, resonance=medita)
        # The server has already read that no moment reaches it.
        self.assertEqual(medita.cached_moment_rows, [])

        self.press()
        changes = kindle_situation([sheet], Situation.CLUE_FOUND)

        self.assertEqual([change.strength_after for change in changes], [2])
        self.assertEqual(
            list(Kindling.objects.values_list("resonance__name", "strength")), [("Medita", 2)]
        )


class OnlyASuperuserPresses(BeforeAnyPress):
    def test_a_clerk_gets_403_and_an_anonymous_visitor_is_sent_to_log_in(self) -> None:
        clerk = get_user_model().objects.create_user(
            username="clerk", password="pw", is_staff=True, is_superuser=False
        )
        before = snapshot()
        for who, expected in (("clerk", 403), ("anonymous", 302)):
            with self.subTest(who=who):
                if who == "clerk":
                    self.client.force_login(clerk)
                else:
                    self.client.logout()

                self.assertEqual(self.client.get(reverse(PAGE)).status_code, expected)
                self.assertEqual(self.press().status_code, expected)

                self.assertEqual(snapshot(), before)


class TheRequiredContentLine(BeforeAnyPress):
    def probe(self) -> rc.ProbeResult:
        (dependency,) = [d for d in rc._declarations() if d.key == "default-rows"]
        return dependency.probe.resolve(None)

    def test_it_names_each_missing_row_and_links_to_the_page(self) -> None:
        result = self.probe()

        self.assertFalse(result.present)
        # Fills and links waiting on content staff have not written are the page's to name.
        pressable = [row for row in missing_default_rows() if not row.waits_on_content]
        self.assertEqual(len(result.missing), len(pressable))
        self.assertLess(len(pressable), len(missing_default_rows()))
        self.assertIn("Check outcomes / Success (level 1)", result.missing)
        self.assertEqual(result.admin_url, reverse(PAGE))

    def test_the_panel_staff_open_shows_the_line_until_the_press(self) -> None:
        before = self.client.get(reverse(PANEL))

        self.assertContains(
            before, f'<a href="{reverse(PAGE)}">Default rows the code reads</a>', html=True
        )
        missing = {row.dependency.key for row in before.context["snapshot"].missing_tuning}
        self.assertIn("default-rows", missing)

        self.press()
        after = self.client.get(reverse(PANEL))

        snapshot_after = after.context["snapshot"]
        self.assertNotIn("default-rows", {r.dependency.key for r in snapshot_after.missing_tuning})
        self.assertIn("default-rows", {r.dependency.key for r in snapshot_after.present_tuning})
