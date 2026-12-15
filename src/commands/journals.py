"""Journal authoring telnet command: the ``journal <subverb>`` namespace (#1350).

The line is read through forms and runs the journal actions, the same seam the web
``JournalEntryViewSet`` uses. Long-form authoring is web-first; this thin surface keeps the
authoring loop integration-testable. Bare ``journal`` lists the caller's recent entries.
"""

from __future__ import annotations

from actions.definitions.journals import (
    CreateJournalEntryAction,
    EditJournalEntryAction,
    ListJournalEntriesAction,
    ReflectInJournalAction,
    RespondToJournalAction,
    SetEntryDispositionAction,
    SetJournalDispositionAction,
    SetRetortConsentAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_ENTRY_CLAUSES = "[title=<title>] [body=<body>] [tags=<tags>] [about=<about>]"


class CmdJournal(ArxCommand):
    """Write and respond to journal entries.

    `journal` lists your recent entries. `journal write` and `journal/public write` write an
    entry (entries are private unless you give the `/public` switch). `journal/reflect`
    writes an entry like `write` and records that it reflects on a deed (the number
    `reflect` lists), on the resonance unsettling you (its name), embracing or disowning it,
    or on the Mire you carry for a Sinner (`mire:` and their name), absolving, condemning or
    succumbing to it. Only you see the reflection.

    `title=`, `body=` and `tags=` are free text: their values run to the next clause word.
    `about=` names the character an entry is about (#3941); `/clear_about` on `edit` clears
    it. `disposition` controls what happens to your private entries after death (#3287):
    `journal disposition <reveal|seal>` sets your character's overall default, and
    `journal disposition <entry>=<inherit|reveal|seal>` overrides a single entry. `consent`
    sets who may Retort or Condemn your entries (ADR-0307): `rivals` (default) or `anyone`.
    """

    key = "journal"
    aliases: list[str] = []
    locks = "cmd:all()"
    takes_switches = True
    action = ListJournalEntriesAction()
    forms = (
        Form("", ListJournalEntriesAction),
        Form("", ListJournalEntriesAction, sub_verb="list"),
        Form(_ENTRY_CLAUSES, CreateJournalEntryAction, sub_verb="write"),
        Form(
            f"[on=<on>] [choice=<choice>] {_ENTRY_CLAUSES}",
            ReflectInJournalAction,
            sub_verb="reflect",
        ),
        Form(
            "<parent>=<type> [title=<title>] [body=<body>]",
            RespondToJournalAction,
            sub_verb="respond",
        ),
        Form(
            "<entry> [title=<title>] [body=<body>] [about=<about>]",
            EditJournalEntryAction,
            sub_verb="edit",
        ),
        Form("<disposition>", SetJournalDispositionAction, sub_verb="disposition"),
        Form("<entry>=<value>", SetEntryDispositionAction, sub_verb="disposition"),
        Form("<consent>", SetRetortConsentAction, sub_verb="consent"),
    )
