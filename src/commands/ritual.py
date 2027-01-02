"""Telnet command for performing magical rituals.

Each verb is a form over one thin action: ``PerformNamedRitualAction`` for a ritual performed
alone, the anima ritual's actions in ``actions/definitions/anima_ritual.py``, and the session
actions in ``actions/definitions/ritual_sessions.py``. The web path uses ``RitualSessionViewSet``
for sessions and ``RitualPerformView`` for single-actor rituals; both converge on the same
service functions.
"""

from __future__ import annotations

from actions.definitions.anima_ritual import (
    AskAnimaPartnerAction,
    AttuneRitualPicksAction,
    EndorseWaitingRitualAction,
    WithholdWaitingRitualAction,
)
from actions.definitions.ritual import PerformNamedRitualAction
from actions.definitions.ritual_sessions import (
    CancelRitualSessionAction,
    DeclineRitualSessionAction,
    DraftRitualSessionAction,
    FireRitualSessionAction,
    JoinRitualSessionAction,
    ListRitualSessionsAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

# What a ritual performed alone may be given, each typed as ``word=value``.
_PERFORM_LINE = (
    "<ritual> [thread=<thread>] [tradition=<tradition>] [affinity=<affinity>] "
    "[resonance=<resonance>] [from=<from>] [honoree=<honoree>] [deed=<deed>] [event=<event>] "
    "[name=<name>] [title=<title>] [body=<body>]"
)
_DRAFT_LINE = (
    "<ritual> [invite=<invite>] [role=<role>] [resonance=<resonance>] "
    "[channel=<channel>] [covenant=<covenant>] "
    "[organization=<organization>] [name=<name>] [type=<type>] [binding=<binding>] [oath=<oath>]"
)


class CmdRitual(ArxCommand):
    """Perform a magical ritual or manage a multi-participant ritual session.

    `ritual <name>` performs a ritual alone. A ritual that asks for more takes these typed words:
    `thread=<thread>`, `tradition=<tradition>`, `affinity=<affinity>`, `resonance=<resonance>`,
    `from=<resonance>` and `amount=<n>`. A retune names the resonance it moves a thread to, and
    leaving `resonance=` out lists where the thread can go. The Rite of Honors takes
    `honoree=<name>`, then either `deed=<deed>` to amplify one or `event=<event>` with
    `name=<text>` to establish a new one, and `title=<text>` and `body=<text>`.

    `ritual anima <partner>` asks someone in the scene to take part in your personal anima
    ritual, which is never done alone. `ritual attune primal=<name or none> outward=<name or
    none>` changes the two resonances that ritual grows. The first setup is free. `ritual
    endorse <performer>` or `ritual withhold <performer>` says whether someone's ritual took
    hold of you.

    `ritual sessions` lists the sessions you lead or are invited to. `ritual draft <name>
    invite=<person>,<person>` drafts one and takes the setup words its ritual asks for, such as
    `role=`, `resonance=`, `covenant=` or `organization=`. A new covenant takes `name=`,
    `type=durance` or `type=battle`, `oath=` and your own vow as `role=`, and a battle covenant
    also takes `binding=standing` or `binding=campaign`. `ritual join <session>` accepts your
    invitation and takes `role=`, `resonance=`, `testament=` or `path=`, `ritual decline
    <session>` declines it, and `ritual fire <session>` and `ritual cancel <session>` are for
    its leader.
    """

    key = "ritual"
    locks = "cmd:all()"
    forms = (
        Form("", ListRitualSessionsAction, sub_verb="sessions"),
        Form(_DRAFT_LINE, DraftRitualSessionAction, sub_verb="draft"),
        Form(
            "<session> [role=<role>] [resonance=<resonance>] [testament=<testament>] [path=<path>]",
            JoinRitualSessionAction,
            sub_verb="join",
        ),
        Form("<session>", DeclineRitualSessionAction, sub_verb="decline"),
        Form("<session>", FireRitualSessionAction, sub_verb="fire"),
        Form("<session>", CancelRitualSessionAction, sub_verb="cancel"),
        Form("<partner>", AskAnimaPartnerAction, sub_verb="anima"),
        Form("[primal=<primal>] [outward=<outward>]", AttuneRitualPicksAction, sub_verb="attune"),
        Form("<performer>", EndorseWaitingRitualAction, sub_verb="endorse"),
        Form("<performer>", WithholdWaitingRitualAction, sub_verb="withhold"),
        Form(_PERFORM_LINE, PerformNamedRitualAction),
    )
