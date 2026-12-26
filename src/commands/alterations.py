"""Telnet commands for resolving Mage Scars (magical alterations).

Thin telnet face of ``actions.definitions.alterations.ResolveAlterationAction``.
The web path uses ``PendingAlterationViewSet.resolve``; both converge on the
same action. Every ``key=value`` word is a named clause of the form, so a description or an
entry line runs up to the next such word and may hold spaces.
"""

from __future__ import annotations

from actions.definitions.alterations import ListPendingAlterationsAction, ResolveAlterationAction
from commands.command import ArxCommand
from commands.syntax.forms import Form

#: The words ``scar resolve`` reads after the pending scar, in the order they print.
_RESOLVE_WORDS = (
    "[template=<library_template>] [name=<name>] [player=<player_description>] "
    "[observer=<observer_description>] [weakness=<weakness_damage_type>] "
    "[weaksize=<weakness_magnitude>] [bonus=<resonance_bonus_magnitude>] "
    "[reactivity=<social_reactivity_magnitude>] [visible=<is_visible_at_rest>] "
    "[parent=<parent_template>] [spot=<region>] [entry=<entry_line>] "
    "[ownentry=<own_entry_line>]"
)


class CmdMageScar(ArxCommand):
    """List your pending Mage Scars and resolve them.

    You can resolve a pending scar from the library with 'template='. You can also write your
    own by giving a name, a description for the player and a description for observers. A value
    runs up to the next 'key=' word, so a description or an entry line may contain spaces.
    'visible' is yes or no.
    """

    key = "scar"
    locks = "cmd:all()"
    action = ListPendingAlterationsAction()
    forms = (
        Form("", ListPendingAlterationsAction),
        Form("", ListPendingAlterationsAction, sub_verb="list"),
        Form(f"<pending> scratch {_RESOLVE_WORDS}", ResolveAlterationAction, sub_verb="resolve"),
        Form(f"<pending> {_RESOLVE_WORDS}", ResolveAlterationAction, sub_verb="resolve"),
    )
