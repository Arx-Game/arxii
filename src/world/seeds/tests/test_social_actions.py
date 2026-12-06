"""Production social-action seed — templates, pools, and Flirt's attraction effects (#1697)."""

from django.test import TestCase, override_settings

from world.checks.constants import EffectType
from world.checks.models import ConsequenceEffect
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.social_actions import seed_social_action_content
from world.seeds.social_checks import seed_social_check_content
from world.seeds.social_relationships import (
    ATTRACTED_CONDITION_NAME,
    VERY_ATTRACTED_CONDITION_NAME,
    seed_social_relationship_content,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SocialActionSeedTests(TestCase):
    """Gates on SEED_SAMPLE_CONTENT (#2698) — Seduce's Smitten wiring needs the
    real Smitten ConditionTemplate, which is content-repo-owned."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()

    def test_seeds_the_social_action_templates(self) -> None:
        from actions.models import ActionTemplate

        for name in ("Intimidate", "Persuade", "Deceive", "Flirt", "Perform"):
            template = ActionTemplate.objects.get(name=name)
            self.assertIsNotNone(template.consequence_pool_id, f"{name} has no pool")
        # Entrance is skipped — its "Presence" check is an unseeded placeholder (#1690).
        self.assertFalse(ActionTemplate.objects.filter(name="Entrance").exists())

    def test_flirt_success_sets_attracted_and_very_attracted(self) -> None:
        from actions.models import ActionTemplate

        flirt = ActionTemplate.objects.get(name="Flirt")
        success = flirt.consequence_pool.entries.get(
            consequence__outcome_tier__name="Success"
        ).consequence
        effects = ConsequenceEffect.objects.filter(
            consequence=success, effect_type=EffectType.SET_RELATIONSHIP_CONDITION
        )
        names = set(effects.values_list("relationship_condition__name", flat=True))
        self.assertEqual(names, {ATTRACTED_CONDITION_NAME, VERY_ATTRACTED_CONDITION_NAME})
        # Attracted is permanent (no duration); Very Attracted is temporary.
        attracted = effects.get(relationship_condition__name=ATTRACTED_CONDITION_NAME)
        very = effects.get(relationship_condition__name=VERY_ATTRACTED_CONDITION_NAME)
        self.assertIsNone(attracted.relationship_condition_duration)
        self.assertIsNotNone(very.relationship_condition_duration)

    def test_flirt_does_not_apply_smitten(self) -> None:
        from actions.models import ActionTemplate

        flirt = ActionTemplate.objects.get(name="Flirt")
        success = flirt.consequence_pool.entries.get(
            consequence__outcome_tier__name="Success"
        ).consequence
        self.assertFalse(
            ConsequenceEffect.objects.filter(
                consequence=success, effect_type=EffectType.APPLY_CONDITION
            ).exists()
        )

    def test_seduce_is_harder_and_sets_attraction_plus_smitten(self) -> None:
        from actions.models import ActionTemplate

        seduce = ActionTemplate.objects.get(name="Seduce")
        self.assertEqual(seduce.difficulty_tier_modifier, 1)  # one tier harder than Flirt
        success = seduce.consequence_pool.entries.get(
            consequence__outcome_tier__name="Success"
        ).consequence
        rel_names = set(
            ConsequenceEffect.objects.filter(
                consequence=success, effect_type=EffectType.SET_RELATIONSHIP_CONDITION
            ).values_list("relationship_condition__name", flat=True)
        )
        self.assertEqual(rel_names, {ATTRACTED_CONDITION_NAME, VERY_ATTRACTED_CONDITION_NAME})
        # Seduce ALSO applies the Smitten condition (Flirt does not).
        self.assertTrue(
            ConsequenceEffect.objects.filter(
                consequence=success, effect_type=EffectType.APPLY_CONDITION
            ).exists()
        )

    def test_idempotent(self) -> None:
        seed_social_action_content()
        seed_social_action_content()
        from actions.models import ActionTemplate

        self.assertEqual(ActionTemplate.objects.filter(name="Flirt").count(), 1)
        flirt = ActionTemplate.objects.get(name="Flirt")
        success = flirt.consequence_pool.entries.get(
            consequence__outcome_tier__name="Success"
        ).consequence
        # No duplicate effects on re-seed.
        self.assertEqual(
            ConsequenceEffect.objects.filter(
                consequence=success, effect_type=EffectType.SET_RELATIONSHIP_CONDITION
            ).count(),
            2,
        )
        # #2540 slice 3: the ask flavors converge too — no duplicate templates/pools.
        for name in ("Con a Boon", "Charm a Boon", "Menace a Boon"):
            self.assertEqual(ActionTemplate.objects.filter(name=name).count(), 1, name)


@override_settings(SEED_SAMPLE_CONTENT=True)
class BoonAskFlavorSeedTests(TestCase):
    """#2540 slice 3 — the three ask-flavor sibling templates each roll their own check."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()
        seed_social_action_content()

    def test_each_flavor_rolls_its_own_check_type(self) -> None:
        from actions.models import ActionTemplate

        expected = {
            "Con a Boon": "Con",
            "Charm a Boon": "Seduction",
            "Menace a Boon": "Intimidation",
        }
        for name, check_type_name in expected.items():
            template = ActionTemplate.objects.get(name=name)
            self.assertEqual(template.check_type.name, check_type_name, name)

    def test_menace_carries_the_intimidation_difficulty_bump(self) -> None:
        from actions.models import ActionTemplate

        menace = ActionTemplate.objects.get(name="Menace a Boon")
        self.assertEqual(menace.difficulty_tier_modifier, 1)
        con = ActionTemplate.objects.get(name="Con a Boon")
        charm = ActionTemplate.objects.get(name="Charm a Boon")
        self.assertEqual(con.difficulty_tier_modifier, 0)
        self.assertEqual(charm.difficulty_tier_modifier, 0)

    def test_flavors_reuse_the_boon_outcome_pool_labels(self) -> None:
        from actions.models import ActionTemplate

        boon_labels = {
            e.consequence.label
            for e in ActionTemplate.objects.get(name="Boon").consequence_pool.entries.all()
        }
        for name in ("Con a Boon", "Charm a Boon", "Menace a Boon"):
            template = ActionTemplate.objects.get(name=name)
            labels = {e.consequence.label for e in template.consequence_pool.entries.all()}
            self.assertEqual(labels, boon_labels, name)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SocialActionTemplateKeyTests(TestCase):
    """A seeded template is found again by its key, never by the name a player reads (#5381)."""

    def setUp(self) -> None:
        # setUp, not setUpTestData: the template rows are idmapper-shared and each test
        # renames or re-seeds them.
        seed_check_resolution_tables()
        seed_social_check_content()
        seed_social_relationship_content()

    def test_a_new_database_gets_calm_under_the_restore_sense_key(self) -> None:
        from actions.models import ActionTemplate

        seed_social_action_content()
        calm = ActionTemplate.objects.get(key="restore_sense")
        self.assertEqual(calm.name, "Calm")
        self.assertFalse(ActionTemplate.objects.filter(name="Restore to Sense").exists())
        self.assertEqual(ActionTemplate.objects.get(name="Intimidate").key, "intimidate")

    def test_a_row_under_the_old_name_keeps_its_name_and_its_pool(self) -> None:
        """A production-shaped row: keyed by the data migration, still named as authored."""
        from actions.models import ActionTemplate, ConsequencePool

        seed_social_action_content()
        row = ActionTemplate.objects.get(key="restore_sense")
        old_pool = ConsequencePool.objects.create(name="Social: Restore to Sense")
        row.name = "Restore to Sense"
        row.consequence_pool = old_pool
        row.save(update_fields=["name", "consequence_pool"])

        seed_social_action_content()

        row.refresh_from_db()
        self.assertEqual(row.name, "Restore to Sense")
        self.assertEqual(row.consequence_pool_id, old_pool.pk)
        self.assertEqual(ActionTemplate.objects.filter(key="restore_sense").count(), 1)
        self.assertFalse(ActionTemplate.objects.filter(name="Calm").exists())
        # The old pool was filled; the seed made no second pool wired to the row.
        self.assertTrue(old_pool.entries.exists())

    def test_a_row_made_before_the_key_existed_is_given_it(self) -> None:
        from actions.models import ActionTemplate

        seed_social_action_content()
        flirt = ActionTemplate.objects.get(key="flirt")
        flirt.key = None
        flirt.save(update_fields=["key"])

        seed_social_action_content()

        flirt.refresh_from_db()
        self.assertEqual(flirt.key, "flirt")
        self.assertEqual(ActionTemplate.objects.filter(name="Flirt").count(), 1)

    def test_a_new_row_gets_its_starting_phrase_and_an_area_action_gets_none(self) -> None:
        """PLACEHOLDER wording, the owner's to replace: each phrase places the target."""
        from actions.models import ActionTemplate

        seed_social_action_content()
        phrases = dict(
            ActionTemplate.objects.filter(key__isnull=False).values_list("key", "attempt_phrase")
        )
        self.assertEqual(phrases["intimidate"], "intimidate {target}")
        self.assertEqual(phrases["flirt"], "flirt with {target}")
        self.assertEqual(phrases["feed"], "feed on {target}")
        self.assertEqual(phrases["boon"], "ask a boon of {target}")
        self.assertEqual(phrases["restore_sense"], "calm {target} down")
        # Perform is an area action: no target, no wait, so the line never applies.
        self.assertEqual(phrases["perform"], "")
        for key, phrase in phrases.items():
            if phrase:
                self.assertIn("{target}", phrase, key)
                ActionTemplate.objects.get(key=key).full_clean()

    def test_an_existing_rows_phrase_is_staffs_and_is_never_written(self) -> None:
        """A production row gets its phrase from the admin, never from a later seed."""
        from actions.models import ActionTemplate

        seed_social_action_content()
        blank = ActionTemplate.objects.get(key="seduce")
        blank.attempt_phrase = ""
        blank.save(update_fields=["attempt_phrase"])
        authored = ActionTemplate.objects.get(key="flirt")
        authored.attempt_phrase = "make eyes at {target}"
        authored.save(update_fields=["attempt_phrase"])

        seed_social_action_content()

        blank.refresh_from_db()
        authored.refresh_from_db()
        self.assertEqual(blank.attempt_phrase, "")
        self.assertEqual(authored.attempt_phrase, "make eyes at {target}")
