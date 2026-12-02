from decimal import Decimal

from django.test import TestCase, override_settings

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.models import CheckTypeAspect, CheckTypeTrait
from world.classes.factories import PathFactory
from world.magic.factories import (
    RitualCheckConfigFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    teach_ritual,
)
from world.magic.seeds_cast import MAGIC_CHECK_TYPE_NAME, get_magic_check_type
from world.magic.seeds_checks import (
    MAGIC_CHECK_CATEGORY_NAME,
    character_magic_check_type_name,
    ensure_character_magic_check_type,
)
from world.magic.services.anima import (
    get_character_anima_ritual,
    provision_player_anima_ritual,
)
from world.magic.services.magic_skills import (
    cast_check_type,
    cast_skill_term,
    cast_term_stat,
    resolve_cast_check,
)
from world.magic.services.resonance_checks import act_stat
from world.progression.factories import CharacterPathHistoryFactory
from world.roster.factories import RosterTenureFactory
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.factories import StatTraitFactory, TraitFactory
from world.traits.models import TraitType


@override_settings(SEED_SAMPLE_CONTENT=True)  # Arcana Aspect gates on #2698
class CharacterMagicCheckTypeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.other = CharacterSheetFactory()
        cls.willpower = TraitFactory(name="willpower", trait_type=TraitType.STAT)
        cls.skill = SkillFactory(name="ritualism")

    def test_synthesizes_per_character_check_weighted_on_stat_and_skill(self):
        ct = ensure_character_magic_check_type(self.sheet, stat=self.willpower, skill=self.skill)
        self.assertEqual(ct.category.name, MAGIC_CHECK_CATEGORY_NAME)
        trait_names = {t.trait.name for t in ct.traits.all()}
        self.assertEqual(trait_names, {"willpower", "ritualism"})
        self.assertTrue(ct.aspects.filter(aspect__name="Arcana").exists())

    def test_distinct_rows_per_character_and_idempotent(self):
        a1 = ensure_character_magic_check_type(self.sheet, stat=self.willpower, skill=self.skill)
        a2 = ensure_character_magic_check_type(self.sheet, stat=self.willpower, skill=self.skill)
        b = ensure_character_magic_check_type(self.other, stat=self.willpower, skill=self.skill)
        self.assertEqual(a1.pk, a2.pk)
        self.assertNotEqual(a1.pk, b.pk)

    def test_per_character_check_type_records_its_owner(self) -> None:
        """#2724: the owner FK is what keeps per-character rows out of the export."""
        check_type = ensure_character_magic_check_type(
            self.sheet, stat=self.willpower, skill=self.skill
        )
        self.assertEqual(check_type.owner_sheet, self.sheet)

    def test_authored_check_types_have_no_owner(self) -> None:
        from world.checks.models import CheckCategory, CheckType

        category, _ = CheckCategory.objects.get_or_create(name="Mental")
        authored = CheckType.objects.create(name="Willpower", category=category)
        self.assertIsNone(authored.owner_sheet)

    def test_pre_existing_null_owner_row_is_repaired(self) -> None:
        """#2724: rows created before this migration have owner_sheet=NULL and must
        be repaired on the next `ensure_character_magic_check_type` call, or they
        keep leaking into the content export forever (get_or_create's `defaults`
        only apply at creation time)."""
        from world.checks.models import CheckCategory, CheckType

        category, _ = CheckCategory.objects.get_or_create(
            name=MAGIC_CHECK_CATEGORY_NAME,
            defaults={"description": "Checks of magical practice, lore, and endurance."},
        )
        name = character_magic_check_type_name(self.sheet)
        pre_existing = CheckType.objects.create(name=name, category=category, owner_sheet=None)
        self.assertIsNone(pre_existing.owner_sheet)

        check_type = ensure_character_magic_check_type(
            self.sheet, stat=self.willpower, skill=self.skill
        )

        self.assertEqual(check_type.pk, pre_existing.pk)
        pre_existing.refresh_from_db()
        self.assertEqual(pre_existing.owner_sheet, self.sheet)


@override_settings(SEED_SAMPLE_CONTENT=True)  # Arcana Aspect gates on #2698
class ProvisionUsesPerCharacterCheckTests(TestCase):
    """A provisioned anima ritual's check_config points to the per-character CheckType."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.tenure = RosterTenureFactory(player_data=cls.account.player_data, end_date=None)
        cls.sheet = cls.tenure.roster_entry.character_sheet
        cls.stat = StatTraitFactory(name="willpower")
        cls.skill = SkillFactory(name="PCProvisionMelee")

    def test_provisioned_ritual_uses_per_character_check_type(self):
        """provision_player_anima_ritual wires check_type to the per-character CheckType."""
        ritual = provision_player_anima_ritual(
            self.account,
            self.sheet,
            self.tenure.roster_entry,
            ritual_name="ProvCheck Ritual",
            stat=self.stat,
            skill=self.skill,
        )

        config = ritual.check_config
        self.assertIsNotNone(config.check_type)
        self.assertEqual(config.check_type.name, character_magic_check_type_name(self.sheet))


class MagicCheckTypeTests(TestCase):
    """The shared check type a caster with a Path rolls (#5394)."""

    def test_shared_check_type_weighs_no_trait_and_no_aspect(self):
        check_type = get_magic_check_type()

        self.assertEqual(check_type.name, MAGIC_CHECK_TYPE_NAME)
        self.assertEqual(check_type.category.name, MAGIC_CHECK_CATEGORY_NAME)
        self.assertIsNone(check_type.owner_sheet)
        self.assertFalse(CheckTypeTrait.objects.filter(check_type=check_type).exists())
        self.assertFalse(CheckTypeAspect.objects.filter(check_type=check_type).exists())

    def test_every_read_returns_the_one_row(self):
        first = get_magic_check_type()
        second = get_magic_check_type()

        self.assertEqual(first.pk, second.pk)


class ResolveCastCheckTests(TestCase):
    """A caster with a Path rolls the shared check; one with none, the template's (#5394)."""

    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.template = ActionTemplateFactory()
        cls.technique = TechniqueFactory(action_template=cls.template)

    def test_caster_with_no_path_falls_back_to_template_check(self):
        cast_check = resolve_cast_check(self.sheet.character, self.technique)
        self.assertEqual(cast_check.check_type, self.template.check_type)

    def test_no_template_and_no_path_returns_none(self):
        templateless = TechniqueFactory(action_template=None)
        self.assertIsNone(resolve_cast_check(self.sheet.character, templateless))

    def test_anima_ritual_check_does_not_set_the_magic_check(self):
        """The ritual's own check type feeds no magic check: the fallback still rolls."""
        config = RitualCheckConfigFactory()
        teach_ritual(config.ritual, self.sheet)
        self.assertEqual(get_character_anima_ritual(self.sheet.character), config.ritual)

        cast_check = resolve_cast_check(self.sheet.character, self.technique)

        self.assertEqual(cast_check.check_type, self.template.check_type)
        self.assertNotEqual(cast_check.check_type, config.check_type)

    def test_caster_with_a_path_rolls_the_magic_check_with_its_stat_and_skill(self):
        stamina = StatTraitFactory(name="stamina")
        manifestation = MagicSkillFactory(name="Manifestation")
        style = TechniqueStyleFactory(name="ResolveCC Style", skill=manifestation)
        path = PathFactory(name="ResolveCC Path of Steel", style=style, stats=[stamina])
        caster = CharacterSheetFactory()
        CharacterPathHistoryFactory(character=caster, path=path)

        cast_check = resolve_cast_check(caster.character, self.technique)

        self.assertEqual(cast_check.check_type, get_magic_check_type())
        self.assertNotEqual(cast_check.check_type, self.template.check_type)
        # The skill term is first, then the Path's stats, each in full.
        self.assertEqual(
            [(term.trait.pk, term.weight) for term in cast_check.extra_traits],
            [(manifestation.pk, Decimal("1.00")), (stamina.pk, Decimal("1.00"))],
        )
        self.assertEqual(cast_skill_term(cast_check).trait.pk, manifestation.pk)
        # The act's own stat is the Path's, though the check type holds no stat row.
        self.assertEqual(act_stat(cast_check.check_type, cast_check.extra_traits), stamina)
        self.assertEqual(cast_term_stat(cast_check), stamina)

    def test_path_with_no_stat_and_no_skill_rolls_the_magic_check_alone(self):
        path = PathFactory(name="ResolveCC Bare Path")
        caster = CharacterSheetFactory()
        CharacterPathHistoryFactory(character=caster, path=path)
        templateless = TechniqueFactory(action_template=None)

        cast_check = resolve_cast_check(caster.character, templateless)

        self.assertEqual(cast_check.check_type, get_magic_check_type())
        self.assertEqual(cast_check.extra_traits, ())
        self.assertIsNone(cast_skill_term(cast_check))
        self.assertIsNone(cast_term_stat(cast_check))
        self.assertEqual(cast_check_type(path, templateless), get_magic_check_type())
