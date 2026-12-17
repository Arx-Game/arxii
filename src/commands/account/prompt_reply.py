"""
Command for replying to pending flow prompts.
"""

from typing import ClassVar

from actions.definitions.account_commands import PromptReplyAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdPromptReply(AccountFormCommand):
    """
    Reply to a pending flow prompt.

    Sends your answer to a suspended flow that is waiting for player input.
    The key identifies which prompt you are responding to.

    Example:
        prompt reply key=confirm-sacrifice answer=yes
        prompt reply key=choose-path answer=north
    """

    key = "prompt reply"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (Form("key=<prompt> answer=<answer>", PromptReplyAction),)
