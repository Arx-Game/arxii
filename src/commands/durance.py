"""Telnet command for the Ritual of the Durance — status / intent / convene (#1700).

A single command routes verbs through the Durance lifecycle:
- bare ``durance`` / ``durance status`` — readiness hub (``DuranceStatusAction``): level,
  unlock gate, eligible paths, declared intent, and whether a training site is present.
- ``durance intent <path|clear>`` — declare (or clear) a path intent via the existing
  ``SetPathIntentAction`` / ``ClearPathIntentAction`` actions.
- ``durance convene`` — open a site-convened Durance session (``ConveneDuranceAction``, over
  ``convene_durance_at_site``); the inductee then joins via ``ritual join <session_pk>``.
- ``durance selectpath <path name or id>`` — late-selection recovery for a character with no
  path on record at all (GM-finalize quickstart, NPCAsset promotion, #2121) via
  ``SelectPathAction``. Distinct from ``intent``: this is the one-time initial pick, of a
  starting path.

This is setup + status only — never a ceremony bypass. The rite itself runs through
the existing ``ritual`` verbs (``ritual join <id> testament=<oration> path=<name>``).
"""

from __future__ import annotations

from actions.definitions.progression_rewards import (
    ClearPathIntentAction,
    ConveneDuranceAction,
    DuranceStatusAction,
    SelectPathAction,
    SetPathIntentAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDurance(ArxCommand):
    """See if you are ready for the Ritual of the Durance, and open a training session for it."""

    key = "durance"
    locks = "cmd:all()"
    help_category = "Progression"
    action = DuranceStatusAction()
    forms = (
        Form("", DuranceStatusAction),
        Form("", DuranceStatusAction, sub_verb="status"),
        Form("clear", ClearPathIntentAction, sub_verb="intent"),
        Form("<path>", SetPathIntentAction, sub_verb="intent"),
        Form("", ConveneDuranceAction, sub_verb="convene"),
        Form("<path>", SelectPathAction, sub_verb="selectpath"),
    )
