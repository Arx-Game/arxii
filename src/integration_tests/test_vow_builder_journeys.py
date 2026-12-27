"""Journeys for the vow page: one vow, its specialties, its perks and their limits (#4880).

Fulmination is a Battle vow that rides Barrier and Strike techniques and has three perks.
Arcing Charge (level 10, value 4) is held by nobody. Kneel (level 30, value 4, met half the
time, so it costs 2) is held by Ysolde and Corvin, and Corvin also holds Static Halo (level 30,
value 2). A retired thread and a refunded perk also name Kneel, and count for nobody. The
sub-role Thunderhead hangs off the vow.
"""

from __future__ import annotations

from decimal import Decimal
import re
from typing import TYPE_CHECKING
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.core.cache import cache
from django.db import DatabaseError
from django.test import tag
from django.urls import reverse
from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage
from web.admin.tests.support import even_chart
from web.admin.vow_builder import live
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSize
from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.covenants.constants import BattleBinding, CommandTier, CovenantType, FocusPickLimitKind
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CombatStyleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    CovenantRoleTechniqueSpecialtyFactory,
    SubroleCovenantRoleFactory,
    VowAddedEffectDamageProfileFactory,
    VowAddedEffectFactory,
    VowFocusPickFactory,
    VowFocusPickLimitFactory,
    engage_vow_with_thread,
)
from world.covenants.models import (
    Covenant,
    CovenantRole,
    CovenantRoleTechniqueSpecialty,
    VowFocusPick,
)
from world.magic.constants import TechniqueFunction
from world.magic.factories import (
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Thread
from world.magic.models.perks import ThreadPerk, ThreadPerkLimit
from world.magic.models.techniques import ConditionTargetKind
from world.skills.factories import SkillFactory

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.magic.models import Technique

# Three places, as the column stores them, so the page reads the same before and after a reload.
BLEND = {"sword_weight": "0.200", "shield_weight": "0.300", "crown_weight": "0.500"}


class VowPage(ReviewedPageRules, BuilderPageCase):
    form_id = "vow-form"
    tables = (CovenantRole, CovenantRoleTechniqueSpecialty, ThreadPerk, ThreadPerkLimit)

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        vow = CovenantRoleFactory(
            name="Fulmination",
            slug="fulmination",
            covenant_type=CovenantType.BATTLE,
            description="Ranged damage. Strikes from afar.",
            speed_rank=3,
            sword_weight=Decimal("0.5"),
            shield_weight=Decimal("0.3"),
            crown_weight=Decimal("0.2"),
            command_tier=CommandTier.values[-1],
            is_champion_role=True,
            grants_insight=True,
            calls_out_windups=True,
            prepares_ground=True,
            reveals_weakness=True,
            enhances_assessment=True,
        )
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=vow, function=TechniqueFunction.BARRIER, multiplier_tenths=15
        )
        perk = {"target_covenant_role": vow, "description": "What the vow gives."}
        charge = VowFocusPickFactory(**perk, min_thread_level=10, name="Arcing Charge", value=4)
        kneel = VowFocusPickFactory(**perk, min_thread_level=30, name="Kneel", value=4)
        halo = VowFocusPickFactory(**perk, min_thread_level=30, name="Static Halo", value=2)
        VowFocusPickLimitFactory(
            perk=kneel, kind=FocusPickLimitKind.TARGET, frequency_tenths=5, description="Kneeling"
        )
        thunderhead = SubroleCovenantRoleFactory(
            name="Thunderhead", parent_role=vow, covenant_type=CovenantType.BATTLE
        )
        host = CovenantFactory(
            covenant_type=CovenantType.BATTLE, battle_binding=BattleBinding.STANDING
        )
        ysolde = cls.sworn("Ysolde Marrow", vow, host, kneel)
        cls.sworn("Corvin Ashe", vow, host, kneel, halo)
        retired = Thread.objects.get(owner=cls.sworn("Retired Thread", vow, host, kneel))
        retired.retired_at = timezone.now()
        retired.save()
        refunded = cls.sworn("Refunded Perk", vow, host)
        ThreadPerkHoldingFactory(
            thread=Thread.objects.get(owner=refunded),
            perk=kneel,
            points_spent=2,
            refunded_at=timezone.now(),
        )
        cls.vow_pk, cls.sub_pk, cls.host_pk = vow.pk, thunderhead.pk, host.pk
        cls.charge_pk, cls.kneel_pk, cls.halo_pk = charge.pk, kneel.pk, halo.pk
        cls.ysolde_pk = ysolde.pk
        flush_cache()

    @staticmethod
    def sworn(name: str, vow: CovenantRole, host: Covenant, *perks: VowFocusPick) -> CharacterSheet:
        """A character sworn to ``vow``, whose thread holds ``perks`` at two points each."""
        sheet = CharacterSheetFactory(character__db_key=name)
        engage_vow_with_thread(sheet, vow, covenant=host, thread_level=30)
        for perk in perks:
            ThreadPerkHoldingFactory(
                thread=Thread.objects.get(owner=sheet), perk=perk, points_spent=2
            )
        return sheet

    def setUp(self) -> None:
        super().setUp()
        # Catalog figures are cached by catalog revision, which a factory write does not bump.
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = reverse("admin_vow_builder", args=[self.vow_pk])
        self.review_url = reverse("admin_vow_builder_review", args=[self.vow_pk])

    def edited_page(self) -> StaffPage:
        return self.set_perk(self.charge_pk, value=5)

    def reviewed_rows(self) -> list[QuerySet]:
        vow = CovenantRole.objects.filter(pk=self.vow_pk)
        return [vow, ThreadPerk.objects.all(), ThreadPerkLimit.objects.all()]

    def set_perk(self, perk_pk: int, page: StaffPage | None = None, **values: object) -> StaffPage:
        page = page or self.open(self.url)
        return page.fill(page.row_of("picks", "id", perk_pk), **values)

    # --- one save ---------------------------------------------------------------------------

    def test_one_save_writes_the_vow_its_perks_and_their_limits_and_credits_them(self) -> None:
        page = self.edited_page().fill(description="Strikes from afar.", **BLEND)
        page.fill("specialties-0", DELETE="on")
        page.add_row("specialties", function=TechniqueFunction.STRIKE, multiplier_tenths=12)
        # Any thread level holds a perk; 15 was never one of the habitual ones (#4458).
        page.add_row("picks", name="Between Rungs", min_thread_level=15, value=3)
        page.add_row(
            f"l{self.charge_pk}",
            kind=FocusPickLimitKind.SETTING,
            frequency_tenths=6,
            reduction=0,
            description="Under open sky",
        )

        saved = self.save(page)

        self.assertIn("Saved and credited to you.", saved.text)
        self.assertIn("Written by Builder Writer", saved.text)
        self.assertEqual(saved.fields["description"], ["Strikes from afar."])
        self.assertEqual(saved.fields["specialties-0-function"], [TechniqueFunction.STRIKE])
        # Value 5, met six times in ten: 3 points.
        self.assertIn("10 Arcing Charge 5 Setting ×0.6 3 no payload 0", saved.text)
        self.assertIn("Level 15 15 Between Rungs 3 none 3", saved.text)
        self.assertIn("30 Static Halo 2 none 2 no payload 1", saved.text)
        written = ThreadPerk.objects.filter(written_by=self.writer)
        self.assertEqual(
            set(written.values_list("name", "target_covenant_role")),
            {("Arcing Charge", self.vow_pk), ("Between Rungs", self.vow_pk)},
        )
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.vow_pk)).exists())

    def test_the_header_names_the_vow_its_sub_roles_and_what_it_rides(self) -> None:
        bolt = TechniqueFactory(name="Bolt")
        TechniqueFunctionTagFactory(technique=bolt, function=TechniqueFunction.BARRIER)

        shown = self.open(self.url).text

        for line in ("· ranged damage Name:", "1 sub-role: Thunderhead", "1 technique"):
            self.assertIn(line, shown)
        self.assertIn("Barrier specialty", shown)
        page = self.open(self.url)
        self.assertIn(reverse("admin:arxii_technique_change", args=[bolt.pk]), page.html)
        # The chip is the description's first clause, cut at a word when it runs long.
        vow = CovenantRole.objects.get(pk=self.vow_pk)
        vow.description = "Very" + " very" * 20
        vow.save()
        chip = re.search(r"· (very(?: very)*\.\.\.)", self.open(self.url).text)
        self.assertLessEqual(len(chip.group(1)), 43)
        vow.description = ""
        vow.save()
        self.assertIn("Covenant of Battle Name:", self.open(self.url).text)

    def test_the_panel_picker_leads_to_the_vow_and_refuses_an_unknown_one(self) -> None:
        pick = reverse("admin_vow_builder_pick")

        self.assertRedirects(
            self.client.get(pick, {"pk": self.vow_pk}), self.url, fetch_redirect_response=False
        )
        self.assertEqual(self.client.get(pick, {"pk": "999999"}).status_code, 400)
        self.assertEqual(self.client.get(pick).status_code, 400)

    # --- perks somebody holds ---------------------------------------------------------------

    def test_a_new_price_for_a_held_perk_names_its_holders_before_it_is_saved(self) -> None:
        page = self.set_perk(self.kneel_pk, value=6)

        self.assert_refused(
            page,
            "Before you save unsaved changes: 1",
            "Kneel's cost goes from 2 to 3 perk points. Two characters hold it.",
            "Ysolde Marrow 2 points paid stay spent.",
            "Corvin Ashe also holds Static Halo. 2 points paid stay spent.",
        )

        warned = self.refuse(page)
        self.assertIn('name="confirm_holders" value="Save anyway"', warned.html)
        self.assertNotIn('name="save" value="Save"', warned.html)

        saved = self.save(page, confirm_holders="Save anyway")
        self.assertIn("30 Kneel 6 Target ×0.5 3 no payload 2", saved.text)

        rarer = self.open(self.url).fill(f"l{self.kneel_pk}-0", frequency_tenths=3)
        self.assert_refused(rarer, "Kneel's cost goes from 3 to 1 perk points.")

    def test_a_perk_somebody_holds_or_something_hangs_from_is_not_deleted(self) -> None:
        VowAddedEffectFactory(covenant_role_id=self.vow_pk, focus_pick_id=self.charge_pk)

        held = self.set_perk(self.kneel_pk, DELETE="on")
        self.assert_refused(
            held,
            "Kneel cannot be deleted while a thread holds or has held it.",
            confirm_holders="Save anyway",
        )
        # The page refuses first, so the delete's own warning is read where it is worded.
        vow = CovenantRole.objects.get(pk=self.vow_pk)
        (change,) = live.pick_changes(vow, {self.kneel_pk: None})
        self.assertEqual(change.headline, "Deleting Kneel reaches 2 holders.")
        paying = self.set_perk(self.charge_pk, DELETE="on")
        self.assert_refused(paying, "'Arcing Charge' still has payload rows.")
        self.assertIn("Added effect: On your own", self.open(self.url).text)

    # --- a save that writes nothing ---------------------------------------------------------

    def test_a_save_that_writes_nothing_leaves_every_reader_on_the_stored_vow(self) -> None:
        """A character's vow handler and a sub-role hold the vow for the life of the process,
        and combat reads its blend off them (#4880 review)."""
        character = CharacterSheet.objects.get(pk=self.ysolde_pk).character
        host = Covenant.objects.get(pk=self.host_pk)
        held = character.covenant_roles.currently_held_role_in(host)
        anchor = CovenantRole.objects.get(pk=self.sub_pk).parent_role
        blend = (Decimal("0.5"), Decimal("0.3"), Decimal("0.2"))

        def edited() -> StaffPage:
            return self.open(self.url).fill(**BLEND)

        nameless = edited().fill(name="")
        impossible = edited().fill(f"l{self.kneel_pk}-0", frequency_tenths=99)
        warned = self.set_perk(self.kneel_pk, edited(), value=6)
        for page, told in (
            (nameless, "This field is required."),
            (impossible, "Ensure this value is less than or equal to 10."),
            (warned, "Before you save"),
        ):
            with self.subTest(told=told):
                self.assert_refused(page, told)
                for reader in (held, anchor):
                    self.assertEqual(
                        (reader.sword_weight, reader.shield_weight, reader.crown_weight), blend
                    )

        page = edited().add_row("picks", name="Under Open Sky", min_thread_level=20, value=4)
        with (
            patch("web.admin.vow_builder.views.stamp_written", side_effect=DatabaseError("boom")),
            self.assertRaises(DatabaseError),
        ):
            self.submit(page)
        self.assertEqual((held.sword_weight, anchor.sword_weight), blend[:1] * 2)
        cached = [perk.name for perk in VowFocusPick.get_all_cached_instances()]
        self.assertNotIn("Under Open Sky", cached)
        self.assertNotIn("Under Open Sky", self.open(self.url).text)
        # The corrected save reaches every reader that already holds the vow.
        self.save(edited())
        corrected = (Decimal("0.2"), Decimal("0.3"), Decimal("0.5"))
        for reader in (held, anchor):
            self.assertEqual(
                (reader.sword_weight, reader.shield_weight, reader.crown_weight), corrected
            )

    # --- what the page reads back -----------------------------------------------------------

    def ridden(self, name: str, **values: object) -> int:
        """A level 3 Strike technique with one damage row, which the vow's effects ride."""
        technique = TechniqueFactory(name=name, intensity=4, level=3, **values)
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.STRIKE)
        return technique.pk

    def catalog(
        self,
        name: str,
        large_rows: int,
        *,
        level: int = 3,
        function: str | None = TechniqueFunction.STRIKE,
    ) -> Technique:
        """A catalog technique of ``large_rows`` equal damage rows, so equal counts tie."""
        technique = TechniqueFactory(name=name, level=level, damage_profile=False)
        for _ in range(large_rows):
            TechniqueDamageProfileFactory(
                technique=technique,
                damage_type=DamageTypeFactory(),
                minimum_success_level=1,
                damage_size=ModifierSize.LARGE,
            )
        if function:
            TechniqueFunctionTagFactory(technique=technique, function=function)
        return technique

    def adds_damage(self, function: str, **values: object) -> None:
        effect = VowAddedEffectFactory(
            covenant_role_id=self.vow_pk, function=function, unlock_thread_level=100, **values
        )
        VowAddedEffectDamageProfileFactory(effect=effect)

    def test_the_power_preview_prices_what_the_vow_rides_and_ranks_it(self) -> None:
        even_chart()
        self.assertIn("No added effect rides a technique yet.", self.open(self.url).text)

        lash = self.ridden("Arc Lash", action_template=ActionTemplateFactory())
        self.adds_damage(TechniqueFunction.STRIKE)
        self.adds_damage(TechniqueFunction.STRIKE, focus_pick_id=self.halo_pk)
        only = self.open(self.url)
        self.assertIn("Catalog rank the only level 3 strike technique", only.text)
        self.assertIn(f"?technique={lash}&amp;covenant_role={self.vow_pk}", only.html)

        # Arc Lash's best line is three Large rows: its own, the vow's and Static Halo's.
        self.catalog("Rank above", 4)
        self.catalog("Rank tied", 3)
        self.catalog("Rank below", 1)
        self.catalog("Rank other level", 5, level=4)
        self.catalog("Rank other job", 6, function=TechniqueFunction.BARRIER)
        quiet = self.ridden("Bare Lash", action_template=None)
        for name in ("Cold Lash", "Dull Lash"):
            self.ridden(name)
        cache.clear()
        shown = self.open(self.url)

        lines = r"Arc Lash No vow (\d+) DE With base vow, level 30 (\d+) DE With Static Halo (\d+)"
        figures = [int(figure) for figure in re.search(lines, shown.text).groups()]
        self.assertEqual(figures, sorted(set(figures)))
        self.assertIn("Level 30: the vow's highest pick level.", shown.text)
        # A tie shares the better place.
        self.assertIn("Catalog rank, level 3 strike techniques 2nd of 7", shown.text)
        self.assertIn("No action template, so the fight simulator cannot cast it.", shown.text)
        self.assertNotIn(f"?technique={quiet}&amp;", shown.html)
        # The vow rides eight techniques: the first three by name are priced, the rest counted.
        preview = shown.text.split("Power preview · Fulmination")[1]
        self.assertNotIn("Dull Lash", preview)
        self.assertIn("+5 more", preview)

    @tag("regression")
    def test_an_untagged_sight_technique_is_a_perception_peer(self) -> None:
        """Regression for #5403. A technique that puts up a sight ranks as perception."""
        even_chart()
        scry = TechniqueFactory(name="Scry Lash", intensity=4, level=3)
        TechniqueFunctionTagFactory(technique=scry, function=TechniqueFunction.PERCEPTION)
        self.adds_damage(TechniqueFunction.PERCEPTION)
        # Scry Lash's best line is its own row plus the vow's Large row; the sight's six
        # Large rows rank above it.
        TechniqueAppliedConditionFactory(
            technique=self.catalog("Untagged Sight", 6, function=None),
            condition=ConditionTemplateFactory(sight_reads_aura=True),
            target_kind=ConditionTargetKind.SELF,
        )

        self.assertIn(
            "Catalog rank, level 3 perception techniques 2nd of 2", self.open(self.url).text
        )

    def test_each_combat_style_says_whether_it_works_and_what_a_mismatch_costs(self) -> None:
        """A mismatched style costs its skill and nothing else; a sub-role goes by its vow."""
        self.assertIn("No combat styles are authored yet.", self.open(self.url).text)
        storm = CombatStyleFactory(name="Storm Footwork", skill=SkillFactory(name="Squall"))
        storm.compatible_roles.add(CovenantRole.objects.get(pk=self.vow_pk))
        CombatStyleFactory(name="Iron Guard", skill=SkillFactory(name="Bulwark"))
        CombatStyleFactory(name="Bare Stance")
        host = Covenant.objects.get(pk=self.host_pk)
        vow = CovenantRole.objects.get(pk=self.vow_pk)
        left = CharacterCovenantRoleFactory(
            covenant_role=vow, covenant=host, left_at=timezone.now()
        )
        second = CharacterCovenantRoleFactory(covenant_role=vow, covenant=host, is_secondary=True)
        for sheet in (
            CharacterSheet.objects.get(pk=self.ysolde_pk),
            left.character_sheet,
            second.character_sheet,
        ):
            sheet.combat_style = storm
            sheet.save()

        elsewhere = CharacterCovenantRoleFactory(
            covenant_role=CovenantRoleFactory(name="Elsewhere", slug="elsewhere-vow")
        ).character_sheet
        elsewhere.combat_style = storm
        elsewhere.save()

        # Of the four, only Ysolde holds the vow now and as a first vow.
        shown = self.open(self.url).text

        self.assertIn("Storm Footwork works Squall 1 ", shown)
        self.assertIn(
            "Iron Guard does not work Bulwark 0 A holder fighting this style loses Bulwark on "
            "attack and defense rolls; its hit stat and defense type still apply.",
            shown,
        )
        self.assertIn(
            "Bare Stance does not work none 0 No style skill to lose; its hit stat and defense "
            "type apply as usual.",
            shown,
        )
        sub_role = self.open(reverse("admin_vow_builder", args=[self.sub_pk]))
        self.assertIn("Storm Footwork works Squall 0", sub_role.text)
        before = self.stored(self.tables)
        self.save(sub_role)
        self.assertEqual(self.stored(self.tables), before)
