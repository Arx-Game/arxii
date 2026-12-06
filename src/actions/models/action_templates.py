"""ActionTemplate and ActionTemplateGate models."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import models

from actions.attempt_phrases import ATTEMPT_PHRASE_MAX_LENGTH, validate_attempt_phrase
from actions.constants import ActionTargetType, GateRole, Pipeline
from actions.models.consequence_pools import ConsequencePool
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from world.scenes.action_constants import ActionDelivery


class ActionTemplateManager(NaturalKeyManager):
    """The template manager, with the one lookup a coded action uses to find its row."""

    def for_action(self, *, key: str, name: str) -> ActionTemplate | None:
        """The template the coded action ``key`` resolves through, or None (#5381).

        The row whose ``key`` is the action's key. A row that holds no key (one made by
        name before the column existed, or by a test factory) is found by ``name``, the
        name the action's seed gives a new row; a keyed row always wins over it. One
        query.
        """
        rows = self.filter(models.Q(key=key) | models.Q(key__isnull=True, name=name))
        found = sorted(rows, key=lambda row: row.key is None)
        return found[0] if found else None


class ActionTemplate(NaturalKeyMixin, SharedMemoryModel):
    """Data-driven resolution specification for authored actions.

    Defines what happens when a character performs a data-driven action:
    which check type to use, which consequence pool to resolve, and
    what pipeline pattern to follow.
    """

    objects = ActionTemplateManager()

    class NaturalKeyConfig:
        fields = ["name"]

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Human-readable name (e.g., 'Fire Bolt', 'Pick Lock').",
    )
    key = models.CharField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
        help_text=(
            "The key of the coded action that resolves through this template (e.g. "
            "'intimidate', 'restore_sense'). Code finds the template by this, never by "
            "its name, so the name is free to change. Leave blank for a template no coded "
            "action looks up."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="Narrative description of this action.",
    )
    attempt_phrase = models.CharField(
        max_length=ATTEMPT_PHRASE_MAX_LENGTH,
        blank=True,
        default="",
        help_text=(
            "How the action reads while someone is trying it on a target, with {target} "
            "where the target goes: 'intimidate {target}', 'flirt with {target}', "
            "'calm {target} down'. Shown after the actor's name and 'is trying to', as in "
            "'Kathryn is trying to calm Ser Aldric down.' You may also "
            "use {they}, {them} and {their} for the target's pronouns. Blank uses the "
            "action's name followed by the target."
        ),
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.PROTECT,
        related_name="action_templates",
        help_text="Check type for the main resolution step.",
    )
    resist_check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resisted_action_templates",
        help_text="Check the target rolls to resist this action; blank = no resisting roll.",
    )
    consequence_pool = models.ForeignKey(
        ConsequencePool,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="action_templates",
        help_text="Consequence pool for the main resolution step. Null = check-only action.",
    )
    pipeline = models.CharField(
        max_length=20,
        choices=Pipeline.choices,
        default=Pipeline.SINGLE,
        help_text="Resolution pattern: SINGLE (one check) or GATED (prerequisite checks first).",
    )
    target_type = models.CharField(
        max_length=20,
        choices=ActionTargetType.choices,
        default=ActionTargetType.SELF,
        help_text="What kind of target this action operates on.",
    )
    icon = models.CharField(
        max_length=50,
        blank=True,
        help_text="Frontend icon identifier.",
    )
    category = models.CharField(
        max_length=50,
        help_text="Grouping category (e.g., 'magic', 'combat', 'exploration').",
    )
    consent_category = models.ForeignKey(
        "arxii.SocialConsentCategory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="action_templates",
        help_text=(
            "Consent category for social actions (#1141). Null = uncategorized "
            "(gated only by the master switch). Staff tag social templates."
        ),
    )
    accepts_pose_text = models.BooleanField(
        default=False,
        help_text="If true, dispatch may carry freeform pose_text echoed with the outcome.",
    )
    default_delivery = models.CharField(
        max_length=20,
        choices=ActionDelivery.choices,
        default=ActionDelivery.POSE,
        help_text=(
            "Default audience routing for this action's result echo (#903). "
            "Intimate/suggestive socials should author WHISPER; players may "
            "override per use."
        ),
    )
    ap_cost = models.PositiveIntegerField(
        default=0,
        help_text="Action points charged on resolution (abstracted time).",
    )
    social_fatigue_cost = models.PositiveIntegerField(
        default=0,
        help_text="Base social fatigue charged on resolution, scaled by effort_level.",
    )
    difficulty_tier_modifier = models.IntegerField(
        default=0,
        help_text=(
            "Shifts this action's resolved difficulty by N tiers relative to the derived base "
            "(#1697). Seduce = +1 (one tier harder than Flirt). 0 for ordinary actions."
        ),
    )
    grants_entry_flourish = models.BooleanField(
        default=False,
        help_text=(
            "If True, a successful dispatch of this action triggers an entry flourish "
            "resonance grant for the actor (used by the Entrance social action)."
        ),
    )
    settles_allegiance = models.BooleanField(
        default=False,
        help_text=(
            "If true, this is the Settle action: resolving it against an NPC under an "
            "allegiance condition ends that condition through the condition's settle pool "
            "(#4091). At most one template may set it; it must be a social template with "
            "no consequence pool of its own."
        ),
    )

    class Meta:
        app_label = "arxii"
        verbose_name = "Action Template"
        verbose_name_plural = "Action Templates"

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        try:
            validate_attempt_phrase(self.attempt_phrase)
        except ValidationError as exc:
            raise ValidationError({"attempt_phrase": exc.messages}) from exc
        if self.settles_allegiance:
            if self.category != "social":  # noqa: STRING_LITERAL - mirrors _SOCIAL_CATEGORY
                raise ValidationError({"category": "The Settle action must be a social action."})
            if self.consequence_pool_id is not None:
                raise ValidationError(
                    {"consequence_pool": "The condition's settle pool supplies the results."}
                )
            others = ActionTemplate.objects.filter(settles_allegiance=True).exclude(pk=self.pk)
            if others.exists():
                raise ValidationError(
                    {"settles_allegiance": "Another template is already the Settle action."}
                )
        if self.pk is None:
            return  # Can't validate gate count before first save
        gate_count = self.gates.count()
        if self.pipeline == Pipeline.SINGLE and gate_count > 0:
            raise ValidationError({"pipeline": "SINGLE pipeline cannot have gates."})
        if self.pipeline == Pipeline.GATED and gate_count == 0:
            raise ValidationError({"pipeline": "GATED pipeline requires at least one gate."})


class ActionTemplateGate(SharedMemoryModel):
    """Optional extra check step that gates an ActionTemplate's main resolution."""

    action_template = models.ForeignKey(
        ActionTemplate,
        on_delete=models.CASCADE,
        related_name="gates",
    )
    gate_role = models.CharField(
        max_length=20,
        choices=GateRole.choices,
        default=GateRole.ACTIVATION,
        help_text="Semantic role of this gate.",
    )
    step_order = models.IntegerField(
        default=0,
        help_text="Execution order (lower = earlier). Negative = before main step.",
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.PROTECT,
        related_name="action_template_gates",
        help_text="Check type for this gate.",
    )
    consequence_pool = models.ForeignKey(
        ConsequencePool,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="action_template_gates",
        help_text="Gate-specific consequences. Null = pure go/no-go check.",
    )
    failure_aborts = models.BooleanField(
        default=True,
        help_text="If True, failing this gate stops the pipeline.",
    )

    class Meta:
        app_label = "arxii"
        verbose_name = "Action Template Gate"
        verbose_name_plural = "Action Template Gates"
        ordering = ["step_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["action_template", "gate_role"],
                name="unique_template_gate_role",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.action_template.name} - {self.get_gate_role_display()}"
