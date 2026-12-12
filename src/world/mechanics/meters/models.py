"""Editable drafts, append-only publications and clocks. Values stay on domain owners."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from core.models import ArxSharedMemoryModel

from .engine import MeterSpec


class MeterDefinition(ArxSharedMemoryModel):
    key = models.SlugField(max_length=120, unique=True)
    draft = models.JSONField(help_text="Edit rules here. Use the preview action before publishing.")
    published = models.ForeignKey(
        "MeterRevision", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    preview_inputs = models.JSONField(
        default=dict, blank=True, help_text='{"value":5,"event":"damage","facts":{"amount":2}}'
    )

    def __str__(self):
        return self.key

    def clean(self):
        spec = MeterSpec.load(self.draft)
        if self.key != spec.key:
            msg = "The preset key must match the draft."
            raise ValidationError(msg)
        if self.published_id and self.key != self.published.config["key"]:
            msg = "Copy a preset to use a different key. Published keys are permanent."
            raise ValidationError(msg)
        if self.published_id and self.published.definition_id != self.pk:
            msg = "Choose a revision of this preset."
            raise ValidationError(msg)


class MeterRevision(ArxSharedMemoryModel):
    definition = models.ForeignKey(
        MeterDefinition, on_delete=models.PROTECT, related_name="revisions"
    )
    config = models.JSONField()
    flows = models.JSONField(default=dict)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.definition_id} / revision {self.pk}"


class MeterState(ArxSharedMemoryModel):
    owner_type = models.CharField(max_length=160)
    owner_id = models.CharField(max_length=128)
    slot = models.CharField(max_length=160)
    revision = models.ForeignKey(MeterRevision, on_delete=models.PROTECT)
    started_at = models.DateTimeField(auto_now_add=True)
    first_round = models.IntegerField(null=True)
    fired = models.JSONField(default=list)
    closed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("owner_type", "owner_id", "slot"), name="unique_meter_owner_slot"
            )
        ]


class MeterReceipt(ArxSharedMemoryModel):
    state = models.ForeignKey(MeterState, on_delete=models.CASCADE, related_name="receipts")
    token = models.CharField(max_length=255)
    clock = models.CharField(max_length=160)
    actor = models.CharField(max_length=160)
    at = models.DateTimeField(auto_now_add=True)
    round_number = models.IntegerField(null=True)
    pose = models.IntegerField(null=True)
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("state", "token"), name="unique_meter_input")
        ]
        indexes = [models.Index(fields=("state", "clock", "-at"), name="meter_clock_index")]
