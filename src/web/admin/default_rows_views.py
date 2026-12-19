"""Superuser page that creates the default rows the database lacks (#5607).

``world.seeds.default_rows`` does the work and only ever creates. A row that exists is left
as it is, whatever its values; nothing is changed or deleted. The rows are credited to the
superuser who pressed, who is linked to a contributor on the spot when they have none, as
the table pastes do, and each created row is written to the admin log under them.
"""

from __future__ import annotations

from itertools import groupby

from django.contrib import messages
from django.contrib.admin.models import ADDITION, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.paste_common import paste_contributor
from web.admin.tuning.views import superuser_required
from world.seeds.default_rows import create_missing_default_rows, missing_default_rows

TITLE = "Create the missing default rows"
PAGE_NAME = "admin_default_rows"


def _created_message(per_group: dict[str, int]) -> str:
    groups = ", ".join(f"{group} {count}" for group, count in per_group.items())
    return f"Created {sum(per_group.values())} rows: {groups}."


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
        if created.rows:
            LogEntry.objects.log_actions(
                request.user.pk,
                created.rows,
                ADDITION,
                change_message="Created as a missing default row (#5607)",
            )
            messages.success(request, _created_message(created.per_group))
        elif created.refused or created.blocked:
            messages.warning(request, "No row was created.")
        else:
            messages.warning(request, "Every default row exists.")
        for refused in created.refused:
            messages.error(
                request, f"Not created: {refused.group}, {refused.label}. {refused.reason}"
            )
        for blocked in created.blocked:
            waiting_on = blocked.blocked_by or "needs a row that was not created first"
            messages.error(
                request,
                f"Not created: {blocked.spec.group}, {blocked.spec.label}. It {waiting_on}.",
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
