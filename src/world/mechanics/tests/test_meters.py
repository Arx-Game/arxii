"""Author a new struggle and change its rules without touching game code."""

from dataclasses import replace

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from flows.consts import FlowActionChoices
from flows.factories import FlowStepDefinitionFactory
from world.mechanics.meters import (
    MeterSpec,
    Rule,
    advance,
    available,
    definition,
    preview,
    project,
)
from world.mechanics.meters.admin import describe
from world.mechanics.meters.models import (
    MeterDefinition,
    MeterDraftEffect,
    MeterFiredRule,
    MeterReceipt,
    MeterState,
)
from world.mechanics.meters.publication import ensure_defaults, presets, publish, write_draft
from world.mechanics.meters.runtime import _state, clock_event

GRIP = MeterSpec(
    "sample",
    "example",
    "Hold",
    0,
    10,
    5,
    (
        Rule("pull", "amount", role="ally", rounds=1, seconds=60),
        Rule("cross", threshold=8, direction="up", once=True, effects=("warn",)),
        Rule("upper", effects=("pin",), reset=5),
        Rule("lower", effects=("free",), close=True),
    ),
)


class MeterTests(TestCase):
    def setUp(self):
        self.owner = MeterDefinition.objects.create(key=GRIP.key)
        write_draft(self.owner, GRIP)
        self.revision = publish(self.owner)

    def move(self, value=5, amount=2, **kwargs):
        return advance(
            self.owner, GRIP.key, "pull", value, role="ally", facts={"amount": amount}, **kwargs
        )

    def test_preview_is_pure(self):
        with self.assertNumQueries(0):
            summary = describe(
                GRIP, {"event": "pull", "value": 5, "role": "ally", "facts": {"amount": 6}}
            )
        self.assertIn("warn, pin", summary)
        self.assertFalse(MeterState.objects.exists())

    def test_a_repeat_read_costs_no_queries(self):
        """Regression for #5495: a meter read was two queries per owner every time."""
        self.move(round_number=1)
        project(self.owner, GRIP.key, 5)
        other = MeterDefinition.objects.create(key="unmoved")
        write_draft(other, replace(GRIP, key="unmoved"))
        publish(other)
        project(other, "unmoved", 5)
        with self.assertNumQueries(0):
            project(self.owner, GRIP.key, 5)
            definition(other, "unmoved")
            project(other, "unmoved", 5)

    def test_a_new_move_is_seen_by_the_next_read(self):
        """A meter read as having no state sees the state its first move creates."""
        self.assertIsNone(_state(self.owner, GRIP.key, ""))
        self.move(round_number=1)
        self.assertIsNotNone(_state(self.owner, GRIP.key, ""))

    def test_replay_clock_and_crossing(self):
        self.assertEqual(self.move(7, round_number=1, token="one").effects, ("warn",))
        self.assertFalse(self.move(7, round_number=2, token="one").allowed)
        self.assertFalse(available(self.owner, GRIP.key, "pull", role="ally", round_number=1))
        result = self.move(9, round_number=2)
        self.assertEqual((result.raw, result.value, result.effects), (11, 5, ("pin",)))
        self.assertEqual(self.move(7, round_number=3).effects, ())
        self.assertEqual(MeterReceipt.objects.count(), 3)
        self.assertEqual(MeterFiredRule.objects.get().rule.position, 1)
        applied = MeterReceipt.objects.get(token="one").applied.select_related("rule")
        self.assertEqual([row.rule.position for row in applied], [0, 1])

    def test_pin_revision_and_roll_back_failed_effect(self):
        self.move(round_number=1)
        revised = replace(
            GRIP, rules=(Rule("pull", -5), Rule("lower", effects=("alarm",), close=True))
        )
        write_draft(self.owner, revised)
        publish(self.owner)
        self.assertEqual(self.move(round_number=2).value, 7)
        with self.assertRaises(ValidationError):
            self.move(slot="other", operations={})
        self.assertEqual(MeterState.objects.count(), 1)
        result = self.move(slot="other")
        self.assertEqual(result.effects, ("alarm",))
        self.assertTrue(result.closed)
        self.assertFalse(self.move(slot="other").allowed)

    def test_all_defaults_round_trip(self):
        ensure_defaults()
        for spec in presets():
            with self.subTest(key=spec.key):
                restored = MeterSpec.load(spec.data())
                self.assertEqual(restored.data(), spec.data())
                row = MeterDefinition.objects.get(key=spec.key)
                self.assertEqual(row.to_spec().data(), spec.data())
                self.assertEqual(row.published.spec.data(), spec.data())
                self.assertEqual(
                    project(
                        self.owner,
                        spec.key,
                        5,
                        facts={
                            "maximum": 10,
                            "threshold": 10,
                            "opposition": 10,
                            "floor_value": 0,
                            "ceiling": 10,
                        },
                    )["label"],
                    spec.label,
                )

    def test_invalid_inputs_fail_closed(self):
        for expr in ("actor.name", "unknown(1)", "1 / 0", "[1]", "2 ** 3"):
            with self.subTest(expr=expr), self.assertRaises(ValidationError):
                preview(replace(GRIP, rules=(Rule("pull", expr),)), "pull", 5)
        self.assertFalse(preview(GRIP, "pull", 5, role="outsider").allowed)

    def test_admin_publishes_saved_draft_and_previews_without_moving(self):
        staff = get_user_model().objects.create_superuser(
            username="meter-staff", email="staff@example.org", password="local"
        )
        self.client.force_login(staff)
        edit = reverse("admin:arxii_meterdefinition_change", args=[self.owner.pk])
        rule = self.owner.draft_rules.get(event="pull")
        form = {
            "family": GRIP.family,
            "label": GRIP.label,
            "low": "0",
            "high": "10",
            "start": "5",
            "two_way": "on",
            "lower_label": "",
            "upper_label": "",
            "duration_seconds": "0",
            "duration_rounds": "0",
            "tick_seconds": "0",
            "tick_rounds": "0",
            "preview_event": "pull",
            "preview_value": "5",
            "preview_role": "ally",
            "draft_rules-TOTAL_FORMS": "1",
            "draft_rules-INITIAL_FORMS": "1",
            "draft_rules-0-id": str(rule.pk),
            "draft_rules-0-definition": str(self.owner.pk),
            "draft_rules-0-position": "0",
            "draft_rules-0-event": "pull",
            "draft_rules-0-role": "ally",
            "draft_rules-0-when": "True",
            "draft_rules-0-delta": "amount * 2",
            "draft_rules-0-threshold": "",
            "draft_rules-0-direction": "both",
            "preview_facts-TOTAL_FORMS": "1",
            "preview_facts-INITIAL_FORMS": "0",
            "preview_facts-0-definition": str(self.owner.pk),
            "preview_facts-0-name": "amount",
            "preview_facts-0-value": "3",
            "_continue": "Save",
        }
        response = self.client.post(edit, form, follow=True)
        self.assertContains(response, "warn, pin")
        self.assertContains(response, "Published")
        self.assertFalse(MeterReceipt.objects.exists())
        response = self.client.post(
            reverse("admin:arxii_meterdefinition_changelist"),
            {"action": "publish_drafts", "_selected_action": [self.owner.pk]},
            follow=True,
        )
        self.assertContains(response, "Published for new meters")
        self.assertEqual(self.move(amount=3).effects, ("warn", "pin"))

    def test_published_flow_stays_frozen_off_grid(self):
        step = FlowStepDefinitionFactory(
            action=FlowActionChoices.SET_CONTEXT_VALUE,
            variable_name="value",
            parameters={"attribute": "test", "value": True},
        )
        write_draft(
            self.owner,
            replace(GRIP, rules=(Rule("pull", 1, effects=(f"flow:{step.flow.name}",)),)),
        )
        publish(self.owner)
        step.variable_name = "missing"
        step.save()
        self.assertEqual(self.move().value, 6)

    def test_clock_replay_and_expiry_precedence(self):
        spec = replace(
            GRIP,
            tick_rounds=2,
            duration_rounds=4,
            rules=(*GRIP.rules, Rule("tick", -1), Rule("expire", close=True)),
        )
        write_draft(self.owner, spec)
        publish(self.owner)
        self.move(round_number=0)
        state = MeterState.objects.get()
        self.assertIsNone(clock_event(state, spec, 1, state.started_at))
        self.assertEqual(clock_event(state, spec, 2, state.started_at), ("tick", "round-1"))
        self.assertEqual(clock_event(state, spec, 4, state.started_at), ("expire", "expiry"))

    def test_provisioning_preserves_staff_work(self):
        ensure_defaults()
        row = MeterDefinition.objects.get(key="grip")
        old = row.published_id
        row.label = "Staff draft"
        row.save()
        ensure_defaults()
        row.refresh_from_db()
        self.assertEqual(row.published_id, old)
        self.assertEqual(row.label, "Staff draft")

    def test_invalid_editor_changes_leave_the_current_revision_alone(self):
        ensure_defaults()
        row = MeterDefinition.objects.get(key="grip")
        current = row.published_id
        MeterDraftEffect.objects.create(rule=row.draft_rules.first(), operation="typo")
        with self.assertRaises(ValidationError):
            publish(row)
        row.refresh_from_db()
        self.assertEqual(row.published_id, current)
        with self.assertRaises(ValidationError):
            replace(GRIP, low="12", high="10").validate()
