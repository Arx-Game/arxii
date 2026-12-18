"""Staff create the lever rows the code reads with a button (#5581).

The owner's words, 2026-12-18: "if there is anything that the code already knows so doing
it by hand is unnecessary, yes I would want that so I do not do it by hand".

The issue: "a button that creates the missing lever rows, a Required content line that
says which are missing, and an action on the condition list that creates a condition's
card levers." "The page never changes or deletes a row." "Pressing it again creates
nothing." "Every row is credited to the superuser who pressed the button."

Each test goes through the admin pages with a signed-in account, as staff would. The
expected rows are ``LEVER_TARGETS``, the list the readers look levers up from.
"""

from __future__ import annotations

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from web.admin.tuning import required_content as rc
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.services import decay_all_conditions_tick
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.mechanics.constants import (
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
    CONDITION_FADE_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
    INCOME_CATEGORY_NAME,
    INCOME_TARGET_NAME,
    LEVER_TARGETS,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.levers import lever_total
from world.mechanics.models import ModifierCategory, ModifierTarget

PAGE = "admin:arxii_modifiertarget_create_lever_rows"
PANEL = "admin_ops_required_content"
TARGET_LIST = "admin:arxii_modifiertarget_changelist"
CONDITION_LIST = "admin:arxii_conditiontemplate_changelist"


def held_levers() -> set[tuple[str, str]]:
    return set(ModifierTarget.objects.values_list("category__name", "name"))


class AdminCase(TestCase):
    def setUp(self) -> None:
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)

    def sign_in(self, username: str, *, superuser: bool):
        user = get_user_model().objects.create_user(
            username=username,
            password="pw",
            is_staff=True,
            is_superuser=superuser,
        )
        self.client.force_login(user)
        return user

    def logged_additions(self, user) -> set[str]:
        """What the admin log says ``user`` added, as each entry names its row."""
        entries = LogEntry.objects.filter(user_id=user.pk, action_flag=ADDITION)
        return set(entries.values_list("object_repr", flat=True))


class CreateTheMissingLeverRows(AdminCase):
    def test_the_page_lists_every_lever_and_one_press_creates_them_all(self) -> None:
        self.sign_in("warden", superuser=True)

        page = self.client.get(reverse(PAGE))

        self.assertEqual(len(page.context["missing"]), len(LEVER_TARGETS))
        self.assertContains(page, "income (new category)")
        # The submit row's rules are in forms.css, which only a change form links (#3667).
        self.assertContains(page, "admin/css/forms.css")
        self.assertEqual(held_levers(), set())

        pressed = self.client.post(reverse(PAGE), follow=True)

        self.assertEqual(held_levers(), set(LEVER_TARGETS))
        self.assertContains(pressed, "income / income")
        categories = {category for category, _ in LEVER_TARGETS}
        self.assertEqual(set(ModifierCategory.objects.values_list("name", flat=True)), categories)

    def test_a_card_can_use_a_created_lever(self) -> None:
        """The issue's success signal: a card effect on a created lever changes its number."""
        self.sign_in("warden", superuser=True)
        self.client.post(reverse(PAGE))
        income = ModifierTarget.objects.get(
            category__name=INCOME_CATEGORY_NAME, name=INCOME_TARGET_NAME
        )
        card = DistinctionFactory(name="Tight-fisted")
        DistinctionEffectFactory(distinction=card, target=income, value_per_rank=-20)
        sheet = CharacterSheetFactory()

        grant_distinction(sheet, card, origin=DistinctionOrigin.GM_AWARD)

        self.assertEqual(lever_total(sheet, INCOME_CATEGORY_NAME, INCOME_TARGET_NAME), -20)

    def test_the_rows_are_credited_to_whoever_pressed(self) -> None:
        self.sign_in("warden", superuser=True)

        self.client.post(reverse(PAGE))

        writers = set(ModifierTarget.objects.values_list("written_by__name", flat=True))
        self.assertEqual(writers, {"warden"})
        writers = set(ModifierCategory.objects.values_list("written_by__name", flat=True))
        self.assertEqual(writers, {"warden"})

    def test_the_press_is_written_to_the_admin_log_under_the_operator(self) -> None:
        warden = self.sign_in("warden", superuser=True)
        self.assertEqual(self.logged_additions(warden), set())

        self.client.post(reverse(PAGE))

        created = {str(target) for target in ModifierTarget.objects.all()}
        self.assertEqual(len(created), len(LEVER_TARGETS))
        self.assertEqual(self.logged_additions(warden), created)

    def test_a_second_press_creates_nothing(self) -> None:
        warden = self.sign_in("warden", superuser=True)
        self.client.post(reverse(PAGE))
        before = ModifierTarget.objects.count()
        logged = LogEntry.objects.filter(user_id=warden.pk).count()

        again = self.client.post(reverse(PAGE), follow=True)

        self.assertEqual(ModifierTarget.objects.count(), before)
        self.assertEqual(LogEntry.objects.filter(user_id=warden.pk).count(), logged)
        self.assertContains(again, "Every lever row exists.")
        self.assertContains(self.client.get(reverse(PAGE)), "Every lever row exists.")

    def test_a_row_staff_already_wrote_is_left_as_it_is(self) -> None:
        self.sign_in("warden", superuser=True)
        income = ModifierCategoryFactory(name=INCOME_CATEGORY_NAME, description="Dan's words")
        target = ModifierTargetFactory(
            category=income, name=INCOME_TARGET_NAME, description="Dan's words"
        )

        page = self.client.get(reverse(PAGE))
        self.assertEqual(len(page.context["missing"]), len(LEVER_TARGETS) - 1)
        self.client.post(reverse(PAGE))

        self.assertEqual(ModifierCategory.objects.filter(name=INCOME_CATEGORY_NAME).count(), 1)
        income.refresh_from_db()
        target.refresh_from_db()
        self.assertEqual(income.description, "Dan's words")
        self.assertEqual(target.description, "Dan's words")
        self.assertIsNone(target.written_by)

    def test_a_row_spelled_differently_is_still_missing(self) -> None:
        """The readers match a name exactly, so a capital makes a lever they do not find."""
        self.sign_in("warden", superuser=True)
        ModifierTargetFactory(
            category=ModifierCategoryFactory(name=INCOME_CATEGORY_NAME), name="Income"
        )

        page = self.client.get(reverse(PAGE))

        missing = {(row.category_name, row.target_name) for row in page.context["missing"]}
        self.assertIn((INCOME_CATEGORY_NAME, INCOME_TARGET_NAME), missing)

    def test_the_list_page_shows_the_button_to_a_superuser_only(self) -> None:
        self.sign_in("warden", superuser=True)
        self.assertContains(self.client.get(reverse(TARGET_LIST)), reverse(PAGE))

        self.client.logout()
        self.sign_in("clerk", superuser=False)
        self.assertEqual(self.client.get(reverse(PAGE)).status_code, 403)
        self.assertEqual(self.client.post(reverse(PAGE)).status_code, 403)
        self.assertEqual(held_levers(), set())


class TheRequiredContentLine(AdminCase):
    def probe(self) -> rc.ProbeResult:
        declared = rc._declarations()  # the shipped row, as its siblings' tests read it
        (dependency,) = [d for d in declared if d.key == "lever-rows"]
        return dependency.probe.resolve(None)

    def test_it_names_each_missing_lever_and_links_to_the_page(self) -> None:
        result = self.probe()

        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), len(LEVER_TARGETS))
        self.assertIn("income / income", result.missing)
        self.assertEqual(result.admin_url, reverse(PAGE))

    def test_it_clears_once_the_button_is_pressed(self) -> None:
        self.sign_in("warden", superuser=True)
        self.client.post(reverse(PAGE))

        self.assertTrue(self.probe().present)

    def test_the_panel_staff_open_shows_the_line_until_the_press(self) -> None:
        """The Game Ops panel itself, loaded by a signed-in superuser."""
        self.sign_in("warden", superuser=True)

        before = self.client.get(reverse(PANEL))

        self.assertContains(
            before, f'<a href="{reverse(PAGE)}">Lever rows the code reads</a>', html=True
        )
        self.assertContains(before, "income / income")
        missing = {row.dependency.key for row in before.context["snapshot"].missing_tuning}
        self.assertIn("lever-rows", missing)

        self.client.post(reverse(PAGE))
        after = self.client.get(reverse(PANEL))

        # The line has moved from the panel's missing table to its list of present rows.
        self.assertNotContains(after, "income / income")
        snapshot = after.context["snapshot"]
        self.assertNotIn("lever-rows", {row.dependency.key for row in snapshot.missing_tuning})
        self.assertIn("lever-rows", {row.dependency.key for row in snapshot.present_tuning})


class CreateCardLevers(AdminCase):
    def setUp(self) -> None:
        super().setUp()
        self.spotless = ConditionTemplateFactory(
            name="Spotless",
            default_duration_type=DurationType.PERMANENT,
            default_duration_value=0,
            passive_decay_per_day=1,
        )
        self.dismay = ConditionTemplateFactory(name="Deep Dismay")

    def run_action(self, *conditions, follow: bool = True):
        return self.client.post(
            reverse(CONDITION_LIST),
            {
                "action": "create_card_levers",
                "_selected_action": [condition.pk for condition in conditions],
            },
            follow=follow,
        )

    def levers_of(self, condition) -> set[tuple[str, str]]:
        return set(
            ModifierTarget.objects.filter(target_condition=condition).values_list(
                "category__name", "name"
            )
        )

    def test_each_selected_condition_gets_its_three_levers(self) -> None:
        self.sign_in("warden", superuser=True)

        self.run_action(self.spotless, self.dismay)

        self.assertEqual(
            self.levers_of(self.spotless),
            {
                (CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, "spotless_build_rate"),
                (CONDITION_PENALTY_PERCENT_CATEGORY_NAME, "spotless_penalty"),
                (CONDITION_FADE_PERCENT_CATEGORY_NAME, "spotless_fade"),
            },
        )
        self.assertEqual(
            self.levers_of(self.dismay),
            {
                (CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, "deep_dismay_build_rate"),
                (CONDITION_PENALTY_PERCENT_CATEGORY_NAME, "deep_dismay_penalty"),
                (CONDITION_FADE_PERCENT_CATEGORY_NAME, "deep_dismay_fade"),
            },
        )
        self.assertFalse(
            ModifierCategory.objects.filter(name=CONDITION_CONTROL_PERCENT_CATEGORY_NAME).exists()
        )
        writers = set(ModifierTarget.objects.values_list("written_by__name", flat=True))
        self.assertEqual(writers, {"warden"})

    def test_the_action_is_written_to_the_admin_log_under_the_operator(self) -> None:
        warden = self.sign_in("warden", superuser=True)

        self.run_action(self.spotless)

        created = {str(t) for t in ModifierTarget.objects.filter(target_condition=self.spotless)}
        self.assertEqual(len(created), 3)
        self.assertEqual(self.logged_additions(warden), created)

    def test_a_card_on_the_created_fade_lever_keeps_the_condition(self) -> None:
        """The created row is the one the daily fade job finds (#5579)."""
        self.sign_in("warden", superuser=True)
        self.run_action(self.spotless)
        fade = ModifierTarget.objects.get(
            category__name=CONDITION_FADE_PERCENT_CATEGORY_NAME, target_condition=self.spotless
        )
        card = DistinctionFactory(name="Somehow Always Spotless")
        DistinctionEffectFactory(distinction=card, target=fade, value_per_rank=-100)
        holder, other = CharacterSheetFactory(), CharacterSheetFactory()
        grant_distinction(holder, card, origin=DistinctionOrigin.GM_AWARD)
        hers = ConditionInstanceFactory(
            target=holder.character, condition=self.spotless, severity=3
        )
        theirs = ConditionInstanceFactory(
            target=other.character, condition=self.spotless, severity=3
        )

        decay_all_conditions_tick()

        hers.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual(hers.severity, 3)
        self.assertEqual(theirs.severity, 2)

    def test_a_lever_the_condition_already_has_is_left_and_a_second_run_adds_nothing(
        self,
    ) -> None:
        self.sign_in("warden", superuser=True)
        build = ModifierCategoryFactory(name=CONDITION_INTENSITY_PERCENT_CATEGORY_NAME)
        ModifierTargetFactory(category=build, name="Dan named this", target_condition=self.spotless)

        self.run_action(self.spotless)

        self.assertEqual(
            self.levers_of(self.spotless),
            {
                (CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, "Dan named this"),
                (CONDITION_PENALTY_PERCENT_CATEGORY_NAME, "spotless_penalty"),
                (CONDITION_FADE_PERCENT_CATEGORY_NAME, "spotless_fade"),
            },
        )

        again = self.run_action(self.spotless)

        self.assertEqual(len(self.levers_of(self.spotless)), 3)
        self.assertContains(again, "The selected conditions have every card lever.")

    def test_a_name_another_target_holds_is_reported_and_not_created(self) -> None:
        self.sign_in("warden", superuser=True)
        other = ConditionTemplateFactory(name="Another Condition")
        fade = ModifierCategoryFactory(name=CONDITION_FADE_PERCENT_CATEGORY_NAME)
        ModifierTargetFactory(category=fade, name="spotless_fade", target_condition=other)

        response = self.run_action(self.spotless)

        self.assertContains(response, "spotless_fade (condition_fade_percent)")
        self.assertEqual(
            self.levers_of(self.spotless),
            {
                (CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, "spotless_build_rate"),
                (CONDITION_PENALTY_PERCENT_CATEGORY_NAME, "spotless_penalty"),
            },
        )

    def test_two_selected_conditions_that_give_one_lever_name_do_not_crash(self) -> None:
        """Found in review of #5582: the second create raised IntegrityError.

        "Wet Hair" and "wet hair" both give ``wet_hair_fade``. One condition gets the
        lever and the other is reported, as the docstring says of a name that is taken.
        """
        self.sign_in("warden", superuser=True)
        first = ConditionTemplateFactory(name="Wet Hair")
        second = ConditionTemplateFactory(name="wet hair")

        response = self.run_action(first, second)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "wet_hair_fade (condition_fade_percent)")
        fade = ModifierTarget.objects.filter(
            category__name=CONDITION_FADE_PERCENT_CATEGORY_NAME, name="wet_hair_fade"
        )
        self.assertEqual(fade.count(), 1)
        self.assertEqual(len(self.levers_of(first)) + len(self.levers_of(second)), 3)

    def test_the_action_is_a_superusers(self) -> None:
        self.sign_in("clerk", superuser=False)

        self.run_action(self.spotless)

        self.assertEqual(self.levers_of(self.spotless), set())
