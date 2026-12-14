# ADR-5534: Presence is always announced; concealment hides who, never that

The owner ruled on 2026-12-14, in #5534, that nobody may watch roleplay undetected at the OOC level:
"it must *always* announce when someone enters a room, even if they are sneaking.
It won't say their *name*, but it MUST report that someone is now present."
So every way a character comes to be watching a room announces it, and a nameless marker stands while they stay.
The marker has one source, `world.conditions.services.has_unseen_presence(room, viewer)`: true when the room holds someone the viewer cannot perceive, by the same `concealed_from` rule that decides who is listed.
It means "someone here is hidden from you", so the hider is not told of himself and a person he has let see him is not told of him either; the coordinator's review of the first screenshots found a hider shown his own marker, and this replaced the first, room-wide reading.
The web room panel (`room_state.has_unseen_presence`), the scene badge (`has_unseen_observer`, now read from the scene's room), the scene page (`SceneDetailSerializer.has_unseen_presence`) and the telnet room text ("Someone here is hidden.") all read it.
Every arrival announces in our `Character` move hooks, whatever moved the character: a hidden arrival gets the one nameless line (`world.stealth.services.announce_unseen_arrival`, through the broadcast-exclusion seam), anyone else the named line.
Hidden means any concealing condition, not only sneaking.
A `quiet=True` move, staff `tel/quiet` included, still runs the sneak re-roll and announces; quiet drops only the departure line and the "from <origin>" flavour.
A hidden login and a dreamwalk into someone's dreamspace announce the same nameless line.
Every concealing condition applied, removed, suppressed or expired pushes fresh room state.
A hider can let chosen people see them (`sneak/reveal <name>`, or the web persona menu's "Let them see you"), which writes those people's sheets into `detected_by` on the hider's active concealments (`reveal_concealment_to`, the one writer, which Search's `register_detection` also uses), so no reader of concealment changes; the list ends with the concealment.
Watching from outside the room (scrying or remote viewing, not built yet) is bound by the same rule: whatever builds it must register the remote watcher so that `has_unseen_presence` counts them and their start is announced with the same nameless line, since a room-derived check cannot see a watcher who is not in the room.
Public-scene reads over the API and staff or GM reads are not watching (owner ruling), so they announce nothing.
We rejected keeping the stored `SceneUnseenObserver` rows (written once where concealment began, they never followed the character and never cleared on leaving, a second source of truth beside the room flag), fixing quiet moves at each of their twelve call sites (the next one would forget), and an "is ally" clause inside `passes_concealment_check` (the batched `concealed_from` would disagree, and no general party relation exists to read), and a room-wide marker that every occupant reads alike (it told a hider about himself, and told an ally of someone they can already see).

> Status: accepted · Source: issue #5534, owner rules and rulings 2026-12-14; verify against `src/world/conditions/services.py` (`has_unseen_presence`, `reveal_concealment_to`, `_refresh_room_if_concealing`), `src/typeclasses/characters.py` (`move_to`, `announce_move_to`, `announce_move_from`, `_announce_arrival`), `src/world/stealth/services.py` (`announce_unseen_arrival`), `src/flows/object_states/room_state.py` and `src/actions/definitions/stealth.py` (`RevealToAction`). Supersedes in part ADR-0083 (the OOC notice is no longer persisted as scene state; it is derived from the room) and ADR-0228 ("arrivals always announce" now covers quiet moves, logins and dreamwalks, and every concealment, not only sneaking).
