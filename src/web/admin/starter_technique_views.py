"""Superuser page that clears the old techniques (#5965).

The default rows page makes three techniques on each Path for every Gift. Once they are all
there, one press here clears the old techniques that are ticked.
``world.seeds.starter_techniques`` does the work.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.tuning.views import superuser_required
from world.seeds.starter_techniques import (
    OldTechniquesCleared,
    clear_old_techniques,
    missing_starter_rows,
    old_techniques,
)

TITLE = "Remove the old techniques"
PAGE_NAME = "admin_starter_techniques"
ISSUE = "#5965"
#: The name of the tick boxes.
REMOVE_FIELD = "remove"


def _log(user_pk: int, done: OldTechniquesCleared) -> None:
    log = LogEntry.objects.log_actions
    log(user_pk, done.removed, DELETION, change_message=f"Replaced technique ({ISSUE})")
    log(user_pk, done.unlisted, CHANGE, change_message=f"No longer offered ({ISSUE})")


def _report(request: HttpRequest, done: OldTechniquesCleared) -> None:
    if done.held_back:
        messages.warning(
            request,
            "No old technique was touched, because some of the new ones are not made yet.",
        )
        return
    gone, kept = len(done.removed), len(done.unlisted)
    messages.success(request, f"Deleted {gone} old technique{pluralize(gone)}.")
    if kept:
        messages.warning(
            request,
            f"Kept {kept} old technique{pluralize(kept)} that something still uses. "
            "New characters are no longer offered them.",
        )


@superuser_required
def starter_techniques(request: HttpRequest) -> HttpResponse:
    """GET lists the old techniques; POST clears the ticked ones."""
    if request.method == "POST":
        ticked = {int(pk) for pk in request.POST.getlist(REMOVE_FIELD) if pk.isdecimal()}
        done = clear_old_techniques(ticked)
        _log(request.user.pk, done)
        _report(request, done)
        return redirect(reverse(PAGE_NAME))
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "old_techniques": old_techniques(),
        "missing": missing_starter_rows(),
        "remove_field": REMOVE_FIELD,
    }
    return render(request, "admin/starter_techniques.html", context)
