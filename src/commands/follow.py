"""Telnet `follow`, `unfollow` and `ditch` (#6004)."""

from actions.definitions.following import DitchAction, FollowAction, UnfollowAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdFollow(ArxCommand):
    """Follow one person in the room through every exit they take."""

    key = "follow"
    locks = "cmd:all()"
    action = FollowAction()
    forms = (Form("<person>", FollowAction),)


class CmdUnfollow(ArxCommand):
    """Stop following the person you are following."""

    key = "unfollow"
    locks = "cmd:all()"
    action = UnfollowAction()
    forms = (Form("", UnfollowAction),)


class CmdDitch(ArxCommand):
    """Shake off someone who is following you."""

    key = "ditch"
    locks = "cmd:all()"
    action = DitchAction()
    forms = (Form("<person>", DitchAction),)
