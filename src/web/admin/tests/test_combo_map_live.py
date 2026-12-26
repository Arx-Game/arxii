"""The combo map's reads (#4891, slice 3 of #4843).

Indulgence is carried by Tipsy and Smitten on the template and by Charmed on its second
stage only. Tipsy is landed by a technique and a vow effect, Charmed by a standoff
approach, and nothing lands Smitten. Readers: a perk situation, a prerequisite and a
modifier target read the property; a modifier target and a condition interaction name
Tipsy itself.
"""

from __future__ import annotations

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from web.admin.combo_map import live
from world.conditions.constants import ConditionInteractionOutcome
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.covenants.factories import (
    CovenantRoleFactory,
    VowAddedEffectAppliedConditionFactory,
    VowAddedEffectFactory,
    VowFocusPickFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks.constants import Situation
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import DistinctionCrashoutCondition
from world.magic.factories import (
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadPerkAppliedConditionFactory,
    ThreadPerkFactory,
)
from world.mechanics.constants import (
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
    EffectKind,
)
from world.mechanics.factories import ModifierTargetFactory, PrerequisiteFactory, PropertyFactory
from world.mechanics.test_helpers import condition_percent_target
from world.quirks.models import SINGLETON_PK, QuirkConfig
from world.standoffs.factories import StandoffApproachFactory


class ComboMapLiveCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.indulgence = PropertyFactory(name="Indulgence")
        cls.lonely = PropertyFactory(name="Lonely")
        cls.tipsy = ConditionTemplateFactory(name="Tipsy")
        cls.tipsy.properties.add(cls.indulgence)
        cls.smitten = ConditionTemplateFactory(name="Smitten")
        cls.smitten.properties.add(cls.indulgence)
        cls.charmed = ConditionTemplateFactory(name="Charmed")
        ConditionStageFactory(condition=cls.charmed, stage_order=1, name="Warm")
        stage_two = ConditionStageFactory(condition=cls.charmed, stage_order=2, name="Smitten")
        stage_two.properties.add(cls.indulgence)
        cls.signed = ConditionTemplateFactory(name="Signed")

        cls.unbound = TechniqueFactory(name="Unbound")
        cls.unbound_label = f"Unbound ({cls.unbound.gift.name})"
        TechniqueAppliedConditionFactory(
            technique=cls.unbound, condition=cls.tipsy, target_kind="self"
        )
        cls.role = CovenantRoleFactory(name="Sage")
        cls.effect = VowAddedEffectFactory(covenant_role=cls.role)
        VowAddedEffectAppliedConditionFactory(effect=cls.effect, condition=cls.tipsy)
        cls.approach = StandoffApproachFactory(
            name="Keep the drinks coming", target_condition=cls.charmed
        )

        cls.situation = VowSituationalPerkSituationFactory(
            situation=Situation.TARGET_HAS_CONDITION_PROPERTY,
            condition_property=cls.indulgence,
            perk__covenant_role=cls.role,
            perk__name="Give Them What They Want",
        )
        cls.prerequisite = PrerequisiteFactory(name="Must be indulgent", property=cls.indulgence)
        cls.scoped = ModifierTargetFactory(
            name="Against the indulgent",
            scope_effect_kind=EffectKind.DAMAGE,
            scope_opponent_property=cls.indulgence,
        )
        cls.against_tipsy = ModifierTargetFactory(
            name="Against the tipsy",
            scope_effect_kind=EffectKind.DAMAGE,
            scope_opponent_condition=cls.tipsy,
        )
        ConditionConditionInteractionFactory(condition=cls.tipsy, other_condition=cls.signed)


class ConditionsCarryingTest(ComboMapLiveCase):
    def test_template_carriers_and_stage_only_carriers(self) -> None:
        rows = live.conditions_carrying(self.indulgence)
        self.assertEqual(
            [(r.name, r.stage_note) for r in rows],
            [("Charmed", "(stage 2 only)"), ("Smitten", ""), ("Tipsy", "")],
        )

    def test_properties_a_condition_carries(self) -> None:
        self.assertEqual(
            [(r.name, r.stage_note) for r in live.properties_carried(self.charmed)],
            [("Indulgence", "(stage 2 only)")],
        )


class SettersTest(ComboMapLiveCase):
    def test_each_setter_kind_lands_its_condition(self) -> None:
        rows = live.setters_for_conditions([self.tipsy, self.charmed])
        self.assertEqual(
            [(r.source.label, r.kind, r.lands) for r in rows],
            [
                ("Keep the drinks coming", "standoff approach", "Charmed on the pressed group"),
                (self.unbound_label, "technique", "Tipsy on self"),
                ("Hold / Lock (Sage base vow)", "vow effect", "Tipsy on the target"),
            ],
        )

    def test_a_perk_of_any_kind_lands_its_condition_and_links_to_the_perk_page(self) -> None:
        sight = ThreadPerkFactory(name="Wine Sight", condition_template=self.signed)
        cast = ThreadPerkFactory(name="Steady Pour")
        ThreadPerkAppliedConditionFactory(perk=cast, condition=self.signed)
        rows = {r.source.label: r for r in live.setters_for_conditions([self.signed])}
        self.assertEqual(set(rows), {"Wine Sight", "Steady Pour"})
        self.assertEqual(
            rows["Wine Sight"].source.url,
            reverse("admin:arxii_threadperk_change", args=[sight.pk]),
        )
        self.assertEqual(
            rows["Steady Pour"].source.url,
            reverse("admin:arxii_threadperk_change", args=[cast.pk]),
        )

    def test_a_pick_effect_names_its_pick_and_level(self) -> None:
        pick = VowFocusPickFactory(
            target_covenant_role=self.role, name="What They Want", min_thread_level=10
        )
        effect = VowAddedEffectFactory(covenant_role=self.role, focus_pick=pick)
        VowAddedEffectAppliedConditionFactory(effect=effect, condition=self.signed)
        rows = live.setters_for_conditions([self.signed])
        self.assertEqual(
            [r.source.label for r in rows],
            [f"{effect.get_function_display()} (Sage pick What They Want, level 10)"],
        )

    def test_each_setter_links_to_its_owner_change_page(self) -> None:
        rows = {r.source.label: r.source.url for r in live.setters_for_conditions([self.tipsy])}
        technique_url = reverse("admin:arxii_technique_change", args=[self.unbound.pk])
        effect_url = reverse("admin:arxii_vowaddedeffect_change", args=[self.effect.pk])
        self.assertEqual(rows[self.unbound_label], technique_url)
        self.assertEqual(rows["Hold / Lock (Sage base vow)"], effect_url)


class ReadersTest(ComboMapLiveCase):
    def _perk_only_situation(self, name: str) -> None:
        perk = VowSituationalPerkFactory(
            covenant_role=None, focus_pick=ThreadPerkFactory(name=name), name=f"{name} bonus"
        )
        VowSituationalPerkSituationFactory(
            perk=perk,
            situation=Situation.TARGET_HAS_CONDITION_PROPERTY,
            condition_property=self.indulgence,
        )

    def test_a_perk_only_situation_reads_the_property_under_its_perk_name(self) -> None:
        self._perk_only_situation("Wine Sight")
        labels = [r.source.label for r in live.readers_for_property(self.indulgence)]
        self.assertIn("Wine Sight: Wine Sight bonus", labels)

    def test_perk_only_situations_cost_the_same_reads_however_many_there_are(self) -> None:
        def reads() -> int:
            with CaptureQueriesContext(connection) as queries:
                live.readers_for_property(self.indulgence)
            return len(queries)

        self._perk_only_situation("First Sight")
        reads()  # The first read loads the staff-written tables into memory (#5352).
        one = reads()
        self._perk_only_situation("Second Sight")
        self._perk_only_situation("Third Sight")
        self.assertEqual(reads(), one)

    def test_property_readers(self) -> None:
        rows = live.readers_for_property(self.indulgence)
        self.assertEqual(
            [(r.source.label, r.kind) for r in rows],
            [
                ("Against the indulgent", "modifier target"),
                ("Sage: Give Them What They Want", "perk situation"),
                ("Must be indulgent", "prerequisite"),
            ],
        )

    def test_condition_readers(self) -> None:
        rows = live.readers_for_condition(self.tipsy)
        self.assertEqual(
            [(r.source.label, r.kind) for r in rows],
            [
                ("Tipsy and Signed", "condition interaction"),
                ("Against the tipsy", "modifier target"),
            ],
        )


class MapsTest(ComboMapLiveCase):
    def test_a_merge_lands_its_result(self) -> None:
        """Regression for #5854. The map lists the row beside what else lands the result."""
        muddled = ConditionTemplateFactory(name="Muddled")
        self.assertTrue(live.condition_map(muddled.pk).set_by_nothing)
        ConditionConditionInteractionFactory(
            condition=self.tipsy,
            other_condition=self.smitten,
            outcome=ConditionInteractionOutcome.MERGE,
            result_condition=muddled,
        )
        self.assertEqual(
            [(r.source.label, r.kind, r.lands) for r in live.setters_for_conditions([muddled])],
            [
                (
                    "Tipsy and Smitten",
                    "condition interaction",
                    "Muddled on the bearer, when two conditions merge or one transforms",
                )
            ],
        )

    def test_property_map_marks_the_condition_nothing_sets(self) -> None:
        combo = live.property_map(self.indulgence.pk)
        self.assertFalse(combo.set_by_nothing)
        self.assertFalse(combo.read_by_nothing)
        self.assertEqual(
            [line.unset_condition for line in combo.set_by if not line.setter], ["Smitten"]
        )

    def test_an_untouched_property_is_set_and_read_by_nothing(self) -> None:
        combo = live.property_map(self.lonely.pk)
        self.assertTrue(combo.set_by_nothing)
        self.assertTrue(combo.read_by_nothing)

    def test_condition_map_groups_readers_by_itself_then_each_property(self) -> None:
        combo = live.condition_map(self.tipsy.pk)
        self.assertEqual(
            [(g.heading, len(g.readers)) for g in combo.reader_groups],
            [("Tipsy", 2), ("Indulgence", 3)],
        )

    def test_a_condition_nothing_sets_or_reads(self) -> None:
        combo = live.condition_map(self.smitten.pk)
        self.assertTrue(combo.set_by_nothing)
        self.assertFalse(combo.read_by_nothing)  # its property is read
        unread = live.condition_map(ConditionTemplateFactory(name="Bored").pk)
        self.assertTrue(unread.read_by_nothing)

    def test_unknown_pk_is_none(self) -> None:
        self.assertIsNone(live.property_map(0))
        self.assertIsNone(live.condition_map(0))


class PersonalityCardSourcesTest(TestCase):
    """The four fields #5381 added: a card that gives a condition, a card's crashout row
    and the quirk config's Dismay link land their condition; a condition percent target
    reads the condition it names."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.spotless = ConditionTemplateFactory(name="Spotless")
        cls.dismay = ConditionTemplateFactory(name="Dismay")
        cls.card = DistinctionFactory(
            name="Somehow Always Spotless", granted_condition=cls.spotless
        )
        cls.hubris = DistinctionFactory(name="Hubris")
        DistinctionCrashoutCondition.objects.create(
            distinction=cls.hubris, condition=cls.dismay, amount=10, needs_goal_tag=True
        )
        cls.anger = DistinctionFactory(name="Anger Issues")
        DistinctionCrashoutCondition.objects.create(
            distinction=cls.anger, condition=cls.dismay, amount=1
        )
        QuirkConfig.objects.create(pk=SINGLETON_PK, dismay_condition=cls.dismay)

    def test_a_card_and_a_crashout_land_their_conditions(self) -> None:
        rows = live.setters_for_conditions([self.spotless, self.dismay])
        self.assertEqual(
            [(r.source.label, r.kind, r.lands) for r in rows],
            [
                ("Quirk config", "config", "Dismay on the roller, on any crashout"),
                ("Anger Issues", "distinction crashout", "Dismay on the holder, on any crashout"),
                (
                    "Hubris",
                    "distinction crashout",
                    "Dismay on the holder, on a failed roll about a goal",
                ),
                (
                    "Somehow Always Spotless",
                    "distinction",
                    "Spotless on its holder, once, when the distinction is gained",
                ),
            ],
        )
        # A crashout row links to the card that owns it.
        urls = {r.source.label: r.source.url for r in rows}
        self.assertEqual(
            urls["Hubris"], reverse("admin:arxii_distinction_change", args=[self.hubris.pk])
        )

    def test_each_condition_percent_target_reads_its_condition(self) -> None:
        for category in (
            CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
            CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
            CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
        ):
            condition_percent_target(category, self.dismay)
        does = sorted(
            r.does for r in live.readers_for_condition(self.dismay) if r.kind == "modifier target"
        )
        self.assertEqual(len(does), 3)
        self.assertTrue(does[0].startswith("build rate: scales every gain of it"))
        self.assertTrue(does[1].startswith("control percent: totalled"))
        self.assertTrue(does[2].startswith("penalty percent: scales each check penalty"))
