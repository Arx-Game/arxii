"""Superuser page that creates the default rows the database lacks (#5607, #5609).

``world.seeds.default_rows`` does the work. It creates a missing row, fills a column that is
blank and adds a link that is missing; a row that exists is left as it is, whatever its
values, and nothing is removed or deleted. The rows are credited to the superuser who
pressed, who is linked to a contributor on the spot when they have none, as the table pastes
do, and each created row, filled column and added link is written to the admin log under
them.
"""

from __future__ import annotations

from itertools import groupby

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.paste_common import paste_contributor
from web.admin.tuning.views import superuser_required
from world.seeds.default_rows import (
    DefaultRowsCreated,
    create_missing_default_rows,
    missing_default_rows,
)

TITLE = "Create the missing default rows"
PAGE_NAME = "admin_default_rows"
ISSUE = "#5609"


def _created_message(created: DefaultRowsCreated) -> str:
    groups = ", ".join(f"{group} {count}" for group, count in created.per_group.items())
    return (
        f"Created {len(created.rows)} rows, filled {len(created.filled)} fields and "
        f"added {len(created.linked)} links: {groups}."
    )


def _log(user_pk: int, created: DefaultRowsCreated) -> None:
    """One admin log entry for each row created, column filled and link added."""
    log = LogEntry.objects.log_actions
    log(
        user_pk,
        created.rows,
        ADDITION,
        change_message=f"Created as a missing default row ({ISSUE})",
    )
    for filled in created.filled:
        log(
            user_pk,
            [filled.row],
            CHANGE,
            change_message=f"Filled blank {filled.column} as a default row ({ISSUE})",
        )
    for link in created.linked:
        log(
            user_pk,
            [link.row],
            CHANGE,
            change_message=f"Added {link.target} to {link.field} as a default row ({ISSUE})",
        )


@superuser_required
def default_rows(request: HttpRequest) -> HttpResponse:
    """GET lists the missing default rows by group; POST creates them."""
    if request.method == "POST":
        try:
            contributor = paste_contributor(request.user)
        except ValueError as refusal:
            messages.error(request, str(refusal))
            return redirect(reverse(PAGE_NAME))
        created = create_missing_default_rows(written_by=contributor)
        if created.changed:
            _log(request.user.pk, created)
            messages.success(request, _created_message(created))
        elif created.refused or created.blocked:
            messages.warning(request, "Nothing was created, filled or linked.")
        else:
            messages.warning(request, "Every default row exists.")
        for refused in created.refused:
            messages.error(request, f"Not done: {refused.group}, {refused.label}. {refused.reason}")
        for group, blocked in groupby(created.blocked, key=lambda row: row.spec.group):
            waiting = list(blocked)
            messages.error(
                request,
                f"Not done: {group}, {len(waiting)} waiting on a row that is missing. "
                f"The first is {waiting[0].spec.label}, which "
                f"{waiting[0].blocked_by or 'needs a row that was not created first'}.",
            )
        return redirect(reverse(PAGE_NAME))
    missing = missing_default_rows()
    groups = [(name, list(rows)) for name, rows in groupby(missing, key=lambda row: row.spec.group)]
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "missing": missing,
        "groups": groups,
        "creatable": sum(1 for row in missing if not row.blocked_by),
    }
    return render(request, "admin/default_rows.html", context)
