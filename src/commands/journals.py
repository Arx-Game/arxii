"""Journal authoring telnet command: the ``journal <subverb>`` namespace (#1350).

The line is read through forms and runs the journal actions, the same seam the web
``JournalEntryViewSet`` uses. Long-form authoring is web-first; this thin surface keeps the
authoring loop integration-testable. Bare ``journal`` lists the caller's recent entries.
"""

from __future__ import annotations

from actions.definitions.journals import (
    BrowseJournalsAction,
    CreateJournalEntryAction,
    EditJournalEntryAction,
    ListJournalEntriesAction,
    ReadJournalEntryAction,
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
    """Read and write journal entries and respond to them.

    'journal' by itself lists your recent entries. 'journal browse' lists the newest entries
    you may read by anyone. 'by=' and 'about=' narrow it to a writer or a subject. 'journal
    read <entry>' shows one entry with its responses. 'journal write' writes a private entry, and
    'journal/public write' writes a public one.

    'journal/reflect' writes an entry that reflects on something. It can be a deed, by the
    number 'reflect' lists. It can be the resonance that unsettles you, by its name, which you
    embrace or disown. It can be the Mire you carry for a Sinner, typed 'mire:' and their name,
    which you absolve, condemn or succumb to. Only you see the reflection.

    The values of 'title=', 'body=' and 'tags=' run up to the next such word. 'about=' names the
    character an entry is about, and 'journal/noabout edit' clears it.

    'disposition' decides what happens to your private entries after your character dies.
    'journal disposition <reveal|seal>' sets the choice for all of them, and 'journal
    disposition <entry>=<inherit|reveal|seal>' sets it for one entry. 'consent' sets who may
    Retort or Condemn your entries: 'rivals', which is the default, or 'anyone'.
    """

    key = "journal"
    aliases: list[str] = []
    locks = "cmd:all()"
    takes_switches = True
    action = ListJournalEntriesAction()
    forms = (
        Form("", ListJournalEntriesAction),
        Form("", ListJournalEntriesAction, sub_verb="list"),
        Form("[by=<by>] [about=<about>]", BrowseJournalsAction, sub_verb="browse"),
        Form("<entry>", ReadJournalEntryAction, sub_verb="read"),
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
