"""Staff edit a draft from its waiting sheet while they review its application (#6198).

The waiting sheet (#5206) shows a submitted draft as the in-game sheet will read; staff
turn on the same Edit switch as on a finished sheet (#3988) and change the fields a draft
also holds. A staff edit writes through ``CharacterDraftSerializer``, so it passes the
validation a player's save passes, and nothing is logged: the player sees the changed
sheet when the application comes back to them.

The sheet's edit mode names its fields by the finished sheet's keys (``StaffEditBody``);
``DRAFT_FIELDS`` maps each one a draft holds onto what character creation writes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rest_framework import serializers

from world.character_creation.constants import BACKGROUND_KEY, ApplicationStatus
from world.character_sheets.types import ProfileTextField, StaffEditFields, StaffEditRows

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
    from rest_framework.request import Request

    from world.character_creation.models import CharacterDraft

#: The finished sheet's prose keys a draft holds, by their ``draft_data`` key.
DRAFT_PROSE_KEYS: dict[str, str] = {
    ProfileTextField.CONCEPT: "concept",
    ProfileTextField.QUOTE: "quote",
    ProfileTextField.DESCRIPTION: "description",
    ProfileTextField.BACKGROUND: BACKGROUND_KEY,
}
#: The finished sheet's identity keys a draft holds, by the draft serializer's field.
DRAFT_IDENTITY_FIELDS: dict[str, str] = {
    "true_height_inches": "height_inches",
    "build": "build_id",
    "gender": "selected_gender_id",
}
NAME_FIELD = "name"
#: Every staff-edit key a draft holds; the rest of the sheet's edit mode reads as text.
DRAFT_FIELDS: tuple[str, ...] = (*DRAFT_PROSE_KEYS, NAME_FIELD, *DRAFT_IDENTITY_FIELDS)


class DraftStaffEditSerializer(serializers.Serializer):
    """Input for ``PATCH .../drafts/{id}/staff-edit/``: the sheet's keys a draft holds.

    Shapes only; ``CharacterDraftSerializer`` judges the values. A key outside the list is
    refused rather than ignored, so a field the draft does not hold never reads as saved.
    """

    concept = serializers.CharField(allow_blank=True, required=False, max_length=255)
    quote = serializers.CharField(allow_blank=True, required=False)
    description = serializers.CharField(allow_blank=True, required=False)
    background = serializers.CharField(allow_blank=True, required=False)
    name = serializers.CharField(required=False, max_length=255)
    true_height_inches = serializers.IntegerField(required=False, allow_null=True)
    build = serializers.IntegerField(required=False, allow_null=True)
    gender = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        unknown = set(self.initial_data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError(
                dict.fromkeys(sorted(unknown), "Staff do not edit this field on a draft.")
            )
        if not attrs:
            msg = "Nothing to change."
            raise serializers.ValidationError(msg)
        return attrs


def can_staff_edit_draft(user: AbstractBaseUser | AnonymousUser, draft: CharacterDraft) -> bool:
    """Staff, while the draft's application is in review (a staff member claimed it)."""
    from world.character_creation.models import DraftApplication  # noqa: PLC0415

    if not user.is_staff:
        return False
    return DraftApplication.objects.filter(draft=draft, status=ApplicationStatus.IN_REVIEW).exists()


def draft_staff_edit_fields(draft: CharacterDraft) -> StaffEditFields:
    """The draft's stored values under the finished sheet's keys, for the Edit switch.

    The keys a draft does not hold read blank; the page draws them as plain text. The rows
    are empty: the row editors write to a character, which does not exist yet.
    """
    data = draft.draft_data
    prose = dict.fromkeys(ProfileTextField.values, "")
    prose.update({field: str(data.get(key) or "") for field, key in DRAFT_PROSE_KEYS.items()})
    return StaffEditFields(
        prose=prose,
        name=str(data.get("first_name") or ""),
        ic_birth_year=None,
        true_height_inches=draft.height_inches,
        weight_pounds=None,
        vocation="",
        social_rank=0,
        build=draft.build_id,
        gender=draft.selected_gender_id,
        pronouns=None,
        species=None,
        heritage=None,
        origin_realm=None,
        family=None,
        tarot_card=None,
        tarot_reversed=False,
        rows=_no_rows(),
    )


def _no_rows() -> StaffEditRows:
    return StaffEditRows(
        stats={},
        skills={},
        specializations={},
        distinctions=[],
        form={},
        markings=[],
        beginnings=None,
        path=None,
        class_level=None,
        public_being=None,
        secret_being=None,
        has_vitals=False,
        has_gift=False,
        has_aura=False,
        kin_node=None,
        residences=[],
        properties=[],
        reputations=[],
        personas=[],
        titles=[],
        noble_titles=[],
        ties=[],
        covenant_roles=[],
        mentor_bonds=[],
    )


def staff_edit_draft(draft: CharacterDraft, changes: dict[str, Any], *, request: Request) -> None:
    """Write ``changes`` (the sheet's keys, validated) to the draft as a player's save would.

    Raises ``serializers.ValidationError`` with the draft serializer's own message when a
    value is refused, keyed by the sheet's field so the page can show it where it stands.
    """
    from world.character_creation.serializers import CharacterDraftSerializer  # noqa: PLC0415

    draft_data = {
        key: changes[field] for field, key in DRAFT_PROSE_KEYS.items() if field in changes
    }
    if NAME_FIELD in changes:
        draft_data["first_name"] = changes[NAME_FIELD]
    payload: dict[str, Any] = {
        column: changes[field]
        for field, column in DRAFT_IDENTITY_FIELDS.items()
        if field in changes
    }
    if draft_data:
        payload["draft_data"] = draft_data
    serializer = CharacterDraftSerializer(
        draft, data=payload, partial=True, context={"request": request}
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
