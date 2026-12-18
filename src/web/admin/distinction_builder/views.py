"""The Distinction Builder (#3675): effects, exclusions and offers on one page.

Pattern: the Upbringing Builder / the tradition slate page. One "distinction"
here is a `Distinction` plus every `DistinctionEffect` and `DistinctionOffer`
hanging off it, plus its own `mutually_exclusive_with` M2M. Save writes the
whole page in one transaction and credits every touched `CreditedContent` row
(the distinction, every effect, every offer - all three inherit it) once the
operator has a linked `ContentContributor`; an unlinked operator sees the
setup guidance instead and nothing is saved, mirroring the Workbench's own gate.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.contrib import admin, messages
from django.db import transaction
from django.forms import Media
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from web.admin.authoring.contributors import current_contributor
from web.admin.authoring.credit import stamp_reviewed, stamp_written
from web.admin.authoring.identity_map import flush_refused_instances
from web.admin.distinction_builder import live
from web.admin.distinction_builder.forms import (
    DistinctionEffectFormSet,
    DistinctionForm,
    DistinctionOfferFormSet,
)
from web.admin.tuning.views import superuser_required
from world.character_creation.constants import OfferChapter
from world.character_creation.models import DistinctionOffer, OfferFirstLook
from world.contributors.models import ContentContributor
from world.distinctions.models import Distinction, DistinctionEffect


@dataclass
class _BuilderForms:
    """The three form layers one distinction's page needs, bundled (ruff PLR0913)."""

    form: DistinctionForm
    effects: DistinctionEffectFormSet
    offers: DistinctionOfferFormSet

    @property
    def media(self) -> Media:
        return self.form.media + self.effects.media + self.offers.media


def _build_forms(request: HttpRequest, distinction: Distinction) -> _BuilderForms:
    data = request.POST if request.method == "POST" else None
    form = DistinctionForm(data, instance=distinction)
    effects = DistinctionEffectFormSet(
        data,
        instance=distinction,
        prefix="effects",
        queryset=DistinctionEffect.objects.select_related(
            "target__category",
            "target__target_being",
            "target__target_scope_check_type",
            "target__target_check_category",
        ),
    )
    offers = DistinctionOfferFormSet(
        data,
        instance=distinction,
        prefix="offers",
        queryset=DistinctionOffer.objects.select_related(
            "schooling_line",
            "glimpse_tag",
            "origin_choice__slot__template",
            "enemy_reason",
            "appearance_section",
        ),
    )
    return _BuilderForms(form, effects, offers)


def _sync_tradition_step_offer_copy(
    distinction: Distinction, contributor: ContentContributor
) -> None:
    """A TRADITION_STEP offer's name/player_line mirror its schooling line, always.

    Never typed on this page for that chapter - whatever the form posted for
    ``name``/``player_line`` on a TRADITION_STEP row is overwritten here from
    the schooling line itself, the one place that wording is authored (#3675
    review round 1, Demo-fidelity defect A). Runs over every current
    TRADITION_STEP offer on the distinction, not just rows this request's
    formset touched, so a row created this save is corrected too.
    """
    offers = DistinctionOffer.objects.filter(
        distinction=distinction, chapter=OfferChapter.TRADITION_STEP, schooling_line__isnull=False
    ).select_related("schooling_line")
    for offer in offers:
        line = offer.schooling_line
        if offer.name != line.name or offer.player_line != line.player_line:
            offer.name = line.name
            offer.player_line = line.player_line
            offer.save(update_fields=["name", "player_line"])
            stamp_written(offer, contributor)


#: The formset's own delete flag and the form-only pins field (#3709).
_DELETE_KEY = "DELETE"
FIRST_LOOK_FIELD = "first_look"


def _set_first_look_pins(offers: DistinctionOfferFormSet) -> None:
    """Write each surviving offer row's "First look for" pins (#3709).

    The pins are a through-model M2M (``OfferFirstLook``), declared on ``OfferForm``
    outside ``Meta.fields`` so ``save_m2m`` never touches them. Written as a diff, not a
    ``set()``: a pin that stays keeps its ``preselected`` flag (#4865, the suggested life,
    authored on the Beginning admin and by the paste's star), a pin that goes is deleted,
    a new one is made plain. A deleted row is skipped: its pins went with it.
    """
    for form in offers.forms:
        if not form.is_valid() or form.cleaned_data.get(_DELETE_KEY) or not form.instance.pk:
            continue
        if not form.has_changed() and FIRST_LOOK_FIELD not in form.changed_data:
            continue
        wanted = {b.pk for b in form.cleaned_data.get(FIRST_LOOK_FIELD, [])}
        pins = form.instance.pins
        pins.exclude(beginning_id__in=wanted).delete()
        present = set(pins.values_list("beginning_id", flat=True))
        OfferFirstLook.objects.bulk_create(
            OfferFirstLook(offer=form.instance, beginning_id=b) for b in wanted - present
        )


def _render_page(
    request: HttpRequest,
    distinction: Distinction,
    forms: _BuilderForms,
    *,
    needs_setup: bool = False,
) -> HttpResponse:
    return render(
        request,
        "admin/distinction_builder/page.html",
        {
            # The admin chrome (site header, user tools, theme toggle) reads these. The
            # app-list sidebar stays off: the builder's two columns need the width.
            **admin.site.each_context(request),
            "is_nav_sidebar_enabled": False,
            "title": distinction.name if distinction.pk else "New Distinction",
            "distinction": distinction,
            "form": forms.form,
            "effects": forms.effects,
            "offers": forms.offers,
            "offer_rows": live.sorted_offer_forms(forms.offers),
            "opener_field_map": live.opener_field_map(),
            "default_slate_url": live.default_slate_url(),
            "needs_setup": needs_setup,
            "media": forms.media,
            "rail": live.rail_counts(distinction) if distinction.pk else None,
            "checks": live.checks(distinction) if distinction.pk else [],
            "preview": live.preview_line(distinction) if distinction.pk else None,
        },
    )


@superuser_required
def distinction_builder(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    """GET renders the page; POST saves every row in one transaction and credits the operator."""
    distinction = Distinction() if pk is None else get_object_or_404(Distinction, pk=pk)
    contributor = current_contributor(request.user)
    forms = _build_forms(request, distinction)
    if request.method == "POST":
        if contributor is None:
            return _render_page(request, distinction, forms, needs_setup=True)
        valid = forms.form.is_valid() and forms.effects.is_valid() and forms.offers.is_valid()
        if valid:
            with transaction.atomic():
                saved = forms.form.save()
                # The form writes the tags; the sun tier reads the cached list (#5557).
                saved.drop_cached_tags()
                forms.effects.instance = saved
                saved_effects = forms.effects.save()
                forms.offers.instance = saved
                saved_offers = forms.offers.save()
                stamp_written(saved, contributor)
                for row in (*saved_effects, *saved_offers):
                    stamp_written(row, contributor)
                _set_first_look_pins(forms.offers)
                _sync_tradition_step_offer_copy(saved, contributor)
            messages.success(request, "Saved and credited to you.")
            return redirect(reverse("admin_distinction_builder", args=[saved.pk]))
        # Drop the refused rows from the identity map once the errors have rendered,
        # even when the render itself raises.
        try:
            return _render_page(request, distinction, forms)
        finally:
            flush_refused_instances(forms.form, forms.effects, forms.offers)
    return _render_page(request, distinction, forms, needs_setup=contributor is None)


@superuser_required
def distinction_builder_pick(request: HttpRequest) -> HttpResponse:
    """GET `?pk=` redirect target for the Builders panel's distinction picker (#3675 Task 10).

    The panel's `<select>` posts nothing of its own - it only names which
    existing row to open - so this is a plain redirect, not a form view. A
    missing or unknown pk is a 400, never a silent redirect to a stale or
    absent row.
    """
    pk_raw = request.GET.get("pk", "")
    if not pk_raw.isdigit() or not Distinction.objects.filter(pk=pk_raw).exists():
        return HttpResponseBadRequest("Pick a distinction to open.")
    return redirect("admin_distinction_builder", pk=int(pk_raw))


@superuser_required
@require_POST
def distinction_builder_review(request: HttpRequest, pk: int) -> HttpResponse:
    """Mark this distinction, its effects and its offers reviewed."""
    distinction = get_object_or_404(Distinction, pk=pk)
    contributor = current_contributor(request.user)
    if contributor is None:
        messages.error(request, "Link a contributor before marking this distinction reviewed.")
    else:
        stamp_reviewed(distinction, contributor)
        for effect in distinction.effects.all():
            stamp_reviewed(effect, contributor)
        for offer in distinction.offers.all():
            stamp_reviewed(offer, contributor)
        messages.success(request, "Marked reviewed.")
    return redirect(reverse("admin_distinction_builder", args=[pk]))
