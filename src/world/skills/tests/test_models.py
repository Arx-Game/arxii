from django.test import TestCase

from world.traits.models import Trait, TraitCategory, TraitType


class SkillModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.trait = Trait.objects.create(
            name="Melee Combat",
            trait_type=TraitType.SKILL,
            category=TraitCategory.COMBAT,
            description="Close-quarters fighting ability",
        )

    def test_a_skill_is_a_skill_type_trait(self):
        """Skill is a proxy of Trait (#5008): saving one makes a SKILL trait."""
        from world.skills.models import Skill

        skill = Skill.objects.create(name="Swordplay", category=TraitCategory.COMBAT)
        assert Trait.objects.get(pk=skill.pk).trait_type == TraitType.SKILL
        assert str(skill) == "Swordplay"

    def test_skill_objects_sees_only_skills(self):
        """A cached stat never comes back through Skill, by pk or natural key."""
        from world.skills.models import Skill

        stat = Trait.objects.create(
            name="strength_test", trait_type=TraitType.STAT, category=TraitCategory.PHYSICAL
        )
        assert Skill.objects.get(pk=self.trait.pk).pk == self.trait.pk
        assert not Skill.objects.filter(pk=stat.pk).exists()
        with self.assertRaises(Skill.DoesNotExist):
            Skill.objects.get(pk=stat.pk)
        with self.assertRaises(Skill.DoesNotExist):
            Skill.objects.get_by_natural_key("strength_test")
        assert Trait.get_by_name("strength_test") == stat


class SkillPointBudgetModelTests(TestCase):
    def test_budget_defaults(self):
        """SkillPointBudget should have sensible defaults."""
        from world.skills.models import SkillPointBudget

        budget = SkillPointBudget.objects.create()
        assert budget.path_points == 50
        assert budget.free_points == 60
        assert budget.points_per_tier == 10
        assert budget.specialization_unlock_threshold == 30
        assert budget.max_skill_value == 30
        assert budget.max_specialization_value == 30


class PathSkillSuggestionModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from world.classes.models import Path, PathStage

        cls.trait = Trait.objects.create(
            name="Defense",
            trait_type=TraitType.SKILL,
            category=TraitCategory.COMBAT,
        )
        cls.character_path = Path.objects.create(
            name="Fighter Path",
            description="A martial warrior path",
            stage=PathStage.PROSPECT,
            minimum_level=1,
        )

    def setUp(self):
        from world.skills.models import Skill

        self.skill = Skill.objects.get(pk=self.trait.pk)

    def test_path_skill_suggestion_unique(self):
        """Path can only have one suggestion per skill."""
        from django.db import IntegrityError

        from world.skills.models import PathSkillSuggestion

        PathSkillSuggestion.objects.create(
            character_path=self.character_path,
            skill=self.skill,
            suggested_value=10,
        )
        with self.assertRaises(IntegrityError):
            PathSkillSuggestion.objects.create(
                character_path=self.character_path,
                skill=self.skill,
                suggested_value=20,
            )
