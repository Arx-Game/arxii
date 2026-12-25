# Apartment rooms (`world/apartments`, #5819)

Every new character gets a bedroom of their own. Staff make a street and a room off it
(the **Circle**) and, if they want their own words, three templates. The game makes
everything past the Circle as characters arrive.

## Rows

| Model | What it holds | Indexed lookups |
|---|---|---|
| `ApartmentSite` | the Circle, and either a `Beginnings` or a `MissionTemplate` (check constraint) | one per Beginning, one per mission |
| `ApartmentTemplate` | name, description and room size for `building`, `hallway` or `bedroom` | unique site + piece |
| `ApartmentHall` | building number, building `Area`, floor, `Wing`, the hall room, bedroom count | unique site + building + floor + wing |
| `ApartmentRoom` | hall, slot 1-20, resident sheet, bedroom, hall-side door (`ExitProfile`), `has_own_text`, `allows_forcing` | unique hall + slot, unique site + resident |

## Layout

20 bedrooms a hall (`SLOTS_PER_HALL`). The central hall fills first, then one wing for each
direction clockwise from north (`Wing`). Nine halls make a floor, 20 floors
(`FLOORS_PER_BUILDING`) a building, and the next building opens off the same Circle.
`hall_index` and `hall_place` are the arithmetic
(`integration_tests/fuzz/test_apartment_layout_fuzz.py`).

Exits: Circle to a building's first central hall is named for the building ("... 2" for the
second), and `out` leads back. Wings hang off their floor's central hall by direction,
central halls stack by `up` and `down`. A bedroom's door is named for its resident and the
way out of the bedroom is `out`. A door also answers to the first word of the name, and
`rename_character` carries a new name to it (`rename_resident_doors`). That is the one path
that renames a character: `rename_persona` refuses the primary persona.

## Granting

`services.grant_apartment(sheet, site)` locks the site row, takes the newest hall or opens
the next, and returns the room already held when called again. The resident gets a `TENANT`
tenancy, and the room becomes their primary home only when they have no current residence
and no primary home. Two callers:

- `finalize_character` through `grant_for_beginnings`. A Beginning with no site grants
  nothing. The character still arrives in the starting room and nobody is made a tenant of
  it. The waiting sheet shows the template names (`sheet_preview._residence`).
- `missions.services.resolution._finish_terminal` through `grant_for_mission`, once a run
  reaches its end, for every participant. An abandoned run grants nothing.

A transaction that grants and may still fail wraps itself in
`discarding_rooms_on_failure()`, which takes the new rooms and doors back out of the
identity map and the rooms' kept contents.

## Templates

A room with no description of its own reads its template
(`RoomState.description` -> `untouched_room_description`). A name is the game object's key,
which the whole game reads, so `apply_template` writes names and sizes to untouched rooms in
one update each; the admin page calls it for the templates a save added or changed. A
deleted template row puts its rooms back to the placeholder (`reapply_piece`). The building
template also names the building `Area`, its description and the exit from the Circle. A resident who renames or redescribes
their bedroom (`set_room_display_data`) sets `has_own_text`, and templates then leave it
alone. `room/restore` (`RestoreRoomTemplateAction`) puts it back.

Unwritten templates read `[PLACEHOLDER]` text (`constants.DEFAULT_NAMES`).

Readers of `ObjectDisplayData.permanent_description` directly (the builder payloads and the
grid export) see no text for an untouched apartment room.

## Door rules (`doors.py`)

- A lock or bars on the hall-side door ask for standing in the **bedroom**, so a guest key
  works from the hall. Leaving a bedroom is never refused. `lock` and `unlock` typed inside
  move the door's lock.
- `forcing_refused`: picking, breaking (`PickLockAction`, `BreakExitAction`) and
  `strike_thing` refuse the door unless the resident allows it (`door allow <exit>`,
  `door forbid <exit>`). Such a door is not offered as something to strike in a fight.
- `hidden_door_ids(hall, viewer)`: the door of a resident who is away (`activity_state`
  not active: no sign-in for 30 days or a declared hiatus) or is retired or dead is not
  listed, named or walked through. A captured or comatose character whose player is about
  keeps their door,
  except by the resident, anyone holding a tenancy or key to the room, and story runners.
  One query for a hall.

## Query cost

Granting takes the same number of queries at 2 and at 180 residents, and so does a repeat
`look` or room-state send in a hall. A first look costs the same with 2 doors as with 20:
`flows.object_states.exit_state.preload_exits` reads each kind of per-exit row in one query
before the exits' commands and states are made (`Exit.at_cmdset_get`, `BaseState.contents`).
It fills only what an exit does not hold, so writes drop it as before. It serves every room.

## Concurrency

`grant_apartment` locks the site row. `TwoGrantsAtOnceTests` in
`integration_tests/test_apartment_journeys.py` races two grants; it needs PostgreSQL.

`StartingArea.grants_residence_tenancy` is still a column and controls nothing; it is removed
in the next pull request of #5819.

A mission's site grants its rooms once the ending is saved, and only when the run ended in
success (`beat_outcome_for_route`, or a track step's own outcome). A failed or abandoned run
grants nothing.
