"""Multi-participant ritual session coordination models.

See `docs/superpowers/specs/2026-05-10-covenants-slice-b-design.md` §4.2-§4.4
for full design rationale.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.db import models
from django.db.models import CheckConstraint, Q, UniqueConstraint
from django.utils.functional import cached_property

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from world.character_sheets.models import CharacterSheet
from world.covenants.models import Covenant, CovenantRole
from world.magic.constants import ParticipantState, ReferenceKind
from world.magic.models.rituals import Ritual
from world.societies.models import Organization


class RitualSession(SharedMemoryModel):
    """Transient coordination row for a multi-participant ritual.

    Persists only during PENDING / READY. Deleted on fire/cancel/expiry/
    threshold-killing decline. Audit trail lives on the resulting domain rows.
    """

    ritual = models.ForeignKey(Ritual, on_delete=models.PROTECT)
    initiator = models.ForeignKey(CharacterSheet, on_delete=models.PROTECT)
    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ritual_sessions",
        help_text="The initiator's active scene at draft time, if any. Server-derived only.",
    )
    proposed_terms = models.TextField(blank=True)
    session_kwargs = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    @PrunedCachedProperty
    def participants_cached(self) -> list:
        """Everybody invited, with the face each takes part as. Any
        ``RitualSessionParticipant`` write drops it (``PopsParentRowsMixin``, #5771)."""
        return list(self.participants.select_related("character_sheet", "persona"))

    @cached_property
    def references_cached(self) -> list:
        """Prefetch target for references via Prefetch(to_attr='references_cached')."""
        return list(self.references.all())


class RitualSessionParticipant(PopsParentRowsMixin, SharedMemoryModel):
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("session", "participants_cached")]

    session = models.ForeignKey(
        RitualSession,
        on_delete=models.CASCADE,
        related_name="participants",
    )
    character_sheet = models.ForeignKey(CharacterSheet, on_delete=models.PROTECT)
    state = models.CharField(
        max_length=16,
        choices=ParticipantState.choices,
        default=ParticipantState.INVITED,
    )
    participant_kwargs = models.JSONField(default=dict, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The face that was invited, or that drafted the session (#5403).",
    )
    face_name = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="That face's name, kept if it is removed.",
    )

    class Meta:
        constraints = [
            # An invitation is for a face (#5403): two faces of one character are two rows.
            UniqueConstraint(
                fields=["session", "persona"],
                name="ritual_session_participant_unique_face_per_session",
            ),
            # The character takes part once, whichever invitation they answer.
            UniqueConstraint(
                fields=["session", "character_sheet"],
                condition=Q(state=ParticipantState.ACCEPTED),
                name="ritual_session_participant_one_join_per_character",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        """A row given no face takes part as the face the character wears (#5403)."""
        if not self.face_name:
            if self.persona_id is None:
                from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

                self.persona = active_persona_for_sheet(self.character_sheet)
            self.face_name = self.persona.name
        super().save(*args, **kwargs)

    def name_shown(self) -> str:
        """The name this participant is listed under: the face on the row (#5403)."""
        return self.face_name if self.persona is None else self.persona.name


class RitualSessionReference(SharedMemoryModel):
    session = models.ForeignKey(
        RitualSession,
        on_delete=models.CASCADE,
        related_name="references",
    )
    participant = models.ForeignKey(
        RitualSessionParticipant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="references",
    )
    kind = models.CharField(max_length=32, choices=ReferenceKind.choices)
    ref_covenant = models.ForeignKey(
        Covenant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ritualsessionreference_set",
    )
    ref_covenant_role = models.ForeignKey(
        CovenantRole,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ritualsessionreference_set",
    )
    ref_organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ritualsessionreference_set",
    )

    class Meta:
        constraints = [
            CheckConstraint(
                check=(
                    (
                        Q(kind=ReferenceKind.COVENANT)
                        & Q(ref_covenant__isnull=False)
                        & Q(ref_covenant_role__isnull=True)
                        & Q(ref_organization__isnull=True)
                    )
                    | (
                        Q(kind=ReferenceKind.COVENANT_ROLE)
                        & Q(ref_covenant__isnull=True)
                        & Q(ref_covenant_role__isnull=False)
                        & Q(ref_organization__isnull=True)
                    )
                    | (
                        Q(kind=ReferenceKind.ORGANIZATION)
                        & Q(ref_covenant__isnull=True)
                        & Q(ref_covenant_role__isnull=True)
                        & Q(ref_organization__isnull=False)
                    )
                ),
                name="ritual_session_reference_exactly_one_ref",
            ),
        ]
