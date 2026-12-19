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
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth import get_user_model
from django.db import models
from django.test import TestCase
from django.urls import reverse

from web.admin.tuning import required_content as rc
from world.achievements.models import StatDefinition
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierTaper
from world.combat.models import OpponentTierTemplate
from world.conditions.models import CapabilityType
from world.magic.constants import AFFINITY_ABYSSAL
from world.magic.factories import AffinityFactory, FuryDegreeShareFactory
from world.magic.models import (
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


def models_in_play() -> list[type[models.Model]]:
    return list(dict.fromkeys(spec.model for spec in DEFAULT_ROWS))


def snapshot() -> dict[type[models.Model], dict[object, dict[str, object]]]:
    """Every row of every model the list names, as the database holds it."""
    return {
        model: {row[model._meta.pk.attname]: row for row in model.objects.values()}
        for model in models_in_play()
    }


def different_value(value: object) -> object:
    """A value that is not ``value``, of the same kind."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int | Decimal):
        return value + 1
    if isinstance(value, str):
        return f"{value} (staff wrote this)"
    return value


class AdminCase(TestCase):
    def setUp(self) -> None:
        AffinityFactory(name=AFFINITY_ABYSSAL)

    def sign_in(self, username: str, *, superuser: bool):
        user = get_user_model().objects.create_user(
            username=username, password="pw", is_staff=True, is_superuser=superuser
        )
        self.client.force_login(user)
        return user

    def press(self, *, follow: bool = False):
        return self.client.post(reverse(PAGE), follow=follow)


class CreateTheMissingDefaultRows(AdminCase):
    def test_the_page_lists_every_row_and_one_press_creates_them_all(self) -> None:
        self.sign_in("warden", superuser=True)

        page = self.client.get(reverse(PAGE))

        self.assertEqual(len(page.context["missing"]), len(DEFAULT_ROWS))
        # The submit row's rules are in forms.css, which only a change form links (#3667).
        self.assertContains(page, "admin/css/forms.css")
        self.assertContains(page, "Check outcomes (7)")
        self.assertFalse(CheckOutcome.objects.exists())

        pressed = self.press(follow=True)

        self.assertContains(pressed, f"Created {len(DEFAULT_ROWS)} rows")
        for spec in DEFAULT_ROWS:
            row = spec.model.objects.get(**spec.lookup)
            for column, value in spec.fields.items():
                self.assertEqual(getattr(row, column), value, f"{spec.group}: {spec.label}")
        self.assertEqual(self.client.get(reverse(PAGE)).context["missing"], [])

    def test_the_numbers_are_the_ones_the_issue_gives(self) -> None:
        self.sign_in("warden", superuser=True)

        self.press()

        def by_tier(model: type[models.Model], column: str) -> dict[str, object]:
            return {row.outcome_tier.name: getattr(row, column) for row in model.objects.all()}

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

    def test_rows_are_credited_to_whoever_pressed_where_the_model_has_a_credit(self) -> None:
        self.sign_in("warden", superuser=True)

        self.press()

        credited = 0
        for model in models_in_play():
            if "written_by" not in {f.name for f in model._meta.get_fields()}:
                continue
            writers = set(model.objects.values_list("written_by__name", flat=True))
            self.assertEqual(writers, {"warden"}, model.__name__)
            credited += 1
        self.assertEqual(credited, 4)

    def test_the_press_is_written_to_the_admin_log_under_the_operator(self) -> None:
        warden = self.sign_in("warden", superuser=True)

        self.press()

        entries = LogEntry.objects.filter(user_id=warden.pk, action_flag=ADDITION)
        self.assertEqual(entries.count(), len(DEFAULT_ROWS))
        self.assertTrue(all("#5607" in entry.change_message for entry in entries))

    def test_a_second_press_creates_nothing(self) -> None:
        warden = self.sign_in("warden", superuser=True)
        self.press()
        before = snapshot()
        logged = LogEntry.objects.filter(user_id=warden.pk).count()

        again = self.press(follow=True)

        self.assertEqual(snapshot(), before)
        self.assertEqual(LogEntry.objects.filter(user_id=warden.pk).count(), logged)
        self.assertContains(again, "Every default row exists.")
        self.assertContains(self.client.get(reverse(PAGE)), "Every default row exists.")


class ARowThatExistsIsNeverWrittenTo(AdminCase):
    def test_every_row_staff_edited_reads_back_unchanged_field_by_field(self) -> None:
        """The key safety test, over the whole list so a new group is covered by itself.

        Press once so every row exists, then give every row other values, then delete every
        leaf row but the last of its model so some of each group are missing and some
        edited. The press must recreate the missing ones and leave every edited one as
        staff left it.
        """
        self.sign_in("warden", superuser=True)
        self.press()
        for spec in DEFAULT_ROWS:
            row = spec.model.objects.get(**spec.lookup)
            edits = {
                column: different_value(getattr(row, column))
                for column in spec.fields
                if column not in {f.split("__")[0] for f in spec.lookup} and column != "pk"
            }
            for column, value in edits.items():
                setattr(row, column, value)
            row.save()
        # CheckOutcome, PropertyCategory and Property rows are what the others point at.
        targets = {CheckOutcome, PropertyCategory, Property}
        deleted = 0
        for model in models_in_play():
            if model in targets:
                continue
            # The last of a tier table is its best tier, whose edited share only goes up, so
            # no recreated worse tier is refused for sitting below it.
            for row in list(model.objects.all())[:-1]:
                row.delete()
                deleted += 1
        self.assertGreater(deleted, 40)
        before = snapshot()

        self.press()

        after = snapshot()
        for model, rows in before.items():
            for key, row in rows.items():
                self.assertEqual(after[model][key], row, f"{model.__name__} {key} was changed")
        self.assertEqual(self.client.get(reverse(PAGE)).context["missing"], [])
        self.assertEqual(sum(len(rows) for rows in after.values()), len(DEFAULT_ROWS))

    def test_a_tier_staff_set_at_another_level_keeps_its_level_and_gets_its_awards(self) -> None:
        self.sign_in("warden", superuser=True)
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

    def test_a_row_deleted_on_purpose_comes_back_and_the_page_lists_it_first(self) -> None:
        self.sign_in("warden", superuser=True)
        self.press()
        RiskCalibration.objects.get(risk="extreme").delete()
        KindledDeedAward.objects.get(outcome_tier__name="Success").delete()

        listed = self.client.get(reverse(PAGE)).context["missing"]
        self.assertEqual(
            {(row.group, row.label) for row in listed},
            {("Risk calibrations", "extreme"), ("Kindled deed awards", "Success: earns 4")},
        )
        self.press()

        self.assertEqual(RiskCalibration.objects.get(risk="extreme").max_fuse_hops, 0)
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier__name="Success").amount, 4)

    def test_a_singleton_that_exists_under_any_key_is_left_and_no_second_is_made(self) -> None:
        self.sign_in("warden", superuser=True)
        CorruptionConfig.objects.create(pk=5, full_corruption_from_share=33)
        AuraPowerConfig.objects.create(pk=1, affinity_edge_percent=40)

        self.press()

        self.assertEqual(
            list(CorruptionConfig.objects.values_list("pk", "full_corruption_from_share")),
            [(5, 33)],
        )
        self.assertEqual(AuraPowerConfig.objects.get().affinity_edge_percent, 40)

    def test_a_row_the_model_refuses_is_reported_and_the_rest_are_still_created(self) -> None:
        """A Fury share may not sit below a worse tier's: the new row is not written."""
        self.sign_in("warden", superuser=True)
        partial = CheckOutcomeFactory(name="Partial Success", success_level=0)
        FuryDegreeShareFactory(outcome_tier=partial, intensity_percent=120)

        pressed = self.press(follow=True)

        self.assertContains(pressed, "A better outcome must buy at least as much")
        self.assertFalse(FuryDegreeShare.objects.filter(outcome_tier__name="Success"))
        self.assertEqual(FuryDegreeShare.objects.get(outcome_tier=partial).intensity_percent, 120)
        self.assertTrue(KindledDeedAward.objects.filter(outcome_tier__name="Success"))

    def test_a_row_waiting_on_a_missing_affinity_is_listed_and_not_created(self) -> None:
        self.sign_in("warden", superuser=True)
        from world.magic.models import Affinity

        Affinity.objects.filter(name=AFFINITY_ABYSSAL).delete()

        page = self.client.get(reverse(PAGE))
        (waiting,) = [row for row in page.context["missing"] if row.blocked_by]
        self.assertEqual(waiting.label, "place_charged (Abyssal)")
        self.assertContains(page, "needs the affinity Abyssal row first")

        self.press()

        self.assertFalse(KindlingSituation.objects.filter(situation="place_charged"))
        self.assertTrue(KindlingSituation.objects.filter(situation="thread_tie_in_danger"))
        self.assertEqual(len(self.client.get(reverse(PAGE)).context["missing"]), 1)


class OnlyASuperuserPresses(AdminCase):
    def test_a_staff_account_that_is_not_a_superuser_gets_403_and_nothing_is_created(self) -> None:
        self.sign_in("clerk", superuser=False)

        self.assertEqual(self.client.get(reverse(PAGE)).status_code, 403)
        self.assertEqual(self.press().status_code, 403)

        for model in models_in_play():
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_an_anonymous_visitor_is_sent_to_log_in(self) -> None:
        self.assertEqual(self.press().status_code, 302)
        self.assertFalse(CheckOutcome.objects.exists())


class TheRequiredContentLine(AdminCase):
    def probe(self) -> rc.ProbeResult:
        (dependency,) = [d for d in rc._declarations() if d.key == "default-rows"]
        return dependency.probe.resolve(None)

    def test_it_names_each_missing_row_and_links_to_the_page(self) -> None:
        result = self.probe()

        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), len(DEFAULT_ROWS))
        self.assertIn("Check outcomes / Success (level 1)", result.missing)
        self.assertEqual(result.admin_url, reverse(PAGE))

    def test_it_clears_once_the_button_is_pressed(self) -> None:
        self.sign_in("warden", superuser=True)
        self.press()

        self.assertTrue(self.probe().present)

    def test_the_panel_staff_open_shows_the_line_until_the_press(self) -> None:
        self.sign_in("warden", superuser=True)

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
