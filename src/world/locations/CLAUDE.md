# Locations - Ambient Value Cascade

Authored substrate for room/area values that cascade through the area
hierarchy. Carries three axis types in one cascade:

- **Stat axis** — ambient stats (crime, order, lighting, …) keyed on a
  `StatKey` TextChoices enum.
- **Resonance axis** — magical resonance magnitudes per room, keyed on a
  FK to `magic.Resonance`. Replaces the former `RoomAuraProfile` /
  `RoomResonance` tag system from Spec C.
- **Damage-type axis (#1744)** — hazard shelter per room, keyed on a FK to
  `conditions.DamageType`. Lets a room/area grant "cover" against a specific
  environmental hazard (e.g. sunlight/radiant). Generic across any hazard the
  `conditions` catalog defines; adding a new one needs zero new discriminator
  code, only new rows. `hazard_is_covered` is the read-side "does this room
  shelter me" gate; wiring specific hazard callers to it is a later slice.

A single read service (`effective_value`) resolves all three axes — stat,
resonance, and damage-type. `hazard_is_covered(room, damage_type, *,
threshold=1)` wraps the damage-type axis as a hard boolean gate ("does the
hazard reach this place at all"), not an arithmetic resistance — that stays
`ConditionResistanceModifier` (per ADR-0073, ADR-0069).

**Position-level shelter (#1756).** `hazard_is_covered_for(character, room,
damage_type)` composes the room cascade with position-level shelter — a
character at a specific `Position` (a tent, table, or alcove) can be sheltered
even when the room as a whole is not. Position shelter is an additive layer
(`PositionShelter` rows in `world.areas.positioning`), not part of the ambient
cascade: it adds on top of the room's resolved value, and a room override does
not cut it. `hazard_is_covered(room, ...)` remains the room-level primitive;
`hazard_is_covered_for` is the character-aware composition.

**Climate → comfort (#1514, #1522).** The stat axis hosts environmental **exposure** axes
(`StatKey.COLD`, `HEAT`, `WET`, `WIND`, `DRY`; listed in `EXPOSURE_STAT_KEYS`). Each is a
non-negative *discomfort* magnitude clamped at a **0-floor** — climate/weather/style push it up,
counter-fixtures push it down, and the floor means a counter (a hearth's negative COLD
modifier) can zero out *its* axis but never go negative or touch another. So a hearth eats
COLD and can never overheat a room.

**Regional climate baseline (#1522).** `felt_exposure` folds a room's effective `Climate`
(`world.weather`, resolved most-specific-wins up the area hierarchy via `Area.climate`) into the
exposure axes: a signed `temperature` → COLD/HEAT, signed `moisture` → WET/DRY, plus a global
per-month seasonal temperature shift. The climate base lands in the **same pre-floor sum** as the
local cascade modifiers (`_exposure_context` resolves it once per room), so a desert's HEAT base
and a cooling fixture's negative HEAT modifier combine *before* the 0-floor (build-to-win). A
`LocationValueOverride` (warded sanctum) still trumps climate. `WIND` is never climate-driven.
`effective_value` itself stays climate-free (authored cascade only) — climate is a comfort-read
concern. See `world/weather/CLAUDE.md`.

**Enclosure** gates the *weather* axes (`WEATHER_EXPOSURE_AXES` = WET, WIND) but never
temperature: `RoomProfile.enclosure` (`evennia_extensions.constants.RoomEnclosure` —
OPEN_AIR/ROOFED/WALLED/SEALED) sets which weather a room shelters from
(`ENCLOSURE_SHELTERED_AXES`: a roof stops rain, walls stop wind). `felt_exposure(room, stat_key=…)`
returns 0 for a sheltered weather axis, else the cascade value; COLD/HEAT always seep (insulation
is fixtures/style, a later slice). `room_discomfort(room)` sums *felt* exposures (≥0).

**Comfort level (1–10).** `comfort_points(room)` = `effective_value(room, AMENITY)` − `room_discomfort`
— a wide pool (amenities push up, discomfort down). `comfort_level(room, *, comfort_offset=0)` maps
it via `COMFORT_LEVEL_FLOORS` to a 1–10 level (5 = "Fine" neutral; bands are PLACEHOLDER, anchored
to ±10k ends); `comfort_offset` is the occupant's per-character contribution (condition penalties/
buffs — wounds, fatigue, chilled, protection magic — supplied by the consumer, e.g. the AP-regen
hook, since the room sets the base and the character's conditions adjust it). `ap_regen_multiplier_pct(level)`
gives the regen % adjustment. `AMENITY` (positive comfort) is how you *add* comfort toward 6–10
(luxury/magic), distinct from mitigation (which only cancels discomfort, floored).

**Per-character comfort readout (#1522 — `character_comfort.py`).** "How uncomfortable am *I*, and
why." `character_comfort_summary(character)` takes each axis's room `felt_exposure`, subtracts the
character's **`comfort_mitigation`** for that axis (floored, per axis — a coat or ward reduces what
*you* feel, never makes you colder or touches another axis), adds an **injury** penalty
(`vitals.health_percentage`), and maps the total to a named band (`COMFORT_BAND_FLOORS`: Comfortable
→ Extremely uncomfortable) with the biting axes as the "why" (`EXPOSURE_REASON_WORDS`).

`comfort_mitigation(character)` is a **general per-PC value any source feeds**: worn clothing summed
off `items.GarmentMitigation` (`EquippedItem` walk; **resonance-imbued garments** are authored
large — a scantily-clad but warded character shrugs off the cold) **plus** the `world.mechanics`
modifier system — spells / conditions / wards write `CharacterModifier`s to the per-axis comfort
targets (`COMFORT_MITIGATION_TARGET_NAMES`, e.g. `cold_mitigation`), read via `get_modifier_total`
(graceful 0 when a target isn't seeded). This is the per-character layer over the room's own
`comfort_summary`; the `comfort` command leads with it. (Imports `items`/`vitals`/`mechanics`
lazily — one-way dependency.) Magnitudes/bands/targets are PLACEHOLDER (seed the targets for
spells/conditions to write to).

**API + React widget (#1522).** `GET /api/locations/comfort/`
(`world.locations.views.ComfortViewSet`, `CharacterComfortSerializer`) → the `CharacterComfort`
schema (`band`, `band_index`, `discomfort`, `reasons`, `injury`, `felt` map). Comfort is
**personal**, so the endpoint only serves the tab's own character (`acting_persona`, #5593;
no character → 404, a character the account doesn't play → 403). The frontend
`ComfortWidget` (`frontend/src/comfort/`) takes the active character id from the `GameTopBar`,
queries it via React Query, and renders a compact band glance (reasons in the tooltip) **only when
something is biting** — it stays silent while the character is comfortable, so a cozy room isn't
cluttered. Mirrors the weather widget's read pattern (`world/weather/CLAUDE.md`).

**Portal-destinations API (#2222).** `GET /api/locations/portal-destinations/`
(`PortalDestinationsViewSet`, `PortalDestinationSerializer`, list-only, paginated) — every
`world.magic` `PortalAnchor` the character could portal-travel to right now. Lives here
(not `world.magic`) as the sibling of `ComfortViewSet` above — same personal, tenure-gated
shape (only serves the tab's own character). Rides
`world.magic.services.portal_travel.portal_destinations()` unmodified; this view adds no
filtering of its own. Discovery only — travel itself dispatches the pre-existing `travel_to`
registry action, unchanged by this endpoint. See `docs/systems/magic.md`'s "Portal travel"
section for the full model/eligibility/action detail.

See `docs/plans/2026-05-09-location-stats-design.md` for the original
cascade design and `docs/plans/2026-05-14-room-cascade-resonance-unification.md`
for the resonance axis addition.

## Models

- **`LocationValueOverride`** — absolute claim at a specific area or room.
  Most-specific override in the cascade chain wins, and any override
  anywhere in the chain causes ALL modifiers in that chain to be ignored.
  **Use rarely** — for warded sanctums, safehouses, magically stabilized
  chambers. The "this is the value, period" claim.
- **`LocationValueModifier`** — additive contribution. Stacks across the
  cascade chain. Carries `change_per_day` for read-time decay/growth.
  **The common authoring path** — including for what feels like
  "the permanent value at this level," which is just a modifier with
  `change_per_day=0`.

Both models inherit from `core.mixins.DiscriminatorMixin` and
`evennia.utils.idmapper.models.SharedMemoryModel`. They use two
discriminators:

- `parent_type` (AREA or ROOM) — selects `area` vs `room_profile` FK.
- `key_type` (STAT, RESONANCE, or DAMAGE_TYPE) — selects `stat_key`
  (CharField from `StatKey`) vs `resonance` (FK to `magic.Resonance`) vs
  `damage_type` (FK to `conditions.DamageType`).

Exactly one of each discriminator pair is populated per row, enforced by
`clean()` which calls `DiscriminatorMixin._validate_discriminator` once
per pair. `_validate_discriminator` treats `None` and `""` as both unset,
so the stat_key CharField (default `""`) works alongside the resonance FK.

## Cascade rule

For any `(room, axis_key)`:

1. Walk the areas from the room outward through `Area.parent`
   (`world.areas.services.containing_areas`): the room's own area, then each parent.
2. **If any level in the chain has authored an Override for the matching axis** → use the
   most-specific Override's value (clamped for stats only). All Modifiers ignored.
3. **Otherwise** → sum every Modifier's `current_value()` across the
   chain for the matching axis. Stats add `STAT_DEFAULTS[stat_key]` and
   clamp to `STAT_CLAMPS[stat_key]`; resonance starts from 0 and is not
   clamped.

The walk starts at the room's own area, so that area is in the set.

**The rows are kept in memory (#5557).** A room profile and each area keep their
own override, modifier, ownership and tenancy rows in a list
(`world/locations/row_lists.py`), and every single-room reader folds those lists.
A second read of the same room asks the database nothing. The four models carry
`PopsParentRowsMixin`, so a row's save or delete drops the list it is in. Never
write one of these rows with a queryset `.update()`: it skips `save()` and leaves
the list stale.

## Authoring discipline

- Default to **Modifier**. Most authored values — even ones that feel
  static, like a noble manor's prestige — should be a Modifier with
  `change_per_day=0`. They're called "modifiers" but they're equally
  valid as authored baselines that happen to never change.
- Reach for **Override** only when you mean "ignore everything upstream
  and downstream — this is the value." If you find yourself authoring
  Overrides routinely, you're probably misusing them.
- Use the `source` field on Modifiers when the originating system needs
  to clean up later: `LocationValueModifier.objects.filter(source="rebellion_1234").delete()`.
- `change_per_day` is signed: negative decays toward zero, positive grows
  away from zero, zero is permanent. `current_value()` clamps to zero
  once a modifier crosses its original sign — eligible for cleanup but
  inert until then.

## Reading

Polymorphic single-axis read:

```python
from world.locations.services import effective_value, hazard_is_covered
from world.locations.constants import StatKey
from world.magic.models import Resonance
from world.conditions.models import DamageType

# Stat axis
crime_here = effective_value(room, stat_key=StatKey.CRIME)

# Resonance axis (e.g. cathedral celestial intensity)
copperi = Resonance.objects.get(name="Copperi")
celestial_here = effective_value(room, resonance=copperi)

# Damage-type axis (#1744) — hazard shelter, e.g. "is this room covered from sunlight"
radiant = DamageType.objects.get(name="Radiant")
sunlit_here = effective_value(room, damage_type=radiant)
covered_from_sun = hazard_is_covered(room, radiant)
```

Exactly one of `stat_key`, `resonance`, or `damage_type` must be provided.

For per-room "is this room tagged with resonance X" gates (e.g. residence
trickle), prefer a direct query on `LocationValueModifier` rows rather
than calling `effective_value` — the cascade walk is overkill if you only
care about what the room itself emits. See `world.magic.services.gain.get_residence_resonances`
for the pattern.

Bulk variant:

```python
from world.locations.services import effective_values_for_rooms

stats = effective_values_for_rooms(rooms, stat_keys=[StatKey.CRIME, StatKey.NOISE])
resonances = effective_values_for_rooms(rooms, resonances=[copperi, predari])
```

## Adding a new stat

1. Add a member to `StatKey` in `constants.py`.
2. Add entries to `STAT_DEFAULTS`, `STAT_CLAMPS`, `SUGGESTED_CHANGE_PER_DAY`.
3. Run `echo "yes" | uv run arx manage makemigrations locations` —
   TextChoices changes emit a Django migration that's a no-op at the DB
   level (the `choices=` kwarg lives in Python, not the column).
4. Run `arx manage migrate locations`.

## Integration notes

- Stats live separately from `world.mechanics` modifier targets (which
  apply to character traits, not locations). Same conceptual pattern,
  parallel implementation.
- The cascade reads use `select_related("area")` so a single override
  resolution stays at 2 queries (closure + override fetch). Modifier path
  is also 2 queries (closure + modifier fetch); modifier `current_value()`
  is in-memory math.
- Trust the SharedMemoryModel identity map. Do NOT build resolve_/batch_
  helpers around stats — repeated reads within a request reuse cached
  instances. See the project's auto-memory note on identity-map discipline.

## Authoring caveats

- Always create rows via `objects.create()` (or the manager). The
  DiscriminatorMixin's `clean()` runs only via `full_clean()` and the
  `save()` override. `bulk_create` and raw SQL inserts skip validation
  and could leave `parent_type` inconsistent with the FKs.
- `applied_at` defaults to `timezone.now` at instance construction, not
  at save time. If you build a row and persist later, the decay anchor
  reflects construction. To "refresh" a modifier (reset its decay clock),
  set `applied_at = timezone.now()` and `save()`.

## Ownership and Tenancy (added 2026-05-10)

Two additional models capture *who holds the deed* and *who has been granted
use* of a location. Designed in `docs/plans/2026-05-10-location-ownership-tenancy-design.md`.

### Models

- **`LocationOwnership`** — deed/title holder. Cascades through the area
  hierarchy: most-specific active row wins. Liege/vassal nesting is
  multiple rows at different tiers, naturally resolved by the cascade.
- **`LocationTenancy`** — granted, time-bound, revocable use right. Does
  NOT follow most-specific-wins. The reader collects ALL applicable rows
  (room-level + ancestor-area-level). Multiple concurrent tenancies
  are valid (married couples, roommates, communal bunkrooms).

Both models use the existing `LocationParentType` for the parent
discriminator (Area XOR Room) and a new `HolderType` for the holder
discriminator (Persona XOR Organization). Each model's `clean()` calls
`DiscriminatorMixin._validate_discriminator()` once per discriminator
and merges errors so all field errors surface together.

### Reading

```python
from world.locations.services import effective_owner, current_tenants

ownership = effective_owner(room)  # LocationOwnership | None
if ownership is not None:
    holder = ownership.get_active_target()  # Persona or Organization

for tenancy in current_tenants(room):
    tenant = tenancy.get_active_target()
```

Both services share the `_room_profile_and_chain(room)` helper, which returns
the profile and the areas the room sits in, and both read the lists those keep.
`effective_owner` uses most-specific-wins selection; `current_tenants`
returns a `list` of the rows whose `ends_at` is unset or still ahead of the
clock, checked on every call.

### Authoring discipline

- Use `ended_at` to retire an Ownership row (transfer, abandonment); do not
  delete. The audit trail is the history.
- **Until a `transfer_ownership` helper exists**, wrap ownership transfers
  in `transaction.atomic`: set `ended_at = now()` on the old row, save it,
  then create the new row. The partial-unique constraint requires the
  old row's commit to land first, and an atomic block prevents a
  concurrent reader from seeing "no active owner."
- For Tenancy, set `ends_at` (planned end OR moment of eviction) to
  retire a row. Keep the row.
- The partial-unique constraint enforces only ONE active Ownership per
  location. Multiple active Tenancies are allowed and expected.
- Most authoring goes through the lifecycle helpers (see below). Direct
  `objects.create()` is fine for test fixtures, but production code uses
  the helpers so the partial-unique + transactional protocol stays in
  one place.

## Relationship lookups (added 2026-05-11)

Four helpers answer "does this persona have owner / tenant standing at
this room?" — the canonical first consumer of the Ownership and Tenancy
substrate. Specific permission checks (`can_decorate`, `can_evict`,
`can_install`, etc.) live in their consuming systems where the rules
naturally belong.

```python
from world.locations.constants import LocationRole
from world.locations.services import (
    has_standing,
    is_owner,
    ownership_for,
    role_at,
    tenancies_for,
)

# Returns the LocationOwnership row, or None
row = ownership_for(persona, room)

# Same but boolean. The DEED only -- still the right call for deed operations.
if is_owner(persona, room):
    ...

# QuerySet of currently-active grants that give this persona standing, any rung
for tenancy in tenancies_for(persona, room):
    ...

# THE GATE (#3902). Name the rung you mean.
if has_standing(persona, room, at_least=LocationRole.TENANT):
    ...

# The highest rank held, or None. OWNER_RANK sits above every LocationRole.
rank = role_at(persona, room)
```

**`is_tenant` is gone (#3902).** It used to mean "holds any tenancy row", and the
moment grants gained a rung that became "holds something, we are not saying what" --
so every call site that read `is_owner(p, r) or is_tenant(p, r)` silently started
meaning "guest included". It was removed rather than redefined, and the eleven sites
that used it now each name a rung. If you want the old any-grant predicate, it is
`bool(tenancies_for(persona, room))`.

### The access ladder (#3902)

A grant carries a **rung** (`LocationTenancy.kind`, a `LocationRole`), and the rungs
are cumulative -- each includes everything below it. Apostate's ruling:

| Rung | What it clears |
| --- | --- |
| **Guest** | Visitation only: locked exits, guards, ward/alarms, reaching a portal anchor. |
| **Tenant** | Also: the servants, room features, installing an anchor, setting a primary home, tagging resonance, editing the room, locking doors, and handing out GUEST keys. |
| **Trustee** | Also: structural building work (`world.buildings` renovation/upgrade/extension/decoration/activation) and granting TENANT. |
| **Owner** | Everything, plus the deed itself and appointing or revoking a trustee. Not a `LocationRole` member -- it is a `LocationOwnership` row. |

**Two axes, not one.** The ladder is AUTHORITY. `is_primary_home` is RESIDENCE, and
they are independent: a trustee may hold real authority over a keep they have never
slept in. Stables capacity, the sheet's Tenanted Rooms card and prestige want
residence, not a rung. (Today `stables_capacity_bonus_for_sheet` uses TENANT-or-above
as the best available proxy and says so in its docstring -- there is no
multi-residence fact in the model, and inventing one is its own design question.)

**Granting is authorized here, not deferred to callers.** `grant_tenancy` requires
`kind`, takes `granted_by`, and enforces the ladder when a persona is granting:
GUEST needs Tenant-or-above, TENANT needs Trustee-or-above, and TRUSTEE is the
owner's alone (trust the owner placed in one person does not pass on to that
person's friends). `granted_by=None` is the system path (character generation,
admin, seeds) and is explicit rather than implied. `can_grant(persona, room, kind)`
is the comparison. **Revocation follows the chain of grants, not rank:**
`end_room_tenancy` lets the holder depart, lets the owner end anything, and
otherwise requires that the caller is the row's `granted_by` AND still clears
`can_grant` for that rung. A tenant cannot pull a key the owner gave; a trustee
cannot evict a tenant the owner installed; a system grant (`granted_by` NULL) ends
only by the owner or the holder. This is what `granted_by` is for.

**The model default is GUEST**, the lowest rung -- a writer who forgets the kwarg
fails closed. Existing rows were filled with TENANT by migration 0147
(`preserve_default=False`), because that is what every row written before the field
existed meant.

### Standing rules

A persona has **owner standing** when:

- The cascade-resolved owner is this persona directly, OR
- The cascade-resolved owner is an Organization this persona is a current
  member of (any rank)

A persona has **tenant standing** when:

- An active LocationTenancy for the room or an ancestor area has
  `tenant_persona = this persona`, OR
- An active tenancy targets an Organization this persona is a current
  member of (any rank)

The helpers do NOT consider rank — downstream systems gate on
`OrganizationMembership.rank` themselves.

The helpers are **strictly per-persona**. This covers two distinct
cases with different rationales:

- **alt_personas** (same `CharacterSheet`, different Persona): OOC the
  character owns the room, but the secondary persona is *secret* by
  design — house guards / servants treat it as an intruder until the
  persona link is discovered. Substrate reflects the IC default; a
  discovery-aware downstream check can compose on top.
- **alt_characters** (same Account, different `CharacterSheet`):
  different characters, no shared standing under any circumstance. The
  Account link is OOC bookkeeping only.

Don't confuse this with the no-alt-outing hard rule — that's about
*display* (never expose Account-level character links). Access checks
are a separate concern.

### Query budgets

- The first read of a room loads one list per place: the room's, then each
  area's. An organization check also loads the persona's memberships once
  (`Persona.cached_organization_memberships`).
- Every later read of the same room is **0 queries**, until a write drops a list.

Both are locked via `assertNumQueries` tests, and the journeys in
`integration_tests/test_repeat_reads_location_journeys.py` show a write
reaching the next read.

## Lifecycle write helpers (added 2026-05-11)

Three helpers in `world.locations.services` wrap the partial-unique +
transactional protocol so callers don't have to reimplement it:

```python
from world.locations.services import (
    transfer_ownership,
    grant_tenancy,
    end_tenancy,
)

# Atomic transfer or claim — ends current owner (if any), creates new row
transfer_ownership(area=ward, to_organization=house_stark, notes="conquest")

# Single-insert new tenancy — no conflict check
grant_tenancy(room_profile=apartment, tenant_persona=traveler, ends_at=next_week)

# Single-update setting ends_at — covers eviction and voluntary departure
end_tenancy(tenancy)
```

`transfer_ownership` wraps the end-existing + create-new sequence in
`transaction.atomic` so concurrent readers never see a "no active owner"
window. It also calls `select_for_update` on the existing-row lookup so
concurrent transfers on the same parent serialize cleanly (T2 waits for
T1's commit). Concurrent *claims* of a never-owned location still race
at the INSERT and rely on the partial-unique constraint to surface
`IntegrityError` to the loser — rare contention in practice.

**Permission gating is the caller's concern.** These helpers do not
call `is_owner` or check authority. Consumers must gate access first
(via `is_owner`, `OrganizationMembership.rank`, etc.) before invoking
them.

## Bulk read helpers (added 2026-05-12)

Three bulk variants of the singular cascade readers, for surfaces that
need to resolve many rooms at once (where-command coloring, dashboards,
list views).

```python
from world.locations.services import (
    effective_stats_for_rooms,
    effective_owners_for_rooms,
    tenancies_for_rooms,
)

# {room.pk: {stat_key: int}}
stat_map = effective_stats_for_rooms(rooms, [StatKey.CRIME, StatKey.LIGHTING])

# {room.pk: LocationOwnership | None}
owner_map = effective_owners_for_rooms(rooms)

# {room.pk: list[LocationTenancy]}  (list, not QuerySet — see below)
tenant_map = tenancies_for_rooms(rooms)
```

All three share a private `_bulk_room_profiles_and_ancestors(rooms)`
helper that batches `RoomProfile` resolution and walks each room's areas
in memory. Per-room resolution happens in Python.

### Query budgets

- `effective_stats_for_rooms`: **3 queries** (profiles + overrides + modifiers)
- `effective_owners_for_rooms`: **2 queries** (profiles + active ownership rows)
- `tenancies_for_rooms`: **2 queries** (profiles + active tenancy rows)

All budgets are independent of room count (one bulk SQL query per kind
of row) and locked via `assertNumQueries` tests.

### Why `tenancies_for_rooms` returns a list, not a QuerySet

Grouping in Python after the bulk fetch precludes lazy evaluation —
the rows are already materialized once. Returning a list per room is
honest about that. The singular `current_tenants` returns a list too: it
reads the rows the room and its areas keep in memory.

### Rooms without a RoomProfile

Fall through cleanly:

- `effective_stats_for_rooms` → `{stat_key: STAT_DEFAULTS[stat_key]_clamped}` for each requested stat
- `effective_owners_for_rooms` → `None`
- `tenancies_for_rooms` → `[]`

## Cleanup sweep (added 2026-05-12)

`LocationValueModifier` rows whose `current_value()` has decayed to
zero accumulate forever without a sweep. The service that prunes them:

```python
from world.locations.services import cleanup_decayed_modifiers

# Returns the count of rows deleted
deleted = cleanup_decayed_modifiers()

# Caller may supply `now` to make the sweep deterministic
deleted = cleanup_decayed_modifiers(now=some_datetime)
```

Iterates rows with non-zero `change_per_day`, computes `current_value()`
in Python (matching read-side semantics), deletes those that have
crossed zero. Static (zero-rate) modifiers are never touched.

### Management command

```bash
arx manage cleanup_decayed_modifiers
```

Prints the count of deleted rows.

### Cron / scheduling

Not wired in v1. Run manually, via `just`, or hook up a scheduled job
later. The function is idempotent.

## Audit history helpers (added 2026-05-12)

Two read-only services that return the full history of a location's
ownership / tenancy rows (active + ended), ordered ascending by
`acquired_at` / `started_at`. Useful for forensics, GM tooling, and
audit log displays.

```python
from world.locations.services import ownership_history_for, tenancy_history_for

# QuerySet[LocationOwnership], oldest first, includes ended rows
for row in ownership_history_for(area=manor):
    ...

# QuerySet[LocationTenancy], same shape
for row in tenancy_history_for(room_profile=apartment):
    ...
```

### No closure walk

History is **per-target-row**, not per-cascade. If you want the
ownership history of the manor and the ward it sits in, call this on
each level yourself. The substrate doesn't conflate those audit
stories.

### Validation

Same `_validate_location_kwargs` shape as the lifecycle helpers —
exactly one of `area` or `room_profile`. Raises `ValueError` on
violation.

## Owner-or-tenant room editing (#1470, widened #2452)

`set_room_display_data(*, room, persona=None, name=None, description=None, is_public=None,
bypass_ownership=False)` is the owner-or-tenant-gated MVP seam for a player editing
a room they own or hold tenancy in (widened #2452) — the first player-facing write
over `RoomProfile` / `ObjectDisplayData`.
`bypass_ownership=True` (staff world-builder, #2449) skips only the ownership raise;
the #1287 scene-privacy re-check always runs, and `persona` may be `None` only in
bypass mode. It:

- re-checks `has_standing(persona, room, at_least=LocationRole.TENANT)` as a hard
  boundary (raises `RoomEditError`, which carries a player-facing
  `user_message` — never surface `str(exc)`);
- refuses to flip `is_public`→True while a non-public scene is live in the room
  (`_has_active_non_public_scene`, the inverse of the #1287 scene-privacy invariant);
- writes name → `ObjectDisplayData.longname`, description → `permanent_description`,
  listing → `RoomProfile.is_public`; idempotent, only supplied fields change.

Callers: `actions.definitions.locations.RoomEditAction` (key `edit_room`), gated by
`actions.prerequisites.IsRoomTenantPrerequisite` (owner-or-tenant, widened #2452).
Faces: the telnet `room` family
(`CmdRoom`, aliases `build`/`manageroom` — `room/name|desc|public` plus the #670
builder verbs), the web action-dispatch endpoint, and the React `RoomEditorPanel`.

## Player tenancy seam + primary home (#670)

- `assign_room_tenant(*, persona, room, tenant_persona, kind=LocationRole.TENANT, ends_at=None, notes="")` —
  rung-gated wrapper over `grant_tenancy` (raises `TenancyGrantNotPermitted`, a `RoomEditError`
  subclass). A TENANT may hand out a GUEST key; a TRUSTEE may hand out a tenancy; only
  the owner appoints a TRUSTEE. Reached by `AssignRoomTenantAction` (kwarg `kind`),
  the telnet `room/tenant`, `room/key` and `room/trustee` switches, and the building
  manager's tenant section, which offers all three rungs.
- `end_room_tenancy(*, persona, tenancy)` — the holder may always end their own
  grant (departure); the owner may end anything; otherwise only the persona recorded
  in `granted_by` may take it back, and only while they still clear `can_grant` for it.
- `set_primary_home(*, persona, room, notes="")` — flags the caller's own active
  TENANT-or-above room tenancy (a guest key is not one) as `is_primary_home` (one active per persona; partial unique
  constraint). Also syncs the character-level residence (`set_residence`, #1514
  Evennia `home`) and recomputes `prestige_from_dwellings` (home-anchored rule,
  see `world.buildings.polish_services`). **Widened #2036:** also writes
  `CharacterSheet.current_residence` (via `world.magic.services.gain.set_residence` — the
  daily resonance-trickle gate, see `world/magic/CLAUDE.md`) on every deliberate
  declaration, and accepts org-derived owner/tenant standing, not only a direct persona
  tenancy — when the persona has no such direct `LocationTenancy` row on the room but has
  TENANT-or-above standing (composed via org membership by `has_standing`), a
  personal tenancy is minted first via `grant_tenancy` (`notes` forwarded to it, e.g.
  authoring "may be charged rent") — the only way "one residence per character" stays
  meaningful when access comes from a shared family/org/Academy grant. `end_tenancy`
  clears `current_residence` when nothing else gives any persona of the character
  TENANT-or-above standing in that room.
- `LocationTenancy` is the **one** tenancy model — #670 removed the old
  `RoomProfile.tenant_persona` pointer.
