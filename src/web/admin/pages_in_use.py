"""Which admin pages a staff member uses, for the short page list (#5600).

The admin registers about 870 pages. Previously the front page and the sidebar listed
every one of them. Now they list the pages in use: the pinned pages
(``AdminPinnedModel``, shared by all staff) and the pages the signed-in account added,
changed or deleted a row on in the last ``RECENTLY_USED_DAYS`` days, read from Django's
own record of admin saves (``LogEntry``). Every other page is still drawn and is hidden
by a style rule, so the search boxes find it; "All pages" on the front page shows the
whole list.

``ArxAdminSite.get_app_list`` marks each page through ``mark_pages_in_use``. An account
with nothing pinned and nothing saved on has every page marked, so a new staff member
starts from the full list.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.utils import timezone

#: How long after a save a page still counts as used: three months.
RECENTLY_USED_DAYS = 90

#: The key ``mark_pages_in_use`` sets on each page of the list.
IN_USE = "in_use"


def recently_saved_on(user: Any) -> set[type]:
    """The model classes ``user`` saved a row of lately, read with one query.

    A save is recorded under the class of the row saved. For most pages that is the
    page's own model. A row of an Evennia table is saved as its typeclass (a character
    is not an ``ObjectDB``), which ``mark_pages_in_use`` takes back to the table's page.
    """
    since = timezone.now() - timedelta(days=RECENTLY_USED_DAYS)
    saved = (
        LogEntry.objects.filter(user_id=user.pk, action_time__gte=since)
        # No ordering: with one, DISTINCT would also compare each entry's time.
        .order_by()
        .values_list("content_type__app_label", "content_type__model")
        .distinct()
    )
    models = set()
    for app_label, model_name in saved:
        try:
            models.add(apps.get_model(app_label, model_name))
        except LookupError:
            # A model since removed, or a typeclass this process has not loaded.
            continue
    return models


def mark_pages_in_use(user: Any, pages: list[dict[str, Any]], pinned: Iterable[type]) -> None:
    """Set ``IN_USE`` on each page: pinned, or saved on lately by ``user``.

    ``pages`` are the model entries of Django's app list, each holding its model class.
    With no page in use at all, every page is marked, so the list is never empty.
    """
    if not pages:
        return
    listed = {page["model"] for page in pages}
    in_use = set(pinned)
    for model in recently_saved_on(user):
        # A class with no page of its own (a typeclass) counts for its table's page.
        in_use.add(model if model in listed else model._meta.concrete_model)  # noqa: SLF001
    for page in pages:
        page[IN_USE] = page["model"] in in_use
    if not any(page[IN_USE] for page in pages):
        for page in pages:
            page[IN_USE] = True


def some_pages_hidden(app_list: Iterable[dict[str, Any]]) -> bool:
    """Whether the short list leaves out any page of ``app_list``."""
    return any(not page.get(IN_USE, True) for app in app_list for page in app["models"])
