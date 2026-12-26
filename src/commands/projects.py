"""Telnet surface for project contribution and status (#1574).

``+project <id>`` shows a project's status; ``project/donate`` gives money, ``project/check``
makes an authored check-based contribution (spending AP), ``project/story`` records the narrative
of how you helped, and ``project/launch`` starts a propaganda campaign. Each line is read through
a form and runs a project action; no business logic in the command.
"""

from __future__ import annotations

from actions.definitions.projects import (
    CheckContributeAction,
    DonateToProjectAction,
    LaunchPropagandaCampaignAction,
    ListCampaignScalesAction,
    ProjectStatusAction,
    StoryContributeAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdProject(ArxCommand):
    """View a project or contribute to it.

    `+project <project>` shows a project's status. `project/donate <project>=<amount>` donates
    that many coppers from your purse. `project/check <project>=<method>` makes a check-based
    contribution, spending action points. `project/story <project>=<text>` records how you
    helped, on your latest contribution. `project/launch <scale>=<campaign>` launches a
    propaganda campaign (#1621), and bare `project/launch` lists the scales.
    """

    key = "project"
    takes_switches = True
    aliases = ("+project",)
    locks = "cmd:all()"
    help_category = "Projects"
    action = ProjectStatusAction()
    forms = (
        Form("<project>", ProjectStatusAction),
        Form("<project>=<amount>", DonateToProjectAction, sub_verb="donate"),
        Form("<project>=<method>", CheckContributeAction, sub_verb="check"),
        Form("<project>=<text>", StoryContributeAction, sub_verb="story"),
        Form("", ListCampaignScalesAction, sub_verb="launch"),
        Form("<scale>=<campaign>", LaunchPropagandaCampaignAction, sub_verb="launch"),
    )
