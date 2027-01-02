# Journals

What a character writes: entries for everyone or for themselves alone, responses to other
characters' entries, and the small weekly XP for writing. After a character dies, some private
entries can be read.

**Code:** `src/world/journals/`, `src/actions/definitions/journals.py`,
`src/commands/journals.py`

A journal is written under the character's own name (`author` is a `CharacterSheet`). Terms are in
[the glossary](../../src/world/journals/AGENT_GLOSSARY.md). The interface calls a public entry a
**White journal** and a private one a **Black journal**; the field is `is_public`.

## Who may read an entry

`services.visible_entries_q` is the rule for the stream. An entry is readable when:

- it is public, or
- an estate settlement revealed it (`revealed_at` is set), or
- the reader wrote it, or
- the reader is staff (staff are not filtered; there is no separate staff read).

The detail endpoint applies the same rule and one more: a bequest grant (below). Anything else
answers 404.

**Block and mute.** The stream leaves out the entries of every character of a blocked player in
both directions, and of a muted character from the muter's own stream only
(`exclude_blocked_and_muted_authors`). `entries_readable_by` applies both rules, for the web stream
and telnet `journal browse` alike. The detail endpoint and `mine/` do not filter authors. On
the entry author's own detail read, responses from a character they muted are left out; everyone
else sees them.

**About.** An entry may name one face it is about (`about_persona`, with `about_face_name` kept
if the face is removed; `about` is the character behind it). The row shows the face's name. It
gives the character id, and `?about=<sheet id>` lists the entry, only for a reader who knows who
wears that face, so a journal about a mask never says who wears it. `about` is neither a tag nor
a tie: a tie needs the subject's consent, and writing about someone must not.

## Writing and responding

The actions in `actions/definitions/journals.py` wrap `services.py`. The web viewset and telnet
`journal write|reflect|respond|edit|disposition|consent` both run them, and `journal/public write`
makes a public entry.

- Telnet reads with `journal browse [by=<name>] [about=<face>]` (the ten newest) and `journal read
  <entry>`, which shows the entry and the titles of its responses.
- Telnet also has `journal` (your five latest entries) and `journal disposition <entry>=<value>`
  (one entry's fate after death).
- An entry may reflect on a deed, a resonance or a Mire (`ReflectInJournalAction`; the web sends
  `reflect_*` keys to `create_journal_entry`).
- A response is Praise, Retort or Condemn (`ResponseType`). It is always public. Nobody can
  respond to a private entry or to their own.
- A response cannot be edited. Changing only the subject or the posthumous setting does not mark
  an entry as edited.
- An entry that has a response cannot be deleted alone (`parent` is `RESTRICT`); a wipe that
  removes both still works.
- **Retort and Condemn need consent** ([ADR-0307](../adr/0307-retort-and-condemn-are-consent-gated.md)).
  They are allowed when the author's `CharacterSheet.retort_consent` is ANYONE, or the two hold
  mutual hostile relationship labels (`relationships.services.mutual_hostile`). Praise and
  nomination are never gated. `can_retort` is the rule, and `annotate_can_retort` is the same
  rule written as SQL for a page of rows: change both together.
- A refused Retort or Condemn, and any response between two accounts with an active block, reads
  the one neutral `JournalError.UNAVAILABLE`, so a refusal never says why. A mute never refuses.
- `JournalKind` marks the three introductions written at character creation (first journal,
  application, whispers), so the sheet and the `?kind=introductions` filter can find them.

`create_journal_entry` stores one tag for spellings that differ only in case or outer spaces and
drops blank ones. No player path edits an entry's tags.

## Weekly XP

`WeeklyJournalXP` counts, per character per game week, the posts made and whether praise or
retort XP was already given or received. The counters reset when the game week changes. The first
three posts of a week pay a falling amount. Condemn shares Retort's flags, so the two are one
weekly allowance. The amounts are the named sizes in `constants.py`. An entry written for a rite
passes `award_weekly_xp=False`, so it does not use up the writer's own posts.

## After death

See [ADR-0229](../adr/0229-posthumous-journal-disposition-is-author-controlled.md) for the choice.

- `CharacterSheet.posthumous_journal_disposition` (REVEAL by default, or SEAL) sets the fate of
  the character's private entries. `JournalEntry.posthumous_override` (INHERIT, REVEAL or SEAL)
  overrides it for one entry.
- `estates.services.execute_settlement` is the only caller of
  `reveal_journals_for_settlement` and `grant_journal_bequest`. The reveal always runs. The grant
  happens only when the will has a writings bequest.
- A reveal stamps `revealed_at` and never changes `is_public`. A revealed entry is called a
  **post mortem**. It is not public, so nobody can praise, retort, condemn or nominate it.
- A bequest recipient reads the dead character's entries with `?deceased=<sheet id>`. SEAL wins
  over a grant: the read paths leave sealed entries out. Without a grant the list is empty rather
  than refused, so probing an id tells nothing.

## The web page and API

`/journals` is one stream, newest first, of everything the reader may read, opened in place, with
a search panel, one writer's journal (`?writer=<id>`) and the reader's own (`?mine=1`). A
`JournalTab` in the scene sidebar writes quickly. (`/missions/journal` is the missions ledger,
not this.)

Endpoints under `/api/journals/entries/`:

- `GET` with the filters `author` (sheet id), `writer` (part of the writer's name), `tag`, `about`, `about_persona`, `kind`,
  `post_mortem=1`, `since=<iso time>`, `black_only=1` (staff only; ignored for others) and
  `deceased`.
- The stream answers `visited_at` (the reader's mark before this request) and
  `since_visit_count`; `?mark_visit=1` then moves the mark. The client sends the old mark back as
  `?since=`, because after the mark moves the server cannot say what "since my last visit" meant.
  A `?deceased=` listing has neither and never moves the mark.
- `mine/`, `<id>/`, `POST` (create), `PATCH <id>/` (owner), `POST <id>/respond/`.
- `disposition/` (`GET`, `PATCH`): the owner's journal settings, `disposition` and
  `retort_consent`, each written through its own action.

Journals also feed achievement stats (`journals.total_written`, `journals.total_public` and the
response counts).
