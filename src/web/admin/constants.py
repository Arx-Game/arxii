from django.db import models

from core_management.content_fixtures import PLACEHOLDER_MARK


class ImportAction(models.TextChoices):
    """What an upload does with one model's rows. None changes or deletes a row (ADR-6192)."""

    SKIP = "skip", "Skip"
    ADD = "add", "Add new rows"


class BacklogStatusFilter(models.TextChoices):
    """`?status=` values the Authoring Workbench queue panel filters on (#3019, #3828).

    Declaration order is dropdown order. An absent `?status=` resolves to
    `UNWRITTEN` (`DEFAULT_BACKLOG_STATUS`), so `ALL` is the explicit way to see
    everything. `UNREVIEWED` means *written and not yet reviewed*, so a review
    pass never lists rows nobody has written yet (#3828).
    """

    UNWRITTEN = "unwritten", "To write"
    UNREVIEWED = "unreviewed", "To review"
    PLACEHOLDER = "placeholder", "Placeholder"
    ALL = "all", "All"


#: What the queue shows when the URL carries no `?status=` at all (#3828): a
#: writing session opens on the work, not on the whole backlog.
DEFAULT_BACKLOG_STATUS = BacklogStatusFilter.UNWRITTEN


class MarkAction(models.TextChoices):
    """The backlog queue's two buttons for the names of unwritten rows."""

    MARK = "mark", f"Mark as {PLACEHOLDER_MARK}"
    UNMARK = "unmark", "Take the mark off"
