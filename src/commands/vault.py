"""Vault access-list management telnet command — the ``vault`` namespace (#2179).

A single command declares where each vault verb's inputs sit in the typed line and the shared
parser reads it, reaching the REGISTRY actions in ``actions/definitions/vault.py``. No game
logic lives here.
"""

from __future__ import annotations

from actions.definitions.vault import (
    VaultAccessAddAction,
    VaultAccessListAction,
    VaultAccessRemoveAction,
    VaultStatusAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdVault(ArxCommand):
    """Manage a vault's access list.

    Bare ``vault`` shows the vault here: its level, how full it is and who founded it. A person
    is added from the faces you can contact and removed by the face on the list. An
    organization is named by its name or its number.
    """

    key = "vault"
    locks = "cmd:all()"
    forms = (
        Form("", VaultStatusAction),
        Form("", VaultStatusAction, sub_verb="status"),
        Form("list", VaultAccessListAction, sub_verb="access"),
        Form("add/org <organization>", VaultAccessAddAction, sub_verb="access"),
        Form("add <person>", VaultAccessAddAction, sub_verb="access"),
        Form("remove/org <organization>", VaultAccessRemoveAction, sub_verb="access"),
        Form("remove <person>", VaultAccessRemoveAction, sub_verb="access"),
    )
