"""What a ritual asks for on the web, ready to draw (#5765).

``Ritual.input_schema`` is what staff authored. Three things keep it from being a form a page
can draw as it stands: older rows spell a select's ``choices`` as ``options`` and leave labels
out, some rows name fields that no player fills in (the invited people, whom the invitation
dialog asks for itself, and hidden ones), and some services need a choice that no row names.
``ritual_form`` answers with one shape for all of them, so the page draws what it is sent and
holds no rule about a particular ritual.

A choice a service cannot do without is listed here by its service path, beside the code that
needs it, and not in the row: staff may rename a ritual or empty its schema and it can still be
finished.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db.models import TextChoices

from actions.kwarg_parsing import id_kwarg
from world.covenants.constants import BattleBinding, CovenantType
from world.magic.constants import (
    GHOST_TUTOR_SERVICE_PATH,
    ParticipantState,
    ParticipationRule,
    ReferenceKind,
    SoulTetherRole,
)
from world.magic.services.soul_tether import SINNER_RESONANCE_KEY, rescuable_sinners

if TYPE_CHECKING:
    from django.db.models import Model

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Ritual, RitualSession

_COVENANTS = "world.covenants.services"
_FOUND_COVENANT = f"{_COVENANTS}.create_covenant_via_session"
_INDUCT_MEMBER = f"{_COVENANTS}.induct_member_via_session"
_CALL_BANNERS = f"{_COVENANTS}.rise_battle_covenant_via_session"
_COVENANT_RITE = f"{_COVENANTS}.perform_covenant_rite"
_MENTORS_VOW = f"{_COVENANTS}.establish_mentor_bond_via_session"
_INDUCT_INTO_ORGANIZATION = (
    "world.societies.membership_services.induct_organization_member_via_session"
)
_BIND_SOUL_TETHER = "world.magic.services.soul_tether.accept_soul_tether_via_session"
_ADVANCE_IN_THE_DURANCE = "world.progression.services.advancement.advance_class_level_via_session"
_REGISTER_FOR_THE_DURANCE = (
    "world.progression.services.durance_registration.register_durance_via_session"
)
SOUL_TETHER_RESCUE_SERVICE_PATH = "world.magic.services.soul_tether.perform_soul_tether_rescue"

#: Rites a player begins with a button on the covenant's own page, which already knows the
#: covenant. The Rituals page points there instead of offering a second way.
COVENANT_PAGE_SERVICES = frozenset({_INDUCT_MEMBER, _CALL_BANNERS, _COVENANT_RITE})

#: What a group ritual is about: the session-level reference its service reads.
_SESSION_TARGETS = {
    _INDUCT_MEMBER: ReferenceKind.COVENANT,
    _CALL_BANNERS: ReferenceKind.COVENANT,
    _COVENANT_RITE: ReferenceKind.COVENANT,
    _MENTORS_VOW: ReferenceKind.COVENANT,
    _INDUCT_INTO_ORGANIZATION: ReferenceKind.ORGANIZATION,
}

#: Fields the service refuses to do without whenever they are shown, whatever the row says.
_REQUIRED_WHEN_SHOWN = {_FOUND_COVENANT: frozenset({"battle_binding"})}

#: Fields whose answers are values the code knows. Rows seeded before #5765 spell them in
#: capitals, which matches no stored value, so each option is read as the member it names.
_KNOWN_VALUES: dict[str, dict[str, type[TextChoices]]] = {
    _FOUND_COVENANT: {"covenant_type": CovenantType, "battle_binding": BattleBinding}
}

#: What one who is invited to either Durance rite may say to the room when it is performed.
_TESTAMENT = {
    "name": "testament",
    "type": "textarea",
    "label": "Testament",
    "applies_to": "candidate_only",
}

#: What an invited participant is asked for beside the row's own ``participant_fields``. The one
#: who begins a Soul Tether picks for their own half; a Sinner who was invited picks theirs here.
_ASKED_OF_THE_INVITED: dict[str, list[dict[str, Any]]] = {
    _BIND_SOUL_TETHER: [
        {
            "name": SINNER_RESONANCE_KEY,
            "type": "resonance_picker",
            "label": "Resonance",
            "required": True,
            "applies_to": "candidate_only",
            "show_if": {"soul_tether_role": SoulTetherRole.SINNER.value},
        }
    ],
    _REGISTER_FOR_THE_DURANCE: [_TESTAMENT],
    _ADVANCE_IN_THE_DURANCE: [_TESTAMENT],
}

_HIDDEN = "hidden"
_PERSON_SEARCH = "character_search"
_COVENANT_PICKER = "covenant_picker"
_VOW_PICKER = "covenant_role_picker"
_SELECT = "select"
#: Fields whose answer reads as words; the rest hold a row's number.
_SHOWN_AS_WORDS = frozenset({"text", "textarea", _SELECT})
_SHOW_IF = "show_if"
_CHOICES_KEY = "choices"


@dataclass(frozen=True)
class RitualChoice:
    """One thing the performer must pick for a ritual that one person performs."""

    #: The name the page sends the picked row's number under.
    field: str
    #: The argument the service takes the row itself as.
    kwarg: str
    label: str
    #: The rows the ritual would take from this character, each with the words it is shown by.
    rows: Callable[[CharacterSheet], list[tuple[Model, str]]]


def _open_affinities(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    from world.magic.services.fall_redemption import affinities_open_to_fall  # noqa: PLC0415

    return [(row, row.name) for row in affinities_open_to_fall(sheet)]


def _summonable_traditions(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    from world.magic.services.ghost_tutor import summonable_traditions  # noqa: PLC0415

    return [(row, row.name) for row in summonable_traditions(sheet)]


def _attunable_items(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    from world.magic.services.touchstones import attunable_items  # noqa: PLC0415

    return [(row, row.display_name) for row in attunable_items(sheet)]


def _rescuable_sinners(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    viewer = sheet.character
    found = [(row, row.character.get_display_name(viewer)) for row in rescuable_sinners(sheet)]
    return sorted(found, key=lambda pair: pair[1])


_CHOICES = {
    "world.magic.services.fall_redemption.perform_fall": RitualChoice(
        "target_affinity", "target_affinity", "Affinity", _open_affinities
    ),
    GHOST_TUTOR_SERVICE_PATH: RitualChoice(
        "tradition_id", "tradition", "Tradition", _summonable_traditions
    ),
    "world.magic.services.touchstones.attune_touchstone": RitualChoice(
        "item_instance_id", "item_instance", "Item", _attunable_items
    ),
    SOUL_TETHER_RESCUE_SERVICE_PATH: RitualChoice(
        "sinner_sheet_id", "sinner", "Sinner", _rescuable_sinners
    ),
}


def ritual_choice(ritual: Ritual) -> RitualChoice | None:
    """The pick a one-person ritual's service cannot do without, or None."""
    return _CHOICES.get(ritual.service_function_path)


def chosen_row(choice: RitualChoice, sheet: CharacterSheet, pk: object) -> Model | None:
    """The row ``pk`` names among those ``sheet`` may pick for ``choice``, or None."""
    wanted = id_kwarg(pk)
    return next((row for row, _label in choice.rows(sheet) if row.pk == wanted), None)


def _led_organizations(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    """The organizations whose rituals this character may lead, as the draft check reads it."""
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    rows = OrganizationMembership.objects.filter(
        persona=sheet.primary_persona,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__can_lead_rituals=True,
        organization__covenant__isnull=True,  # a covenant has its own rites
    ).select_related("organization")
    return [
        (row.organization, row.organization.name) for row in rows.order_by("organization__name")
    ]


def _select(
    name: str,
    label: str,
    rows: Callable[[CharacterSheet], list[tuple[Model, str]]],
    sheet: CharacterSheet | None,
) -> dict[str, Any]:
    offered = [] if sheet is None else rows(sheet)
    return {
        "name": name,
        "type": _SELECT,
        "label": label,
        "required": True,
        "choices": [{"value": row.pk, "label": shown} for row, shown in offered],
    }


def _target_field(kind: ReferenceKind, sheet: CharacterSheet | None) -> dict[str, Any]:
    """The field that names what a group ritual is about, sent as a typed reference."""
    if kind == ReferenceKind.ORGANIZATION:
        field = _select("organization", "Organization", _led_organizations, sheet)
    else:
        field = {
            "name": "target_covenant",
            "type": _COVENANT_PICKER,
            "label": "Covenant",
            "required": True,
        }
    return {**field, "emits_reference": kind.value}


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _known(value: object, members: type[TextChoices] | None) -> object:
    """``value`` as the member of ``members`` it names in any case, else unchanged."""
    if members is None:
        return value
    return next((m for m in members if m.value == str(value).lower()), value)


def _drawable(field: dict[str, Any], *, path: str = "") -> dict[str, Any]:
    """One authored field with a label, its choices spelled out and its known values read."""
    name = field["name"]
    known = _KNOWN_VALUES.get(path, {})
    fallback = "Vow" if field["type"] == _VOW_PICKER else _words(name)
    drawn = {**field, "label": field.get("label") or fallback}
    if name in _REQUIRED_WHEN_SHOWN.get(path, ()):
        drawn["required"] = True
    if not isinstance(drawn.get(_SHOW_IF), dict):
        drawn.pop(_SHOW_IF, None)
    else:
        drawn[_SHOW_IF] = {
            other: str(_known(value, known.get(other))) for other, value in drawn[_SHOW_IF].items()
        }
    options = [_known(option, known.get(name)) for option in drawn.pop("options", None) or []]
    if drawn["type"] == _SELECT and _CHOICES_KEY not in drawn:
        drawn[_CHOICES_KEY] = [
            {
                "value": str(option),
                "label": (
                    option.label if isinstance(option, TextChoices) else _words(str(option).lower())
                ),
            }
            for option in options
        ]
    return drawn


def _authored(ritual: Ritual, key: str) -> list[dict[str, Any]]:
    schema = ritual.input_schema
    fields = schema.get(key) if isinstance(schema, dict) else None
    # The blob is typed by hand: a field with no name or type is left out, not a broken page.
    return [f for f in fields or [] if isinstance(f, dict) and f.get("name") and f.get("type")]


def participant_fields(ritual: Ritual) -> list[dict[str, Any]]:
    """What each person who takes part chooses for themselves."""
    asked = [
        *_authored(ritual, "participant_fields"),
        *_ASKED_OF_THE_INVITED.get(ritual.service_function_path, ()),
    ]
    return [_drawable(field) for field in asked if field["type"] != _HIDDEN]


def session_terms(session: RitualSession) -> list[dict[str, str]]:
    """What the initiator proposed and the role each person who joined took, in words.

    An invited player reads it before they answer."""
    ritual = session.ritual
    terms = []
    for ref in session.references.all():
        about = ref.ref_covenant or ref.ref_organization
        if ref.participant_id is None and about is not None:
            terms.append({"label": ref.get_kind_display(), "value": about.name})
    for authored in _authored(ritual, "fields"):
        answer = session.session_kwargs.get(authored["name"])
        if authored["type"] not in _SHOWN_AS_WORDS or answer in (None, ""):
            continue
        field = _drawable(authored, path=ritual.service_function_path)
        words = {choice["value"]: choice["label"] for choice in field.get(_CHOICES_KEY, ())}
        terms.append({"label": field["label"], "value": words.get(str(answer), str(answer))})
    for joined in session.participants_cached:
        if joined.state != ParticipantState.ACCEPTED:
            continue
        roles = [
            ref.ref_covenant_role.name
            for ref in session.references.all()
            if ref.participant_id == joined.pk and ref.ref_covenant_role is not None
        ]
        tether_role = joined.participant_kwargs.get("soul_tether_role")
        if tether_role in SoulTetherRole.values:
            roles.append(SoulTetherRole(tether_role).label)
        terms.extend({"label": joined.name_shown(), "value": role} for role in roles)
    return terms


def ritual_form(ritual: Ritual, sheet: CharacterSheet | None) -> dict[str, Any] | None:
    """The form the web draws to begin ``ritual`` as ``sheet``; None when it asks for nothing.

    ``sheet`` is the character the player acts as. Without one the picks that depend on the
    character are empty.
    """
    path = ritual.service_function_path
    target = _SESSION_TARGETS.get(path)
    choice = ritual_choice(ritual)
    alone = ritual.participation_rule == ParticipationRule.SINGLE_ACTOR
    supplied: list[dict[str, Any]] = []
    # The invitation dialog asks whom to invite; a second field for it would be sent nowhere.
    left_out = {_HIDDEN} if alone else {_HIDDEN, _PERSON_SEARCH}
    if target is not None:
        supplied.append(_target_field(target, sheet))
        left_out.add(_COVENANT_PICKER)
    if choice is not None:
        supplied.append(_select(choice.field, choice.label, choice.rows, sheet))
    supplied_names = {field["name"] for field in supplied}
    fields = supplied + [
        _drawable(field, path=path)
        for field in _authored(ritual, "fields")
        if field["type"] not in left_out and field["name"] not in supplied_names
    ]
    own = participant_fields(ritual)
    if ritual.input_schema is None and not fields:
        return None
    return {"fields": fields, "participant_fields": own}
