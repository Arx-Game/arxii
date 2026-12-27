# Stealth: the sneak stance (#3288, #5534)

Stealth hides *who*, never *that* (ADR-0228,
[ADR-5534](../adr/adr-5534-presence-is-always-announced-concealment-hides-who-never-that.md)).
A sneaking character holds the `Concealed` condition with the sneak `source_description`, so
they drop off in-character surfaces while every room they are in discloses a nameless unseen
presence. Magical concealment is never re-rolled or stripped by this stance.

Code: `src/world/stealth/` (`services.py`, and the player lines in `constants.py`),
`actions/definitions/stealth.py`, `commands/stealth.py`. The presence marker, who can see
through concealment and what concealment hides from each verb are in
[conditions.md](conditions.md), "Concealment: presence is always announced".

## Player verbs

- `sneak` / `unsneak` (web and telnet). Declaring rolls Stealth once. A failure is told to the
  sneaker only. A success in front of others names the sneaker, who was watched doing it.
- `reveal_to` (telnet `sneak/reveal <name>`, web persona menu "Let them see you", shown only
  while the viewer is hidden) lets one chosen person see the hider until the concealment ends.

## Moving

- One concealment roll per room per visit. Each arrival rolls again. A failure strips the
  stance, the arrival is a normal named one, and only the character is told.
- Departures are silent under any concealment, and so is the logout line.
- Every arrival announces, whatever moved the character: a walk, a quiet move, staff
  `tel/quiet`, a login or a dreamwalk. A hidden one gets the nameless line.
- `Character.move_to`, `announce_move_from` and `announce_move_to` hold this; their docstrings
  have the `quiet` and `arrival_announced` rules.

A posted guard contests a sneaking arrival: see [npc-services.md](npc-services.md), "Guard".

## Finding and reporting a hidden character

- `search` also rolls against every concealed character present; a success lets that searcher
  alone perceive them.
- The room panel's unseen-presence row (`UnseenPresenceRow.tsx`) has a report dialog. It posts
  to `/api/player-submissions/player-reports/hidden-presence/`
  (`report_hidden_presence`), which files a staff-visible `PlayerReport` for each played,
  concealed character in the room. The reporter never learns who.
