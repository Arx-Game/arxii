"""Journeys for the page that replaces the placeholder fighting styles (#5961).

A superuser opens the page. It lists the styles that are not the game's starting ones, with
who uses each. She presses once: the starting styles are made, the characters and drafts of
each ticked style move to the style she picked, and the ticked styles go.

Expected values come from the owner's rulings on the issue: eleven styles, every Tradition
teaches each one, no weapon kind in light armor is left without a mitigation style, small
weapons and bare hands never pair with heavy armor, and a style a person wrote stays unless
she ticks it.
"""

from django.contrib.admin.models import DELETION, LogEntry
from django.test import TestCase
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.models import CharacterDraft
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.covenants.constants import DefenseStyle
from world.covenants.factories import CombatStyleFactory, CombatStyleGearFactory
from world.covenants.models import CombatStyle
from world.items.constants import GearArchetype
from world.magic.factories import TraditionFactory
from world.magic.services.tradition_teaching import styles_taught_by
from world.skills.factories import MagicSkillFactory
from world.skills.models import Skill
from world.traits.factories import StatTraitFactory
from world.traits.models import CharacterTraitValue

PAGE = "admin_fighting_styles"
OLD = "PLACEHOLDER Evasion Style 2"
WRITTEN = "The Deadly Dance"
NEW = "PLACEHOLDER small or thrown weapons, evasion"
RATING = 30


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
        cls.draft_pk = CharacterDraftFactory(
            selected_combat_style=old, draft_data={"magic_skills": {str(old.skill_id): 15}}
        ).pk

    def setUp(self) -> None:
        self.client.force_login(self.warden)

    def listed(self) -> dict:
        page = self.client.get(reverse(PAGE))
        self.assertEqual(page.status_code, 200)
        return {old.style.name: old for old in page.context["old_styles"]}

    def press(self, *ticked: int, to: str = NEW):
        data = {"remove": [str(pk) for pk in ticked], **{f"move_{pk}": to for pk in ticked}}
        page = self.client.post(reverse(PAGE), data, follow=True)
        self.assertEqual(page.status_code, 200)
        return [str(message) for message in page.context["messages"]]

    def test_the_page_lists_the_old_styles_and_writes_nothing(self) -> None:
        listed = self.listed()

        self.assertEqual(set(listed), {OLD, WRITTEN})
        self.assertEqual((listed[OLD].characters, listed[OLD].drafts), (1, 1))
        self.assertTrue(listed[OLD].unwritten)
        self.assertFalse(listed[WRITTEN].unwritten)
        self.assertEqual(listed[OLD].suggested, NEW)
        self.assertEqual(CombatStyle.objects.count(), 2)

    def test_one_press_makes_the_eleven_styles_for_every_tradition(self) -> None:
        self.press()

        made = CombatStyle.objects.exclude(name__in=[OLD, WRITTEN])
        self.assertEqual(made.count(), 11)
        self.assertTrue(all(style.name.startswith("PLACEHOLDER ") for style in made))
        taught = {style.pk for style in styles_taught_by(self.tradition)}
        self.assertTrue({style.pk for style in made} <= taught)
        # A new character's Tradition teaches them too, whichever it is.
        late = {style.pk for style in styles_taught_by(TraditionFactory())}
        self.assertEqual(late, {style.pk for style in made})

    def test_heavy_armor_never_pairs_with_bare_hands_bows_small_weapons_or_magic(self) -> None:
        self.press()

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
        self.press()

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
        said = self.press(self.old_pk)

        self.assertIn("removed 1 old style. Moved 1 character and 1 draft", said[0])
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
        self.press(self.old_pk)

        self.assertEqual(set(self.listed()), {WRITTEN})

    def test_a_second_press_makes_nothing_and_a_renamed_style_is_not_an_old_one(self) -> None:
        self.press(self.old_pk)
        style = CombatStyle.objects.get(name=NEW)
        style.name = "Written by staff"
        style.save()

        said = self.press()

        self.assertIn("Created 0 rows and removed 0 old styles.", said[0])
        self.assertEqual(set(self.listed()), {WRITTEN})

    def test_a_style_whose_new_one_was_deleted_stays_and_the_page_says_so(self) -> None:
        self.press()
        CombatStyle.objects.get(name=NEW).delete()

        said = self.press(self.old_pk)

        self.assertIn(OLD, self.listed())
        self.assertIn(f"Left as it was: {OLD}", " ".join(said))
        self.assertIn(NEW, " ".join(said))

    def test_only_a_superuser_may_open_or_press_it(self) -> None:
        self.client.force_login(AccountFactory(is_staff=True))

        self.assertNotEqual(self.client.get(reverse(PAGE)).status_code, 200)
        self.client.post(reverse(PAGE), {"remove": [str(self.old_pk)]})

        self.assertEqual(CombatStyle.objects.count(), 2)
