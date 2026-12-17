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

    The Sphinx gives a three-tier verdict on your known techniques against that vow's
    authored demands. Soft gate: the Sphinx informs, it never blocks; you may still swear a
    vow it warns about.
    """

    key = "sphinx"
    locks = "cmd:all()"
    help_category = "Covenants"
    action = SphinxVerdictAction()
    forms = (Form("<vow>", SphinxVerdictAction),)
