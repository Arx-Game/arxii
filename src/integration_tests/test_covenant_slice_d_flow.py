"""End-to-end integration test for Covenants Slice D.

Exercises the full pipeline:
  legend creation → credit fan-out → view refresh → covenant level recompute
  → narrative message delivery.
"""

from __future__ import annotations

from django.test import TestCase, tag

from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantLevelThresholdFactory,
    CovenantRoleFactory,
)
from world.narrative.constants import NarrativeCategory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import CovenantLegendCredit, CovenantLegendSummary, LegendEntry
from world.societies.services import create_legend_event, refresh_legend_views
from world.stories.constants import EraStatus, StoryScope
from world.stories.factories import (
    EraFactory,
    StoryFactory,
)


def _ensure_active_era():
    """Return an active Era, creating one if none exists."""
    from world.stories.models import Era

    active = Era.objects.get_active()
    if active is None:
        return EraFactory(status=EraStatus.ACTIVE)
    return active


# The legend-summary materialized views only exist on Postgres; the SQLite
# tier has no societies_covenantlegendsummary table.
@tag("postgres")
class CovenantSliceDFlowIntegrationTest(TestCase):
    """End-to-end exercise of the Slice D loop.

    Asserts the entire pipeline: legend → credit fan-out → view refresh →
    covenant level recompute → narrative message delivery.
    """

    def test_full_legend_to_level_up_flow(self) -> None:
        # ===== Phase 1: Setup =====
        _ensure_active_era()

        # Level thresholds (small numbers for the test)
        CovenantLevelThresholdFactory(level=1, required_legend=0)
        CovenantLevelThresholdFactory(level=2, required_legend=100)
        CovenantLevelThresholdFactory(level=3, required_legend=300)

        # Two engaged members in one covenant
        covenant = CovenantFactory()
        parent_role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
        member1 = CharacterCovenantRoleFactory(
            covenant=covenant,
            covenant_role=parent_role,
            engaged=True,
        )
        member2 = CharacterCovenantRoleFactory(
            covenant=covenant,
            covenant_role=parent_role,
            engaged=True,
        )

        # Invalidate cached handlers so the fan-out sees the current state.
        member1.character_sheet.character.covenant_roles.invalidate()
        member2.character_sheet.character.covenant_roles.invalidate()

        # ===== Phase 2: A deed worth 150 to each member =====
        # What a deed is worth is the pricing seam's business (#4599); this flow starts from
        # the minted deeds and follows the covenant's credit, level and message.
        story = StoryFactory(
            scope=StoryScope.CHARACTER,
            character_sheet=member1.character_sheet,
        )
        create_legend_event(
            "The covenant's first stand",
            LegendSourceTypeFactory(name="story"),
            150,
            [member1.character_sheet.primary_persona, member2.character_sheet.primary_persona],
            story=story,
        )

        # ===== Phase 4: Assertions on legend creation =====
        # Two LegendEntry rows (one per participant persona)
        entries = LegendEntry.objects.filter(
            persona__character_sheet__in=[
                member1.character_sheet,
                member2.character_sheet,
            ]
        )
        self.assertEqual(entries.count(), 2, "Expected 2 LegendEntry rows (one per participant)")

        # CovenantLegendCredit fan-out: one credit per (entry, covenant)
        # Both engaged members credit the same covenant → 2 credits total
        credit_qs = CovenantLegendCredit.objects.filter(covenant=covenant)
        self.assertEqual(
            credit_qs.count(),
            2,
            "Expected 2 CovenantLegendCredit rows (one per engaged member's entry)",
        )

        # ===== Phase 5: Assert materialized view + covenant level =====
        refresh_legend_views()
        summary = CovenantLegendSummary.objects.get(pk=covenant.pk)
        # 2 entries × 150 base_value = 300
        self.assertEqual(
            summary.legend_total,
            300,
            f"Expected CovenantLegendSummary.legend_total == 300, got {summary.legend_total}",
        )

        covenant.refresh_from_db()
        self.assertEqual(
            covenant.level,
            3,
            f"Expected covenant.level == 3 (crossed 300 threshold), got {covenant.level}",
        )

        # ===== Phase 6: Assert NarrativeMessage delivery =====
        msgs = NarrativeMessage.objects.filter(category=NarrativeCategory.COVENANT)
        self.assertGreaterEqual(msgs.count(), 1, "Expected at least one COVENANT NarrativeMessage")
        msg = msgs.latest("id")
        self.assertIn(
            covenant.name,
            msg.body,
            f"Expected covenant name '{covenant.name}' in NarrativeMessage body",
        )
        self.assertIn(
            "level 3",
            msg.body.lower(),
            "Expected 'level 3' in NarrativeMessage body",
        )

        delivery_sheets = set(
            NarrativeMessageDelivery.objects.filter(message=msg).values_list(
                "recipient_character_sheet_id", flat=True
            )
        )
        self.assertIn(
            member1.character_sheet_id,
            delivery_sheets,
            "Expected member1 to receive the covenant level-up message",
        )
        self.assertIn(
            member2.character_sheet_id,
            delivery_sheets,
            "Expected member2 to receive the covenant level-up message",
        )
