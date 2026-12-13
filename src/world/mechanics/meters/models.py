"""Editable drafts, append-only publications and clocks. Values stay on domain owners.

A draft is the definition row plus its rule rows. Publishing copies them into an immutable
revision (same columns, its own rule rows) and clones any flow a rule names, so later edits
to the live flow never reach a revision a running meter has pinned.
"""

from collections import defaultdict
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.functional import cached_property

from core.models import ArxSharedMemoryModel
from flows.models.flows import FlowDefinition

from .constants import Direction
from .engine import MeterSpec, Rule
from .expressions import MAX_LENGTH, formula_value

FLOW_PREFIX = "flow:"
RULE_FORMULAS = ("delta", "when", "cost", "difficulty")
RULE_OPTIONAL_FORMULAS = ("threshold", "reset")
RULE_PLAIN = (
    "event",
    "role",
    "seconds",
    "rounds",
    "poses",
    "priority",
    "once",
    "direction",
    "close",
    "shared",
    "clock",
    "carry",
)
CONFIG_FIELDS = (
    "family",
    "label",
    "low",
    "high",
    "start",
    "two_way",
    "lower_label",
    "upper_label",
    "duration_seconds",
    "duration_rounds",
    "tick_seconds",
    "tick_rounds",
)


class MeterConfig(models.Model):
    """The range, labels and timing of a meter. Its rules are rows of the concrete model."""

    family = models.CharField(max_length=60, blank=True)
    label = models.CharField(max_length=120, blank=True, help_text="The short name players see.")
    low = models.CharField(max_length=MAX_LENGTH, default="0", help_text="A number or formula.")
    high = models.CharField(max_length=MAX_LENGTH, default="10", help_text="A number or formula.")
    start = models.CharField(max_length=MAX_LENGTH, default="5", help_text="A number or formula.")
    two_way = models.BooleanField(default=True)
    lower_label = models.CharField(max_length=120, blank=True)
    upper_label = models.CharField(max_length=120, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    duration_rounds = models.PositiveIntegerField(default=0)
    tick_seconds = models.PositiveIntegerField(default=0)
    tick_rounds = models.PositiveIntegerField(default=0)

    class Meta:
        abstract = True

    def config_values(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in CONFIG_FIELDS}

    def to_spec(self, rows=None) -> MeterSpec:
        """Build and validate the meter these rows describe. Raises ValidationError.

        ``rows`` is the result of ``rule_rows()`` when the caller already read it.
        """
        spec = self.build_spec(rows or self.rule_rows())
        spec.validate()
        return spec

    def build_spec(self, rows) -> MeterSpec:
        rules, effects = rows
        return MeterSpec(
            key=self.meter_key,
            low=formula_value(self.low),
            high=formula_value(self.high),
            start=formula_value(self.start),
            rules=tuple(
                rule.to_rule(tuple(effect.spec_name() for effect in effects[rule.pk]))
                for rule in rules
            ),
            **{k: v for k, v in self.config_values().items() if k not in {"low", "high", "start"}},
        )

    def rule_rows(self) -> tuple[list["MeterRuleColumns"], dict[int, list["MeterEffectColumns"]]]:
        raise NotImplementedError

    @property
    def meter_key(self) -> str:
        raise NotImplementedError


class MeterRuleColumns(models.Model):
    """One rule. The position is its identity inside a meter: milestones and receipts use it."""

    position = models.PositiveSmallIntegerField(default=0)
    event = models.CharField(max_length=60)
    delta = models.CharField(max_length=MAX_LENGTH, default="0")
    when = models.CharField(max_length=MAX_LENGTH, default="True")
    role = models.CharField(max_length=60, blank=True)
    seconds = models.PositiveIntegerField(default=0)
    rounds = models.PositiveIntegerField(default=0)
    poses = models.PositiveIntegerField(default=0)
    priority = models.IntegerField(default=0)
    once = models.BooleanField(default=False)
    threshold = models.CharField(max_length=MAX_LENGTH, blank=True)
    direction = models.CharField(max_length=10, choices=Direction.choices, default=Direction.BOTH)
    reset = models.CharField(max_length=MAX_LENGTH, blank=True)
    close = models.BooleanField(default=False)
    carry = models.BooleanField(default=False)
    shared = models.BooleanField(default=False)
    clock = models.CharField(max_length=60, blank=True)
    cost = models.CharField(max_length=MAX_LENGTH, default="0")
    difficulty = models.CharField(max_length=MAX_LENGTH, default="0")

    class Meta:
        abstract = True
        ordering = ("position", "pk")

    def __str__(self):
        return f"{self.position + 1}. {self.event} {self.role}".strip()

    def rule_values(self) -> dict[str, Any]:
        """The columns a copy of this rule shares, formulas as stored."""
        return {
            name: getattr(self, name)
            for name in (*RULE_FORMULAS, *RULE_OPTIONAL_FORMULAS, *RULE_PLAIN)
        }

    def to_rule(self, effects: tuple[str, ...] = ()) -> Rule:
        values = {name: formula_value(getattr(self, name)) for name in RULE_FORMULAS}
        for name in RULE_OPTIONAL_FORMULAS:
            text = getattr(self, name)
            values[name] = formula_value(text) if text else None
        values.update({name: getattr(self, name) for name in RULE_PLAIN})
        return Rule(effects=effects, **values)

    def clean(self):
        self.to_rule().validate()


class MeterEffectColumns(models.Model):
    """One effect of a rule, in order: a registered operation, or a flow the rule runs."""

    position = models.PositiveSmallIntegerField(default=0)
    operation = models.CharField(
        max_length=120, blank=True, help_text="A registered operation for this meter family."
    )

    class Meta:
        abstract = True
        ordering = ("position", "pk")

    def spec_name(self) -> str:
        return f"{FLOW_PREFIX}{self.flow.name}" if self.flow_id else self.operation

    def clean(self):
        if bool(self.operation) == bool(self.flow_id):
            msg = "Name an operation or choose a flow, not both and not neither."
            raise ValidationError(msg)


def effect_constraint(prefix: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=(
            models.Q(operation="", flow__isnull=False)
            | (models.Q(flow__isnull=True) & ~models.Q(operation=""))
        ),
        name=f"{prefix}_effect_operation_xor_flow",
    )


def _rows(rule_model, effect_model, **parent):
    rules = list(rule_model.objects.filter(**parent))
    effects = defaultdict(list)
    for effect in effect_model.objects.filter(rule__in=rules).select_related("flow"):
        effects[effect.rule_id].append(effect)
    return rules, effects


class MeterDefinition(MeterConfig, ArxSharedMemoryModel):
    """The draft staff edit. Publish it to start using it."""

    key = models.SlugField(max_length=120, unique=True)
    published = models.ForeignKey(
        "MeterRevision", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    preview_event = models.CharField(max_length=60, blank=True)
    preview_value = models.FloatField(default=0)
    preview_role = models.CharField(max_length=60, blank=True)
    preview_start = models.BooleanField(default=False)

    def __str__(self):
        return self.key

    @property
    def meter_key(self) -> str:
        return self.key

    def rule_rows(self):
        return _rows(MeterDraftRule, MeterDraftEffect, definition=self)

    def preview_inputs(self) -> dict[str, Any]:
        """Keyword arguments for ``preview``; empty until staff choose an event."""
        if not self.preview_event:
            return {}
        return {
            "event": self.preview_event,
            "value": self.preview_value,
            "role": self.preview_role,
            "start": self.preview_start,
            "facts": {fact.name: fact.value for fact in self.preview_facts.all()},
        }

    def clean(self):
        if self.published_id and self.published.definition_id != self.pk:
            msg = "Choose a revision of this preset."
            raise ValidationError(msg)


class MeterDraftRule(MeterRuleColumns, ArxSharedMemoryModel):
    definition = models.ForeignKey(
        MeterDefinition, on_delete=models.CASCADE, related_name="draft_rules"
    )


class MeterDraftEffect(MeterEffectColumns, ArxSharedMemoryModel):
    rule = models.ForeignKey(MeterDraftRule, on_delete=models.CASCADE, related_name="effects")
    flow = models.ForeignKey(
        FlowDefinition,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="A saved flow to run. Publishing freezes a copy of its steps.",
    )

    class Meta(MeterEffectColumns.Meta):
        constraints = [effect_constraint("meterdraft")]


class MeterPreviewFact(ArxSharedMemoryModel):
    """A number the preview supplies, such as the amount of damage."""

    definition = models.ForeignKey(
        MeterDefinition, on_delete=models.CASCADE, related_name="preview_facts"
    )
    name = models.CharField(max_length=60)
    value = models.FloatField()

    class Meta:
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(fields=("definition", "name"), name="unique_meter_preview_fact")
        ]

    def __str__(self):
        return f"{self.name} = {self.value}"


class MeterRevision(MeterConfig, ArxSharedMemoryModel):
    """An immutable publication. Running meters keep the revision they started with."""

    definition = models.ForeignKey(
        MeterDefinition, on_delete=models.PROTECT, related_name="revisions"
    )
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.definition.key} / revision {self.pk}"

    @property
    def meter_key(self) -> str:
        return self.definition.key

    def rule_rows(self):
        return _rows(MeterRevisionRule, MeterRevisionEffect, revision=self)

    @cached_property
    def loaded(
        self,
    ) -> tuple[MeterSpec, tuple["MeterRevisionRule", ...], dict[str, FlowDefinition]]:
        """The rules, their rows by position and the frozen flows, read once per revision.

        A revision never changes after publication, so what it reads stays true.
        """
        rows = self.rule_rows()
        rules, effects = rows
        flows = {
            effect.spec_name(): effect.flow
            for rule in rules
            for effect in effects[rule.pk]
            if effect.flow_id
        }
        return self.to_spec(rows), tuple(rules), flows

    @property
    def spec(self) -> MeterSpec:
        return self.loaded[0]

    @property
    def rules(self) -> tuple["MeterRevisionRule", ...]:
        return self.loaded[1]

    @property
    def flows(self) -> dict[str, FlowDefinition]:
        return self.loaded[2]


class MeterRevisionRule(MeterRuleColumns, ArxSharedMemoryModel):
    revision = models.ForeignKey(MeterRevision, on_delete=models.PROTECT, related_name="rule_set")

    class Meta(MeterRuleColumns.Meta):
        constraints = [
            models.UniqueConstraint(fields=("revision", "position"), name="unique_meter_rule_slot")
        ]


class MeterRevisionEffect(MeterEffectColumns, ArxSharedMemoryModel):
    rule = models.ForeignKey(MeterRevisionRule, on_delete=models.PROTECT, related_name="effects")
    flow = models.ForeignKey(
        FlowDefinition,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="The frozen copy of the flow, made when the revision was published.",
    )

    class Meta(MeterEffectColumns.Meta):
        constraints = [effect_constraint("meterrevision")]


class MeterState(ArxSharedMemoryModel):
    owner_type = models.CharField(max_length=160)
    owner_id = models.CharField(max_length=128)
    slot = models.CharField(max_length=160)
    revision = models.ForeignKey(MeterRevision, on_delete=models.PROTECT)
    started_at = models.DateTimeField(auto_now_add=True)
    first_round = models.IntegerField(null=True)
    closed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("owner_type", "owner_id", "slot"), name="unique_meter_owner_slot"
            )
        ]


class MeterFiredRule(ArxSharedMemoryModel):
    """A once-only rule this meter has already used."""

    state = models.ForeignKey(MeterState, on_delete=models.CASCADE, related_name="fired_rules")
    rule = models.ForeignKey(MeterRevisionRule, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=("state", "rule"), name="unique_meter_fired")]


class MeterReceipt(ArxSharedMemoryModel):
    state = models.ForeignKey(MeterState, on_delete=models.CASCADE, related_name="receipts")
    token = models.CharField(max_length=255)
    clock = models.CharField(max_length=160)
    actor = models.CharField(max_length=160)
    at = models.DateTimeField(auto_now_add=True)
    round_number = models.IntegerField(null=True)
    pose = models.IntegerField(null=True)
    before = models.FloatField()
    value = models.FloatField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("state", "token"), name="unique_meter_input")
        ]
        indexes = [models.Index(fields=("state", "clock", "-at"), name="meter_clock_index")]


class MeterReceiptRule(ArxSharedMemoryModel):
    """A rule one input applied, in the order it applied."""

    receipt = models.ForeignKey(MeterReceipt, on_delete=models.CASCADE, related_name="applied")
    rule = models.ForeignKey(MeterRevisionRule, on_delete=models.PROTECT, related_name="+")
    order = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ("order",)
        constraints = [
            models.UniqueConstraint(fields=("receipt", "order"), name="unique_meter_applied")
        ]
