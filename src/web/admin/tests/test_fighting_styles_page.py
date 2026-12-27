"""Journeys for the game's starting fighting styles and the page that removes the old ones (#5961).

A superuser ticks Fighting styles on the default rows page, which makes the starting styles
with the vows each one works with (#5967). Then she opens the other page. It lists every
other style, with who uses each. She presses once: the characters and drafts of each ticked
style move to the style she picked, and the ticked styles go.

Expected values come from the owner's rulings on the issue: eleven styles, every Tradition
teaches each one, no weapon kind in light armor is left without a mitigation style, small
weapons and bare hands never pair with heavy armor, and a style a person wrote stays unless
she ticks it.
"""

from unittest.mock import patch

from django.contrib.admin.models import DELETION, LogEntry
from django.test import TestCase
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import ApplicationStatus
from world.character_creation.factories import CharacterDraftFactory, DraftApplicationFactory
from world.character_creation.models import CharacterDraft
from world.character_creation.sheet_preview import _combat_style, _Plan
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.serializers import _build_combat_style
from world.covenants.constants import DefenseStyle
from world.covenants.factories import (
    CombatStyleFactory,
    CombatStyleGearFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CombatStyle
from world.items.constants import GearArchetype
from world.items.crafting.models import AccentArchetypeAllowance
from world.magic.factories import CharacterTraditionFactory, TraditionFactory
from world.magic.services.tradition_teaching import styles_taught_by
from world.mechanics.factories import ModifierTargetFactory
from world.skills.factories import MagicSkillFactory, TrainingAllocationFactory
from world.skills.models import Skill, TrainingAllocation
from world.traits.factories import StatTraitFactory
from world.traits.models import CharacterTraitValue

PAGE = "admin_fighting_styles"
ROWS_PAGE = "admin_default_rows"
OLD = "PLACEHOLDER Evasion Style 2"
WRITTEN = "The Deadly Dance"
NEW = "PLACEHOLDER small or thrown weapons, evasion"
RATING = 30
#: The vows the list suggests styles for, by the first word of their slug.
SLUGS = (
    "warden",
    "front-line",
    "ambuscade",
    "fulmination",
    "lifeward",
    "cynosure",
    "sage",
    "pathfinder",
)


class ReplacingThePlaceholderStyles(TestCase):
    """One placeholder style in use, one a person wrote, and the page that replaces them."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.warden = AccountFactory(is_staff=True, is_superuser=True)
        for stat in ("strength", "agility"):
            StatTraitFactory(name=stat)
        cls.tradition = TraditionFactory(name="The Vigil")
        old = CombatStyleFactory(
            name=OLD, defense_style=DefenseStyle.EVASION, skill=MagicSkillFactory(name=OLD)
        )
        CombatStyleGearFactory(style=old, gear_archetype=GearArchetype.THROWN)
        CombatStyleFactory(name=WRITTEN, skill=MagicSkillFactory(name=WRITTEN))
        cls.old_pk, cls.old_skill_pk = old.pk, old.skill_id
        sheet = CharacterSheetFactory(combat_style=old)
        CharacterTraitValue.objects.create(character=sheet, trait=old.skill, value=RATING)
        cls.sheet_pk = sheet.pk
        for vow in SLUGS:
            CovenantRoleFactory(name=vow, slug=f"{vow}-vow")
        cls.other_vow_pk = CovenantRoleFactory(name="A vow of her own").pk
        cls.draft_pk = CharacterDraftFactory(
            selected_combat_style=old, draft_data={"magic_skills": {str(old.skill_id): 15}}
        ).pk

    def setUp(self) -> None:
        self.client.force_login(self.warden)

    def listed(self) -> dict:
        page = self.client.get(reverse(PAGE))
        self.assertEqual(page.status_code, 200)
        return {old.style.name: old for old in page.context["old_styles"]}

    def make(self) -> None:
        """Make the starting styles from the default rows page."""
        self.client.post(
            reverse(ROWS_PAGE), {"group": ["Fighting styles", "Small weapon crafting"]}, follow=True
        )

    def press(self, *ticked: int):
        """Remove the ticked styles, moving their characters to the small weapon style."""
        new = CombatStyle.objects.filter(name=NEW).values_list("pk", flat=True).first() or 0
        data = {
            "remove": [str(pk) for pk in ticked],
            **{f"move_{pk}": str(new) for pk in ticked},
        }
        page = self.client.post(reverse(PAGE), data, follow=True)
        self.assertEqual(page.status_code, 200)
        return [str(message) for message in page.context["messages"]]

    def test_the_page_lists_the_old_styles_and_writes_nothing(self) -> None:
        page = self.client.get(reverse(PAGE))
        self.assertContains(page, "Make the new styles first")
        self.assertNotContains(page, "Remove the ticked styles")
        self.assertEqual(CombatStyle.objects.count(), 2)
        self.make()

        listed = self.listed()

        self.assertEqual(set(listed), {OLD, WRITTEN})
        self.assertEqual((listed[OLD].characters, listed[OLD].drafts), (1, 1))
        self.assertTrue(listed[OLD].unwritten)
        self.assertFalse(listed[WRITTEN].unwritten)
        self.assertEqual(CombatStyle.objects.get(pk=listed[OLD].suggested).name, NEW)
        self.assertEqual(CombatStyle.objects.count(), 13)

    def vows_of(self, name: str) -> set[str]:
        style = CombatStyle.objects.get(name=f"PLACEHOLDER {name}")
        self.assertFalse(style.works_with_all_vows)
        return set(style.compatible_roles.values_list("name", flat=True))

    def test_each_style_starts_with_its_suggested_vows_and_every_vow_with_no_suggestion(
        self,
    ) -> None:
        self.make()

        own = {"A vow of her own"}
        everyone = {*SLUGS, *own}
        armored = {"warden", "front-line", "lifeward", *own}
        for name, vows in (
            ("small or thrown weapons, evasion", everyone - {"warden"}),
            ("larger one-handed weapon, evasion", everyone - {"fulmination"}),
            ("larger one-handed weapon, mitigation", armored),
            ("weapon and shield, mitigation", armored),
            ("big two-handed weapon, mitigation", armored),
            ("lance, mitigation", armored),
            ("unarmed or claws, evasion", everyone - {"fulmination"}),
            ("light or no armor, mitigation", everyone - {"fulmination"}),
            ("bow or crossbow, evasion", everyone - {"warden", "front-line"}),
            ("fights with magic, barrier", everyone - {"front-line", "ambuscade", "pathfinder"}),
            ("fights with magic, evasion", everyone - {"front-line"}),
        ):
            with self.subTest(name):
                self.assertEqual(self.vows_of(name), vows)

    def test_a_vow_staff_untick_stays_unticked_and_a_later_vow_is_added(self) -> None:
        self.make()
        style = CombatStyle.objects.get(name=NEW)
        style.compatible_roles.remove(self.other_vow_pk)
        style.drop_cached_vows()
        CovenantRoleFactory(name="A later vow")

        self.make()

        vows = set(style.compatible_roles.values_list("name", flat=True))
        self.assertNotIn("A vow of her own", vows)
        self.assertIn("A later vow", vows)
        self.assertEqual(
            style.cached_vow_ids, set(style.compatible_roles.values_list("pk", flat=True))
        )

    def test_the_default_rows_make_the_eleven_styles_for_every_tradition(self) -> None:
        self.make()

        made = CombatStyle.objects.exclude(name__in=[OLD, WRITTEN])
        self.assertEqual(made.count(), 11)
        self.assertTrue(all(style.name.startswith("PLACEHOLDER ") for style in made))
        taught = {style.pk for style in styles_taught_by(self.tradition)}
        self.assertTrue({style.pk for style in made} <= taught)
        # A new character's Tradition teaches them too, whichever it is.
        late = {style.pk for style in styles_taught_by(TraditionFactory())}
        self.assertEqual(late, {style.pk for style in made})

    def test_heavy_armor_never_pairs_with_bare_hands_bows_small_weapons_or_magic(self) -> None:
        self.make()

        heavy = CombatStyle.objects.filter(gear__gear_archetype=GearArchetype.HEAVY_ARMOR)
        kinds = {row.gear_archetype for style in heavy for row in style.gear.all()}
        self.assertEqual(
            kinds,
            {
                GearArchetype.MELEE_ONE_HAND,
                GearArchetype.MELEE_TWO_HAND,
                GearArchetype.LANCE,
                GearArchetype.SHIELD,
                GearArchetype.MEDIUM_ARMOR,
                GearArchetype.HEAVY_ARMOR,
            },
        )

    def test_mitigation_without_armor_covers_every_melee_kind(self) -> None:
        self.make()

        [style] = CombatStyle.objects.filter(
            defense_style=DefenseStyle.GEAR_SOAK, gear__gear_archetype=GearArchetype.LIGHT_ARMOR
        )
        kinds = {row.gear_archetype for row in style.gear.all()}
        self.assertTrue(
            {
                GearArchetype.UNARMED,
                GearArchetype.MELEE_SMALL,
                GearArchetype.MELEE_ONE_HAND,
                GearArchetype.MELEE_TWO_HAND,
                GearArchetype.LANCE,
                GearArchetype.SHIELD,
            }
            <= kinds
        )
        self.assertNotIn(GearArchetype.RANGED, kinds)

    def test_a_ticked_style_goes_and_its_character_and_draft_move(self) -> None:
        self.make()

        said = self.press(self.old_pk)

        self.assertIn("Removed 1 old style. Moved 1 character and 1 draft", said[0])
        self.assertFalse(CombatStyle.objects.filter(pk=self.old_pk).exists())
        self.assertFalse(Skill.objects.filter(pk=self.old_skill_pk).exists())
        new = CombatStyle.objects.get(name=NEW)
        sheet = CharacterSheet.objects.get(pk=self.sheet_pk)
        self.assertEqual(sheet.combat_style, new)
        self.assertEqual(
            CharacterTraitValue.objects.get(character=sheet, trait=new.skill).value, RATING
        )
        draft = CharacterDraft.objects.get(pk=self.draft_pk)
        self.assertEqual(draft.selected_combat_style, new)
        self.assertEqual(draft.draft_data["magic_skills"], {str(new.skill_id): 15})
        self.assertTrue(
            LogEntry.objects.filter(action_flag=DELETION, object_id=str(self.old_pk)).exists()
        )

    def test_a_style_left_unticked_stays(self) -> None:
        self.make()

        self.press(self.old_pk)

        self.assertEqual(set(self.listed()), {WRITTEN})

    def test_a_second_press_makes_nothing_and_a_renamed_style_is_not_an_old_one(self) -> None:
        self.make()
        self.press(self.old_pk)
        style = CombatStyle.objects.get(name=NEW)
        style.name = "Written by staff"
        style.save()

        self.make()

        self.assertEqual(CombatStyle.objects.count(), 12)
        self.assertContains(self.client.get(reverse(PAGE)), ">Written by staff</option>")
        self.assertEqual(set(self.listed()), {WRITTEN})

    def test_a_style_whose_new_one_was_deleted_stays_and_the_page_says_so(self) -> None:
        self.make()
        CombatStyle.objects.get(name=NEW).delete()

        said = self.press(self.old_pk)

        self.assertIn(OLD, self.listed())
        self.assertIn(f"Left as it was: {OLD}", " ".join(said))
        self.assertIn("no longer exists", " ".join(said))

    def test_a_waiting_application_with_no_style_is_named_before_and_after(self) -> None:
        # Every Tradition teaches a style after the press, so she has to choose one now.
        draft = CharacterDraftFactory(
            selected_tradition_id=self.tradition.pk, draft_data={"first_name": "Ysmay"}
        )
        DraftApplicationFactory(draft=draft)
        answered = CharacterDraftFactory(
            selected_tradition_id=self.tradition.pk, draft_data={"first_name": "Hobb"}
        )
        DraftApplicationFactory(draft=answered, status=ApplicationStatus.DENIED)

        page = self.client.get(reverse(PAGE))
        said = " ".join(self.press())

        self.assertContains(page, "Ysmay")
        self.assertNotContains(page, "Hobb")
        self.assertIn("Ysmay", said)
        self.assertNotIn("Hobb", said)

    def test_two_old_skills_in_training_become_one_plan(self) -> None:
        self.make()
        old, new = (CombatStyle.objects.get(name=name) for name in (OLD, NEW))
        for skill in (old.skill, new.skill):
            TrainingAllocationFactory(character_id=self.sheet_pk, skill=skill)

        self.press(self.old_pk)

        plans = TrainingAllocation.objects.filter(character_id=self.sheet_pk)
        self.assertEqual([plan.skill_id for plan in plans], [new.skill_id])
        self.assertFalse(Skill.objects.filter(pk=self.old_skill_pk).exists())

    def test_a_style_whose_new_one_has_no_skill_stays_and_the_page_says_so(self) -> None:
        self.make()
        bare = CombatStyle.objects.get(name=NEW)
        bare.skill = None
        bare.save(update_fields=["skill"])

        said = " ".join(self.press(self.old_pk))

        self.assertIn(f"Left as it was: {OLD}", said)
        self.assertIn("has no skill", said)
        draft = CharacterDraft.objects.get(pk=self.draft_pk)
        self.assertEqual(draft.draft_data["magic_skills"], {str(self.old_skill_pk): 15})

    def test_a_press_that_fails_leaves_the_ratings_a_character_reads(self) -> None:
        self.make()
        traits = CharacterSheet.objects.get(pk=self.sheet_pk).character.traits
        self.assertEqual((traits.get_trait_value(OLD), traits.get_trait_value(NEW)), (RATING, 0))

        with (
            patch("world.seeds.fighting_styles._Replacing._drop_skill", side_effect=ValueError),
            self.assertRaises(ValueError),
        ):
            self.press(self.old_pk)

        self.assertEqual((traits.get_trait_value(OLD), traits.get_trait_value(NEW)), (RATING, 0))

    def test_small_weapons_take_an_accent_only_where_one_handed_weapons_do(self) -> None:
        # An accent with no list goes on anything, so a first row would narrow it.
        listed, free = (ModifierTargetFactory(name=name) for name in ("menace", "majesty"))
        AccentArchetypeAllowance.objects.create(
            target=listed, gear_archetype=GearArchetype.MELEE_ONE_HAND
        )

        self.make()

        small = GearArchetype.MELEE_SMALL
        self.assertTrue(
            AccentArchetypeAllowance.objects.filter(target=listed, gear_archetype=small).exists()
        )
        self.assertFalse(AccentArchetypeAllowance.objects.filter(target=free).exists())

    def every_vow(self) -> None:
        """Move her to the new style, and tick it as working with every vow."""
        self.make()
        self.press(self.old_pk)
        style = CombatStyle.objects.get(name=NEW)
        style.works_with_all_vows = True
        style.save(update_fields=["works_with_all_vows"])

    def test_the_sheet_says_a_style_ticked_for_every_vow_works_with_every_vow(self) -> None:
        self.every_vow()
        # A list left from before the box was ticked is not read while it is.
        CombatStyle.objects.get(name=NEW).taught_by.add(self.tradition)
        sheet = CharacterSheet.objects.get(pk=self.sheet_pk)
        own = TraditionFactory(name="Her own Tradition")
        CharacterTraditionFactory(character=sheet, tradition=own)

        shown = _build_combat_style(sheet)

        self.assertEqual((shown["vows"], shown["tradition_name"]), (["Every vow"], own.name))

    def test_the_waiting_sheet_says_the_same(self) -> None:
        self.every_vow()
        CombatStyle.objects.get(name=NEW).taught_by.add(self.tradition)
        own = TraditionFactory(name="Her own Tradition")
        draft = CharacterDraft.objects.get(pk=self.draft_pk)
        draft.selected_tradition = own
        draft.save(update_fields=["selected_tradition"])

        shown = _combat_style(_Plan(draft, "", None, None, [], "", "", [], None, None))

        self.assertEqual((shown["vows"], shown["tradition_name"]), (["Every vow"], own.name))

    def test_only_a_superuser_may_open_or_press_it(self) -> None:
        self.client.force_login(AccountFactory(is_staff=True))

        self.assertNotEqual(self.client.get(reverse(PAGE)).status_code, 200)
        self.client.post(reverse(PAGE), {"remove": [str(self.old_pk)]})

        self.assertEqual(CombatStyle.objects.count(), 2)
