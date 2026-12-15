"""Motif binding telnet command — the ``motif`` namespace (#2030, facets #5021).

One command declares where each of the motif actions' inputs sits in the line; the shared
parser reads it and ``dispatch_player_action`` (the seam the web ``MotifStyleViewSet`` uses)
reaches the actions in ``actions/definitions/motif_style.py`` and ``motif_facet.py``. No game
logic lives here. Claim validation (unclaimed resonance, per-resonance cap, a facet a signed
flourish needs) stays in the service layer. A facet name resolves through ``find_facet``, so
aliases and plurals ("Wolves") reach their facet.

The verbs live under the ``motif`` namespace to avoid broad one-word key
collisions with exits/channels/aliases (same reasoning as ``CmdSanctum``).
"""

from __future__ import annotations

from actions.definitions.motif_facet import BindMotifFacetAction, UnbindMotifFacetAction
from actions.definitions.motif_style import (
    BindMotifStyleAction,
    ListMotifStylesAction,
    UnbindMotifStyleAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdMotif(ArxCommand):
    """Bind styles and facets to your claimed resonances.

    Typed alone, or as `motif list`, it lists your styles and facets.
    """

    key = "motif"
    locks = "cmd:all()"
    forms = (
        Form("", ListMotifStylesAction),
        Form("", ListMotifStylesAction, sub_verb="list"),
        Form("<style>=<resonance>", BindMotifStyleAction, sub_verb="bindstyle"),
        Form("<style>", UnbindMotifStyleAction, sub_verb="unbindstyle"),
        Form("<facet>=<resonance>", BindMotifFacetAction, sub_verb="bindfacet"),
        Form("<facet>=<resonance>", UnbindMotifFacetAction, sub_verb="unbindfacet"),
    )
