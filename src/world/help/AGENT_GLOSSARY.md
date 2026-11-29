# Help glossary

**Help entry**:
An out-of-character explanation of what something on a page means, stored as a row of
Evennia's own `HelpEntry` and read by the web and by telnet `help` alike. It has a name, a
main text, aliases, a category and locks. It is never lore: lore is a codex entry (ADR-5346).
_Avoid_: help file, tooltip (the tooltip is the mouse-over text), codex entry, mechanics entry.

**Mouse-over text**:
The text a web page shows while the mouse rests on a word that has a help entry
(`HelpHoverText.text`). It may run to several sentences and is often a shorter form of the
main text. Telnet never prints it.
_Avoid_: tooltip, summary (a codex entry's `summary` is a different field), hover line.

**Alias** (of a help entry):
Another name a help entry answers to, stored the way Evennia stores it (a tag on the entry).
A heading finds its entry by its own words, so an alias keeps a reworded heading linked.
_Avoid_: "also answers to", synonym.

**Earlier version**:
A text a save replaced, kept with the account whose save replaced it (`HelpTextVersion`,
`CGExplanationVersion`). Restoring one is itself a save, so the text it replaces is kept too.
_Avoid_: revision, history row, undo.

**Edit switch**:
The staff-only switch that turns a page's headings and labels into things staff can edit in
place. One switch, kept for the browser tab, shared with the character sheet's staff edit
mode (`useStaffEditMode`). The server refuses a save from a non-staff account whatever the
switch shows.
_Avoid_: edit mode toggle, admin mode.
