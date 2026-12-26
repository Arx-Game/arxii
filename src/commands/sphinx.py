"""Telnet ``sphinx`` command (#2640): the Sphinx of Black Quartz's vow-suitability verdict.

The line is read through the form and the verdict is ``SphinxVerdictAction``
(``actions/definitions/sphinx.py``), which the REST endpoint's judgment shares.
"""

from __future__ import annotations

from actions.definitions.sphinx import SphinxVerdictAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdSphinx(ArxCommand):
    """Ask the Sphinx of Black Quartz to judge a vow.

    The Sphinx compares the techniques you know with what the vow demands and gives one of three
    verdicts. It never stops you, so you may still swear a vow it warns you about.
    """

    key = "sphinx"
    locks = "cmd:all()"
    help_category = "Covenants"
    action = SphinxVerdictAction()
    forms = (Form("<vow>", SphinxVerdictAction),)
