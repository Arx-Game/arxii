# Tidings

The public feed: recent public events that a character would have heard about. It is the pull side
of public reaction. (The push side, the staff gemit, is in [narrative.md](narrative.md#gemit-1450).)

**Code:** `src/world/tidings/`, `src/actions/definitions/tidings.py`,
`src/commands/social/tidings.py`

The name is "tidings" because `gossip` already means reading level-1 secrets and `news` means
out-of-character game news.

## No feed table

`world.tidings` has no models and no migrations. `services.py` queries other systems' rows and
merges them, newest first, up to a limit. To put a new kind of event in the feed, add a query
there and a member of `FeedItemKind` (the API serializer validates the kind against that list).

## Who sees what

An item reaches a society scope. An empty scope gives no society items, though a civic hub still
lists birthdays.

| Item | Source | Scoped to |
|------|--------|-----------|
| Deed | `LegendEntry` in `societies_aware` | the scope |
| Scandal | `Secret` in `societies_exposed`; the subject is the face the scandal is about | the scope |
| Pardon | `PardonGrant` of a society | the scope |
| Verdict | a tried `JusticeCase` that did not acquit; the line names the sentence kind only | the scope |
| Menace | `MenaceEvent` and unconverted `AfflictionSign` rows | every scope |
| Repricing | a `StatureShift` caused by a band change | every scope |
| Birthday | upcoming birthdays (next 21 IC days) of living, active, rostered characters | civic hub only |

A scandal's category is the first of its archetypes whose name ends in "Scandal".

The web is sent each item's label (its category, else the kind's words) as `category`, so every
page shows the server's words.

## The two scopes

- **The viewer's circles** (`public_feed_for(persona)`): the societies the persona has a
  `SocietyReputation` with, plus the societies of the organizations it belongs to. An
  organization with no society adds nothing. Because it reads the persona, not the account, a
  character in a mask hears what that face hears.
- **A civic hub** (`hub_feed_for_room(room)`): the local societies of the room's area
  (`societies_for_area`, an ancestor walk), plus birthdays. It is the same for every viewer.
  The function does not check for a board or crier; every caller must.

A third reader, `house_feed_for(organization)`, is the household's feed: its members' deeds
(whether or not any society knows them), exposed scandals about them, surfaced domain crises,
proclamations and standing changes. A crisis that has not surfaced never appears.

## Where players read it

- Web: `GET /api/tidings/feed/` (the request's acting character; a request that plays nobody gets
  an empty list), shown by `TidingsFeed` on `/tidings` and the home page.
- Telnet: `tidings`, and `tidings local` in a hub room.
- A **civic hub** is a room with an active Notice Board or Town Crier feature
  (`room_features.services.active_hub_feature`; a room has at most one). Arriving there echoes
  the two freshest items, and `room_state` carries a `hub` block that `HubTidingsPanel` renders.
  Installing a Town Crier also places a "Town Crier" NPC in the room. The two feature kinds come
  from the `civic_hubs` seed cluster.
