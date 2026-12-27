"""Favor authoring in admin (#4333 slice 1): Devotion config, Chosen favor config,
the per-being check type, the Distinction Builder's favor targets, the sentinels.

Driven as a staff member through the real admin pages with the test client.
"""

from __future__ import annotations

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB

from web.admin.tuning import required_content as rc
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.factories import CheckTypeFactory
from world.checks.modifier_models import LevelTier, ModifierLevelBaseline
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.game_clock.week_services import get_current_game_week
from world.mechanics.constants import FAVOR_EARNING_CATEGORY_NAME, FAVOR_INVOCATION_CATEGORY_NAME
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.worship.admin import invocation_difficulty_rows
from world.worship.constants import FavorAwardKind
from world.worship.factories import (
    DevotionConfigFactory,
    DevotionStandingFactory,
    FavorInvocationFactory,
    FavorOutcomeAwardFactory,
    WorshippedBeingFactory,
)
from world.worship.favor_services import ensure_being_modifier_targets
from world.worship.invocation_services import get_devotion_config
from world.worship.models import FavorOutcomeAward, PatronageValence


def _probe(key: str) -> rc.ProbeResult:
    probe = next(dep.probe for dep in rc._declarations() if dep.key == key)
    return probe.resolve(None)


def _end_the_ladder_at_six() -> None:
    """Leave no seeded level above the six ranks these tests write, and no tier jump."""
    ModifierLevelBaseline.objects.filter(lane=ModifierLane.CHECK, level__gt=6).delete()
    for tier in LevelTier.objects.all():
        tier.bonus_points = 0
        tier.save()


class DevotionConfigAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser("favoradmin", "fa@example.com", "pw-1234567")
        cls.success = CheckOutcomeFactory(name="Success", success_level=1)
        cls.failure = CheckOutcomeFactory(name="Failure", success_level=-1)

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def test_changelist_opens_the_singleton(self) -> None:
        response = self.client.get(reverse("admin:arxii_devotionconfig_changelist"))
        config = get_devotion_config()
        self.assertRedirects(
            response, reverse("admin:arxii_devotionconfig_change", args=(config.pk,))
        )

    def test_change_form_shows_terms_awards_and_context(self) -> None:
        ensure_level_ladder()
        config = DevotionConfigFactory()
        FavorOutcomeAwardFactory(
            config=config, kind=FavorAwardKind.INVOCATION, outcome_tier=self.success, amount=10
        )
        FavorInvocationFactory(outcome_tier=self.success, game_week=get_current_game_week())

        body = self.client.get(
            reverse("admin:arxii_devotionconfig_change", args=(config.pk,))
        ).content.decode()

        for text in (
            "Invocation check",
            "Daunting (42 points)",  # at level 1
            "Favor ease low threshold",
            "Invocations per week",
            "Earning rate",
            "Favor outcome awards: one table, eight kinds",
            "the +15 modifier is an example), at level 1",
            "Invocations last week",
        ):
            self.assertIn(text, body, text)

    def test_divine_intervention_config_shows_odds_by_favor_band(self) -> None:
        from world.traits.factories import CheckRankFactory, ResultChartFactory
        from world.traits.models import ResultChart, ResultChartOutcome
        from world.worship.services import get_divine_intervention_config

        _end_the_ladder_at_six()
        for rank, points in ((0, 0), (1, 25), (2, 50), (3, 75), (4, 100), (5, 125), (6, 150)):
            CheckRankFactory(rank=rank, min_points=points, name=f"Rank {rank}")
        # The words are read at level 1, rank 1 on this ladder, so Daunting is three ranks up
        # at rank 4 (100) and Trivial five ranks down at the mirror of rank 4. Harrowing reads
        # rank 6, so the ladder goes up to it. Reference roller 48 (rank 1). At the example
        # settings the example characters roll at 40 (niche: rank 1, gap 0), 70 (rank 2,
        # gap -1) and 100 (rank 4, gap -3).
        botch = CheckOutcomeFactory(name="Critical Failure", success_level=-2)
        for gap, failure_to, with_botch in ((0, 20, False), (-1, 40, False), (-3, 90, True)):
            chart = ResultChartFactory(rank_difference=gap)
            first = 1
            if with_botch:
                ResultChartOutcome.objects.create(
                    chart=chart, min_roll=1, max_roll=5, outcome=botch
                )
                first = 6
            ResultChartOutcome.objects.create(
                chart=chart, min_roll=first, max_roll=failure_to, outcome=self.failure
            )
            ResultChartOutcome.objects.create(
                chart=chart, min_roll=failure_to + 1, max_roll=100, outcome=self.success
            )
        ResultChart.clear_cache()
        for kind, amount in (
            (FavorAwardKind.INTERVENTION_SPEND, 10),
            (FavorAwardKind.INTERVENTION_DEBT, 10),
            (FavorAwardKind.INTERVENTION_WAIT_HOURS, 72),
        ):
            FavorOutcomeAwardFactory(
                config=get_devotion_config(), kind=kind, outcome_tier=self.success, amount=amount
            )
        config = get_divine_intervention_config()

        body = self.client.get(
            reverse("admin:arxii_divineinterventionconfig_change", args=(config.pk,))
        ).content.decode()

        self.assertIn("Odds and cost at these settings", body)
        self.assertIn("Divine intercession threshold", body)
        self.assertIn("(Devotion config, 30)", body)
        # Each row states the inputs behind its numbers.
        self.assertIn(
            "favor 65 (ease 30), favor invocation modifier +30, Hard 40, botch immune", body
        )
        self.assertIn("favor 20 (ease 0), favor invocation modifier +0, Daunting 100", body)
        self.assertIn("Odds by example character, at level 1", body)
        # Faith niche: the chart's Failure 20 and Success 80, no backfire.
        self.assertIn("<td>0%</td><td>20%</td><td>0%</td><td>80%</td><td>0%</td>", body)
        # High favor, no niche: Failure 40, Success 60.
        self.assertIn("<td>0%</td><td>40%</td><td>0%</td><td>60%</td><td>0%</td>", body)
        # Outsider: a 5% backfire band, Failure 85, Success 10.
        self.assertIn("<td>5%</td><td>85%</td><td>0%</td><td>10%</td><td>0%</td>", body)
        # The cost of a Success: 10 spent, 10 owed cut by 25% and 50% (rounded up), the 72 hour
        # wait cut the same way.
        self.assertIn("<td>Success</td><td>10</td><td>10</td><td>8</td><td>5</td>", body)
        self.assertIn("<td>72</td><td>54</td><td>36</td>", body)

    def test_staff_pages_carry_the_demo_labels_and_notes(self) -> None:
        from world.ceremonies.models import CeremonyConfig
        from world.worship.factories import MiracleFactory, WorshippedBeingFactory
        from world.worship.services import get_divine_intervention_config

        config = get_devotion_config()
        body = self.client.get(
            reverse("admin:arxii_devotionconfig_change", args=(config.pk,))
        ).content.decode()
        self.assertIn("What the favor outcome award rows pay", body)
        self.assertIn("a Critical Success ritual already refills anima", body)

        ceremony = CeremonyConfig.objects.create()
        miracle_above = MiracleFactory(favor_threshold=50, being=WorshippedBeingFactory())
        gate_body = self.client.get(
            reverse(
                "admin:arxii_divineinterventionconfig_change",
                args=(get_divine_intervention_config().pk,),
            )
        ).content.decode()
        self.assertIn(f"<td>{miracle_above.being.name}</td><td>50</td>", gate_body)
        body = self.client.get(
            reverse("admin:arxii_ceremonyconfig_change", args=(ceremony.pk,))
        ).content.decode()
        self.assertIn("Devotion officiant (removed)", body)
        self.assertIn("See the Officiant award rows", body)
        self.assertIn("To be replaced by the symbolic-item weighting", body)

        being = WorshippedBeingFactory()
        miracle = MiracleFactory(being=being)
        body = self.client.get(
            reverse("admin:arxii_worshippedbeing_change", args=(being.pk,))
        ).content.decode()
        self.assertIn("Divine intervention", body)
        self.assertIn("Intervention answers", body)
        self.assertIn(miracle.name, body)
        body = self.client.get(
            reverse("admin:arxii_miracle_change", args=(miracle.pk,))
        ).content.decode()
        self.assertIn("Worship pool cost", body)

    def test_the_being_page_lists_each_pool_rows_effects_with_their_conditions(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
        from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
        from world.conditions.factories import ConditionTemplateFactory
        from world.worship.factories import WorshippedBeingFactory

        pool = ConsequencePoolFactory(name="Pool of answers")
        for label, condition in (("A breath", "Respite"), ("A price", "Brand of Silence")):
            row = ConsequenceFactory(outcome_tier=self.failure, label=label)
            ConsequenceEffectFactory(
                consequence=row,
                condition_template=ConditionTemplateFactory(name=condition),
                target="self",
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=row)
        being = WorshippedBeingFactory(intervention_pool=pool)

        body = self.client.get(
            reverse("admin:arxii_worshippedbeing_change", args=(being.pk,))
        ).content.decode()

        self.assertIn(": Respite", body)
        self.assertIn(": Brand of Silence", body)

    def test_odds_table_is_read_from_the_result_charts(self) -> None:
        from world.traits.factories import CheckRankFactory, ResultChartFactory
        from world.traits.models import ResultChart, ResultChartOutcome

        _end_the_ladder_at_six()
        for rank, points in ((0, 0), (1, 25), (2, 50), (3, 75), (4, 100), (5, 125), (6, 150)):
            CheckRankFactory(rank=rank, min_points=points, name=f"Rank {rank}")
        # Reference roller 48 (rank 1). Daunting at level 1 is 100 on this ladder, eased 10
        # a point: 90 and 80 are rank 3 (gap -2), 70, 60 and 50 rank 2 (gap -1), and from
        # 40 down rank 1 or lower (gap 0, or the nearest authored chart, which is 0).
        for gap, success_width in ((-2, 20), (-1, 50), (0, 80)):
            chart = ResultChartFactory(rank_difference=gap)
            ResultChartOutcome.objects.create(
                chart=chart, min_roll=1, max_roll=100 - success_width, outcome=self.failure
            )
            ResultChartOutcome.objects.create(
                chart=chart, min_roll=101 - success_width, max_roll=100, outcome=self.success
            )
        ResultChart.clear_cache()
        config = get_devotion_config()

        body = self.client.get(
            reverse("admin:arxii_devotionconfig_change", args=(config.pk,))
        ).content.decode()

        self.assertIn("Odds at these settings", body)
        # Merged by chart, derived from the config and charts, not listed in code.
        self.assertIn("1 to 2 points", body)
        self.assertIn("20%", body)
        self.assertIn("3 to 5 points", body)
        self.assertIn("50%", body)
        self.assertIn("6 or more points", body)
        self.assertIn("80%", body)

    def test_saving_an_invocation_award(self) -> None:
        config = DevotionConfigFactory()
        check_type = CheckTypeFactory(name="Invocation")
        url = reverse("admin:arxii_devotionconfig_change", args=(config.pk,))
        response = self.client.post(
            url,
            {
                "invocation_check_type": str(check_type.pk),
                "base_difficulty": "daunting",
                "favor_ease_low_threshold": "30",
                "favor_ease_low_points": "15",
                "favor_ease_high_threshold": "60",
                "favor_ease_high_points": "30",
                "invocations_per_week": "3",
                "favored_deed_percent": "100",
                "associated_deed_percent": "50",
                "weekly_deed_favor_cap": "8",
                "sacrifice_min_carried_days": "14",
                "sacrifice_carried_days_per_point": "90",
                "sacrifice_carried_max_points": "3",
                "maker_tie_max_points": "3",
                "made_for_max_points": "4",
                "made_from_max_points": "3",
                "shown_window_weeks": "4",
                "shown_engagements_per_point": "2",
                "shown_max_points": "3",
                "sacrifice_ease_per_point": "10",
                "sacrifices_per_week": "3",
                "odds_reference_roller_points": "48",
                "worn_item_max_points": "8",
                "worn_items_counted": "3",
                "resonance_fed_per_point": "10",
                "resonance_fed_max_points": "3",
                "invocation_meaning_ease_max": "40",
                "invocation_ease_per_keepsake_point": "3",
                "keepsake_wait_days": "14",
                "keepsakes_per_character": "5",
                "keepsake_max_points": "3",
                "keepsake_deed_legend_per_point": "10",
                "trophy_legend_per_point": "10",
                "trophy_max_points": "4",
                "rite_ease_per_point": "3",
                "rite_items_counted": "3",
                "requested_item_max_points": "4",
                "requested_item_max_value": "5",
                "prayer_ap_per_favor": "5",
                "prayer_weekly_ap_cap": "30",
                "outcome_awards-TOTAL_FORMS": "1",
                "outcome_awards-INITIAL_FORMS": "0",
                "outcome_awards-MIN_NUM_FORMS": "0",
                "outcome_awards-MAX_NUM_FORMS": "1000",
                "outcome_awards-0-kind": FavorAwardKind.INVOCATION,
                "outcome_awards-0-outcome_tier": str(self.success.pk),
                "outcome_awards-0-amount": "10",
            },
        )
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        config.refresh_from_db()
        self.assertEqual(config.invocation_check_type, check_type)
        award = FavorOutcomeAward.objects.get(config=config)
        self.assertEqual(
            (award.kind, award.outcome_tier, award.amount), ("invocation", self.success, 10)
        )

    def test_difficulty_table_follows_the_terms(self) -> None:
        # Level 1 words on the 18 + 8 a level ladder, as the ranks they stand for start: Trivial -42
        # (rank -4), Easy -26 (rank -2), Normal 0, Hard 26 (rank 2), Daunting 42 (rank 4).
        ensure_level_ladder()
        config = DevotionConfigFactory()
        rows = invocation_difficulty_rows(config, chosen_ease=30)
        self.assertEqual(
            rows,
            [
                ["1 to 29", "Daunting", "Hard", "Normal", "Normal"],
                ["30 to 59", "Hard", "Normal", "Normal", "Easy"],
                # 42 - 30 - 30 - 15 is -33, nearer Easy (-26) than Trivial (-42).
                ["60 or more", "Normal", "Normal", "Easy", "Easy"],
            ],
        )

    def test_sentinels(self) -> None:
        config = DevotionConfigFactory(invocation_check_type=None)
        self.assertFalse(_probe("favor-invocation-check-type").present)
        self.assertFalse(_probe("favor-invocation-awards").present)
        config.invocation_check_type = CheckTypeFactory()
        config.save()
        FavorOutcomeAwardFactory(
            config=config, kind=FavorAwardKind.INVOCATION, outcome_tier=self.success
        )
        self.assertTrue(_probe("favor-invocation-check-type").present)
        self.assertTrue(_probe("favor-invocation-awards").present)


class ChosenAndBeingAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser(
            "chosenadmin", "ca@example.com", "pw-1234567"
        )
        cls.being = WorshippedBeingFactory(name="Ombrin")
        cls.chosen_sheet = CharacterSheetFactory()
        DevotionStandingFactory(
            character_sheet=cls.chosen_sheet,
            being=cls.being,
            favor=1,
            valence=PatronageValence.DEVOTIONAL,
            established_at=timezone.now(),
        )
        # A pact holder (#4341) is not a Chosen: not counted, never granted the distinction.
        cls.pact_sheet = CharacterSheetFactory()
        DevotionStandingFactory(
            character_sheet=cls.pact_sheet,
            being=cls.being,
            favor=1,
            valence=PatronageValence.PACT,
            established_at=timezone.now(),
        )

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def test_chosen_favor_config_shows_the_new_terms(self) -> None:
        from world.worship.services import get_chosen_favor_config

        config = get_chosen_favor_config()
        body = self.client.get(
            reverse("admin:arxii_chosenfavorconfig_change", args=(config.pk,))
        ).content.decode()
        for text in (
            "Chosen distinction",
            "Chosen per being",
            "Ombrin 1",
        ):
            self.assertIn(text, body, text)
        self.assertNotIn("Earn bonus percent", body)
        # #4341: opening the page creates the patron targets the distinction's effects use.
        from world.mechanics.models import ModifierTarget

        self.assertEqual(
            sorted(
                ModifierTarget.objects.filter(targets_patron=True).values_list("name", flat=True)
            ),
            ["Your patron favor earning", "Your patron favor invocation"],
        )

    def test_saving_the_chosen_distinction_grants_it_to_the_chosen(self) -> None:
        """#4341: staff designate the Chosen distinction; every Chosen lacking it gets it."""
        from world.distinctions.factories import DistinctionFactory
        from world.distinctions.models import CharacterDistinction
        from world.worship.services import get_chosen_favor_config

        config = get_chosen_favor_config()
        distinction = DistinctionFactory(name="Chosen", slug="chosen-admin")
        response = self.client.post(
            reverse("admin:arxii_chosenfavorconfig_change", args=(config.pk,)),
            {
                "anima_recovery_threshold": config.anima_recovery_threshold,
                "ceremony_edge_threshold": config.ceremony_edge_threshold,
                "ceremony_edge_bonus": config.ceremony_edge_bonus,
                "chosen_distinction": distinction.pk,
            },
        )

        self.assertEqual(response.status_code, 302)
        holders = set(
            CharacterDistinction.objects.filter(distinction=distinction).values_list(
                "character_id", flat=True
            )
        )
        self.assertEqual(holders, {self.chosen_sheet.pk})

    def test_a_chosen_whose_distinction_excludes_it_is_skipped_and_named(self) -> None:
        """#4341: an exclusion conflict skips that Chosen; the save names her."""
        from django.contrib.messages import get_messages

        from world.distinctions.factories import CharacterDistinctionFactory
        from world.distinctions.models import CharacterDistinction
        from world.worship.services import get_chosen_favor_config

        config = get_chosen_favor_config()
        distinction = DistinctionFactory(name="Chosen", slug="chosen-excluded")
        rival = DistinctionFactory(name="Faithless", slug="faithless")
        distinction.mutually_exclusive_with.add(rival)
        excluded = CharacterSheetFactory()
        DevotionStandingFactory(
            character_sheet=excluded,
            being=self.being,
            valence=PatronageValence.DEVOTIONAL,
            established_at=timezone.now(),
        )
        CharacterDistinctionFactory(character=excluded, distinction=rival)

        response = self.client.post(
            reverse("admin:arxii_chosenfavorconfig_change", args=(config.pk,)),
            {
                "anima_recovery_threshold": config.anima_recovery_threshold,
                "ceremony_edge_threshold": config.ceremony_edge_threshold,
                "ceremony_edge_bonus": config.ceremony_edge_bonus,
                "chosen_distinction": distinction.pk,
            },
        )

        self.assertEqual(response.status_code, 302)
        holders = set(
            CharacterDistinction.objects.filter(distinction=distinction).values_list(
                "character_id", flat=True
            )
        )
        self.assertEqual(holders, {self.chosen_sheet.pk})
        told = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertIn("Granted Chosen to 1 Chosen.", told)
        self.assertIn(
            f"Not granted to {excluded.character.key}: a distinction they hold excludes Chosen.",
            told,
        )


class DistinctionBuilderFavorTargetTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.models import PlayerData
        from world.contributors.factories import ContentContributorFactory

        cls.staff = AccountDB.objects.create_superuser("dbfavor", "db@example.com", "pw-1234567")
        PlayerData.objects.create(
            account=cls.staff, contributor=ContentContributorFactory(name="Favor Writer")
        )
        cls.being = WorshippedBeingFactory(name="Ombrin")
        ensure_being_modifier_targets(cls.being)
        cls.distinction = DistinctionFactory(name="Touched by Ombrin")
        for category in (FAVOR_INVOCATION_CATEGORY_NAME, FAVOR_EARNING_CATEGORY_NAME):
            DistinctionEffectFactory(
                distinction=cls.distinction,
                target=ModifierTarget.objects.get(category__name=category, target_being=cls.being),
                value_per_rank=15,
            )
        DistinctionEffectFactory(
            distinction=cls.distinction,
            target=ModifierTarget.objects.get(
                category__name=FAVOR_INVOCATION_CATEGORY_NAME, targets_patron=True
            ),
            value_per_rank=30,
        )

    def test_effect_rows_name_the_being_and_the_unit(self) -> None:
        self.client.force_login(self.staff)
        body = self.client.get(
            reverse("admin_distinction_builder", args=[self.distinction.pk])
        ).content.decode()
        self.assertIn("Being: Ombrin. Value is difficulty points eased; 15 is one band.", body)
        self.assertIn("Being: Ombrin. Value is percent added to the earning rate.", body)
        self.assertIn(
            "Being: Your patron (only for a being she is the Chosen of). Value is difficulty "
            "points eased; 15 is one band.",
            body,
        )
        self.assertIn('two "any being" targets', body)

    def test_target_picker_finds_favor_targets_by_being(self) -> None:
        self.client.force_login(self.staff)
        response = self.client.get(
            "/admin/autocomplete/",
            {
                "app_label": "arxii",
                "model_name": "distinctioneffect",
                "field_name": "target",
                "term": "Ombrin",
            },
        )
        texts = sorted(row["text"] for row in response.json()["results"])
        self.assertEqual(
            texts,
            [
                "Ombrin favor earning (favor_earning)",
                "Ombrin favor invocation (favor_invocation)",
            ],
        )


class ModifierTargetListWithManyBeingsTests(TestCase):
    """The Modifier Targets list as beings are added: a being's two favor targets sort
    after every other target, so they never stand in front of the rest."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountDB.objects.create_superuser("manybeings", "mb@example.com", "pw-1234567")
        for name in ("Zathrin", "Ombrin", "Calvar"):
            ensure_being_modifier_targets(WorshippedBeingFactory(name=name))
        cls.strength = ModifierTargetFactory(
            name="strength", category=ModifierCategoryFactory(name="stat", display_order=1)
        )
        cls.url = reverse("admin:arxii_modifiertarget_changelist")

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def _names(self, query: str = "") -> list[str]:
        response = self.client.get(self.url + query)
        self.assertEqual(response.status_code, 200)
        return [target.name for target in response.context["cl"].result_list]

    def test_a_beings_rows_come_last_and_sit_together(self) -> None:
        names = self._names()

        self.assertEqual(
            names[-6:],
            [
                "Calvar favor earning",
                "Calvar favor invocation",
                "Ombrin favor earning",
                "Ombrin favor invocation",
                "Zathrin favor earning",
                "Zathrin favor invocation",
            ],
        )
        self.assertLess(names.index("strength"), names.index("Calvar favor earning"))
        self.assertLess(names.index("Any being favor earning"), names.index("Calvar favor earning"))
        self.assertLess(
            names.index("Your patron favor earning"), names.index("Calvar favor earning")
        )

    def test_the_filter_hides_them_or_shows_only_them(self) -> None:
        hidden = self._names("?being_rows=hide")
        only = self._names("?being_rows=only")

        self.assertIn("strength", hidden)
        self.assertIn("Any being favor earning", hidden)
        self.assertFalse([name for name in hidden if name.startswith(("Calvar", "Ombrin"))])
        self.assertEqual(len(only), 6)
        self.assertNotIn("strength", only)
