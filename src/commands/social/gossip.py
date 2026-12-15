"""Telnet ``gossip`` command (#1572, #5350) — work the rumor mill at a social hub.

Thin over ``world.secrets.gossip``: **plant** (spread a Level-1 secret you've come into), **seek**
(roll to overhear a hot secret you don't yet know), **suppress** (talk a secret's heat down). Gated
on Gossip >= 1 and standing in an ``is_social_hub`` room (the services enforce both). The reserved
``gossip`` verb — see ``commands/CLAUDE.md`` (``gossip`` is for Level-1-secret access at hubs).
"""

from __future__ import annotations

from actions.definitions.accusations import SmearAction
from actions.definitions.gossip import (
    ListGossipAction,
    PlantGossipAction,
    SeekGossipAction,
    SuppressGossipAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdGossip(ArxCommand):
    """Work the rumor mill at a social hub.

    Bare ``gossip`` lists your gossipable secrets (and their heat in this hub's region).
    ``gossip seek`` rolls to overhear a hot secret you don't yet know, ``gossip plant <#>``
    spreads secret # (raising its regional heat), ``gossip suppress <#>`` talks secret #'s
    heat down, and ``gossip smear <character> = <claim>`` mints a false rumor about them and
    sets it spreading (#1825; only against someone open to antagonism).
    """

    key = "gossip"
    locks = "cmd:all()"
    forms = (
        Form("", ListGossipAction),
        Form("", ListGossipAction, sub_verb="list"),
        Form("", SeekGossipAction, sub_verb="seek"),
        Form("<secret>", PlantGossipAction, sub_verb="plant"),
        Form("<secret>", SuppressGossipAction, sub_verb="suppress"),
        Form("<target>=<content>", SmearAction, sub_verb="smear"),
    )
