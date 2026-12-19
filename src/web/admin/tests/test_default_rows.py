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

Two scenarios, each built once in ``setUpTestData``. ``BeforeAnyPress`` holds the Abyssal
affinity and a superuser, and its tests start from an empty database. ``AfterOnePress`` is
that plus one press by the superuser, and each of its tests varies one piece of the result.
Both classes keep only primary keys and flush the idmapper on the last line of
``setUpTestData``. This is a plain ``TestCase`` and not ``JourneyCase`` because
``JourneyCase`` is tagged ``postgres``, which keeps it off the SQLite fast tier these tests
are meant to run on.
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth import get_user_model
from django.db import models
from django.test import Client, TestCase, tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from web.admin.tuning import required_content as rc
from world.achievements.models import StatDefinition
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierTaper
from world.combat.models import OpponentTierTemplate
from world.conditions.models import CapabilityType
from world.magic.constants import AFFINITY_ABYSSAL
from world.magic.factories import (
    AffinityFactory,
    FuryDegreeShareFactory,
    KindlingSituationFactory,
)
from world.magic.models import (
    Affinity,
    AuraPowerConfig,
    CorruptionConfig,
    FuryDegreeShare,
    KindledDeedAward,
    KindlingSituation,
    LessonOutcomeAward,
    ResonanceCheckAward,
    SineatingOutcomeAward,
)
from world.mechanics.factories import PropertyCategoryFactory
from world.mechanics.models import Property, PropertyCategory, PropertyDurability
from world.seeds.default_rows import DEFAULT_ROWS
from world.stories.models import RiskCalibration
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

PAGE = "admin_default_rows"
PANEL = "admin_ops_required_content"
#: Rows one press creates, pinned so a spec added or dropped by accident shows here.
TOTAL_ROWS = 85


def models_in_play() -> list[type[models.Model]]:
    return list(dict.fromkeys(spec.model for spec in DEFAULT_ROWS))


def snapshot() -> dict[type[models.Model], dict[object, dict[str, object]]]:
    """Every row of every model the list names, as the database holds it."""
    return {
        model: {row[model._meta.pk.attname]: row for row in model.objects.values()}
        for model in models_in_play()
    }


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


class BeforeAnyPress(TestCase):
    """The Abyssal affinity and a superuser, nothing else: no default row exists yet."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.abyssal_pk = AffinityFactory(name=AFFINITY_ABYSSAL).pk
        cls.warden_pk = (
            get_user_model()
            .objects.create_user(username="warden", password="pw", is_staff=True, is_superuser=True)
            .pk
        )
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
        client.post(reverse(PAGE))
        flush_cache()


class CreateTheMissingDefaultRows(BeforeAnyPress):
    def test_the_page_lists_every_row_and_one_press_creates_them_all(self) -> None:
        page = self.client.get(reverse(PAGE))

        self.assertEqual(len(page.context["missing"]), len(DEFAULT_ROWS))
        # The submit row's rules are in forms.css, which only a change form links (#3667).
        self.assertContains(page, "admin/css/forms.css")
        self.assertContains(page, "Check outcomes (7)")
        self.assertFalse(CheckOutcome.objects.exists())

        pressed = self.press(follow=True)

        self.assertContains(pressed, f"Created {len(DEFAULT_ROWS)} rows")
        self.assertEqual(self.client.get(reverse(PAGE)).context["missing"], [])

    def test_a_row_waiting_on_a_missing_affinity_is_listed_and_reported_not_created(self) -> None:
        Affinity.objects.filter(name=AFFINITY_ABYSSAL).delete()

        page = self.client.get(reverse(PAGE))
        (waiting,) = [row for row in page.context["missing"] if row.blocked_by]
        self.assertEqual(waiting.spec.label, "place_charged (Abyssal)")
        self.assertContains(page, "needs the affinity Abyssal row first")

        pressed = self.press(follow=True)

        self.assertContains(
            pressed,
            "Not created: Kindling situations, place_charged (Abyssal). "
            "It needs the affinity Abyssal row first.",
        )
        self.assertFalse(KindlingSituation.objects.filter(situation="place_charged"))
        self.assertTrue(KindlingSituation.objects.filter(situation="thread_tie_in_danger"))
        self.assertEqual(len(self.client.get(reverse(PAGE)).context["missing"]), 1)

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
        self.assertContains(again, "No row was created.")
        self.assertNotContains(again, "Every default row exists.")


class ARowThatExistsIsNeverWrittenTo(BeforeAnyPress):
    def test_a_tier_staff_set_at_another_level_keeps_its_level_and_gets_its_awards(self) -> None:
        success = CheckOutcomeFactory(
            name="Success", success_level=7, description="Dan's words", display_template="x"
        )
        physical = PropertyCategoryFactory(name="Physical", description="Dan's words")

        page = self.client.get(reverse(PAGE))
        self.assertEqual(len(page.context["missing"]), len(DEFAULT_ROWS) - 2)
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

        self.assertEqual(sum(model.objects.count() for model in models_in_play()), TOTAL_ROWS)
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
            set(Property.objects.values_list("category__name", flat=True)), {"Physical"}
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
        credited = 0
        for model in models_in_play():
            if "written_by" not in {f.name for f in model._meta.get_fields()}:
                continue
            writers = set(model.objects.values_list("written_by__name", flat=True))
            self.assertEqual(writers, {"warden"}, model.__name__)
            credited += 1
        self.assertEqual(credited, 4)

        entries = LogEntry.objects.filter(user_id=self.warden_pk, action_flag=ADDITION)
        self.assertEqual(entries.count(), len(DEFAULT_ROWS))

    def test_a_second_press_creates_nothing(self) -> None:
        before = snapshot()
        logged = LogEntry.objects.filter(user_id=self.warden_pk).count()

        again = self.press(follow=True)

        self.assertEqual(snapshot(), before)
        self.assertEqual(LogEntry.objects.filter(user_id=self.warden_pk).count(), logged)
        self.assertContains(again, "Every default row exists.")
        self.assertContains(self.client.get(reverse(PAGE)), "Every default row exists.")

    def edit_every_row(self) -> None:
        """Give each row a real other value in every column its spec writes."""
        for spec in DEFAULT_ROWS:
            row = spec.model.objects.get(**spec.lookup)
            keys = {name.split("__")[0] for name in spec.lookup}
            edits = {
                column: different_value(spec.model, column, getattr(row, column))
                for column in spec.fields
                if column not in keys
            }
            for column, value in edits.items():
                setattr(row, column, value)
            row.save()
            row.refresh_from_db()
            for column, value in edits.items():
                self.assertEqual(getattr(row, column), value, f"{spec.label}: {column}")

    def delete_all_but_the_last(self) -> None:
        """Delete every leaf row but the last of its model, by primary key."""
        # CheckOutcome, PropertyCategory and Property rows are what the others point at.
        targets = {CheckOutcome, PropertyCategory, Property}
        for model in models_in_play():
            if model in targets:
                continue
            # The last of a tier table is its best tier, whose edited share only goes up, so
            # no recreated worse tier is refused for sitting below it.
            rows = list(model.objects.order_by("pk"))
            for row in rows[:-1]:
                row.delete()
            if len(rows) > 1:
                self.assertEqual(model.objects.count(), 1, model.__name__)

    def test_every_row_staff_edited_reads_back_unchanged_field_by_field(self) -> None:
        """The key safety test, over the whole list so a new group is covered by itself.

        Every row with columns gets a real other value, then every leaf row but the last of
        its model is deleted so some of each group are missing and some edited. The press
        must recreate the missing ones and leave every edited one as staff left it.
        """
        self.edit_every_row()
        self.delete_all_but_the_last()
        before = snapshot()

        self.press()

        after = snapshot()
        for model, rows in before.items():
            for key, row in rows.items():
                self.assertEqual(after[model][key], row, f"{model.__name__} {key} was changed")
        self.assertEqual(self.client.get(reverse(PAGE)).context["missing"], [])
        self.assertEqual(sum(len(rows) for rows in after.values()), len(DEFAULT_ROWS))


class OnlyASuperuserPresses(BeforeAnyPress):
    def test_a_clerk_gets_403_and_an_anonymous_visitor_is_sent_to_log_in(self) -> None:
        clerk = get_user_model().objects.create_user(
            username="clerk", password="pw", is_staff=True, is_superuser=False
        )
        for who, expected in (("clerk", 403), ("anonymous", 302)):
            with self.subTest(who=who):
                if who == "clerk":
                    self.client.force_login(clerk)
                else:
                    self.client.logout()

                self.assertEqual(self.client.get(reverse(PAGE)).status_code, expected)
                self.assertEqual(self.press().status_code, expected)

                for model in models_in_play():
                    self.assertFalse(model.objects.exists(), model.__name__)


class TheRequiredContentLine(BeforeAnyPress):
    def probe(self) -> rc.ProbeResult:
        (dependency,) = [d for d in rc._declarations() if d.key == "default-rows"]
        return dependency.probe.resolve(None)

    def test_it_names_each_missing_row_and_links_to_the_page(self) -> None:
        result = self.probe()

        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), len(DEFAULT_ROWS))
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
