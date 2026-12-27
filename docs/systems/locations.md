# Locations (ambient value cascade, ownership and tenancy)

Room and area values that cascade down the `Area` hierarchy (ambient stats, resonance,
shelter against a damage type), plus who holds the deed to a place and who may use it.

**Source:** `src/world/locations/`. The models, cascade rule, access ladder and service
helpers are described in [the folder guide](../../src/world/locations/CLAUDE.md). The
damage-type axis is ADR-0069.

Enclosure keeps the weather out of WET (a roof) and of WET, WIND and LIGHTING (walls). It
cancels only the `weather:` rows and, for WET and WIND, the climate base. A room's own rows
still count indoors, and COLD and HEAT are always felt in full (#5018, `felt_exposure`).

## Home and residence

- A room becomes a character's default residence when they acquire it or rent it as a tenant
  and have none. A guest key does not, and a trustee chooses the room if it is their home
  (#5677, `maybe_default_residence`).
- `end_tenancy` recounts the tenant's `prestige_from_dwellings`, as `hand_over_building` does
  for seller and buyer (#5829).

## Room aura

`tag_room_resonance` / `untag_room_resonance` (`world.magic.services.gain`) add and remove the
room's resonance modifier row, which the daily residence trickle reads. Players reach them
with `room/aura <resonance>` / `room/aura clear <resonance>` or the web `RoomAuraPicker`; both
need owner or tenant standing (`IsRoomTenantPrerequisite`).

## Who reads the cascade

- Magic: Sanctum income reads the resonance axis.
- Conditions: the shelter axis is keyed on `DamageType`.
- Weather: climate and weather feed the exposure axes ([weather.md](weather.md)).
- Items and mechanics: `GarmentMitigation` rows and `CharacterModifier` comfort targets reduce
  a character's own discomfort.
- Buildings: decorations write the AMENITY axis, and `comfort_level` is shown on the room state
  ([buildings.md](buildings.md)).
