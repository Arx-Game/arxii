"""
These exceptions are raised when players try to execute some action. Methods that are
called by commands or from the website should raise one of these exceptions whenever
the action should be blocked.
"""


class CommandError(Exception):
    """A refusal the player is told.

    ``plain`` marks a line that holds no colour markup of its own (a usage line, a refusal that
    quotes what was typed). Evennia reads ``|m`` as magenta in any text it sends, so a plain line
    is sent with each ``|`` doubled, and the structured ``command_error`` frame keeps it as is.
    """

    def __init__(self, msg: str, details: str | None = None, *, plain: bool = False) -> None:
        self.msg = msg
        self.details = details
        self.plain = plain
