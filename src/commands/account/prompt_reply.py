"""
Command for replying to pending flow prompts.
"""

from typing import ClassVar

from actions.definitions.account_commands import PromptReplyAction
from commands.account.base import AccountFormCommand
from commands.syntax.forms import Form


class CmdPromptReply(AccountFormCommand):
    """
    Answer a question that the game is waiting on.

    The key says which question you are answering.

    Example:
        prompt reply key=confirm-sacrifice answer=yes
        prompt reply key=choose-path answer=north
    """

    key = "prompt reply"
    aliases: ClassVar[list[str]] = []
    locks = "cmd:all()"
    help_category = "Account"
    forms = (Form("key=<prompt> answer=<answer>", PromptReplyAction),)
