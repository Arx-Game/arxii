"""Dramatic-moment suggestion telnet command — the ``moment`` namespace (#2183).

The telnet twin of the web ``GMPromptViewSet`` (``world/gm/views.py``; #4101 retired the
dedicated ``DramaticMomentSuggestionViewSet``, folding confirm/dismiss into the one GM
prompt queue): both converge on the account-authorized
``ConfirmDramaticMomentSuggestionAction`` / ``DismissDramaticMomentSuggestionAction``
(``actions/definitions/dramatic_moments.py``). The actor's own account authorizes
(``acting_account``).

No business logic lives here; the GM gate and resolution live entirely in the Actions
and service functions. ``moment suggestions`` lists via ``visible_prompts_for``
(#4101 fix round 1, ruling R12-2) — the ONE visibility source every GM-prompt
listing surface (REST and telnet alike) reads, so a GM who muted the
dramatic_moment group sees telnet match the web exactly. A non-GM's query is
simply empty (``account_can_gm_scene`` gates the dramatic_moment branch inside
it) — a non-GM player must never see pending suggestions about themselves
(oracle leak, #2183 review), just with no separate denial naming who may look.
"""

from __future__ import annotations

from actions.definitions.dramatic_moments import (
    ConfirmDramaticMomentSuggestionAction,
    DismissDramaticMomentSuggestionAction,
    ListDramaticMomentTypesAction,
    ListMomentSuggestionsAction,
    TagDramaticMomentAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdMoment(ArxCommand):
    """List and resolve dramatic-moment suggestions; tag dramatic moments.

    Suggestions lists the PENDING suggestions for the active scene here, confirm mints the
    dramatic-moment tag and dismiss closes one with none. Tag list shows the types a GM may
    tag with.

    GM-gated: only the active scene's GM, owner, or staff may list, confirm,
    dismiss, or tag. Only the scene's GM or staff may name a resonance the character does
    not already have, and nobody tags a character they play.
    """

    key = "moment"
    locks = "cmd:all()"
    action = ConfirmDramaticMomentSuggestionAction()
    forms = (
        Form("", ListMomentSuggestionsAction, sub_verb="suggestions"),
        Form("<suggestion_id>", ConfirmDramaticMomentSuggestionAction, sub_verb="confirm"),
        Form("<suggestion_id>", DismissDramaticMomentSuggestionAction, sub_verb="dismiss"),
        Form("list", ListDramaticMomentTypesAction, sub_verb="tag"),
        Form(
            "<target>=<moment_type> [resonance=<resonance>]",
            TagDramaticMomentAction,
            sub_verb="tag",
        ),
    )
