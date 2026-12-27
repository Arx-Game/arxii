"""Superuser page that replaces the placeholder fighting styles (#5961).

It lists every style that is not one of the game's starting ones, with who uses it. Styles
nobody has named are ticked for removal, and one staff wrote is not. One press makes the
starting styles, moves the characters of each ticked style to the one picked for it, and
removes the ticked styles. ``world.seeds.fighting_styles`` does the work.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.admin.models import ADDITION, DELETION, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.paste_common import paste_contributor
from web.admin.tuning.views import superuser_required
from world.seeds.default_rows import CREATED_LOG_PREFIX
from world.seeds.default_rows.fighting_style_rows import FIGHTING_STYLES
from world.seeds.fighting_styles import (
    StylesReplaced,
    applications_without_a_style,
    old_styles,
    replace_fighting_styles,
)

TITLE = "Replace the placeholder fighting styles"
PAGE_NAME = "admin_fighting_styles"
ISSUE = "#5961"
#: The name of the tick boxes, and what the name of each style's list starts with.
REMOVE_FIELD = "remove"
MOVE_PREFIX = "move_"


def _moves(request: HttpRequest) -> dict[int, str]:
    """The new style picked for each ticked old one."""
    listed = {style.name for style in FIGHTING_STYLES}
    ticked = [int(pk) for pk in request.POST.getlist(REMOVE_FIELD) if pk.isdecimal()]
    picked = {pk: request.POST.get(f"{MOVE_PREFIX}{pk}", "") for pk in ticked}
    return {pk: name for pk, name in picked.items() if name in listed}


def _log(user_pk: int, done: StylesReplaced) -> None:
    log = LogEntry.objects.log_actions
    log(user_pk, done.created.rows, ADDITION, change_message=f"{CREATED_LOG_PREFIX} ({ISSUE})")
    log(user_pk, done.removed, DELETION, change_message=f"Replaced fighting style ({ISSUE})")


def _report(request: HttpRequest, done: StylesReplaced) -> None:
    made, gone = len(done.created.rows), len(done.removed)
    messages.success(
        request,
        f"Created {made} row{pluralize(made)} and removed {gone} old style{pluralize(gone)}. "
        f"Moved {done.characters_moved} character{pluralize(done.characters_moved)} and "
        f"{done.drafts_moved} draft{pluralize(done.drafts_moved)} to a new style.",
    )
    if done.skills_kept:
        messages.warning(
            request,
            "Switched off instead of deleted, because something still uses them: "
            f"{', '.join(done.skills_kept)}.",
        )
    for left in done.stayed:
        messages.warning(
            request,
            f"Left as it was: {left.old}. The style picked for its characters, {left.new}, "
            f"{left.reason}. Pick another one.",
        )
    waiting = applications_without_a_style()
    if waiting:
        messages.warning(
            request,
            "Cannot be approved until the player chooses a fighting style, so send back: "
            f"{', '.join(str(application.draft) for application in waiting)}.",
        )
    for refused in done.created.refused:
        messages.error(request, f"Not done: {refused.label}. {refused.reason}")
    for row in done.created.blocked:
        messages.error(request, f"Not done: {row.spec.label}. {row.blocked_by}")


def _press(request: HttpRequest) -> None:
    try:
        contributor = paste_contributor(request.user)
    except ValueError as refusal:
        messages.error(request, str(refusal))
        return
    done = replace_fighting_styles(_moves(request), written_by=contributor)
    _log(request.user.pk, done)
    _report(request, done)


@superuser_required
def fighting_styles(request: HttpRequest) -> HttpResponse:
    """GET lists the old styles; POST makes the starting ones and replaces the ticked ones."""
    if request.method == "POST":
        _press(request)
        return redirect(reverse(PAGE_NAME))
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "old_styles": old_styles(),
        "waiting": applications_without_a_style(),
        "new_styles": [style.name for style in FIGHTING_STYLES],
        "remove_field": REMOVE_FIELD,
        "move_prefix": MOVE_PREFIX,
    }
    return render(request, "admin/fighting_styles.html", context)
