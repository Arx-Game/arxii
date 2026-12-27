"""Superuser page that removes the old fighting styles (#5961).

The default rows page makes the game's starting styles. This one lists every other style,
with who uses it. Styles nobody has named are ticked for removal, and one staff wrote is not.
One press moves the characters of each ticked style to the one picked for it, and removes the
ticked styles. ``world.seeds.fighting_styles`` does the work.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.admin.models import DELETION, LogEntry
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse

from web.admin import arx_admin_site
from web.admin.tuning.views import superuser_required
from world.seeds.fighting_styles import (
    StylesReplaced,
    applications_without_a_style,
    new_styles,
    old_styles,
    replace_fighting_styles,
)

TITLE = "Remove the old fighting styles"
PAGE_NAME = "admin_fighting_styles"
ISSUE = "#5961"
#: The name of the tick boxes, and what the name of each style's list starts with.
REMOVE_FIELD = "remove"
MOVE_PREFIX = "move_"


def _moves(request: HttpRequest) -> dict[int, int]:
    """The id of the new style picked for each ticked old one."""
    ticked = [int(pk) for pk in request.POST.getlist(REMOVE_FIELD) if pk.isdecimal()]
    picked = {pk: request.POST.get(f"{MOVE_PREFIX}{pk}", "") for pk in ticked}
    return {pk: int(new) for pk, new in picked.items() if new.isdecimal()}


def _report(request: HttpRequest, done: StylesReplaced) -> None:
    gone = len(done.removed)
    messages.success(
        request,
        f"Removed {gone} old style{pluralize(gone)}. "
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
            f"Left as it was: {left.old}. The style picked for its characters "
            f"{left.reason}{f' ({left.new})' if left.new else ''}. Pick another one.",
        )
    waiting = applications_without_a_style()
    if waiting:
        messages.warning(
            request,
            "Cannot be approved until the player chooses a fighting style, so send back: "
            f"{', '.join(str(application.draft) for application in waiting)}.",
        )


@superuser_required
def fighting_styles(request: HttpRequest) -> HttpResponse:
    """GET lists the old styles; POST replaces the ticked ones."""
    if request.method == "POST":
        done = replace_fighting_styles(_moves(request))
        LogEntry.objects.log_actions(
            request.user.pk,
            done.removed,
            DELETION,
            change_message=f"Replaced fighting style ({ISSUE})",
        )
        _report(request, done)
        return redirect(reverse(PAGE_NAME))
    context = {
        **arx_admin_site.each_context(request),
        "title": TITLE,
        "old_styles": old_styles(),
        "waiting": applications_without_a_style(),
        "new_styles": new_styles(),
        "remove_field": REMOVE_FIELD,
        "move_prefix": MOVE_PREFIX,
    }
    return render(request, "admin/fighting_styles.html", context)
