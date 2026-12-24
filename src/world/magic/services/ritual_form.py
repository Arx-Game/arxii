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

from world.covenants.constants import BattleBinding, CovenantType
from world.magic.constants import GHOST_TUTOR_SERVICE_PATH, ParticipationRule, ReferenceKind
from world.magic.services.soul_tether import SINNER_RESONANCE_KEY, bound_sinners
from world.magic.types.soul_tether import SoulTetherRole

if TYPE_CHECKING:
    from django.db.models import Model

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Ritual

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
    ]
}

_HIDDEN = "hidden"
_PERSON_SEARCH = "character_search"
_COVENANT_PICKER = "covenant_picker"
_SELECT = "select"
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
    #: The rows this character may pick, each with the words it is shown by.
    rows: Callable[[CharacterSheet], list[tuple[Model, str]]]


def _affinities(_sheet: CharacterSheet) -> list[tuple[Model, str]]:
    from world.magic.models import Affinity  # noqa: PLC0415

    return [(row, row.name) for row in Affinity.objects.order_by("name")]


def _own_traditions(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    rows = sheet.character_traditions.filter(
        left_at__isnull=True, tradition__is_active=True
    ).select_related("tradition")
    return [(row.tradition, row.tradition.name) for row in rows]


def _held_touchstones(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    from world.items.models import ItemInstance  # noqa: PLC0415

    rows = ItemInstance.objects.filter(
        holder_character_sheet=sheet,
        attuned_to_character_sheet__isnull=True,
        template__tied_resonance__isnull=False,
    ).select_related("template")
    return [(row, row.display_name) for row in rows.order_by("pk")]


def _bound_sinners(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    return [(sinner, sinner.primary_persona.name) for sinner in bound_sinners(sheet)]


_CHOICES = {
    "world.magic.services.fall_redemption.perform_fall": RitualChoice(
        "target_affinity", "target_affinity", "Affinity", _affinities
    ),
    GHOST_TUTOR_SERVICE_PATH: RitualChoice(
        "tradition_id", "tradition", "Tradition", _own_traditions
    ),
    "world.magic.services.touchstones.attune_touchstone": RitualChoice(
        "item_instance_id", "item_instance", "Item", _held_touchstones
    ),
    SOUL_TETHER_RESCUE_SERVICE_PATH: RitualChoice(
        "sinner_sheet_id", "sinner", "Sinner", _bound_sinners
    ),
}


def ritual_choice(ritual: Ritual) -> RitualChoice | None:
    """The pick a one-person ritual's service cannot do without, or None."""
    return _CHOICES.get(ritual.service_function_path)


def chosen_row(choice: RitualChoice, sheet: CharacterSheet, pk: object) -> Model | None:
    """The row ``pk`` names among those ``sheet`` may pick for ``choice``, or None."""
    return next((row for row, _label in choice.rows(sheet) if row.pk == pk), None)


def _led_organizations(sheet: CharacterSheet) -> list[tuple[Model, str]]:
    """The organizations whose rituals this character may lead, as the draft check reads it."""
    from world.societies.membership_services import is_generic_organization  # noqa: PLC0415
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    rows = OrganizationMembership.objects.filter(
        persona=sheet.primary_persona,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__can_lead_rituals=True,
    ).select_related("organization__org_type")
    return [
        (row.organization, row.organization.name)
        for row in rows.order_by("organization__name")
        if is_generic_organization(row.organization)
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
    drawn = {**field, "label": field.get("label") or _words(name)}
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
