"""Telnet player channel command (#3299).

One ``channel`` command (aliases ``chan``, ``channels``) on the AccountCmdSet, so it
works with or without a puppet. It replaces Evennia's stock ``@channel`` and takes no
``@channel`` alias. Parse, resolve, call the account-authorized channel Actions
(``actions/definitions/channels.py``); no business logic lives here. Incoming channel
messages reach a telnet session through live delivery
(``world.channels.services.deliver_channel_message``), not through this command.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from evennia.accounts.models import AccountDB

from commands.command import ArxCommand
from commands.exceptions import CommandError

if TYPE_CHECKING:
    from actions.base import Action
    from world.channels.models import Channel, ChannelSubscription

_USAGE = (
    "Usage: channel [list] | channel join|leave|mute|unmute|who <name> | "
    "channel as <name>[=<number>] | channel <name>=<message>"
)
_SUBVERB_LIST = "list"
_SUBVERB_AS = "as"
# Subverbs that take a bare channel name. A line with "=" after one of these words is a
# post to a channel whose name starts with that word ("channel Leave Takers=hello").
_SUBVERB_JOIN = "join"
_SUBVERB_LEAVE = "leave"
_SUBVERB_MUTE = "mute"
_SUBVERB_UNMUTE = "unmute"
_SUBVERB_WHO = "who"
_NAME_SUBVERBS = frozenset(
    {_SUBVERB_JOIN, _SUBVERB_LEAVE, _SUBVERB_MUTE, _SUBVERB_UNMUTE, _SUBVERB_WHO}
)
# After a channel's own name ("pub off"), the words players bring from other MUDs.
_WORD_ON = "on"
_WORD_OFF = "off"
_CHANNEL_WORDS = "one of: on, off, mute, unmute, who"


def _account_of(command: ArxCommand) -> AccountDB:
    """The caller's account: the caller itself with no puppet, else its account."""
    caller = command.caller
    account = caller if isinstance(caller, AccountDB) else caller.account
    if account is None:
        msg = "You must be logged in to use channels."
        raise CommandError(msg)
    return account


def _run_as_account(command: ArxCommand, action: Action, **kwargs: Any) -> None:
    """Run an account-authorized channel action and tell the caller its message. The tag has
    an open browser tab read its channels again: joining or muting by typing changes them."""
    result = action.run(actor=None, account=_account_of(command), **kwargs)
    if result.message:
        command.msg((result.message, {"channels_changed": True}))


def _name_verb(command: ArxCommand, subverb: str, **channel: Any) -> None:
    """Run ``join``, ``leave``, ``mute``, ``unmute`` or ``who`` on the channel the keyword
    names (``channel_name`` or ``channel_id``)."""
    from actions.definitions.channels import (  # noqa: PLC0415
        JoinChannelAction,
        LeaveChannelAction,
        ListChannelPeopleAction,
        SetChannelMuteAction,
    )

    if subverb == _SUBVERB_JOIN:
        _run_as_account(command, JoinChannelAction(), **channel)
    elif subverb == _SUBVERB_LEAVE:
        _run_as_account(command, LeaveChannelAction(), **channel)
    elif subverb == _SUBVERB_WHO:
        _run_as_account(command, ListChannelPeopleAction(), **channel)
    else:
        muted = subverb == _SUBVERB_MUTE
        _run_as_account(command, SetChannelMuteAction(), muted=muted, **channel)


def use_channel(command: ArxCommand, channel: Channel, rest: str, *, typed: str) -> None:
    """Do what a line that opens with a channel's name asks (#6266): one of the words ``on``,
    ``off``, ``mute``, ``unmute`` or ``who``, or else a message to say there. ``typed`` is the
    name as a player types it."""
    from actions.definitions.channels import PostToChannelAction  # noqa: PLC0415

    word = rest.lower()
    if not rest:
        command.msg(f"Usage: {typed} <message>, or {typed} and {_CHANNEL_WORDS}")
    elif word == _WORD_ON:
        muted = channel.subscriptions.filter(account=_account_of(command), muted=True).exists()
        _name_verb(command, _SUBVERB_UNMUTE if muted else _SUBVERB_JOIN, channel_id=channel.pk)
    elif word == _WORD_OFF:
        _name_verb(command, _SUBVERB_LEAVE, channel_id=channel.pk)
    elif word in {_SUBVERB_MUTE, _SUBVERB_UNMUTE, _SUBVERB_WHO}:
        _name_verb(command, word, channel_id=channel.pk)
    else:
        _run_as_account(command, PostToChannelAction(), channel_id=channel.pk, body=rest)


def use_named_channel(command: ArxCommand, line: str) -> bool:
    """Whether ``line`` opened with the name of a channel this player may name, and was done."""
    from world.channels.services import channel_opening  # noqa: PLC0415

    account = command.caller.account
    opening = channel_opening(account, line) if account is not None else None
    if opening is None:
        return False
    channel, rest = opening
    use_channel(command, channel, rest, typed=channel.display_name.lower())
    return True


class CmdChannel(ArxCommand):  # noqa: COMMAND_FORMS - an account command: its actions run with no actor, so there is nobody to find a channel for
    """Talk on out-of-character channels.

    Syntax:
        channel
        channel list
        channel join <name>
        channel leave <name>
        channel mute <name>
        channel unmute <name>
        channel who <name>
        channel as <name>
        channel as <name>=<number>
        channel <name>=<message>

    Type 'channel' by itself to see the channels you can use. 'channel as <name>'
    lists who you can speak as there. Pick one by its number. Channel names are not
    case-sensitive.

    A channel's own name is a command too. For a channel named Lantern Wardens, type
    'lantern wardens <message>' to talk, or 'lantern wardens' and one of on, off, mute,
    unmute or who. The Public channel also answers to 'pub'.
    """

    key = "channel"
    aliases = ("chan", "channels")
    locks = "cmd:all()"
    help_category = "Comms"
    action = None  # routes to multiple actions

    def func(self) -> None:
        try:
            self._dispatch()
        except CommandError as err:
            self.msg(str(err))

    def _dispatch(self) -> None:
        args = (self.args or "").strip()
        if not args:
            self._list()
            return
        tokens = args.split(None, 1)
        first = tokens[0].lower()
        rest = tokens[1].strip() if len(tokens) > 1 else ""

        if first == _SUBVERB_LIST and not rest:
            self._list()
        elif first in _NAME_SUBVERBS and rest and "=" not in rest:
            _name_verb(self, first, channel_name=rest)
        elif first == _SUBVERB_AS and rest:
            self._identity(args, rest)
        elif "=" in args:
            self._post(args)
        else:
            raise CommandError(_USAGE)

    # ------------------------------------------------------------------
    # Helpers

    def _account(self) -> AccountDB:
        return _account_of(self)

    def _run(self, action: Action, **kwargs: Any) -> None:
        _run_as_account(self, action, **kwargs)

    # ------------------------------------------------------------------
    # Subverbs

    def _list(self) -> None:
        from world.channels.services import (  # noqa: PLC0415
            accessible_channels_for,
            subscriptions_by_channel,
        )

        account = self._account()
        channels: list[Channel] = list(accessible_channels_for(account))
        if not channels:
            self.msg("You have no channels.")
            return
        subscriptions = subscriptions_by_channel(account)
        lines = ["|wChannels|n"]
        lines.extend(
            f"  {channel.display_name} ({channel.get_kind_display()}) "
            f"{self._state(subscriptions.get(channel.pk))}"
            for channel in sorted(channels, key=lambda c: c.display_name.lower())
        )
        self.msg("\n".join(lines))

    @staticmethod
    def _state(subscription: ChannelSubscription | None) -> str:
        if subscription is None:
            return "- not joined"
        state = "muted" if subscription.muted else "joined"
        tenure = subscription.display_tenure
        speaker = tenure.speaker_name if tenure is not None else "nobody chosen yet"
        return f"- {state}, speaking as {speaker}"

    def _identity(self, args: str, rest: str) -> None:
        """``channel as <name>`` lists the choices; ``channel as <name>=<n>`` picks one.

        A right-hand side that is not a number is a post to a channel whose name starts
        with "as" ("channel As You Wish=hello").
        """
        from actions.definitions.channels import SetChannelIdentityAction  # noqa: PLC0415

        if "=" not in rest:
            self._list_identities(rest)
            return
        name, choice = (part.strip() for part in rest.split("=", 1))
        # int(), not str.isdigit(): "\u00b2" passes isdigit() and int() refuses it.
        try:
            number = int(choice)
        except ValueError:
            self._post(args)
            return
        self._run(SetChannelIdentityAction(), channel_name=name, choice=number)

    def _list_identities(self, name: str) -> None:
        from world.channels.services import channel_named, eligible_tenures  # noqa: PLC0415
        from world.channels.types import ChannelError  # noqa: PLC0415

        account = self._account()
        channel = channel_named(account, name)
        if channel is None:
            raise CommandError(ChannelError.NO_SUCH_CHANNEL)
        tenures = eligible_tenures(account, channel)
        if not tenures:
            raise CommandError(ChannelError.INELIGIBLE_IDENTITY)
        lines = [f"|wWho you can speak as in {channel.display_name}|n"]
        lines.extend(f"  {i}. {tenure.speaker_name}" for i, tenure in enumerate(tenures, 1))
        lines.append(f"Pick one with: channel as {channel.display_name}=<number>")
        self.msg("\n".join(lines))

    def _post(self, args: str) -> None:
        from actions.definitions.channels import PostToChannelAction  # noqa: PLC0415

        name, body = (part.strip() for part in args.split("=", 1))
        if not name:
            raise CommandError(_USAGE)
        self._run(PostToChannelAction(), channel_name=name, body=body)


class CmdPub(ArxCommand):  # noqa: COMMAND_FORMS - an account command, as CmdChannel is
    """Talk to everyone on the Public channel, out of character.

    Syntax:
        pub <message>
        pub :<pose>
        pub on
        pub off
        pub mute
        pub unmute
        pub who

    'pub hi' shows "[Public] Ariel: hi". 'pub :waves.' shows "[Public] Ariel waves."
    'pub off' leaves the channel and 'pub on' brings you back. 'pub who' lists the people
    on it.
    """

    key = "pub"
    locks = "cmd:all()"
    help_category = "Comms"
    action = None  # account actions, run with no actor

    def func(self) -> None:
        from world.channels.services import ensure_public_channel  # noqa: PLC0415

        try:
            use_channel(self, ensure_public_channel(), (self.args or "").strip(), typed=self.key)
        except CommandError as err:
            self.msg(str(err))
