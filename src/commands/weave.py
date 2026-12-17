"""Telnet ``weave`` command — the thin shell over WeaveThreadAction (#1337, #2033).

Thin telnet face of ``actions.definitions.threads.WeaveThreadAction``. The form below says where
its inputs sit in ``thread weave resonance=<name> <anchor>=<value> [name=<thread name>]``; the
shared parser reads the line and the action does all eligibility and creation (the action and
the ``weave_thread`` service). The web path uses the same action through the thread viewset,
whose ``ThreadSerializer._resolve_target`` (``world/magic/serializers.py``) performs the matching
target resolution for the web POST body.

Not reachable from this generic grammar: SANCTUM (woven via ``sanctum weave``, a room-anchored
verb with its own slot grammar — see ``commands/sanctum.py``) and GIFT (committed automatically
via ``provision_latent_gift_thread`` / the species-gift pipeline, never authored freehand by
name/id).
"""

from __future__ import annotations

from actions.definitions.threads import WeaveThreadAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdWeaveThread(ArxCommand):
    """Weave a new thread anchored to something you are unlocked for.

    Name exactly one anchor. A trait, a facet, a technique, a covenant role or a mantle is named
    by its name or its number. A capstone is one of your own recorded capstones, by its title or
    its number. A relationship track is the partner here and the kind of tie, written with a
    colon: ``track=Marcus:Trust``. The thread's name is optional and may hold spaces; every
    value runs to the next ``name=`` word.

    Examples:
        ``thread weave resonance=Embers trait=Bravery name=Ember of the First Hearth``
        ``thread weave resonance=Embers track=Marcus:Trust name=Bound to Marcus``
    """

    key = "thread weave"
    locks = "cmd:all()"
    action = WeaveThreadAction()
    forms = (
        Form(
            "[resonance=<resonance>] [trait=<trait>] [track=<track>] [capstone=<capstone>] "
            "[facet=<facet>] [technique=<technique>] [role=<role>] [mantle=<mantle>] "
            "[name=<name>]",
            WeaveThreadAction,
        ),
    )
