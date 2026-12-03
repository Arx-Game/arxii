"""The Volatile object kind builder (#4154): one volatile object kind on one page.

A kind of volatile object is a ``Property`` with a ``PropertyDetonation`` (the pool it
sets off and the amplify percent) and the ``Application`` rows that pair a capability
with it. Pattern: the Power Builder. Superuser-only; an operator with no linked
``ContentContributor`` sees the setup guidance and nothing is saved. The existing
separate admins for those rows stay.

The forms are plain forms, so a refused submit never writes onto an identity-mapped
row. The rows a save can write are also kept in a ``CacheGuard`` and put back on every
path that does not commit (refusal, setup gate, an error out of the save).
"""

from __future__ import annotations

from django.contrib import admin, messages
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from actions.models import ConsequencePool
from core.identity_map import CacheGuard
from web.admin.authoring.contributors import current_contributor
from web.admin.tuning.views import superuser_required
from web.admin.volatile_kind_builder import live
from web.admin.volatile_kind_builder.forms import (
    APPLICATIONS_PREFIX,
    ApplicationFormSet,
    BaseApplicationFormSet,
    DetonationForm,
    PropertyForm,
)
from web.admin.volatile_kind_builder.save import kept_rows, save_kind, watch_new_rows
from world.mechanics.models import Application, Property, PropertyDetonation

#: The submit row's three buttons, in admin's own names.
SAVE_ADD_ANOTHER = "_addanother"
SAVE_CONTINUE = "_continue"


def _detonation_of(prop: Property | None) -> PropertyDetonation | None:
    if prop is None:
        return None
    return (
        PropertyDetonation.objects.filter(property=prop).select_related("consequence_pool").first()
    )


def _build_forms(
    request: HttpRequest, prop: Property | None, detonation: PropertyDetonation | None
) -> tuple[PropertyForm, DetonationForm, BaseApplicationFormSet]:
    data = request.POST if request.method == "POST" else None
    stored_apps = list(
        Application.objects.filter(target_property=prop)
        .select_related("capability", "default_template")
        .order_by("name", "pk")
        if prop is not None
        else []
    )
    property_form = PropertyForm(
        data,
        property_pk=prop.pk if prop is not None else None,
        initial=(
            {"name": prop.name, "category": prop.category_id, "description": prop.description}
            if prop is not None
            else {}
        ),
    )
    detonation_form = DetonationForm(
        data,
        initial=(
            {
                "consequence_pool": detonation.consequence_pool_id,
                "amplify_percent": detonation.amplify_percent,
            }
            if detonation is not None
            else {}
        ),
    )
    applications = ApplicationFormSet(
        data,
        prefix=APPLICATIONS_PREFIX,
        property_pk=prop.pk if prop is not None else None,
        own_ids={app.pk for app in stored_apps},
        initial=[
            {
                "application": app.pk,
                "capability": app.capability_id,
                "name": app.name,
                "default_template": app.default_template_id,
            }
            for app in stored_apps
        ],
    )
    return property_form, detonation_form, applications


def _shown_pool(
    detonation_form: DetonationForm, detonation: PropertyDetonation | None
) -> ConsequencePool | None:
    """The pool whose entries show: the posted pick when valid, else the saved one."""
    if detonation_form.is_bound and detonation_form.is_valid():
        return detonation_form.cleaned_data["consequence_pool"]
    return detonation.consequence_pool if detonation is not None else None


def _render_page(
    request: HttpRequest,
    prop: Property | None,
    detonation: PropertyDetonation | None,
    forms: tuple[PropertyForm, DetonationForm, BaseApplicationFormSet],
    *,
    needs_setup: bool = False,
) -> HttpResponse:
    property_form, detonation_form, applications = forms
    title = "Change volatile object kind" if prop is not None else "Add volatile object kind"
    return render(
        request,
        "admin/volatile_kind_builder/page.html",
        {
            # The admin chrome (site header, user tools, theme toggle) reads these.
            **admin.site.each_context(request),
            "is_nav_sidebar_enabled": False,
            "title": title,
            "prop": prop,
            "property_form": property_form,
            "detonation_form": detonation_form,
            "applications": applications,
            "pool_lines": live.pool_lines(_shown_pool(detonation_form, detonation)),
            "placed_text": live.placed_text(live.placed_now(prop)),
            "needs_setup": needs_setup,
            "save_add_another": SAVE_ADD_ANOTHER,
            "save_continue": SAVE_CONTINUE,
        },
    )


def _after_save_url(request: HttpRequest, prop: Property) -> str:
    if SAVE_ADD_ANOTHER in request.POST:
        return reverse("admin_volatile_kind_new")
    if SAVE_CONTINUE in request.POST:
        return reverse("admin_volatile_kind", args=[prop.pk])
    return reverse("admin:arxii_propertydetonation_changelist")


@superuser_required
def volatile_kind(request: HttpRequest, property_pk: int | None = None) -> HttpResponse:
    """GET renders the page; POST saves the property, detonation and applications."""
    prop = None if property_pk is None else get_object_or_404(Property, pk=property_pk)
    detonation = _detonation_of(prop)
    contributor = current_contributor(request.user)
    if request.method != "POST":
        forms = _build_forms(request, prop, detonation)
        return _render_page(request, prop, detonation, forms, needs_setup=contributor is None)
    guard = CacheGuard()
    watch_new_rows(guard)
    guard.keep(*kept_rows(prop))
    committed = False
    try:
        forms = _build_forms(request, prop, detonation)
        if contributor is None:
            return _render_page(request, prop, detonation, forms, needs_setup=True)
        property_form, detonation_form, applications = forms
        # Every form validates (no short-circuit), so every error shows at once.
        valid = [property_form.is_valid(), detonation_form.is_valid(), applications.is_valid()]
        if not all(valid):
            return _render_page(request, prop, detonation, forms)
        saved = save_kind(
            prop, property_form, detonation_form, applications, contributor, request.user.pk
        )
        committed = True
    finally:
        # Nothing was written on a refusal, the setup gate or an error out of the save:
        # every kept row gets its stored values back, after the page has rendered.
        if not committed:
            guard.restore()
    messages.success(request, "Saved and credited to you.")
    return redirect(_after_save_url(request, saved))


@superuser_required
def volatile_kind_pick(request: HttpRequest) -> HttpResponse:
    """GET ``?pk=`` redirect target for a picker: 400 on a missing, unknown or
    non-volatile property pk, never a silent redirect."""
    raw = request.GET.get("pk", "")
    if not raw.isdigit() or not PropertyDetonation.objects.filter(property_id=int(raw)).exists():
        return HttpResponseBadRequest("Pick a volatile object kind to open.")
    return redirect("admin_volatile_kind", property_pk=int(raw))
