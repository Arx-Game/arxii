"""Constants for help entries (#5346)."""

from django.db import models

#: The category the web editor files a new entry under. Evennia's admin form and
#: telnet ``sethelp`` let staff choose another for a new entry.
DEFAULT_HELP_CATEGORY = "General"


class HelpTextField(models.TextChoices):
    """The two texts of a help entry that keep earlier versions."""

    TEXT = "text", "Main text"
    HOVER = "hover", "Mouse-over text"
