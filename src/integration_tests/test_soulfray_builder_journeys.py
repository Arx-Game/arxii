"""Journeys for the Soulfray Stage Builder: what a cast costs a caster at each stage.

The ladder has five stages. Fraying has its own two consequences and inherits two from a shared
pool; Tearing has nothing yet; Ripping has one; Sundering has one for each roll result; and a
Critical Failure at Unravelling can kill, which the Crossing at level 10 asks a caster to
approach (#4089).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from django.db import DatabaseError
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.models import ConsequencePool, ConsequencePoolEntry
from integration_tests.builder_pages import BuilderPageCase, ReviewedPageRules, StaffPage
from integration_tests.harness import template_fields
from web.admin.authoring.credit import stamp_reviewed
from web.admin.soulfray_builder.forms import BaseEffectFormSet
from web.admin.tests.soulfray_ladder import build_ladder, shared_pool, stock
from web.admin.tuning import required_content
from world.checks.constants import EffectType
from world.checks.factories import CheckTypeFactory, ConsequenceEffectFactory, ConsequenceFactory
from world.checks.models import Consequence, ConsequenceEffect
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionCheckModifier, ConditionStage, ConditionStageOnEntry
from world.conditions.types import AdvancementResistFailureKind
from world.magic.factories import (
    AudereMajoraThresholdFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models import SoulfrayConfig
from world.magic.services.soulfray import soulfray_ladder_summary
from world.mechanics.factories import PropertyFactory

if TYPE_CHECKING:
    from django.db.models import QuerySet


class SoulfrayStageBuilder(ReviewedPageRules, BuilderPageCase):
    form_id = "soulfray-stage-form"
    tables = (
        ConditionStage,
        ConditionStage.properties.through,
        ConditionStageOnEntry,
        ConditionCheckModifier,
        ConsequencePool,
        ConsequencePoolEntry,
        Consequence,
        ConsequenceEffect,
    )

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ladder = build_ladder()
        config = ensure_soulfray_config()
        config.resilience_check_type = CheckTypeFactory(name="Magical Endurance")
        config.save()
        shaken = ConditionTemplateFactory(name="Shaken")
        shut = PropertyFactory(name="shut to anima")
        common = shared_pool(ladder, ("Partial Success", "Success"))
        fraying = ladder.stage("Fraying")
        stock(fraying, ladder, tiers=("Critical Failure", "Failure"), parent=common)
        fraying.advancement_resist_failure_kind = AdvancementResistFailureKind.HOLD_OVERFLOW
        fraying.resist_check_type = CheckTypeFactory(name="Hold together")
        fraying.resist_difficulty_level = 4
        fraying.rounds_to_next = 3
        fraying.severity_multiplier = "1.50"
        fraying.save()
        fraying.properties.add(shut)
        ConditionStageOnEntry.objects.create(stage=fraying, condition=shaken, severity=2)
        ConditionCheckModifierFactory(
            condition=None,
            stage=fraying,
            check_type=config.resilience_check_type,
            modifier_value=-3,
        )
        slip = Consequence.objects.get(label="Fraying Failure")
        slip.theater = True
        slip.save()
        ConsequenceEffectFactory(
            consequence=slip,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=shaken,
            condition_severity=1,
        )
        stock(ladder.stage("Ripping"), ladder, tiers=("Failure",))
        stock(ladder.stage("Sundering"), ladder)
        stock(ladder.stage("Unravelling"), ladder, lethal_tier="Critical Failure")
        AudereMajoraThresholdFactory(
            boundary_level=10, minimum_warp_stage=ladder.stage("Sundering")
        )
        ConsequencePoolFactory(name="Unused pool")
        # Pools other parts of the game draw from: a technique, another condition, a trap's base.
        TechniqueFactory(clash_resolution_pool=ConsequencePoolFactory(name="Clash pool"))
        cls.numb_pk = ConditionStageFactory(
            condition=ConditionTemplateFactory(name="Poison"),
            stage_order=1,
            name="Numb",
            consequence_pool=ConsequencePoolFactory(name="Numb pool"),
        ).pk
        ConsequencePoolFactory(name="Trap", parent=ConsequencePoolFactory(name="Trap base"))
        cls.shaken_pk, cls.shut_pk = shaken.pk, shut.pk
        cls.tier_pks = {name: tier.pk for name, tier in ladder.outcomes.items()}
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.url = self.stage_url("Fraying")
        self.review_url = reverse("admin_soulfray_builder_review", args=[self.stage("Fraying").pk])

    @staticmethod
    def stage(name: str) -> ConditionStage:
        return ConditionStage.objects.get(name=name)

    @staticmethod
    def pool(name: str) -> ConsequencePool:
        return ConsequencePool.objects.get(name=name)

    def stage_url(self, name: str) -> str:
        return reverse("admin_soulfray_builder", args=[self.stage(name).pk])

    def edited_page(self) -> StaffPage:
        return self.open(self.url).fill("stage", description="The seams show.")

    def reviewed_rows(self) -> list[QuerySet]:
        own = Consequence.objects.filter(pool_entries__pool=self.pool("Soulfray - Fraying"))
        return [
            ConditionStage.objects.filter(name="Fraying"),
            ConsequencePool.objects.filter(name="Soulfray - Fraying"),
            own,
            ConsequenceEffect.objects.filter(consequence__in=own),
        ]

    def row(self, page: StaffPage, label: str) -> str:
        """The prefix of the table row that shows the consequence ``label``."""
        return page.row_of("rows", "consequence", Consequence.objects.get(label=label).pk)

    def add_consequence(self, page: StaffPage, tier: str, label: str, **values: Any) -> str:
        """Press "+ Add a consequence", and return the prefix of the new row's effects."""
        index = page.fields["rows-TOTAL_FORMS"][0]
        page.add_row("rows", outcome_tier=self.tier_pks[tier], label=label, **values)
        return self.new_row_effects(page, index)

    @staticmethod
    def new_row_effects(page: StaffPage, index: str) -> str:
        """Add the effects form the row "+ Add a consequence" clones carries for row ``index``."""
        effects = f"new{index}"
        cloned = template_fields(page.html, "empty-row-template", ("__prefix__", index))
        own = {name: value for name, value in cloned.items() if name.startswith(f"{effects}-")}
        page.fields.update(own)
        return effects

    @staticmethod
    def add_effect(page: StaffPage, effects: str, kind: str, **values: Any) -> None:
        """Press "Add an effect" in the row whose effects post under ``effects``."""
        count = int(page.fields[f"{effects}-TOTAL_FORMS"][0])
        # Every new row clones one template, which spells the row's prefix as a placeholder.
        if effects.startswith("new"):
            template, swaps = "empty-effect-new", [("new__prefix__", effects)]
        else:
            template, swaps = f"empty-effect-{effects}", []
        cloned = template_fields(page.html, template, *swaps, ("__prefix__", str(count)))
        typed = {"target": "self", "execution_order": count, "effect_type": kind, **values}
        for name, value in typed.items():
            field = f"{effects}-{count}-{name}"
            if field not in cloned:
                msg = f"the page's blank effect draws no {name!r} field"
                raise AssertionError(msg)
            cloned[field] = [str(value)]
        page.fields.update(cloned)
        page.fields[f"{effects}-TOTAL_FORMS"] = [str(count + 1)]

    @staticmethod
    def drawn_at(name: str) -> set[tuple[str, int]]:
        """What the game's resilience roll can draw at a stage, with each weight."""
        summary = next(one for one in soulfray_ladder_summary() if one.stage.name == name)
        return {(drawn.consequence.label, drawn.weight) for drawn in summary.consequences}

    def test_one_save_writes_the_stage_its_penalty_and_its_whole_consequence_pool(self) -> None:
        page = self.open(self.stage_url("Tearing"))
        # The new row's "Add an effect" button tells the page's script which template to clone.
        row_template = page.html.split('<template id="empty-row-template">')[1]
        self.assertIn(
            'data-new-row="1" data-template="empty-effect-new"',
            row_template.split("</template>")[0],
        )
        page.fill("stage", description="Your hands shake.", properties=[self.shut_pk])
        page.fill("onentry-0", condition=self.shaken_pk, severity=2)
        page.fill("penalty", modifier_value=-5)
        page.fill("pool", parent=self.pool("Soulfray - common").pk)
        effects = self.add_consequence(
            page, "Critical Failure", "The skin splits", weight=2, theater="on"
        )
        self.add_effect(
            page,
            effects,
            EffectType.APPLY_CONDITION,
            condition_template=self.shaken_pk,
            condition_severity=2,
        )
        self.add_effect(page, effects, EffectType.ADD_PROPERTY, property=self.shut_pk)

        saved = self.save(page, save_continue="Save and continue editing")

        self.assertIn("3 consequences reachable here; none can kill;", saved.text)
        self.assertIn("Apply Condition, self, Shaken sev 2", saved.text)
        stage = self.stage("Tearing")
        self.assertEqual(stage.description, "Your hands shake.")
        self.assertEqual([one.pk for one in stage.properties.all()], [self.shut_pk])
        entered = ConditionStageOnEntry.objects.get(stage=stage)
        self.assertEqual((entered.condition_id, entered.severity), (self.shaken_pk, 2))
        penalty = ConditionCheckModifier.objects.get(stage=stage)
        self.assertEqual(
            (penalty.check_type.name, penalty.modifier_value), ("Magical Endurance", -5)
        )
        self.assertEqual(
            (stage.consequence_pool.name, stage.consequence_pool.parent.name),
            ("Soulfray - Tearing", "Soulfray - common"),
        )
        self.assertEqual(
            self.drawn_at("Tearing"),
            {("The skin splits", 2), ("common Partial Success", 1), ("common Success", 1)},
        )
        split = Consequence.objects.get(label="The skin splits")
        self.assertEqual(
            (split.outcome_tier.name, split.theater, split.character_loss),
            ("Critical Failure", True, False),
        )
        sent = ConsequenceEffect.objects.filter(consequence=split).order_by("execution_order")
        self.assertEqual(
            [(one.effect_type, one.condition_severity, one.property_id) for one in sent],
            [(EffectType.APPLY_CONDITION, 2, None), (EffectType.ADD_PROPERTY, None, self.shut_pk)],
        )
        for credited in (stage, stage.consequence_pool, split, *sent):
            self.assertEqual(credited.written_by, self.writer)
        # The stage now has its consequences, so Required content stops listing it.
        self.assertNotIn("Tearing", required_content._probe_soulfray_stage_pools().missing)

    def test_a_shared_row_is_reweighted_or_dropped_here_and_never_rewritten(self) -> None:
        """Its wording and effects belong to every stage that shares it, whatever is posted."""
        shared = [Consequence, ConsequenceEffect]
        before = self.stored(shared)
        page = self.open(self.url)
        kept, dropped = self.row(page, "common Success"), self.row(page, "common Partial Success")
        page.fill(kept, weight=5).fill(dropped, remove="on")
        pk = Consequence.objects.get(label="common Success").pk
        self.assertNotIn(f"e{pk}-TOTAL_FORMS", page.fields)
        self.assertIn("<td>common Success</td>", page.html)
        self.assertNotIn('value="common Success"', page.html)
        for box in ("character_loss", "theater"):
            self.assertRegex(page.html, rf'<input[^>]*name="{kept}-{box}"[^>]*disabled')
        own_row = self.row(page, "Fraying Failure")
        for row, source in ((kept, "Soulfray - common"), (own_row, "this stage")):
            drawn = page.html.split(f'name="{row}-weight"')[1].split("</tr>")[0]
            self.assertIn(f"<td>{source}</td>", drawn)
        page.fields.update(
            {
                f"{kept}-label": ["Rewritten from here"],
                f"{kept}-outcome_tier": [str(self.tier_pks["Failure"])],
                f"{kept}-character_loss": ["on"],
                f"{kept}-theater": ["on"],
                f"e{pk}-TOTAL_FORMS": ["0"],
                f"e{pk}-INITIAL_FORMS": ["0"],
            }
        )
        # The page draws no effect editor for a shared row, so this effect is posted by hand.
        forged = {
            "target": "self",
            "execution_order": "0",
            "effect_type": EffectType.APPLY_CONDITION,
            "condition_template": str(self.shaken_pk),
            "condition_severity": "2",
        }
        page.fields.update({f"e{pk}-0-{name}": [value] for name, value in forged.items()})
        page.fields[f"e{pk}-TOTAL_FORMS"] = ["1"]

        saved = self.save(page, save_continue="Save and continue editing")

        own = {("Fraying Critical Failure", 3), ("Fraying Failure", 3)}
        self.assertEqual(self.drawn_at("Fraying"), {*own, ("common Success", 5)})
        self.assertEqual(self.stored(shared), before)
        self.assertIsNone(Consequence.objects.get(pk=pk).written_by)
        # The table shows the weight this stage draws the shared row at.
        self.assertEqual(saved.fields[f"{self.row(saved, 'common Success')}-weight"], ["5"])
        # The dropped row stays in the table, so it can be put back.
        self.save(saved.fill(self.row(saved, "common Partial Success"), remove=None))
        self.assertEqual(
            self.drawn_at("Fraying"),
            {*own, ("common Success", 5), ("common Partial Success", 1)},
        )

    def test_a_row_the_stage_owns_is_edited_and_a_removed_one_keeps_its_text(self) -> None:
        page = self.open(self.url)
        slip = Consequence.objects.get(label="Fraying Failure")
        page.fill(self.row(page, "Fraying Failure"), label="The thread slips", weight=4)
        page.fill(f"e{slip.pk}-0", condition_severity=3)
        self.add_effect(
            page,
            f"e{slip.pk}",
            EffectType.APPLY_CONDITION,
            condition_template=self.shaken_pk,
            condition_severity=5,
        )
        page.fill(self.row(page, "Fraying Critical Failure"), remove="on")
        # A blank added row is skipped. So is one that a refused save drew again with its Remove
        # box, whatever is in its effects.
        blank = page.fields["rows-TOTAL_FORMS"][0]
        page.add_row("rows")
        self.add_effect(page, self.new_row_effects(page, blank), EffectType.APPLY_CONDITION)
        unwanted = self.add_consequence(page, "Failure", "Never mind")
        self.add_effect(page, unwanted, EffectType.APPLY_CONDITION)
        page = self.refuse(page)
        page.fill(page.row_of("rows", "label", "Never mind"), remove="on")

        self.save(page)

        self.assertEqual(
            self.drawn_at("Fraying"),
            {("The thread slips", 4), ("common Partial Success", 1), ("common Success", 1)},
        )
        effects = ConsequenceEffect.objects.filter(consequence=slip)
        self.assertEqual(
            set(effects.values_list("condition_severity", "written_by")),
            {(3, self.writer.pk), (5, self.writer.pk)},
        )
        self.assertTrue(Consequence.objects.filter(label="Fraying Critical Failure").exists())
        self.assertFalse(Consequence.objects.filter(label="Never mind").exists())

    def test_a_new_row_that_arrives_without_an_effects_form_is_saved_with_none(self) -> None:
        """A row whose page drew no effect editor has no effects. That is no error."""
        page = self.open(self.stage_url("Tearing"))
        page.add_row("rows", outcome_tier=self.tier_pks["Failure"], label="The breath catches")
        self.assertFalse([name for name in page.fields if name.startswith("new")])

        self.save(page)

        row = ConsequencePoolEntry.objects.get(pool__name="Soulfray - Tearing").consequence
        self.assertEqual(row.label, "The breath catches")
        self.assertFalse(ConsequenceEffect.objects.filter(consequence=row).exists())

    def test_copied_rows_are_this_stages_own_with_their_effects(self) -> None:
        copy_from = f"?copy_from={self.stage('Fraying').pk}"
        empty = self.open(self.stage_url("Tearing"))
        self.assertIn(f'href="{copy_from}">Copy rows from Fraying', empty.html)
        page = self.open(f"{empty.url}{copy_from}")
        self.assertIn("copies 1 effect from Fraying", page.text)
        self.assertIn('value="Save and open Ripping"', page.html)

        landed = self.save(page, save_next="Save and open Ripping")

        self.assertEqual(landed.url, self.stage_url("Ripping"))
        self.assertEqual(
            self.drawn_at("Tearing"), {("Fraying Critical Failure", 3), ("Fraying Failure", 3)}
        )
        copied = ConsequencePoolEntry.objects.get(
            pool__name="Soulfray - Tearing", consequence__label="Fraying Failure"
        ).consequence
        self.assertEqual(Consequence.objects.filter(label="Fraying Failure").count(), 2)
        effect = ConsequenceEffect.objects.get(consequence=copied)
        self.assertEqual(
            (effect.effect_type, effect.condition_template_id, effect.written_by),
            (EffectType.APPLY_CONDITION, self.shaken_pk, self.writer),
        )

    def test_a_pool_that_the_rest_of_the_game_draws_from_cannot_be_taken_or_changed(self) -> None:
        """This page edits the pool it holds, so any other holder's draws would change too."""
        spare = self.pool("Unused pool").pk
        not_free = "Pick a Soulfray stage's pool or a pool nothing else uses"
        # Offered: a stage's pool or its shared parent, and a pool nothing else holds, which
        # Trap is although the pool it inherits from is held.
        html = self.open(self.stage_url("Tearing")).html
        select = re.search(r'<select name="pool-pool".*?</select>', html, re.DOTALL).group()
        # The database decides whether "common" sorts before "Fraying".
        self.assertCountEqual(
            re.findall(r"<option [^>]*>([^<]+)</option>", select),
            [
                "New pool",
                "Soulfray - Fraying",
                "Soulfray - Ripping",
                "Soulfray - Sundering",
                "Soulfray - Unravelling",
                "Soulfray - common",
                "Trap",
                "Unused pool",
            ],
        )
        for stage, picked, told in (
            ("Tearing", {"pool": "Clash pool", "parent": "Unused pool"}, not_free),
            ("Tearing", {"pool": "Numb pool", "parent": "Unused pool"}, not_free),
            ("Tearing", {"pool": "Trap base"}, not_free),
            ("Tearing", {"parent": "Soulfray - Fraying"}, "inheritance is one level deep"),
            ("Ripping", {"parent": "Soulfray - Ripping"}, "is not this stage's own pool"),
            (
                "Tearing",
                {"parent": "Soulfray - Ripping"},
                "Soulfray - Ripping is a Soulfray stage's own pool",
            ),
            (
                "Tearing",
                {"pool": "Soulfray - common"},
                "Soulfray - common is another Soulfray stage's shared parent",
            ),
            (
                "Tearing",
                {"pool": "Soulfray - Ripping", "parent": "Unused pool"},
                "Soulfray - Ripping is also used elsewhere",
            ),
        ):
            with self.subTest(stage=stage, picked=picked):
                page = self.open(self.stage_url(stage)).fill("stage", severity_threshold=99)
                page.fill("pool", **{name: self.pool(one).pk for name, one in picked.items()})
                self.assert_refused(page, told)

        # A free pool keeps its own parent unless this page is told to change it.
        self.save(self.open(self.url).fill("pool", pool=spare))
        self.assertEqual(self.stage("Fraying").consequence_pool_id, spare)
        self.assertIsNone(self.pool("Unused pool").parent)
        common = self.pool("Soulfray - common")
        self.save(self.open(self.url).fill("pool", parent=common.pk))
        self.assertEqual(self.pool("Unused pool").parent, common)
        # One save may take a free pool and give it a parent.
        other = ConsequencePoolFactory(name="Second spare")
        ripping = self.open(self.stage_url("Ripping"))
        self.save(ripping.fill("pool", pool=other.pk, parent=common.pk))
        self.assertEqual(self.stage("Ripping").consequence_pool_id, other.pk)
        self.assertEqual(self.pool("Second spare").parent, common)

    def test_a_save_that_cannot_be_right_is_refused_whole(self) -> None:
        homeless = self.open(self.stage_url("Tearing")).fill("stage", name="Renamed")
        self.add_consequence(homeless.fill("pool", new_name=""), "Failure", "Nowhere to go")
        wordless = self.open(self.stage_url("Tearing")).fill("stage", name="Renamed")
        self.add_consequence(wordless, "Failure", "")
        switched = self.edited_page().fill("pool", parent=self.pool("Unused pool").pk)
        switched.fill(self.row(switched, "Fraying Failure"), label="Edited")
        slip = Consequence.objects.get(label="Fraying Failure").pk
        switched.fill(f"e{slip}-0", condition_severity=4)

        for page, told in (
            (homeless, "Name the new pool: this save adds rows"),
            (wordless, "This field is required."),
            (switched, "Change the pool or its parent, or edit its rows, in one save; not both."),
        ):
            with self.subTest(told=told):
                self.assert_refused(page, told)

    def test_an_edit_to_a_table_that_moved_since_it_was_opened_is_refused(self) -> None:
        """Rows are matched by place, so an edit would land on another row's text."""
        common = self.pool("Soulfray - common")
        moved = "consequence table changed after the page was loaded"

        page = self.open(self.url)
        page.fill(self.row(page, "Fraying Failure"), label="Edited")
        late = ConsequencePoolEntryFactory(
            pool=common,
            consequence=ConsequenceFactory(
                outcome_tier_id=self.tier_pks["Critical Failure"], label="Arrived late"
            ),
        )
        self.assert_refused(page, moved)

        page = self.open(self.url)
        page.fill(self.row(page, "Fraying Failure"), label="Edited")
        late.is_excluded = True
        late.save()
        self.assert_refused(page, moved)

    def test_a_save_or_review_that_fails_part_way_leaves_every_reader_as_it_was(self) -> None:
        """A cast reads the stage, its pool and the rows from the same shared copies."""
        fraying = self.stage("Fraying")
        page = self.edited_page().fill("penalty", modifier_value=-7)
        page.fill("pool", parent=self.pool("Unused pool").pk)
        first = self.open(self.stage_url("Tearing")).fill("stage", severity_threshold=99)
        self.add_consequence(first, "Failure", "Never written")
        before, drawn = self.stored(self.tables), self.drawn_at("Fraying")

        for posted in (page, first):
            with (
                patch.object(BaseEffectFormSet, "save", side_effect=DatabaseError("boom")),
                self.assertRaises(DatabaseError),
            ):
                self.submit(posted)
        stamped = []

        def stamp_two_then_fail(*args: Any) -> None:
            if len(stamped) == 2:
                msg = "boom"
                raise DatabaseError(msg)
            stamped.append(args)
            stamp_reviewed(*args)

        with (
            patch(
                "web.admin.soulfray_builder.views.stamp_reviewed", side_effect=stamp_two_then_fail
            ),
            self.assertRaises(DatabaseError),
        ):
            self.client.post(self.review_url)

        self.assertEqual(len(stamped), 2)
        self.assertEqual(self.stored(self.tables), before)
        self.assertEqual(fraying.description, "PLACEHOLDER stage warning")
        self.assertEqual(fraying.consequence_pool.parent.name, "Soulfray - common")
        self.assertIsNone(fraying.reviewed_by)
        self.assertIsNone(fraying.consequence_pool.reviewed_by)
        self.assertEqual(self.drawn_at("Fraying"), drawn)
        self.assertEqual(self.stage("Tearing").severity_threshold, 6)
        self.assertIsNone(self.stage("Tearing").consequence_pool)
        held = {one.label for one in Consequence.get_all_cached_instances()}
        self.assertNotIn("Never written", held)
        pools = {one.name for one in ConsequencePool.get_all_cached_instances()}
        self.assertNotIn("Soulfray - Tearing", pools)

    def test_the_page_says_how_deadly_the_ladder_is(self) -> None:
        page = self.open(self.stage_url("Unravelling"))
        for line in (
            # Unravelling starts at 66; its one lethal row weighs 1 beside a row of 3.
            "Unravelling can kill. Non-lethal casts stop adding severity at 65, one short of it.",
            "First stage that can kill Unravelling, at 66",
            "Non-lethal casts stop at 65",
            "Checkpoint warns of death at Unravelling",
            "Chance a Critical Failure here kills: 1 in 4 by weight. Non-lethal casts never "
            "draw it.",
            "6 consequences reachable here; 1 can kill.",
            "Consequences 6 From the shared pool 0 Effects fired 0 Can kill Yes, 1 row",
            "Magical Endurance",
            "Spin the wheel: if any option for a roll result is ticked or can kill, a roll "
            "with that result spins the outcome wheel instead of just showing the result.",
            "OK: every roll result draws something here.",
            "OK: a stage can kill (Unravelling).",
            "Warn: 1 stage has no consequences yet.",
            "Warn: Sundering can be reached by a non-lethal cast and is one stage below a death "
            "stage. Check its warning text says so.",
        ):
            self.assertIn(line, page.text)
        # Each stage's bar is its threshold against the top one.
        widths = re.findall(r'sf-bar-fill[^"]*" style="width:(\d+)%"', page.html)
        self.assertEqual(widths, ["2", "9", "24", "55", "100"])
        self.assertIn("Unravelling (open)", page.text)
        # Only one stage is open, only one is a step below a death, and only one result kills.
        for once in ("(open)", "can be reached by a non-lethal cast", "here kills:"):
            self.assertEqual(page.text.count(once), 1, once)
        self.assertIn(
            "Crossings that need this stage level 10 threshold",
            self.open(self.stage_url("Sundering")).text,
        )

        # A stage reached by time and not by severity sets no cap.
        timed = self.save(
            page.fill("stage", severity_threshold=""), save_continue="Save and continue editing"
        )
        self.assertIn("Non-lethal casts stop at no cap", timed.text)
        self.assertIn('style="width:0%"', timed.html)

        lethal = self.row(timed, "Unravelling death")
        self.save(timed.fill(lethal, character_loss=None))
        empty = self.open(self.stage_url("Tearing"))
        for line in (
            'No stage can kill yet. The Required-content row "Some Soulfray stage can kill" '
            "stays red.",
            "No consequences yet: a caster here gains severity and nothing happens.",
            "Warn: no Soulfray stage can kill. Soulfray is meant to be able to.",
            "Warn: this stage has no consequences; a caster here gains severity and nothing "
            "happens.",
            "First stage that can kill none",
            "Non-lethal casts stop at no cap",
            "Crossings that need this stage none",
        ):
            self.assertIn(line, empty.text)

        fraying = self.pool("Soulfray - Fraying").pk
        shared = self.save(
            empty.fill("pool", pool=fraying, parent=self.pool("Soulfray - common").pk),
            save_continue="Save and continue editing",
        )
        for line in (
            "This pool is also Fraying's pool; an edit here changes that stage too.",
            "4 consequences reachable here; none can kill; Critical Success draws nothing at "
            "this stage.",
            "OK: the pool has consequences, so this stage does something.",
            "Warn: no consequence for Critical Success at this stage.",
            "Consequences 4 From the shared pool 2 Effects fired 1 Can kill No",
            "OK: every stage has consequences.",
        ):
            self.assertIn(line, shared.text)

        for name in ("Ripping", "Sundering"):
            emptied = self.stage(name)
            emptied.consequence_pool = None
            emptied.save()
        self.assertIn(
            "Warn: 2 stages have no consequences yet.", self.open(self.stage_url("Tearing")).text
        )

    def test_a_review_of_one_stage_leaves_the_shared_rows_unreviewed(self) -> None:
        self.client.post(self.review_url)

        self.assertIsNotNone(self.stage("Fraying").reviewed_by)
        self.assertIsNone(Consequence.objects.get(label="common Success").reviewed_by)

    def test_only_the_soulfray_conditions_own_stages_open_here(self) -> None:
        numb = reverse("admin_soulfray_builder", args=[self.numb_pk])
        self.assertEqual(self.client.get(numb).status_code, 404)
        self.assertEqual(self.client.post(numb, {}).status_code, 404)
        pick = reverse("admin_soulfray_builder_pick")
        tearing = self.stage("Tearing").pk
        self.assertRedirects(self.client.get(pick, {"pk": tearing}), self.stage_url("Tearing"))
        for other in ({}, {"pk": self.numb_pk}, {"pk": 999999}):
            self.assertEqual(self.client.get(pick, other).status_code, 400)
        index = reverse("admin_soulfray_builder_index")
        self.assertRedirects(self.client.get(index), self.url)

        # With no condition named as Soulfray, no stage is a Soulfray stage.
        config = SoulfrayConfig.objects.get()
        config.condition = None
        config.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        sent = self.client.get(index, follow=True)
        self.assertRedirects(sent, reverse("admin_authoring"))
        self.assertContains(sent, "No Soulfray stages exist yet.")
