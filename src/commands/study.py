"""Telnet face of ``StudyAction`` and ``StudyItemAction`` (#5423).

``study`` reads its line through its forms. ``identify`` and ``sense`` are aliases that ask a
named question: ``identify <name>[=<guess>]`` studies for identity, ``sense <name>`` for mood.
Each has forms of its own that preset the question, so a name that is not there is refused
with the one shared line, as ``study`` refuses it.

Forms:

- ``study <name>``: a general study, listing what can be found on them.
- ``study <name> for <thing>``: ``identity``, ``mood``, ``threat``, ``credits``,
  ``enchantment``, a number from the look's or a general study's list, or the name of a worn
  piece an enchantment is on.
- ``study <name> with <technique>``: cast a sight technique first.
- ``study <name>'s <item>`` and ``study <item>``: study a thing.
- ``study <opponent> for threat``: read an opponent of the fight you are in.
- ``study/discreet ...``: harder for the target to notice; ``study/tell ...``: tell them of a
  compulsion found.
"""

from __future__ import annotations

from actions.definitions.study import StudyAction, StudyItemAction
from commands.command import ArxCommand
from commands.syntax.forms import Form
from world.forms.constants import StudyKind

# The verbs this command answers to.
_STUDY_VERB = "study"
_IDENTIFY_VERB = "identify"
_SENSE_VERB = "sense"


class CmdStudy(ArxCommand):
    """Look closely at someone or something to find what is hidden.

    You get one good look at a person or a thing in a scene: every study reads that one
    look. Studying someone for their identity, or for something worked on them, may be
    noticed; /discreet makes that harder.

    identify <name>[=<guess>] and sense <name> ask a named question.
    """

    key = _STUDY_VERB
    aliases = [_IDENTIFY_VERB, _SENSE_VERB]
    locks = "cmd:all()"
    help_category = "General"
    action = StudyAction()
    forms = (
        Form("<owner>'s <item>", StudyItemAction),
        Form("<opponent> for threat", StudyAction),
        Form("<target> [with <sight>] [for <purpose>]", StudyAction),
        Form("<item> [for <purpose>]", StudyItemAction),
        Form("<target>", StudyAction, verb=_IDENTIFY_VERB, sets=(("purpose", StudyKind.IDENTITY),)),
        Form(
            "<target>=<guess>",
            StudyAction,
            verb=_IDENTIFY_VERB,
            sets=(("purpose", StudyKind.IDENTITY),),
        ),
        Form("<target>", StudyAction, verb=_SENSE_VERB, sets=(("purpose", StudyKind.MOOD),)),
    )
