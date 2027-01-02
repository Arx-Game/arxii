# Room Features (#669)

A room feature is an improvement installed in one room: a Sanctum, a Lab, a Library and so on.
The app also holds what else can be fitted to a room or an exit: traps, prepared ground, and
bars, wards and alarms.

**Code:** `src/world/room_features/`. **API prefix:** `/api/room-features/`.

## The framework

- `RoomFeatureKind` is a staff-authorable catalog row. Its `service_strategy` is unique, so
  there is one kind per strategy, and `max_level` caps the level.
- `RoomFeatureInstance` is the installed feature. Its primary key is the room, so a room holds
  one. Dissolving sets `dissolved_at` and keeps the row; `.active()` leaves it out.
  Because the key is the room, a dissolved row still holds the room. So every path that puts a
  feature into a room calls `services.put_feature_in_room`, which replaces a dissolved row. It
  keeps the row of a kind in `constants.STRATEGIES_THAT_KEEP_THEIR_ROW` (Sanctum), because
  threads and payouts hang off it. A room with a dissolved Sanctum therefore takes no new
  feature. `services.feature_slot_refusal` answers the same question before anybody pays.
- A project that began while the feature stood in the room is an upgrade. If staff removed the
  feature before the project ended, the same row comes back with its details.
- A kind's home app registers a strategy handler (`register_room_feature_strategy`). Resolving a
  `ROOM_FEATURE_PROGRESSION` project runs it, for an install or an upgrade. A kind whose
  `install_mechanism` is `RITUAL` is first installed by its ritual instead.
- `StartRoomFeatureProjectAction` starts such a project for someone with tenant standing or
  better in the room. For a project, the Lab is the only kind with its own command and endpoint.
- Staff install and remove features from the world builder (`staff_install_feature`,
  `staff_dissolve_feature`). The install refuses Sanctum and Vault.
- `RoomFeatureKindOwnerType` rows say who may own a kind, and
  `RoomFeatureKind.allowed_building_kinds` says which buildings may hold it. No rows means no
  limit. `services.building_rules_refusal` reads both when a player's project installs a feature.
  It is not asked for an upgrade or for staff. A room in no building fails a building limit.
  Covenant Sanctification reads the owner types too; the other rituals read neither. No
  organization type is a devotional order yet (`constants.OWNER_TYPE_ORG_TYPE_NAMES`).

## Kinds

| Strategy | What it does | Where |
|---|---|---|
| `SANCTUM` | Grows resonance for its weavers | [sanctum.md](sanctum.md) |
| `SHRINE` | A holy site of one being, founded by the room's holder (`found_shrine`), never by a project | [worship.md](worship.md) |
| `LAB` | Crafting station that wears with use and is repaired for coin | [items.md](items.md) |
| `FIELD`, `GRANARY` | Grow food; raise a domain's food capacity | [agriculture.md](agriculture.md) |
| `STABLES` | Adds mount capacity | [companions.md](companions.md) |
| `BANK` | Where org-vault deposits and withdrawals are done | [currency.md](currency.md#org-vault) |
| `VAULT` | Guards the room's loose items by an access list (`vault_services.py`) | [items.md](items.md) |
| `BRIG` | Holds captives (`brig_services.py`) | [justice.md](justice.md) |
| `WORKSHOP_OF_INIQUITY` | Gates frame jobs, and recipes that require it | [justice.md](justice.md) |
| `NOTICE_BOARD`, `TOWN_CRIER` | The room's local tidings; `active_hub_feature` finds the one present. Installing a Notice Board creates its [board](boards.md); installing a Town Crier places a crier `Functionary` if the role is authored | [tidings.md](tidings.md) |
| `LIBRARY` | Takes `LIBRARY_AP_DISCOUNT_PER_LEVEL` AP per level off codex learning (floor 1). The discount is in `CodexTeachingOffer.accept`, which nothing calls yet | [codex.md](codex.md) |
| `TRAINING_ROOM` | Takes `TRAINING_ROOM_AP_DISCOUNT_PER_LEVEL` AP per level off technique learning (floor 0), in `learn_technique` | [magic.md](magic.md) |
| `SIEGE_DECK` | Adds `SIEGE_DECK_ARMAMENT_PER_LEVEL` per level to a ship's armament in battle, summed over the ship's rooms | [ships.md](ships.md) |
| `CAPTAINS_QUARTERS` | No bonus. Meant to make ship surfaces reachable; nothing reads it yet | |
| `COMMAND_CENTER` | No bonus. Meant as the place for the family books; nothing reads it yet | |
| `SOCIAL_HUB` | See below | |

Library, Training Room, Siege Deck and Captain's Quarters (#675) have no details model: the bonus
is read from the instance's level when it is used.

### Social Hub (#1694)

The upgradeable amplifier on top of `RoomProfile.is_social_hub`. Installing it sets that flag and
adds a `TRAFFIC` modifier of `SOCIAL_HUB_CROWD_DRAW_PER_LEVEL` per level
(`sync_social_hub_traffic`). Deed spreading reads the room's activity band, so deeds told there
spread further. Prestige awarded at the deed itself is not raised. Dissolving drops the modifier
and leaves the flag, which staff may have set on their own.

## Traps (#1051, #3002, #3011)

A `Trap` is not a room feature: a room may hold several, and one may be tied to a `Position`.
Entry and disarming resolve through the shared check and consequence pool
(`trap_services.py`).

- **Placement.** A situation's `SituationTrapLink` rows mint armed traps (ADR-0199), so a GM
  places them with `stage situation`. There is no trap catalog. Casts can also leave zone
  hazards, which are traps with a duration.
- **GM management.** `gm trap list|arm|disarm` (`actions/definitions/traps.py`).
- **Lifetime.** A trap with a `created_by_sheet` (GM-placed or cast) is disarmed when the scene
  finishes (`teardown_conjured_hazards`). An admin-authored trap stays armed.
- **Players.** `search` finds hidden traps with the one room search (#6300); a trap's own
  `detect_check_type` is rolled by whoever walks into it. `GET /api/room-features/traps/` and
  the room panel list the traps the character can see, and `trap disarm <name>` or the panel
  disarms one.

## Prepared ground (#2646)

`PreparedGround` marks a room a character readied before a fight, one per character. A
perception technique cast outside combat records it for a character whose engaged covenant role
has `prepares_ground`. While the preparer is there, a fight that a hostile cast, a lethal duel or
a battle place opens is stamped `on_chosen_ground`. A fight that a game master, a story beat or a
mission opens is not, and neither is a PvP duel ([combat.md](combat.md#how-a-fight-starts)).

## Bars, wards and alarms (#2177)

These are not room features either: a room can hold a feature, a ward and an alarm together, and
each exit has its own bars.

- **Bars** (`ExitBarsDetails`) stop strangers passing, alongside the lock. Blows break them
  (`break_exit`, or a strike in a fight).
- **Ward** (`RoomWardDetails`) reacts to an unauthorized entrant with a harmful condition,
  damage, or both, with no check. It runs on a resonance reserve that the daily
  `room_ward_upkeep_tick` drains; an empty ward lapses until funded.
- **Alarm** (`RoomAlarmDetails`) echoes in the room and tells the owner and tenant personas.
- **Entry** goes through `react_to_unauthorized_entry`, called on exit travel and portal travel.
- **Install and upgrade** are projects (`StartDefenseInstallationAction`), and
  `FundRoomWardAction` fills a ward. Telnet `defense`, web `/api/room-features/defenses/`.
- **Reading.** `exit-bars/`, `room-wards/` and `room-alarms/` list the defenses of rooms the
  acting persona may build in; staff read all (#5692).
