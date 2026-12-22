"""Superuser page that makes the default rows and values the database lacks (#5607, #5609, #5640).

``world.seeds.default_rows`` does the work, for the groups staff tick. It creates a missing
row, fills a blank column, adds a missing link and changes a listed value from its listed old
one. Nothing is removed or deleted, and each of these is done once, so what staff rename,
delete or set back stays as they left it. The rows are credited to the superuser who
pressed, who is linked to a contributor on the spot when they have none, as the table pastes
do, and every write is in the admin log under them.
"""

from __future__ import annotations

from collections.abc import Collection, Sized
from dataclasses import dataclass, field

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.change_values import FieldChange, change_record
from web.admin.paste_common import paste_contributor
from web.admin.tuning.views import superuser_required
from world.seeds.default_rows import (
    CREATED_LOG_PREFIX,
    GROUP_NOTES,
    DefaultRowsCreated,
    MissingDefaultRow,
    create_missing_default_rows,
    missing_default_rows,
)

TITLE = "Create the missing default rows"
PAGE_NAME = "admin_default_rows"
ISSUE = "#5640"
#: The name of the tick boxes.
GROUP_FIELD = "group"


@dataclass
class PageGroup:
    """One group of the list as the page shows it."""

    name: str
    rows: list[MissingDefaultRow] = field(default_factory=list)

    @property
    def note(self) -> str:
        """What starts to happen in play once the group's rows exist, if anything does."""
        return GROUP_NOTES.get(self.name, "")

    @property
    def ready(self) -> int:
        """How many of the writes a press can do."""
        return sum(1 for row in self.rows if not row.blocked_by)

    @property
    def needs(self) -> list[str]:
        """The other groups that make rows this one needs."""
        return list(dict.fromkeys(name for row in self.rows for name in row.needs_groups))


def _by_group(rows: list[MissingDefaultRow]) -> list[PageGroup]:
    groups: dict[str, PageGroup] = {}
    for row in rows:
        groups.setdefault(row.spec.group, PageGroup(row.spec.group)).rows.append(row)
    return list(groups.values())


def _count(done: Sized, noun: str) -> str:
    """How many things a press did, "1 row" or "4 rows"."""
    return f"{len(done)} {noun}{pluralize(done)}"


def _created_message(created: DefaultRowsCreated) -> str:
    groups = ", ".join(f"{group} {count}" for group, count in created.per_group.items())
    return (
        f"Created {_count(created.rows, 'row')}, filled {_count(created.filled, 'field')}, "
        f"added {_count(created.linked, 'link')} and changed "
        f"{_count(created.changed_values, 'value')}: {groups}."
    )


def _log(user_pk: int, created: DefaultRowsCreated) -> None:
    """One admin log entry for each row created, column filled, link added and value changed."""
    log = LogEntry.objects.log_actions
    log(user_pk, created.rows, ADDITION, change_message=f"{CREATED_LOG_PREFIX} ({ISSUE})")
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
    for changed in created.changed_values:
        values = [FieldChange(v.field, v.before, v.after) for v in changed.spec.changes]
        log(user_pk, [changed.row], CHANGE, change_message=change_record(values))


def _press(request: HttpRequest, groups: Collection[str]) -> None:
    """Do the ticked groups and say what was done and what was not."""
    try:
        contributor = paste_contributor(request.user)
    except ValueError as refusal:
        messages.error(request, str(refusal))
        return
    created = create_missing_default_rows(groups, written_by=contributor)
    if created.changed:
        _log(request.user.pk, created)
        messages.success(request, _created_message(created))
    elif created.refused or created.blocked:
        messages.warning(request, "Nothing was created, filled, linked or changed.")
    else:
        messages.warning(request, "Every default row in the ticked groups exists.")
    for refused in created.refused:
        messages.error(request, f"Not done: {refused.group}, {refused.label}. {refused.reason}")
    for group in _by_group(created.blocked):
        first = group.rows[0]
        messages.error(
            request,
            f"Not done: {group.name}, {len(group.rows)} waiting on a row that is missing. "
            f"The first is {first.spec.label}, which "
            f"{first.blocked_by or 'needs a row that was not created first'}.",
        )


@superuser_required
def default_rows(request: HttpRequest) -> HttpResponse:
    """GET lists the missing default rows by group; POST makes those of the ticked groups."""
    if request.method == "POST":
        groups = request.POST.getlist(GROUP_FIELD)
        if groups:
            _press(request, groups)
        else:
            messages.warning(request, "Tick at least one group first. Nothing was done.")
        return redirect(reverse(PAGE_NAME))
    missing = missing_default_rows()
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "missing": missing,
        "groups": _by_group(missing),
        "group_field": GROUP_FIELD,
        "creatable": sum(1 for row in missing if not row.blocked_by),
    }
    return render(request, "admin/default_rows.html", context)
