"""Telnet ``evidence`` command (#1825) — the physical-evidence namespace.

Thin over the evidence Actions (the same seams the web dispatches): **gather** what a
crime left at this scene, **dispose** of what you hold, **produce** a filed frame's
evidence from the case file (authority-gated), **examine** what you're holding against
the forger's craft. No business logic in the command.
"""

from __future__ import annotations

from actions.definitions.evidence import (
    DisposeEvidenceAction,
    ExamineEvidenceAction,
    GatherEvidenceAction,
    ListCaseEvidenceAction,
    ListEvidenceAction,
    ProduceCaseEvidenceAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdEvidence(ArxCommand):
    """Work the physical evidence a crime leaves behind.

    Typed alone it lists the evidence at this scene (of your own deeds) and what you hold.
    Name evidence by the number the list prints; ``evidence gather`` alone claims the one trace
    your crime left here, and ``evidence produce`` alone lists the filed cases you could pull
    evidence from (it needs authority).
    """

    key = "evidence"
    locks = "cmd:all()"
    forms = (
        Form("", ListEvidenceAction),
        Form("", ListEvidenceAction, sub_verb="list"),
        Form("", GatherEvidenceAction, sub_verb="gather"),
        Form("<evidence>", GatherEvidenceAction, sub_verb="gather"),
        Form("<evidence>", DisposeEvidenceAction, sub_verb="dispose"),
        Form("", ListCaseEvidenceAction, sub_verb="produce"),
        Form("<case>", ProduceCaseEvidenceAction, sub_verb="produce"),
        Form("<evidence>", ExamineEvidenceAction, sub_verb="examine"),
    )
