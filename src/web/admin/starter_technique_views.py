"""Superuser page that makes the placeholder techniques and clears the old ones (#5965).

One press makes three techniques on each Path for every Gift, each named PLACEHOLDER and what
it is, and clears the old techniques that are ticked. ``world.seeds.starter_techniques`` does
the work.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.paste_common import paste_contributor
from web.admin.tuning.views import superuser_required
from world.magic.models import Technique
from world.seeds.default_rows import CREATED_LOG_PREFIX
from world.seeds.default_rows.starter_technique_rows import STARTER_EFFECTS, STARTER_GIFTS
from world.seeds.starter_techniques import (
    TechniquesReplaced,
    missing_starter_rows,
    old_techniques,
    replace_techniques,
)

TITLE = "Replace the old techniques"
PAGE_NAME = "admin_starter_techniques"
ISSUE = "#5965"
#: The name of the tick boxes.
REMOVE_FIELD = "remove"


def _log(user_pk: int, done: TechniquesReplaced) -> None:
    log = LogEntry.objects.log_actions
    log(user_pk, done.created.rows, ADDITION, change_message=f"{CREATED_LOG_PREFIX} ({ISSUE})")
    log(user_pk, done.removed, DELETION, change_message=f"Replaced technique ({ISSUE})")
    log(user_pk, done.unlisted, CHANGE, change_message=f"No longer offered ({ISSUE})")


def _report(request: HttpRequest, done: TechniquesReplaced) -> None:
    made = sum(isinstance(row, Technique) for row in done.created.rows)
    gone, kept = len(done.removed), len(done.unlisted)
    messages.success(
        request,
        f"Created {made} technique{pluralize(made)} and deleted {gone} old one{pluralize(gone)}.",
    )
    if kept:
        messages.warning(
            request,
            f"Kept {kept} old technique{pluralize(kept)} that something still uses. "
            "New characters are no longer offered them.",
        )
    if done.held_back:
        messages.warning(
            request, "No old technique was touched, because some new rows could not be made."
        )
    for refused in done.created.refused:
        messages.error(request, f"Not done: {refused.label}. {refused.reason}")
    # Many rows can wait on the same missing one, so each reason is said once.
    for reason in dict.fromkeys(row.blocked_by for row in done.created.blocked):
        messages.error(request, f"Not done: a new row {reason}.")


def _press(request: HttpRequest) -> None:
    try:
        contributor = paste_contributor(request.user)
    except ValueError as refusal:
        messages.error(request, str(refusal))
        return
    ticked = {int(pk) for pk in request.POST.getlist(REMOVE_FIELD) if pk.isdecimal()}
    done = replace_techniques(ticked, written_by=contributor)
    _log(request.user.pk, done)
    _report(request, done)


@superuser_required
def starter_techniques(request: HttpRequest) -> HttpResponse:
    """GET lists the old techniques; POST makes the new ones and clears the ticked ones."""
    if request.method == "POST":
        _press(request)
        return redirect(reverse(PAGE_NAME))
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "old_techniques": old_techniques(),
        "missing": missing_starter_rows(),
        "listed": len(STARTER_EFFECTS) * len(STARTER_GIFTS),
        "remove_field": REMOVE_FIELD,
    }
    return render(request, "admin/starter_techniques.html", context)
