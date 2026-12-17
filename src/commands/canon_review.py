"""Telnet ``canon`` command (#2003) — staff canon-review queue surface.

Thin layer over the canon-review actions (``actions/definitions/canon_review.py``), which
call ``world.stories.services.canon_review``, the same service the web
``CanonReviewViewSet`` calls. Staff-only (``perm(Admin)`` on the command, and the actions
refuse anyone else). Subverbs:

- ``canon list`` — pending reviews (oldest first).
- ``canon clear <review> [notes=<notes>]`` — approve a PENDING review.
- ``canon changes <review> notes=<notes>`` — send a review back with notes.

No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.canon_review import (
    ClearCanonReviewAction,
    ListCanonReviewsAction,
    RequestCanonChangesAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCanonReview(ArxCommand):
    """Staff canon-review queue (#2003).

    List shows the pending reviews, oldest first. Clear approves one, with notes if you
    give them. Changes sends one back and needs notes.
    """

    key = "canon"
    aliases = ()
    locks = "cmd:perm(Admin)"
    help_category = "Staff"
    action = ListCanonReviewsAction()
    forms = (
        Form("", ListCanonReviewsAction, sub_verb="list"),
        Form("<review> [notes=<notes>]", ClearCanonReviewAction, sub_verb="clear"),
        Form("<review> [notes=<notes>]", RequestCanonChangesAction, sub_verb="changes"),
    )
