# Buildings

Buildings covers the structures players and organizations hold: getting one built, bought or
granted, laying out its rooms, furnishing it, and keeping it in condition. A `Building`
decorates an `Area` at level `BUILDING` ([areas.md](areas.md)), and who holds it is recorded as
location ownership (`src/world/locations/`).

Code: `src/world/buildings/`. The terms (space budget, condition tier, fortification level,
mothballed, listing and so on) are in the
[glossary](../../src/world/buildings/AGENT_GLOSSARY.md).

## Getting a building

There are three routes: a permit and a construction project (`activate_permit`, then
`complete_building_construction`), a property grant (`grant_property_house`) and the purchase
of a listing (`purchase_building`). All three end in `hand_over_building`
(`handover_services.py`). An estate transfer and ship construction set the owner their own way.

It moves the deed (`LocationOwnership` of the area, which every building command checks) and
`Building.owner_persona` (which upkeep and dwelling prestige read) together, ending any earlier
owner's deed. `set_building_owner` writes the owner alone and counts both owners' prestige
again; an estate uses it too.

It then opens a way in (`open_way_in`): an exit pair between a street of the ward and the entry
room, unless an exit already leads in. A street is an outdoor, public, published room of the
ward, outside any building. The exit is named after the `BuildingKind`, with a number when the
name is taken, and the way back is "out". A ward with no street leaves the house waiting until
staff publish or move a room there (`open_waiting_ways_in`).

### Permits and construction

- An NPC service offer of kind `PERMIT` calls `issue_permit` ([npc-services.md](npc-services.md)).
  It creates a permit item and its `BuildingPermitDetails` (building kind, approved wards,
  largest size). The `building_permit` item template must exist, or the grant raises
  `PermitIssuanceError`.
- The permit belongs to the character, not to one of their faces: the check is on the item's
  `holder_character_sheet`. The holder's persona name on the details row is display only.
- `validate_permit_site` requires an unused permit, an outdoor room, a ward the permit approves,
  a ward that allows the building kind and is not `CLOSED`, and a size within the permit's cap.
  The other `PermitEligibility` values are not checked there. Each refusal is a
  `PermitValidationError` subclass.
- `activate_permit` locks the permit row, validates again, marks it consumed and opens a
  `BUILDING_CONSTRUCTION` project. The registry action is `activate_permit`; no telnet command
  calls it.
- `complete_building_construction` creates the area and the building, copies the contributed
  materials to `BuildingMaterial` rows, destroys those items through
  `destroy_consumed_item_instance` (preserved, because the contribution protects them), and
  creates one entry room. A second call for the same project returns the existing building.
- `MaterialLoreEffect` is a staff-authored table that gives a material a special property.
  `Building.computed_stats()` sums it, and nothing calls that yet. `contribution_value_for_construction` values a material by its price and
  `lore_value`, but the project framework does not call it yet (`add_contribution` counts one
  progress per item).

### Property grants

`grant_property_house(persona, profile)` hands a persona a new building with one entry room, with
no permit or project. The profile names the building kind, the ward (a shared placeholder ward
when blank) and the starting condition. Character creation is the caller today, through
`Beginnings.property_grant_profile`; the service takes any persona.

A profile with `activation_target_tier` set grants a house that still has to be brought to life.
Until then it pays no upkeep and `refurbish_building` refuses it, so activation cannot be bought
around. `start_building_activation` opens the `BUILDING_ACTIVATION` project. Completing it sets
the condition tier, stamps `property_activated_at` and staffs the venue from its kind's profile
(`ensure_staffing_for_building`).

### Buying a listing

A `BuildingListing` offers one building for coin. `purchase_building` moves the price from the
buyer's purse to the listing's organization treasury (a shared placeholder office when blank),
transfers ownership of the building's area, sets `owner_persona` and marks the listing sold.
The action is `purchase_building`; it has no telnet command and no web control. Players cannot
list their own buildings.

## Space budget

`Building.space_budget` is copied from `BuildingSizeTier` at construction. Each room spends its
`RoomSizeTier` units from it, so a building trades room count for room size (ADR-0075). A room
with no size counts as zero. Digging and resizing within the budget are instant and free.

## Room builder

`room_services.py` holds `dig_room`, `resize_room`, `remove_room`, `link_rooms`, `unlink_rooms`,
`rename_exit` and `place_room`. It shares the room-graph core with the staff world builder
(`world.areas.grid_services`).

- `dig_room` needs only a direction and a name. `like=` copies another room's size and
  description.
- Map coordinates are cosmetic. A dig onto an occupied cell lands unplaced, and only
  `place_room` refuses a collision. `room/map` draws the floor for telnet (`map_render.py`).
- `remove_room` refuses the entry room, a room with an installed feature, a room with an open
  decoration project, and a removal that would cut other rooms off. It ends tenancies, deletes
  the exits before it moves the contents (an exit is one of the room's contents), then moves
  everything else to the entry room.
- `unlink_rooms` also refuses to strand a room, the last way in from outside included.
- `dig_room`, `link_rooms` and `rename_exit` refuse a name or alias that another exit of the
  room already has.

### Who may do what

Restructuring a building is open to its owner or a `TRUSTEE`
(`IsRoomTrusteePrerequisite` and the same check in the services). Settling arrears, refurbishing,
preparing, ultra upkeep and `set_building_style` are the owner's alone
(`IsRoomOwnerPrerequisite`). Editing a room's name or description, setting a primary home,
tagging a resonance and granting tenancy use the standing check (`IsRoomTenantPrerequisite`).
Ending a tenancy needs only a character, and the service decides.

Telnet is the `room` command (aliases `build`, `manageroom`). `drop`, `settle`, `refurbish` and
`prepare` only show the cost until `/confirm`.

## Projects that change a building

Each kind is registered in `buildings/apps.py` and applies once, guarded by `applied_at`.

| Kind | Effect | How a player starts it |
|---|---|---|
| `BUILDING_EXTENSION` | adds to the space budget | `room/extend` |
| `INTERIOR_DESIGN` | applies a staff-authored polish `ProjectTemplate` to the building or a room | `room/decorate` |
| `BUILDING_RENOVATION` | points the building at another `BuildingKind` | `room/renovate` (bare lists the kinds) |
| `BUILDING_ACTIVATION` | brings a granted house to life | `start_building_activation` action |
| `BUILDING_PREPARATION` | raises condition one tier, above Excellent | `room/prepare` |
| `FORTIFICATION_UPGRADE` | raises `fortification_level` | ship hull upgrades only |
| `BUILDING_UPGRADE` | raises `target_size` and re-copies the space budget | no action yet |

- Fortification and size upgrades set the higher of the old and new value, so a lower project
  that completes later never lowers it.
- A renovation swaps the catalog row. The flags on a `BuildingKind` are descriptive tags of the
  kind and have no numeric weight.
- `fortification_level` is capped at `MAX_FORTIFICATION_LEVEL`. A battle copies it once into a
  `Fortification` ([battles.md](battles.md#sieges-1713)). `buildings` never imports `battles`.
  `start_fortification_upgrade` checks no standing itself.

## Condition and upkeep

`Building.condition_tier` runs from Decayed to Immaculate. Excellent is normal (ADR-0093). The
weekly task `buildings.weekly_upkeep` walks every building:

1. A tier above Excellent drops one step once it has been held for `ABOVE_NORMAL_DWELL_DAYS`.
   Immaculate stays while `ultra_upkeep` is on and the owner can pay the premium.
2. The weekly cost is the sum of `weekly_upkeep_cost` over the building's project instances,
   paid all or nothing from the owner's purse. Paid weeks win back one tier per
   `REGAIN_WEEKS_PER_TIER` below Excellent.
3. A missed week adds arrears, capped at `ARREARS_CAP_WEEKS` times the weekly cost. A building
   above Excellent drops straight to Excellent. Past `GRACE_MISSES` it loses a tier every
   `SLIP_WEEKS_PER_TIER` weeks, down to Decayed.

Missed upkeep never touches polish or feature rows. `set_condition_tier` is the path for moving
an existing building's tier, because it also stamps the time and recomputes prestige.

Recovery is in `condition_services.py`, and each refusal is a `ConditionServiceError`, except too little coin,
which raises `ValidationError`:

- `settle_upkeep_arrears` pays what is owed.
- `refurbish_building` buys the building back to Excellent. Arrears must be settled.
- `start_building_preparation` commissions the next tier above Excellent. It needs settled
  arrears, an Excellent building or better, and no other preparation open. The cost is a share
  of the house's base prestige with a floor. It is funded with `project/donate` and helped by
  the "Direct the Household" contribution method. An underfunded one changes nothing.
- `set_ultra_upkeep` toggles the premium.

Only the owner's actions print arrears, missed weeks and ultra upkeep. Other players see the
condition label.

**Mothballing** (`buildings.mothball_sweep`, weekly) acts on a building whose owner's character
is long inactive or dormant: its rooms turn private, their earlier setting is kept in
`MothballedRoomState`, and upkeep stops. The owner's return restores the rooms with no
back-billing. A building with no owner persona is never mothballed.

## Prestige from a home

`recompute_persona_prestige_from_dwellings` counts the persona's primary home only: that room's
polish, plus the building's polish and style bonus when the persona is the building's
`owner_persona`. Each part is multiplied by the containing building's condition tier. A persona
with no primary home gets zero. `apply_project_completion` and `apply_room_polish_delta`
(`polish_services.py`) are the writers of polish.

## Styles

An `ArchitecturalStyle` is either default (anyone may build it) or a throwback style, which
`can_build_style` allows only to a character who knows a codex entry under the style's subject
(ADR-0079). `set_building_style` turns the style's affinities into location modifiers on the
building's area (`src/world/locations/`). The player action is `set_building_style`
(`room/style`). `cost_multiplier` is not charged yet.

## Decorations and furniture

A `RoomDecoration` is an instant comfort fixture (`place_decoration`, `remove_decoration`;
`room/fixture`, `room/removefixture`). Its kind's amenity and affinities become permanent room
modifiers tagged `decor:<pk>`, so removal deletes exactly those. Fixtures stack.

- A catalog kind charges `cost_coppers` to the placer before the row is created. Removal does
  not refund.
- A kind with `crafted_item_template` set is placed from a crafted item instead, at no charge,
  and the item's quality scales the amenity (ADR-0192). The item moves into the room and stops
  being held, so it cannot be given or sold while it decorates. Removing the decoration leaves
  the item lying there for anyone to pick up.
- Trap: `world.items.polish_services.place_item_in_room` is a second, unused "item placed in a
  room" path that feeds polish rather than comfort. Neither path knows about the other.

The room-state payload carries `decorations` and `comfort_level`, so scenes can show them.

## API and web

Every write goes through action dispatch. `/api/buildings/` is read-only:

| Endpoint | Who | Returns |
|---|---|---|
| `manager/<building_id>/` | the owner or a trustee | rooms, exits, budget, floors, tenancies |
| `manager/for-room/<room_id>/` | any signed-in character | building id, permission flags, the room's Visitor's Entries and the resident's own room controls |
| `manager/room/<room_id>/comfort/` | the owner or a trustee | exposure per axis, comfort level, placed and placeable fixtures |
| `room-size-tiers/`, `decoration-templates/`, `building-kinds/` | signed in | catalogs |
| `architectural-styles/` | signed in | only the styles the acting character can build |

The acting character is the one the tab names (`X-Character-ID`).

The web builder is `frontend/src/buildings/`: `BuildingBuilderDialog`, opened by "Manage
Building" in the room panel, with a draggable floor canvas.

## Seeds

`world/buildings/seeds.py` holds create-only helpers for the permit template, building kinds,
size tiers, styles, decoration kinds, the preparation contribution method, a placeholder grant
profile and a placeholder listing. Their magnitudes are placeholders.
