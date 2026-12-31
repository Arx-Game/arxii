"""Serializers for player submission models."""

from __future__ import annotations

from dataclasses import asdict

from django.core.exceptions import ObjectDoesNotExist
from evennia.objects.models import ObjectDB
from rest_framework import serializers

from world.player_submissions.constants import PetitionCategory, ReportCategory
from world.player_submissions.github_issues import (
    issue_draft_for_bug,
    issue_draft_for_error,
)
from world.player_submissions.models import (
    BugReport,
    CheckProposal,
    Petition,
    PlayerFeedback,
    PlayerReport,
    SystemErrorReport,
)
from world.scenes.models import Persona, Scene

_NO_ROSTER_ENTRY = "This persona's character has no roster entry."
_NO_ACTIVE_TENURE = "This persona's character has no active tenure."
_NOT_OWNED = "You are not currently playing this persona."
_REPORTED_NO_ROSTER_ENTRY = "Reported persona's character has no roster entry."
_REPORTED_NO_TENURE = "Reported persona has no active player."
_REPORTER_ACCOUNT_USERNAME = "reporter_account.username"
_REPORTER_PERSONA_NAME = "reporter_persona.name"
_CANNOT_REPORT_SELF = "You cannot report yourself."


def _validate_owned_persona(persona: Persona, account_pk: int) -> Persona:
    """Validate that ``account_pk`` is currently playing ``persona``.

    Walks persona -> character -> roster_entry -> current_tenure and
    confirms the active tenure belongs to the requesting account.
    """
    sheet = persona.character_sheet
    try:
        entry = sheet.roster_entry
    except ObjectDoesNotExist as exc:
        raise serializers.ValidationError(_NO_ROSTER_ENTRY) from exc
    tenure = entry.current_tenure
    if tenure is None:
        raise serializers.ValidationError(_NO_ACTIVE_TENURE)
    if tenure.player_data.account_id != account_pk:
        raise serializers.ValidationError(_NOT_OWNED)
    return persona


def _account_for_persona(persona: Persona) -> int:
    """Return the account id of the persona's current active tenure.

    Raises ``ValidationError`` if the persona has no current player —
    staff shouldn't be actioning reports against characters with no
    current player.
    """
    sheet = persona.character_sheet
    try:
        entry = sheet.roster_entry
    except ObjectDoesNotExist as exc:
        raise serializers.ValidationError(_REPORTED_NO_ROSTER_ENTRY) from exc
    tenure = entry.current_tenure
    if tenure is None:
        raise serializers.ValidationError(_REPORTED_NO_TENURE)
    return tenure.player_data.account_id


class PlayerFeedbackCreateSerializer(serializers.ModelSerializer):
    """Write serializer - player creates feedback.

    A supplied ``reporter_persona`` must be one the requesting account
    currently plays. A player with no character sends none (#6180).
    ``location`` is auto-populated server-side and is not accepted as
    input.
    """

    class Meta:
        model = PlayerFeedback
        fields = ["reporter_persona", "description", "creation_stage"]

    def validate_reporter_persona(self, value: Persona | None) -> Persona | None:
        if value is None:
            return None
        account = self.context["account"]
        return _validate_owned_persona(value, account.pk)


class PlayerFeedbackDetailSerializer(serializers.ModelSerializer):
    """Read serializer for staff review."""

    reporter_account_username = serializers.CharField(
        source=_REPORTER_ACCOUNT_USERNAME,
        read_only=True,
    )
    reporter_persona_name = serializers.CharField(
        source=_REPORTER_PERSONA_NAME,
        read_only=True,
        allow_null=True,
    )
    creation_stage_label = serializers.CharField(
        source="get_creation_stage_display",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = PlayerFeedback
        fields = [
            "id",
            "reporter_account",
            "reporter_account_username",
            "reporter_persona",
            "reporter_persona_name",
            "description",
            "creation_stage",
            "creation_stage_label",
            "location",
            "created_at",
            "status",
        ]
        read_only_fields = ["id", "reporter_account", "creation_stage", "created_at"]


class BugReportCreateSerializer(serializers.ModelSerializer):
    """Frontend supplies ``reporter_persona``; ``location`` is server-derived."""

    class Meta:
        model = BugReport
        fields = ["reporter_persona", "description"]

    def validate_reporter_persona(self, value: Persona) -> Persona:
        account = self.context["account"]
        return _validate_owned_persona(value, account.pk)


class BugReportDetailSerializer(serializers.ModelSerializer):
    reporter_account_username = serializers.CharField(
        source=_REPORTER_ACCOUNT_USERNAME,
        read_only=True,
    )
    reporter_persona_name = serializers.CharField(
        source=_REPORTER_PERSONA_NAME,
        read_only=True,
    )
    issue_draft = serializers.SerializerMethodField()

    class Meta:
        model = BugReport
        fields = [
            "id",
            "reporter_account",
            "reporter_account_username",
            "reporter_persona",
            "reporter_persona_name",
            "description",
            "location",
            "created_at",
            "status",
            "github_issue_number",
            "github_issue_url",
            "issue_draft",
        ]
        read_only_fields = [
            "id",
            "reporter_account",
            "created_at",
            "github_issue_number",
            "github_issue_url",
        ]

    def get_issue_draft(self, obj: BugReport) -> dict:
        """The redacted, staff-editable draft for the File GitHub issue dialog."""
        return asdict(issue_draft_for_bug(obj))


def _persona_named(name: str) -> Persona:
    """The persona a report names: by persona name first, then by character name."""
    if not name:
        raise serializers.ValidationError(
            {"reported_persona_name": "Please name the player you are reporting."}
        )
    from world.scenes.known_faces import faces_named  # noqa: PLC0415
    from world.scenes.real_person import sheets_by_real_name  # noqa: PLC0415

    # Case-insensitive exact match: the face named, else the character of that real name.
    reported = next(iter(faces_named(name)), None)
    if reported is None:
        sheet = sheets_by_real_name(name).first()
        if sheet is not None:
            reported = sheet.primary_persona
    if reported is None:
        raise serializers.ValidationError(
            {"reported_persona_name": f"No persona or character named '{name}' found."}
        )
    return reported


class PlayerReportCreateSerializer(serializers.ModelSerializer):
    """Frontend supplies reporter persona + who is reported (#1279).

    The reporter_persona is a PK (the player's own face). The reported persona is
    named, since a player does not know persona PKs, or given by PK where the page
    was opened from that face's look window (#5403): the name a viewer reads there
    may be a description no name lookup resolves. The reported_account is derived
    from the reported persona's current active tenure. If the reported persona has
    no current player, the submission is rejected.
    """

    reported_persona_name = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        help_text="The name of the character/persona being reported.",
    )
    reported_persona = serializers.PrimaryKeyRelatedField(
        queryset=Persona.objects.all(),
        write_only=True,
        required=False,
        help_text="The persona being reported, when the look window named it.",
    )

    class Meta:
        model = PlayerReport
        fields = [
            "reporter_persona",
            "reported_persona",
            "reported_persona_name",
            "category",
            "behavior_description",
            "asked_to_stop",
            "blocked_or_muted",
            "scene",
            "interaction",
        ]

    def validate_reporter_persona(self, value: Persona) -> Persona:
        account = self.context["account"]
        return _validate_owned_persona(value, account.pk)

    def validate(self, attrs: dict) -> dict:
        reported_name = attrs.pop("reported_persona_name", "").strip()
        reporter = attrs.get("reporter_persona")
        reported = attrs.get("reported_persona") or _persona_named(reported_name)
        if reporter is not None and reported == reporter:
            raise serializers.ValidationError(
                {"reported_persona_name": _CANNOT_REPORT_SELF},
            )
        attrs["reported_persona"] = reported
        attrs["reported_account_id"] = _account_for_persona(reported)
        return attrs


class HiddenPresenceReportCreateSerializer(serializers.Serializer):
    """#3288 — report the unseen presence in your current room.

    Deliberately carries NO reported-identity input: the reporter never learns who
    the hidden presence is. Resolution happens server-side in
    ``services.report_hidden_presence`` against the concealed occupants of the
    reporter's room.
    """

    reporter_persona = serializers.PrimaryKeyRelatedField(queryset=Persona.objects.all())
    category = serializers.ChoiceField(
        choices=ReportCategory.choices,
        default=ReportCategory.HARASSMENT,
    )
    behavior_description = serializers.CharField()

    def validate_reporter_persona(self, value: Persona) -> Persona:
        account = self.context["account"]
        return _validate_owned_persona(value, account.pk)


class PlayerReportDetailSerializer(serializers.ModelSerializer):
    """Staff-only detail serializer with full identity context."""

    reporter_account_username = serializers.CharField(
        source=_REPORTER_ACCOUNT_USERNAME,
        read_only=True,
    )
    reporter_persona_name = serializers.CharField(
        source=_REPORTER_PERSONA_NAME,
        read_only=True,
    )
    reported_account_username = serializers.CharField(
        source="reported_account.username",
        read_only=True,
    )
    reported_persona_name = serializers.CharField(
        source="reported_persona.name",
        read_only=True,
    )

    class Meta:
        model = PlayerReport
        fields = [
            "id",
            "reporter_account",
            "reporter_account_username",
            "reporter_persona",
            "reporter_persona_name",
            "reported_account",
            "reported_account_username",
            "reported_persona",
            "reported_persona_name",
            "category",
            "behavior_description",
            "asked_to_stop",
            "blocked_or_muted",
            "scene",
            "interaction",
            "location",
            "created_at",
            "status",
        ]
        read_only_fields = [
            "id",
            "reporter_account",
            "reported_account",
            "created_at",
        ]


class SystemErrorReportDetailSerializer(serializers.ModelSerializer):
    """Staff read + status-update view of an auto-captured error (#1164).

    Everything is read-only except ``status`` — the report is system-authored, so staff
    only triage it (OPEN -> REVIEWED / DISMISSED), never edit its captured contents. The
    same serializer drives retrieve and update, matching the BugReport pattern.
    """

    actor_persona_name = serializers.SerializerMethodField()
    issue_draft = serializers.SerializerMethodField()

    class Meta:
        model = SystemErrorReport
        fields = [
            "id",
            "signature",
            "label",
            "exception_type",
            "message",
            "traceback",
            "actor_persona",
            "actor_persona_name",
            "occurrence_count",
            "first_seen",
            "last_seen",
            "status",
            "github_issue_number",
            "github_issue_url",
            "issue_draft",
        ]
        read_only_fields = [
            "id",
            "signature",
            "label",
            "exception_type",
            "message",
            "traceback",
            "actor_persona",
            "occurrence_count",
            "first_seen",
            "last_seen",
            "github_issue_number",
            "github_issue_url",
        ]

    def get_actor_persona_name(self, obj: SystemErrorReport) -> str | None:
        """The acting persona's name, or ``None`` — actor_persona is nullable."""
        return obj.actor_persona.name if obj.actor_persona_id is not None else None

    def get_issue_draft(self, obj: SystemErrorReport) -> dict:
        """The redacted, staff-editable draft for the File GitHub issue dialog."""
        return asdict(issue_draft_for_error(obj))


class FileIssueInputSerializer(serializers.Serializer):
    """Staff-approved title + body to file as a GitHub issue (#1164).

    The frontend submits the final, staff-edited text — already redacted/curated — so the
    service trusts it and only POSTs to GitHub.
    """

    title = serializers.CharField(max_length=256)
    body = serializers.CharField()


class PetitionSerializer(serializers.ModelSerializer):
    """Read serializer for petitions (#2288)."""

    category_display = serializers.CharField(source="get_category_display", read_only=True)
    sender_context = serializers.SerializerMethodField()

    class Meta:
        model = Petition
        fields = (
            "id",
            "category",
            "category_display",
            "scene",
            "subject_character",
            "description",
            "status",
            "staff_notes",
            "created_at",
            "resolved_at",
            "sender_context",
        )
        read_only_fields = fields

    def get_sender_context(self, obj: Petition) -> dict | None:
        """Kudos + standing columns — staff-only (the ignore bit stays silent)."""
        request = self.context.get("request")
        if request is None or not request.user.is_staff:
            return None
        from world.player_submissions.services import sender_context  # noqa: PLC0415

        return sender_context(obj.account)


class PetitionCreateSerializer(serializers.Serializer):
    """Input for filing a petition — structured, near-zero free text (#2288)."""

    category = serializers.ChoiceField(choices=PetitionCategory.choices)
    description = serializers.CharField(max_length=1000)
    scene = serializers.PrimaryKeyRelatedField(
        queryset=Scene.objects.all(), required=False, allow_null=True
    )
    subject_character = serializers.PrimaryKeyRelatedField(
        queryset=ObjectDB.objects.all(), required=False, allow_null=True
    )


class CheckProposalCreateSerializer(serializers.ModelSerializer):
    """Frontend supplies ``submitted_by_persona``; the account is server-derived (#3295)."""

    class Meta:
        model = CheckProposal
        fields = [
            "submitted_by_persona",
            "proposed_name",
            "intent",
            "suggested_traits_text",
            "situation_text",
            "scene",
        ]

    def validate_submitted_by_persona(self, value: Persona) -> Persona:
        account = self.context["account"]
        return _validate_owned_persona(value, account.pk)


class CheckProposalDetailSerializer(serializers.ModelSerializer):
    """Staff-inbox detail view: adopt/decline with review notes (#3295)."""

    submitted_by_account_username = serializers.CharField(
        source="submitted_by_account.username",
        read_only=True,
    )
    submitted_by_persona_name = serializers.CharField(
        source="submitted_by_persona.name",
        read_only=True,
    )

    class Meta:
        model = CheckProposal
        fields = [
            "id",
            "submitted_by_account",
            "submitted_by_account_username",
            "submitted_by_persona",
            "submitted_by_persona_name",
            "proposed_name",
            "intent",
            "suggested_traits_text",
            "situation_text",
            "scene",
            "status",
            "reviewer",
            "review_notes",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = [
            "id",
            "submitted_by_account",
            "submitted_by_persona",
            "proposed_name",
            "intent",
            "suggested_traits_text",
            "situation_text",
            "scene",
            "reviewer",
            "created_at",
            "resolved_at",
        ]
