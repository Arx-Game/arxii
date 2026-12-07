"""The kit view's reads for one character (#4918, slice 5 of #4843).

Tempest is a vow at thread level 20. Its holder knows
Bolt (a strike), Watch (perception, which the vow adds nothing to) and Bare (no function
tag). The vow adds to strikes: a base row, a base row that unlocks at level 50, a row
riding covenant allies' casts, a row on the chosen Spark pick, and a row on Unchosen, a
pick the holder does not hold. At perk level 10 the holder's vow thread holds Spark (4 points
spent) and Gale (3): 7 points.
"""

from __future__ import annotations

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from web.admin.kit_view import live
from web.admin.tests.test_vow_builder import even_chart
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import PathFactory
from world.covenants.constants import CovenantType, DefenseStyle, VowEffectFrequency
from world.covenants.factories import (
    CombatStyleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    SubroleCovenantRoleFactory,
    VowAddedEffectDamageProfileFactory,
    VowAddedEffectFactory,
    VowFocusPickFactory,
    engage_vow_with_thread,
)
from world.covenants.perks.constants import PerkBeneficiary
from world.magic.constants import TargetKind, TechniqueFunction
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models import Thread
from world.progression.factories import CharacterPathHistoryFactory
from world.seeds.modifier_values import seed_modifier_value_tables
from world.skills.factories import SkillFactory


def _technique(name: str, *functions: str):
    technique = TechniqueFactory(name=name)
    for function in functions:
        TechniqueFunctionTagFactory(technique=technique, function=function)
    return technique


def _hold(sheet, role, pick, points: int):
    """The perk ``pick`` held on the sheet's vow thread on ``role``'s anchor."""
    anchor = role.parent_role if role.parent_role_id is not None else role
    thread = Thread.objects.get(
        owner=sheet, target_kind=TargetKind.COVENANT_ROLE, target_covenant_role=anchor
    )
    return ThreadPerkHoldingFactory(thread=thread, perk=pick, points_spent=points)


def _know(sheet, *techniques) -> None:
    for technique in techniques:
        CharacterTechniqueFactory(character=sheet, technique=technique)


class KitLiveCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_modifier_value_tables()
        cls.covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        cls.vow = CovenantRoleFactory(name="Tempest", covenant_type=CovenantType.DURANCE)
        cls.spark = VowFocusPickFactory(target_covenant_role=cls.vow, name="Spark", value=4)
        cls.gale = VowFocusPickFactory(target_covenant_role=cls.vow, name="Gale", value=3)
        cls.unchosen = VowFocusPickFactory(target_covenant_role=cls.vow, name="Unchosen", value=2)

        strike = TechniqueFunction.STRIKE
        cls.base = VowAddedEffectFactory(covenant_role=cls.vow, function=strike)
        cls.locked = VowAddedEffectFactory(
            covenant_role=cls.vow, function=strike, unlock_thread_level=50
        )
        cls.allies = VowAddedEffectFactory(
            covenant_role=cls.vow,
            function=strike,
            beneficiary=PerkBeneficiary.COVENANT_ALLIES,
            unlock_thread_level=10,
        )
        cls.on_spark = VowAddedEffectFactory(
            covenant_role=cls.vow, function=strike, focus_pick=cls.spark
        )
        cls.on_unchosen = VowAddedEffectFactory(
            covenant_role=cls.vow, function=strike, focus_pick=cls.unchosen
        )

        cls.bolt = _technique("Bolt", strike)
        cls.watch = _technique("Watch", TechniqueFunction.PERCEPTION)
        cls.bare = _technique("Bare")

        cls.sheet = CharacterSheetFactory()
        engage_vow_with_thread(cls.sheet, cls.vow, covenant=cls.covenant, thread_level=20)
        _hold(cls.sheet, cls.vow, cls.spark, 4)
        _hold(cls.sheet, cls.vow, cls.gale, 3)
        _know(cls.sheet, cls.watch, cls.bolt, cls.bare)
        CharacterPathHistoryFactory(character=cls.sheet, path=PathFactory(name="Tomes"))
        CharacterGiftFactory(character=cls.sheet, gift=GiftFactory(name="Storms"))


class TechniqueLinesTest(KitLiveCase):
    def _line(self, name: str) -> live.TechniqueLine:
        kit = live.kit_for(self.sheet)
        return next(line for line in kit.techniques if line.technique.label == name)

    def test_techniques_are_ordered_by_name_and_linked(self) -> None:
        kit = live.kit_for(self.sheet)
        self.assertEqual(
            [line.technique.label for line in kit.techniques], ["Bare", "Bolt", "Watch"]
        )
        self.assertEqual(
            self._line("Bolt").technique.url,
            reverse("admin:arxii_technique_change", args=[self.bolt.pk]),
        )
        self.assertEqual(self._line("Bolt").functions, "Strike")
        self.assertEqual(self._line("Bolt").base, self.bolt.cached_effect_summary["summary"])

    def test_base_lines_then_the_chosen_pick(self) -> None:
        groups = self._line("Bolt").groups
        self.assertEqual([group.label for group in groups], ["Base", "Spark"])
        base_texts = [line.text for line in groups[0].lines]
        self.assertEqual(len(base_texts), 3)
        self.assertIn(self.base.cached_effect_summary, base_texts)
        self.assertEqual(
            [line.text for line in groups[1].lines], [self.on_spark.cached_effect_summary]
        )

    def test_a_pick_the_character_did_not_choose_is_absent(self) -> None:
        texts = [line.text for group in self._line("Bolt").groups for line in group.lines]
        self.assertEqual(len(texts), 4)
        self.assertNotIn("Unchosen", [group.label for group in self._line("Bolt").groups])

    def test_a_row_above_the_thread_level_is_marked_with_its_unlock(self) -> None:
        lines = self._line("Bolt").groups[0].lines
        marks = {line.text: line.unlocks_at for line in lines}
        self.assertEqual(marks[self.locked.cached_effect_summary], 50)
        self.assertIsNone(marks[self.base.cached_effect_summary])

    def test_a_row_riding_allies_casts_names_who_it_rides(self) -> None:
        lines = self._line("Bolt").groups[0].lines
        rides = {line.text: line.rides for line in lines}
        self.assertEqual(rides[self.allies.cached_effect_summary], "Covenant Allies")
        self.assertEqual(rides[self.base.cached_effect_summary], "")

    def test_a_technique_the_vow_adds_nothing_to_says_so(self) -> None:
        watch = self._line("Watch")
        self.assertEqual(watch.groups, [])
        self.assertEqual(watch.nothing, "nothing: Tempest adds nothing to Perception")
        self.assertEqual(self._line("Bare").nothing, "nothing: it carries no function tag")


class PreviewTest(KitLiveCase):
    """The Preview column (#4930): the technique's DE with its vow lines, at its vow level."""

    def setUp(self) -> None:
        super().setUp()
        even_chart()

    def _preview(self, name: str) -> str:
        return next(
            line.preview
            for line in live.kit_for(self.sheet).techniques
            if line.technique.label == name
        )

    def test_a_technique_with_no_function_tag_reads_not_applicable(self) -> None:
        self.assertEqual(self._preview("Bare"), live.NO_PREVIEW)

    def test_a_technique_with_no_vow_line_reads_its_own_de(self) -> None:
        self.assertRegex(self._preview("Watch"), r"^[1-9]\d* DE$")

    def test_a_vow_damage_line_raises_it_and_the_vow_level_scales_it(self) -> None:
        before = int(self._preview("Bolt").split()[0])
        flat = VowAddedEffectFactory(
            covenant_role=self.vow,
            function=TechniqueFunction.STRIKE,
            beneficiary=PerkBeneficiary.WHOLE_GROUP,
        )
        VowAddedEffectDamageProfileFactory(effect=flat)
        with_line = int(self._preview("Bolt").split()[0])
        self.assertGreater(with_line, before)
        # The holder's vow is level 20 and the row unlocks at 0: +3 per 10 levels is +6 points a
        # band, which raises the level the row is read at, so the same row adds more.
        scaled = VowAddedEffectFactory(
            covenant_role=self.vow,
            function=TechniqueFunction.STRIKE,
            beneficiary=PerkBeneficiary.WHOLE_GROUP,
            unlock_thread_level=0,
            damage_tenths=3,
            frequency=VowEffectFrequency.ONCE_PER_ROUND,
        )
        VowAddedEffectDamageProfileFactory(effect=scaled)
        self.assertGreater(int(self._preview("Bolt").split()[0]) - with_line, with_line - before)


class PicksAndSheetTest(KitLiveCase):
    def test_the_held_picks_by_level_with_the_points_spent(self) -> None:
        (level,) = live.kit_for(self.sheet).picks
        self.assertEqual((level.vow, level.level, level.spent), ("Tempest", 10, 7))
        self.assertEqual([pick.label for pick in level.picks], ["Gale", "Spark"])
        self.assertEqual(
            level.picks[1].url, reverse("admin:arxii_vowfocuspick_change", args=[self.spark.pk])
        )

    def test_perks_on_other_threads_are_listed_with_whether_they_work(self) -> None:
        thread = ThreadFactory(owner=self.sheet, level=10)
        working = ThreadPerkFactory(name="Steady Hand")
        waiting = ThreadPerkFactory(name="Deep Hand", required_resonance_points=50)
        ThreadPerkHoldingFactory(thread=thread, perk=working, points_spent=2)
        ThreadPerkHoldingFactory(thread=thread, perk=waiting, points_spent=3)
        held = {row.perk.label: row for row in live.kit_for(self.sheet).other_perks}
        self.assertEqual(set(held), {"Steady Hand", "Deep Hand"})
        self.assertEqual((held["Steady Hand"].spent, held["Steady Hand"].active), (2, True))
        self.assertEqual((held["Deep Hand"].spent, held["Deep Hand"].active), (3, False))
        self.assertEqual(held["Steady Hand"].thread, thread.target_trait.name)
        self.assertEqual(
            held["Steady Hand"].perk.url,
            reverse("admin:arxii_threadperk_change", args=[working.pk]),
        )

    def test_a_vow_threads_perks_are_not_listed_among_the_other_threads(self) -> None:
        self.assertEqual(live.kit_for(self.sheet).other_perks, [])

    def test_the_sheet_names_path_gift_vow_level_and_defense(self) -> None:
        self.sheet.combat_style = CombatStyleFactory(
            name="Kit Evasion Style", defense_style=DefenseStyle.EVASION
        )
        self.sheet.save()
        kit = live.kit_for(self.sheet)
        self.assertEqual(kit.sheet.path, "Tomes")
        self.assertEqual(kit.sheet.gifts, ["Storms"])
        (vow,) = kit.sheet.vows
        self.assertEqual(
            (vow.vow.label, vow.level, vow.defense, vow.is_secondary, vow.engaged),
            ("Tempest", 20, "Evasion", False, True),
        )
        self.assertEqual(vow.vow.url, reverse("admin_vow_builder", args=[self.vow.pk]))
        self.assertEqual(kit.level, 20)


class AbsentPartsTest(KitLiveCase):
    def test_a_vow_with_no_combat_style_has_no_defense(self) -> None:
        (vow,) = live.kit_for(self.sheet).sheet.vows
        self.assertEqual(vow.defense, "")

    def test_a_character_with_no_vow_and_no_technique(self) -> None:
        kit = live.kit_for(CharacterSheetFactory())
        self.assertEqual((kit.techniques, kit.picks, kit.sheet.vows), ([], [], []))
        self.assertEqual((kit.sheet.path, kit.sheet.gifts, kit.level), ("", [], None))

    def test_a_character_with_no_vow_knows_techniques_the_vow_adds_nothing_to(self) -> None:
        sheet = CharacterSheetFactory()
        _know(sheet, self.bolt)
        (line,) = live.kit_for(sheet).techniques
        self.assertEqual(line.nothing, "nothing: no engaged vow")

    def test_a_secondary_vow_only(self) -> None:
        sheet = CharacterSheetFactory()
        engage_vow_with_thread(
            sheet, self.vow, covenant=self.covenant, thread_level=10, is_secondary=True
        )
        _know(sheet, self.bolt)
        kit = live.kit_for(sheet)
        self.assertEqual(kit.picks, [])
        (vow,) = kit.sheet.vows
        self.assertTrue(vow.is_secondary)
        self.assertIsNone(kit.level)
        # A secondary vow's base rows still ride the character's own casts.
        (line,) = kit.techniques
        self.assertEqual([group.label for group in line.groups], ["Base"])

    def test_a_sub_role_holder_counts_the_anchor_picks(self) -> None:
        choir = SubroleCovenantRoleFactory(name="Tempest Choir", parent_role=self.vow)
        sheet = CharacterSheetFactory(
            combat_style=CombatStyleFactory(
                name="Kit Choir Evasion", defense_style=DefenseStyle.EVASION
            )
        )
        engage_vow_with_thread(sheet, choir, covenant=self.covenant, thread_level=30)
        _hold(sheet, choir, self.gale, 3)
        kit = live.kit_for(sheet)
        (level,) = kit.picks
        self.assertEqual((level.vow, level.spent), ("Tempest Choir", 3))
        (vow,) = kit.sheet.vows
        # The thread keys on the anchor; the defense comes from the character's style.
        self.assertEqual((vow.level, vow.defense), (30, "Evasion"))


class StyleTest(KitLiveCase):
    """The Sheet module's Style row (#4932): the style, and whether it works with each vow."""

    def _styled(self, style, sheet=None):
        sheet = sheet or self.sheet
        sheet.combat_style = style
        sheet.save()
        return live.kit_for(sheet).sheet

    def test_no_style(self) -> None:
        facts = live.kit_for(self.sheet).sheet
        self.assertIsNone(facts.style)
        self.assertEqual(facts.style_lines, [])

    def test_a_style_listing_the_vow_works_with_it(self) -> None:
        style = CombatStyleFactory(name="Kit Listed Style")
        style.compatible_roles.add(self.vow)
        facts = self._styled(style)
        self.assertEqual(facts.style.label, "Kit Listed Style")
        self.assertEqual(
            facts.style.url, reverse("admin:arxii_combatstyle_change", args=[style.pk])
        )
        self.assertEqual(facts.style_lines, ["works with Tempest"])

    def test_an_unlisted_style_with_a_skill_says_the_skill_does_not_count(self) -> None:
        style = CombatStyleFactory(name="Kit Unlisted Style", skill=SkillFactory())
        self.assertEqual(
            self._styled(style).style_lines,
            ["not a style for Tempest: its skill does not count on attack and defense rolls"],
        )

    def test_an_unlisted_style_with_no_skill(self) -> None:
        style = CombatStyleFactory(name="Kit Bare Style")
        self.assertEqual(self._styled(style).style_lines, ["not a style for Tempest"])

    def test_a_sub_role_holder_counts_by_the_anchor(self) -> None:
        choir = SubroleCovenantRoleFactory(
            name="Tempest Style Choir", slug="tempest-style-choir", parent_role=self.vow
        )
        sheet = CharacterSheetFactory()
        engage_vow_with_thread(sheet, choir, covenant=self.covenant, thread_level=30)
        style = CombatStyleFactory(name="Kit Anchor Style")
        style.compatible_roles.add(self.vow)
        self.assertEqual(self._styled(style, sheet).style_lines, ["works with Tempest Style Choir"])

    def test_no_vow_shows_just_the_style(self) -> None:
        facts = self._styled(CombatStyleFactory(name="Kit Lone Style"), CharacterSheetFactory())
        self.assertEqual((facts.style.label, facts.style_lines), ("Kit Lone Style", []))

    def test_a_secondary_vow_gets_no_line(self) -> None:
        sheet = CharacterSheetFactory()
        engage_vow_with_thread(
            sheet, self.vow, covenant=self.covenant, thread_level=10, is_secondary=True
        )
        self.assertEqual(
            self._styled(CombatStyleFactory(name="Kit Side Style"), sheet).style_lines, []
        )


class QueryCountTest(KitLiveCase):
    """The reads do not grow with techniques, added effects or picks."""

    _made = 0

    def _holder(self, *, techniques: int, picks: int):
        # Each call names its rows apart: two calls of one size would otherwise reuse a pick
        # and add a second identical effect on it, which Postgres's scope constraint refuses.
        QueryCountTest._made += 1
        run = QueryCountTest._made
        sheet = CharacterSheetFactory()
        engage_vow_with_thread(sheet, self.vow, covenant=self.covenant, thread_level=20)
        for index in range(techniques):
            technique = _technique(f"Count {run} {index}", TechniqueFunction.STRIKE)
            _know(sheet, technique)
        for index in range(picks):
            pick = VowFocusPickFactory(
                target_covenant_role=self.vow, name=f"Count pick {run} {index}", min_thread_level=10
            )
            _hold(sheet, self.vow, pick, 1)
            VowAddedEffectFactory(
                covenant_role=self.vow, function=TechniqueFunction.STRIKE, focus_pick=pick
            )
        return sheet

    def _count(self, sheet) -> int:
        with CaptureQueriesContext(connection) as queries:
            live.kit_for(sheet)
        return len(queries)

    def _with_other_perks(self, count: int):
        sheet = self._holder(techniques=1, picks=1)
        thread = ThreadFactory(owner=sheet, level=10)
        for _ in range(count):
            ThreadPerkHoldingFactory(thread=thread, perk=ThreadPerkFactory(), points_spent=1)
        return sheet

    def test_perks_on_other_threads_cost_a_fixed_number_of_reads(self) -> None:
        self._count(self._with_other_perks(1))  # warm the shared rows
        small = self._count(self._with_other_perks(1))
        large = self._count(self._with_other_perks(5))
        self.assertEqual(small, large)
        self.assertEqual(large, KIT_QUERIES_WITH_OTHER_PERKS)

    def test_the_count_is_the_same_at_two_sizes(self) -> None:
        self._count(self._holder(techniques=1, picks=1))  # warm the shared rows
        small = self._count(self._holder(techniques=1, picks=1))
        large = self._count(self._holder(techniques=6, picks=4))
        self.assertEqual(small, large)
        self.assertEqual(large, KIT_QUERIES)


#: One primary vow with picks and techniques the vow adds to: the memberships, thread
#: levels, the techniques with six payload prefetches, their function tags, the
#: sub-role resolve, the added effects with four payload prefetches, the held picks
#: (twice: the filter and the picks module), the held perks on other threads, the pick limits,
#: path and gifts, and the power preview's frame (#4930: two check ranks, the result charts and the
#: blend config, read once; the Preview column reads nothing per technique here).
KIT_QUERIES = 24

#: The same character holding perks on a thread that is not a vow thread: ``KIT_QUERIES`` already
#: has the other-perks module's held rows; the batch active reader adds one read for them.
KIT_QUERIES_WITH_OTHER_PERKS = 25
