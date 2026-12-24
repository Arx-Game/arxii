from typing import cast

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.functional import cached_property

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.shared_rows import SharedRows
from flows.constants import EventName
from flows.filters.validator import validate_filter_schema
from flows.flow_event import FlowEvent
from flows.helpers.logic import resolve_self_placeholders
from flows.models.flows import FlowDefinition
from world.contributors.models import CreditedContent


class TriggerDefinition(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Reusable template describing when to launch another flow.

    ``base_filter_condition`` allows simple equality checks against event data to
    decide if the trigger should fire. For example, given an ``examined`` event::

        TriggerDefinition(
            name="on examine at me",
            event_name=EventName.EXAMINED,
            flow_definition=response_flow,
            base_filter_condition={"target": 5},
        )

    A trigger based on this definition will only activate when the ``examined``
    event's ``target`` equals ``5`` (the object's primary key).
    """

    name = models.CharField(max_length=255, unique=True)
    event_name = models.CharField(
        max_length=64,
        choices=EventName.choices,
        help_text="The event name this trigger listens for.",
    )
    flow_definition = models.ForeignKey(
        FlowDefinition,
        on_delete=models.CASCADE,
        help_text="The flow to execute when this trigger activates.",
    )
    base_filter_condition = models.JSONField(
        blank=True,
        null=True,
        help_text="Base JSON condition to filter when this trigger is valid.",
    )
    description = models.TextField(
        blank=True,
        null=True,
        help_text="Optional description of the trigger.",
    )
    priority = models.IntegerField(
        default=0,
        help_text="Higher priority triggers fire first.",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    cached_installing_templates = SharedRows("installing_templates")

    class Meta:
        app_label = "arxii"

    def clean(self) -> None:
        super().clean()
        if self.base_filter_condition:
            validate_filter_schema(
                self.base_filter_condition,
                event_name=self.event_name,
            )

    def matches_event(self, event: FlowEvent, obj: object = None) -> bool:
        conditions = resolve_self_placeholders(
            cast(dict[str, object] | None, self.base_filter_condition),
            obj,
        )
        return self.event_name == event.event_type and event.matches_conditions(
            conditions,
        )

    def __str__(self) -> str:
        return str(self.name)


class Trigger(SharedMemoryModel):
    """Represents an active trigger on an object, based on a TriggerDefinition."""

    trigger_definition = models.ForeignKey(
        TriggerDefinition,
        on_delete=models.CASCADE,
        help_text="The trigger template this is based on.",
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): a trigger listens on whatever object an event
    # reaches - a room, an exit, a prop, a character - so there is no more
    # specific model; "a trigger really can fire on a vase" is the audit's own
    # example of a keeper.
    obj = models.ForeignKey(
        "objects.ObjectDB",
        on_delete=models.CASCADE,
        related_name="triggers",
        help_text="The object this trigger is associated with.",
    )
    additional_filter_condition = models.JSONField(
        blank=True,
        null=True,
        help_text=("Optional JSON condition to further refine when this trigger activates."),
    )
    source_condition = models.ForeignKey(
        "arxii.ConditionInstance",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="triggers",
        help_text=(
            "Condition that installed this trigger. Null for system-installed "
            "triggers (e.g. combat escalation room triggers)."
        ),
    )
    source_stage = models.ForeignKey(
        "arxii.ConditionStage",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="stage_triggers",
        help_text="If set, active only while source_condition is at this stage.",
    )

    class Meta:
        app_label = "arxii"

    def clean(self) -> None:
        super().clean()
        # ConditionStage and ConditionInstance both FK to ConditionTemplate
        # via the `condition` field.
        if (
            self.source_stage
            and self.source_condition
            and self.source_stage.condition_id != self.source_condition.condition_id
        ):
            raise ValidationError(
                {
                    "source_stage": (
                        "source_stage must belong to source_condition's ConditionTemplate"
                    ),
                }
            )
        if self.additional_filter_condition:
            validate_filter_schema(
                self.additional_filter_condition,
                event_name=self.trigger_definition.event_name,
            )

    @cached_property
    def trigger_data_items(self) -> list["TriggerData"]:
        return list(self.data.all())

    @property
    def data_map(self) -> dict[str, str]:
        return {d.key: d.value for d in self.trigger_data_items}

    @property
    def priority(self) -> int:
        return int(self.trigger_definition.priority)

    def get_usage_limit(self, event_type: str) -> int | None:
        """Return how many times this trigger may fire for ``event_type``.

        The limit is looked up in ``data_map`` using the key
        ``f"usage_limit_{event_type}"`` if present. If absent, ``usage_limit``
        is used as a generic fallback. If neither key is found, ``1`` is
        returned by default. Values less than or equal to ``0`` or ``None``
        disable the limit and ``None`` is returned.

        Args:
            event_type: The type of event currently being processed.

        Returns:
            Optional integer usage limit. ``None`` means unlimited.
        """

        limit_key = f"usage_limit_{event_type}"
        raw_value = self.data_map.get(limit_key, self.data_map.get("usage_limit"))

        if raw_value is None:
            return 1

        try:
            limit = int(raw_value)
        except (ValueError, TypeError):
            return None

        if limit <= 0:
            return None
        return limit

    def __str__(self) -> str:
        return f"{self.trigger_definition.name} for {self.obj.key}"


class TriggerData(SharedMemoryModel):
    """Stores long-lived, arbitrary data associated with a specific Trigger."""

    trigger = models.ForeignKey(
        Trigger,
        on_delete=models.CASCADE,
        related_name="data",
        help_text="The specific trigger instance this data is associated with.",
    )
    key = models.CharField(max_length=255, help_text="The data key.")
    value = models.TextField(help_text="The data value.")

    class Meta:
        app_label = "arxii"
        unique_together = ("trigger", "key")

    def __str__(self) -> str:
        return f"Data for {self.trigger} - {self.key}: {self.value}"
