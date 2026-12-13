"""SceneActionRequest model for social action checks within scenes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.fatigue.constants import EffortLevel
from world.magic.models.commitments import CommittingDeclaration
from world.scenes.action_constants import (
    ACTION_AIM_MAX_LENGTH,
    ActionDelivery,
    ActionRequestStatus,
    CastPullTier,
    DifficultyChoice,
)

if TYPE_CHECKING:
    from world.magic.models import Resonance
    from world.scenes.models import Persona

_PERSONA_MODEL = "arxii.Persona"
_INTERACTION_MODEL = "arxii.Interaction"


class DefenderConsentFields(models.Model):
    """Per-defender consent fields shared by the primary-target request and
    each additional-target row. Difficulty is authored by the DEFENDER at
    consent (not the initiator at dispatch)."""

    difficulty_choice = models.CharField(
        max_length=20,
        choices=DifficultyChoice.choices,
        default=DifficultyChoice.NORMAL,
        help_text="Plausibility band chosen by the defender at consent.",
    )
    resolved_difficulty = models.IntegerField(
        null=True,
        blank=True,
        help_text="Numeric difficulty used for resolution.",
    )
    resist_effort_level = models.CharField(
        max_length=20,
        choices=EffortLevel.choices,
        blank=True,
        default="",
        help_text="Optional active-resistance effort spent by the defender.",
    )

    class Meta:
        abstract = True


class SceneActionRequest(CommittingDeclaration, DefenderConsentFields, SharedMemoryModel):
    """A request to perform a social action against another character in a scene.

    Represents the full lifecycle of a contested social action: request,
    consent, resolution, and result recording.
    """

    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        related_name="action_requests",
        help_text="The scene where this action takes place",
    )
    initiator_persona = models.ForeignKey(
        _PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="initiated_action_requests",
        help_text="The persona performing the action",
    )
    target_persona = models.ForeignKey(
        _PERSONA_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="received_action_requests",
        help_text=(
            "The persona being targeted. Null for area actions (to the room) "
            "or standalone technique casts."
        ),
    )
    pose_text = models.TextField(
        blank=True,
        help_text="Freeform telling/pose echoed with the outcome (area/social actions).",
    )
    aim = models.CharField(
        max_length=ACTION_AIM_MAX_LENGTH,
        blank=True,
        default="",
        help_text=(
            "What the initiator says the action is for, as the tail of the sentence "
            "'<Actor> is trying to <act> ...' ('into leaving with her', 'to open the "
            "gate'). Optional. Shown to the target on the consent prompt and to whoever "
            "can see the interaction the action came with (#5381)."
        ),
    )
    source_interaction = models.ForeignKey(
        _INTERACTION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_constraint=False,
        related_name="attached_action_requests",
        help_text=(
            "The pose, say, whisper or table talk this action was sent with (#5381). "
            "While the target has not answered, its readers, and nobody else, read that "
            "the initiator is trying the action. Null for an action made with no "
            "interaction, and in an ephemeral scene, which stores none."
        ),
    )
    delivery = models.CharField(
        max_length=20,
        choices=ActionDelivery.choices,
        blank=True,
        default="",
        help_text=(
            "Resolved audience routing for the result echo (#903). Blank = "
            "resolve from the template's default_delivery at resolution time."
        ),
    )
    delivery_receivers = models.ManyToManyField(
        _PERSONA_MODEL,
        blank=True,
        related_name="delivery_scoped_action_requests",
        help_text="Explicit WHISPER audience (#903). Empty = the action target alone.",
    )
    target_personas = models.ManyToManyField(
        _PERSONA_MODEL,
        through="SceneActionTarget",
        related_name="+",
        blank=True,
    )
    effort_level = models.CharField(
        max_length=20,
        blank=True,
        default="medium",
        help_text="EffortLevel value — modifies the check and scales social fatigue.",
    )
    spread_deed_target = models.ForeignKey(
        "arxii.LegendEntry",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="spread_action_requests",
        help_text="For spread_a_tale: the deed being spread.",
    )
    action_template = models.ForeignKey(
        "arxii.ActionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scene_action_requests",
        help_text="Data-driven action template if applicable",
    )
    treatment = models.ForeignKey(
        "arxii.TreatmentTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="action_requests",
        help_text="Treatment being attempted, when the action_key is treat_condition.",
    )
    target_condition_instance = models.ForeignKey(
        "arxii.ConditionInstance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="treatment_action_requests",
        help_text=(
            "Condition instance being treated, when applicable. Play deletes the instance "
            "(healing, expiry, waking, a bulk clear), so this goes null then and "
            "target_condition_name / target_condition_template say what it was (#4475)."
        ),
    )
    target_wound = models.ForeignKey(
        "arxii.Wound",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The wound a mending treatment names (#5436); blank mends the largest.",
    )
    target_condition_template = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "Snapshot of the treated instance's template, taken the first time the request "
            "is saved with an instance. Outlives the instance (#4475)."
        ),
    )
    target_condition_name = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_default="",
        help_text=(
            "Snapshot of the treated condition's name. Outlives the instance and the "
            "template (#4475)."
        ),
    )
    target_pending_alteration = models.ForeignKey(
        "arxii.PendingAlteration",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="treatment_action_requests",
        help_text="Pending alteration being treated, when applicable.",
    )
    thread_used = models.ForeignKey(
        "arxii.Thread",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="treatment_action_requests",
        help_text="Bond thread used to pay the cost of a treatment, when required.",
    )
    action_key = models.CharField(
        max_length=100,
        blank=True,
        help_text="Key identifying the action type (e.g., 'intimidate', 'persuade')",
    )
    technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scene_action_requests",
        help_text="Technique used for this action, if any",
    )
    # Snapshot fields for ritual check specs (nullable, fired-action audit only)
    snapshot_ritual = models.ForeignKey(
        "arxii.Ritual",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Ritual that fired this action (snapshot audit field)",
    )
    snapshot_stat = models.ForeignKey(
        "arxii.Trait",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Primary stat from ritual check spec at fire time",
    )
    snapshot_skill = models.ForeignKey(
        "arxii.Skill",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Skill from ritual check spec at fire time",
    )
    snapshot_specialization = models.ForeignKey(
        "arxii.Specialization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional specialization from ritual check spec at fire time",
    )
    snapshot_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The ritual's outward pick (Celestial or Abyssal) that the partner consented to"
        ),
    )
    snapshot_primal_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The Primal resonance pick from the ritual check spec at fire time",
    )
    cast_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The resonance the player named for the requested cast, held while the request "
            "is pending (#5231); null means she named none and the cast uses the default."
        ),
    )
    snapshot_check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="CheckType from ritual check spec at fire time",
    )
    snapshot_target_difficulty = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Target difficulty from ritual check spec at fire time",
    )
    status = models.CharField(
        max_length=20,
        choices=ActionRequestStatus.choices,
        default=ActionRequestStatus.PENDING,
        db_index=True,
    )
    result_interaction = models.OneToOneField(
        _INTERACTION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_constraint=False,
        related_name="action_request_result",
        help_text="The interaction recording the result of this action",
    )
    action_interaction = models.OneToOneField(
        _INTERACTION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_constraint=False,
        related_name="action_request_action",
        help_text="ACTION-mode Interaction for this cast (carries the power ledger).",
    )
    originated_as_entrance = models.BooleanField(
        default=False,
        help_text=(
            "This cast was dispatched as a technique-driven entrance (#2183); "
            "resolve_accepted_cast fires the entrance hooks when set."
        ),
    )
    cast_openly = models.BooleanField(
        default=False,
        help_text=(
            "The caster waived their style's cast concealment for this cast (#2710). "
            "Persisted rather than passed, because a consent-gated cast poses at ACCEPT "
            "time: a flag held only in the calling frame would silently go subtle when "
            "the target accepts. One-way — it can only waive concealment, never add it."
        ),
    )
    invoke_being = models.ForeignKey(
        "arxii.WorshippedBeing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "The being whose favor the initiator calls on before this action's check "
            "(#4333). Persisted rather than passed for the same reason as cast_openly: "
            "the check rolls at ACCEPT time. The invocation itself is the "
            "FavorInvocation row linked back to this request."
        ),
    )
    invoke_line = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="The initiator's optional one-line description of the invocation.",
    )
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this action was resolved",
    )

    class Meta:
        indexes = [
            models.Index(fields=["scene", "status"]),
            models.Index(fields=["initiator_persona", "created_at"]),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Snapshot the treated condition's template and name the first time it is set."""
        if self.target_condition_instance_id and not self.target_condition_name:
            self.snapshot_target_condition()
        super().save(*args, **kwargs)

    def snapshot_target_condition(self) -> None:
        """Copy the live treated instance's template and name onto this request."""
        template = self.target_condition_instance.condition
        self.target_condition_template = template
        self.target_condition_name = template.name

    def __str__(self) -> str:
        target = self.target_persona.name if self.target_persona_id else "room"
        action = self.action_key or "template"
        return f"{self.initiator_persona.name} -> {target}: {action} ({self.get_status_display()})"

    def clean(self) -> None:
        super().clean()
        if not self.action_key and not self.action_template_id and not self.technique_id:
            msg = "A request needs one of: action_key, action_template, or technique."
            raise ValidationError(msg)
        if self.treatment_id is not None:
            if (
                self.target_condition_instance_id is None
                and self.target_pending_alteration_id is None
                and self.target_wound_id is None
            ):
                raise ValidationError(
                    {
                        "treatment": (
                            "A treatment request must target a condition "
                            "instance, a wound or a pending alteration."
                        ),
                    }
                )
            if (
                self.target_condition_instance_id is not None
                and self.target_pending_alteration_id is not None
            ):
                raise ValidationError(
                    {
                        "treatment": (
                            "A treatment request may target only one of "
                            "condition instance or pending alteration."
                        ),
                    }
                )

    @property
    def is_standalone_cast(self) -> bool:
        """A technique cast with no enhanced base action (derived, not stored)."""
        return bool(self.technique_id) and not self.action_template_id and not self.action_key

    @property
    def single_target(self) -> Persona | None:
        """The primary target persona (sugar over the denormalized FK)."""
        return self.target_persona


class SceneActionTarget(DefenderConsentFields, SharedMemoryModel):
    """One additional (non-primary) target of a multi-target action request.

    The primary target stays on ``SceneActionRequest.target_persona``; these rows
    carry the additional targets, each with its own consent + result so they
    resolve independently and never block one another.
    """

    action_request = models.ForeignKey(
        "arxii.SceneActionRequest",
        on_delete=models.CASCADE,
        related_name="additional_targets",
    )
    target_persona = models.ForeignKey(
        _PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="action_target_rows",
    )
    status = models.CharField(
        max_length=20,
        choices=ActionRequestStatus.choices,
        default=ActionRequestStatus.PENDING,
        db_index=True,
    )
    result_interaction = models.OneToOneField(
        _INTERACTION_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        # Interaction is partitioned; a FK referencing it cannot use the plain
        # PK on PostgreSQL. Mirror SceneActionRequest's interaction FKs and skip
        # the DB-level constraint (the ORM relation still works).
        db_constraint=False,
        related_name="+",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["action_request_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["action_request", "target_persona"],
                name="uniq_action_target",
            ),
        ]


class SceneActionPullDeclaration(SharedMemoryModel):
    """A paid thread pull declared alongside a scene action request (#854, #1919).

    Persisted for PENDING benign casts AND social consent actions so the
    declaration survives until consent-resolution. Immediate casts charge
    in-line and need no row; combat pulls live on ``CombatPull`` in the combat
    app.

    For social actions (#1919), the declaration is charged exactly once at
    accept-time via ``_charge_social_pull``; the ``charged_at`` /
    ``charged_flat_bonus`` fields guard against double-charging across
    multi-target resolutions.
    """

    request = models.OneToOneField(
        "arxii.SceneActionRequest",
        on_delete=models.CASCADE,
        related_name="pull_declaration",
        help_text="The action request this pull was declared with.",
    )
    tier = models.PositiveSmallIntegerField(
        choices=CastPullTier.choices,
        help_text="Paid pull tier (1-3).",
    )
    threads = models.ManyToManyField(
        "arxii.Thread",
        through="arxii.ScenePullThread",
        related_name="action_pull_declarations",
        help_text="Threads pulled, owned by the actor; each is paid by its pull row's resonance.",
    )
    charged_at = models.DateTimeField(
        null=True,
        blank=True,
        default=None,
        help_text="When the pull was first charged at resolution time; guards "
        "against double-charging across multi-target resolutions (#1919).",
    )
    charged_flat_bonus = models.IntegerField(
        null=True,
        blank=True,
        default=None,
        help_text="Cached FLAT_BONUS total from the first charge, returned on "
        "idempotent subsequent calls without re-charging (#1919).",
    )

    def payers(self) -> dict[int, Resonance]:
        """Thread id -> the resonance that pays for it, as recorded when it was declared."""
        return {
            row.thread_id: row.paying_resonance
            for row in self.pull_threads.select_related("paying_resonance")
        }

    def __str__(self) -> str:
        return f"Action pull (tier {self.tier}) for request {self.request_id}"


class ScenePullThread(SharedMemoryModel):
    """One thread in a scene action's pull declaration, with the resonance that pays (#5123).

    The payer is a fact about a (declaration, thread) pair, and may be a resonance the
    thread holds no row for (the character holds it, so it can pay; it brings no perks).
    """

    declaration = models.ForeignKey(
        SceneActionPullDeclaration,
        on_delete=models.CASCADE,
        related_name="pull_threads",
    )
    thread = models.ForeignKey(
        "arxii.Thread",
        on_delete=models.CASCADE,
        related_name="+",
    )
    paying_resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The resonance this pull charges for the thread, and whose perks apply.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["declaration", "thread"], name="uniq_scene_pull_thread"
            ),
        ]

    def __str__(self) -> str:
        return f"ScenePullThread(declaration={self.declaration_id} thread={self.thread_id})"


class PersuasionContest(SharedMemoryModel):
    """One live request per pair and context. Consent stays on the opening request."""

    actor = models.ForeignKey("arxii.CharacterSheet", on_delete=models.CASCADE, related_name="+")
    target = models.ForeignKey("arxii.CharacterSheet", on_delete=models.CASCADE, related_name="+")
    scene = models.ForeignKey("arxii.Scene", null=True, on_delete=models.CASCADE)
    encounter = models.ForeignKey("arxii.CombatEncounter", null=True, on_delete=models.CASCADE)
    opening_request = models.OneToOneField(
        SceneActionRequest, null=True, on_delete=models.RESTRICT, related_name="persuasion"
    )
    aim = models.CharField(max_length=ACTION_AIM_MAX_LENGTH, blank=True)
    expires_at = models.DateTimeField(null=True)
    progress = models.IntegerField(default=0)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(scene__isnull=True) | models.Q(encounter__isnull=True),
                name="persuasion_single_context",
            ),
            models.UniqueConstraint(
                fields=["actor", "target", "scene"],
                condition=models.Q(closed_at__isnull=True, scene__isnull=False),
                name="one_live_scene_persuasion",
            ),
            models.UniqueConstraint(
                fields=["actor", "target", "encounter"],
                condition=models.Q(closed_at__isnull=True, encounter__isnull=False),
                name="one_live_encounter_persuasion",
            ),
            models.UniqueConstraint(
                fields=["actor", "target"],
                condition=models.Q(
                    closed_at__isnull=True, encounter__isnull=True, scene__isnull=True
                ),
                name="one_live_freeform_persuasion",
            ),
        ]
