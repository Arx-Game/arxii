"""Workbench deep-link building, shared by every stock-admin surface (#3020).

Promoted from ``content_row_export_views._workbench_url`` (#3018) so the
credit-status changelist cell, the change-form object-tool link, and the
row-export fallbacks all build the same URL the same way.
"""

from __future__ import annotations

from urllib.parse import urlencode

from django.contrib import admin
from django.db.models import Model
from django.urls import NoReverseMatch, reverse

from core.app_domains import resolve_model_by_name
from world.character_creation.models import Beginnings, OriginTemplate
from world.character_sheets.models import CharacterSheet
from world.combat.models import CreatureTemplate
from world.conditions.models import ConditionStage, ConditionTemplate
from world.covenants.models import CharacterVowFocusPick, CovenantRole
from world.distinctions.models import Distinction
from world.magic.services.soulfray import is_soulfray_stage
from world.mechanics.models import Application, Property, PropertyDetonation
from world.missions.constants import OptionKind
from world.missions.models import MissionOption, MissionOptionOpponentLine
from world.societies.models import Organization, Society
from world.worship.models import WorshippedBeing

#: Model -> the custom page that edits one of its rows (a Soulfray ConditionStage is the
#: one conditional case and is handled in ``builder_url``).
_BUILDER_ROUTES: tuple[tuple[type[Model], str], ...] = (
    (OriginTemplate, "admin_upbringing_builder"),
    (Beginnings, "admin_tradition_slate"),
    (Distinction, "admin_distinction_builder"),
    (CreatureTemplate, "admin_standoff_profile"),
    (Organization, "admin_faction_rules_organization"),
    (Society, "admin_faction_rules_society"),
    (MissionOptionOpponentLine, "admin_placement_mission"),
    (WorshippedBeing, "admin_being_service"),
    (MissionOption, "admin_trial_builder"),
    (CovenantRole, "admin_vow_builder"),
    (Application, "admin_power_builder"),
)


def builder_url(obj: object) -> str:
    """The custom-admin-page builder route for ``obj``, or "" when it has none.

    Generalised from ``upbringing_builder_tags.builder_url`` (#3660) so the
    Beginnings change form's "Open the tradition slate" object tool (#3675)
    shares the same lookup rather than re-deriving it. ``OriginTemplate``
    opens on the Upbringing Builder; ``Beginnings`` opens on the tradition
    slate page keyed by its own pk; ``Distinction`` opens on the Distinction
    Builder (#3675 Task 8); a Soulfray ``ConditionStage`` opens on the Soulfray
    Stage Builder (#4089). Any other condition's stage has no builder. A
    ``CreatureTemplate`` opens on the Standoff Profile Builder (#4354). An ``Organization``
    or ``Society`` opens on its Faction Rules page, and a mission option opponent line on
    its Placement page (#4361). A ``WorshippedBeing`` opens on the Being Service
    builder (#4333). A CHECK ``MissionOption`` opens on the Trial builder (#4513). A
    ``CovenantRole`` opens on its vow page (#4880). An ``Application`` opens on the Power
    Builder (#5066). A ``PropertyDetonation`` opens on the Volatile object kind builder
    (#4154), keyed by its property.
    """
    if isinstance(obj, ConditionStage):
        if obj.pk and is_soulfray_stage(obj):
            return reverse("admin_soulfray_builder", args=[obj.pk])
        return ""
    if isinstance(obj, PropertyDetonation):
        # The page is keyed by the property, which the detonation hangs off.
        return reverse("admin_volatile_kind", args=[obj.property_id]) if obj.pk else ""
    if isinstance(obj, MissionOption) and obj.option_kind != OptionKind.CHECK:
        return ""  # a trial's routes are keyed by a check's outcome tiers
    for model, url_name in _BUILDER_ROUTES:
        if isinstance(obj, model):
            return reverse(url_name, args=[obj.pk]) if obj.pk else ""
    return ""


#: Model -> the object-tool text for its builder page; checked in order, so the
#: ``MissionOption`` entry stays after ``MissionOptionOpponentLine``.
_BUILDER_LABELS: tuple[tuple[type[Model] | tuple[type[Model], ...], str], ...] = (
    (OriginTemplate, "Open in Upbringing Builder"),
    (Beginnings, "Open the tradition slate"),
    (Distinction, "Open in Distinction Builder"),
    (CreatureTemplate, "Open the Standoff Profile Builder"),
    (WorshippedBeing, "Open the Being Service builder"),
    ((Organization, Society), "Edit its faction rules"),
    (MissionOptionOpponentLine, "Open the Placement page"),
    (MissionOption, "Open in Trial builder"),
    (CovenantRole, "Open the vow page"),
    (Application, "Open in the Power Builder"),
    (PropertyDetonation, "Open in the Volatile object kind builder"),
)


def builder_label(obj: object) -> str:
    """The object-tool link text for ``builder_url(obj)``; "" when it has no builder page."""
    if isinstance(obj, ConditionStage):
        return "Open in Soulfray Stage Builder" if is_soulfray_stage(obj) else ""
    for model, label in _BUILDER_LABELS:
        if isinstance(obj, model):
            return label
    return ""


def combo_map_url(obj: object) -> str:
    """The combo map page for a property or a condition (#4891), or "" for anything else."""
    if isinstance(obj, Property) and obj.pk:
        return reverse("admin_combo_map_property", args=[obj.pk])
    if isinstance(obj, ConditionTemplate) and obj.pk:
        return reverse("admin_combo_map_condition", args=[obj.pk])
    return ""


def kit_view_url(obj: object) -> str:
    """The kit view for a character sheet or a chosen focus pick's character (#4918), or "".

    ``CharacterCovenantRole`` has no admin page, so the chosen pick's change form is the
    membership-level form that carries the link.
    """
    if isinstance(obj, CharacterSheet) and obj.pk:
        return reverse("admin_kit_view", args=[obj.pk])
    if isinstance(obj, CharacterVowFocusPick) and obj.pk:
        return reverse("admin_kit_view", args=[obj.character_role.character_sheet_id])
    return ""


def workbench_editor_url(model_label: str, pk: object) -> str:
    """Build the Authoring Workbench editor deep-link for one row.

    Unlike a per-model admin change-form URL, this always resolves -
    ``admin_authoring_editor`` is a fixed route, not one built off the admin
    registry (#3019 review, Item 2).
    """
    query = urlencode({"model": model_label, "pk": pk})
    return f"{reverse('admin_authoring_editor')}?{query}"


def workbench_page_url(model_label: str, pk: object) -> str:
    """Build the Authoring Workbench PAGE link that opens one row (#4155).

    For a link a browser navigates to (a change form's object tool, a bookmark):
    the dashboard, which loads htmx and swaps the row's editor fragment into its
    own panel on load. ``workbench_editor_url`` above is the fragment's own URL
    and belongs only in an ``hx-get`` inside that page: served as a document it
    has no htmx, and every action button on it fell back to a plain form POST
    the fragment view never reads, which dropped the edit.
    """
    query = urlencode({"model": model_label, "pk": pk})
    return f"{reverse('admin_authoring')}?{query}"


def admin_change_url(model_label: str, pk: object) -> str | None:
    """Stock-admin change-form link for one row, or ``None`` when it has no ``ModelAdmin``.

    The inverse of ``workbench_editor_url``: the workbench editor only ever
    exposes a row's prose fields, so this is the link an author follows to
    reach everything else on the row (sort orders, flags, foreign keys).

    Not every credited model has a registered ``ModelAdmin`` (inline-only
    payload rows such as ``magic.TechniqueDamageProfile`` never get one) - so checking
    ``admin.site._registry`` first keeps
    an unregistered model from ever reaching ``reverse()``. The
    ``NoReverseMatch`` catch is defense in depth for any other reason
    ``admin:<app_label>_<model_name>_change`` might not resolve. Callers
    render nothing for ``None`` rather than a dead link.

    Promoted here from ``authoring.views._admin_change_url`` so the
    related-entries pane and the backlog queue build the same URL the same
    way - the ``(model_label, pk)`` signature both ``RelatedEntry`` and
    ``BacklogRow`` can satisfy, since neither carries the model class itself.
    """
    return _registered_admin_reverse(model_label, "change", args=(pk,))


def admin_changelist_url(model_label: str) -> str | None:
    """Stock-admin changelist link for a whole model, or ``None`` when it has no ``ModelAdmin``.

    The table-level sibling of ``admin_change_url``. The Required content panel
    (#3831) links every dependency to the page where staff author its rows, and a
    model with no registered admin renders no link rather than a dead one.
    """
    return _registered_admin_reverse(model_label, "changelist")


def _registered_admin_reverse(
    model_label: str, view: str, *, args: tuple[object, ...] = ()
) -> str | None:
    """Reverse ``admin:<app>_<model>_<view>`` only for a model registered in ``admin.site``.

    Checking the registry first keeps an unregistered model from ever reaching
    ``reverse()``; the ``NoReverseMatch`` catch is defense in depth.
    """
    try:
        model = resolve_model_by_name(model_label)
    except LookupError:
        return None
    if model not in admin.site._registry:  # noqa: SLF001
        return None
    app_label = model._meta.app_label  # noqa: SLF001
    model_name = model._meta.model_name  # noqa: SLF001
    try:
        return reverse(f"admin:{app_label}_{model_name}_{view}", args=args)
    except NoReverseMatch:
        return None
