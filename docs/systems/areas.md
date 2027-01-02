# Areas System

Spatial hierarchy for organizing rooms into buildings, neighborhoods, wards, baronies,
counties, duchies, kingdoms, empires, continents, worlds, and planes. The ladder is sizes only
(#4085): a barony is the actual holding a title or a Lord Mayor stands on, whatever its shape
(a city, a fortress, a temple), and there is no "region" rung; the boundary word travels across
is not a size (see `docs/systems/secrets.md`, gossip reach).

**Source:** `src/world/areas/`

---

## Enums (constants.py)

```python
from world.areas.constants import AreaLevel
# BUILDING(10), NEIGHBORHOOD(20), WARD(30), BARONY(40), COUNTY(53), DUCHY(56),
# KINGDOM(60), EMPIRE(65), CONTINENT(70), WORLD(80), PLANE(90)
# (CITY was 40 and BARONY 46 until #4085 merged them at 40; REGION (50) was retired.)
```

`GridOrigin` (AUTHORED / STORY / PLAYER, #2436/#2448) says who authored a grid element. Only
AUTHORED areas and rooms that carry their identity key (`Area.slug`, `RoomProfile.fixture_key`)
export through `core_management.grid_export.export_grid_bundles()`; GM-built and player-built
rows never do. The default is PLAYER, so nothing exports by accident, and promotion to AUTHORED
is a deliberate staff act. See [content-authoring.md](content-authoring.md).

### Feudal rungs (#3983)

`COUNTY`/`DUCHY`/`EMPIRE` were added between `BARONY` and `CONTINENT` so a duchy can
contain a county, a county a barony, on the same `Area.parent` map/tree the rest of the Atlas
ladder already walks — no parallel hierarchy (`BARONY` absorbed the old `CITY` at value 40 in
#4085, so a city is a barony, ADR-0310). `KINGDOM` (pre-existing) sits between `COUNTY` and
`EMPIRE`. The Almanach de Catenys's `TitleTier` (`world.societies.houses.constants`:
empire/kingdom/duchy/march/county/barony, #3091's six-step noun ladder) maps onto these levels via
`TIER_TO_AREA_LEVEL` — `MARCH` is a county-tier holding and shares `AreaLevel.COUNTY` rather than
getting a rung of its own:

```python
TIER_TO_AREA_LEVEL: dict[str, int] = {
    TitleTier.EMPIRE: AreaLevel.EMPIRE,
    TitleTier.KINGDOM: AreaLevel.KINGDOM,
    TitleTier.DUCHY: AreaLevel.DUCHY,
    TitleTier.MARCH: AreaLevel.COUNTY,
    TitleTier.COUNTY: AreaLevel.COUNTY,
    TitleTier.BARONY: AreaLevel.BARONY,
}
```

`world.societies.houses.almanach.plant_rung` is what actually mints a rung: it plants one `Area`
per tier down to the barony seat (`_CHAIN_BELOW`), a `Domain` per chain `Area` (1:1 with `Area`),
and a `Title` per chain tier, all sharing one seat `Domain` — so every title, however high, always
has a concrete barony-level seat underneath it and the liege walk never runs out of ancestors to
climb. See `docs/systems/houses.md`'s Almanach de Catenys section for the full ladder rules
(liege-by-containment, re-homing, demesne/vassal counts) and ADR-0309.

### Capital (`Area.is_capital`, #3983 Plan B)

A realm's one designated capital `Area` (`areas_one_capital_per_realm`, a
`UniqueConstraint(fields=["realm"], condition=Q(is_capital=True))` — a realm may have
zero, never more than one). Read by `almanach_reads.charter_for_realm`'s `capital_name`
and gated on by the definer claim's estate pitch (`creator._validate_kin_and_lands`
refuses `estate_name` with "That realm has no capital yet" when absent);
`almanach.plan_estate` plants a definer's or staff member's estate `Area` under it (or
under a named district within it — a WARD-level `Area`, `HouseClaim.estate_district`).
Distinct from a title's own **Seat** (`docs/systems/houses.md` — a landed title's own
barony-level demesne; see `world.societies.AGENT_GLOSSARY.md`'s Capital entry, the
canonical definition, for the full distinction).

---

## Models

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Area` (SharedMemoryModel) | A spatial hierarchy node at a specific level | `name`, `level` (AreaLevel), `parent` (self-FK), `realm` (FK to `realms.Realm`), `description`, `grid_x`/`grid_y` (nullable, parent-local rendering coordinates, #2223), `is_capital` (bool, one per realm, #3983 Plan B — see "Capital" below), `slug` (unique, the natural key) and `origin` (`GridOrigin`), `art`, `climate`, `season` (held all year; blank follows the calendar, see [weather.md](weather.md), #6056), `phase` (held at one time of day; blank follows the clock, #6267), `dominant_society` |
| `AreaClosure` | Read-only materialized view for transitive closure | `ancestor` (FK), `descendant` (FK), `depth` |
| `AreaElevationRequirement` | Authored config: what a declarer must hold/pay to elevate an area to `to_level` (#696 gap 3) | `to_level` (unique AreaLevel), `min_held_buildings`, `min_order_stat`, `cost_coppers` (all PLACEHOLDER) |

---

## Key Methods

### Area Model

```python
from world.areas.models import Area

# Validation on save: child level must be < parent level, no circular chains
area = Area(name="Market District", level=AreaLevel.NEIGHBORHOOD, parent=city_area)
area.save()  # Runs full_clean() and refreshes AreaClosure materialized view

area.delete()  # Also refreshes AreaClosure
```

### Service Functions

```python
from world.areas.services import (
    get_ancestry,            # Full ancestor chain from root down to area
    get_ancestor_at_level,   # Find ancestor at specific AreaLevel
    get_effective_realm,     # Walk up hierarchy to find nearest realm
    get_descendant_areas,    # All areas in the subtree below
    get_rooms_in_area,       # All RoomProfiles in area and descendants
    reparent_area,           # Move area under a new parent (auto-refreshes closure)
    get_room_profile,        # Get or create RoomProfile for a room ObjectDB
    area_grid_path,          # Root->area chain of parent-local (grid_x, grid_y) pairs
)
```

### Coordinates (`grid_x`/`grid_y`, #2223)

`Area.grid_x`/`grid_y` are nullable integers giving an area's position within its
**own parent's** local grid — rendering/hint data only, mirroring `RoomProfile.grid_x`/
`grid_y`'s convention one level up the hierarchy. They are never consulted for routing
(see `find_route()` below and ADR-0120): connectivity is exits, full stop.

```python
from world.areas.services import area_grid_path

# Root -> area chain of parent-local (grid_x, grid_y) pairs, one entry per
# ancestor (via get_ancestry); unset coordinates come back as (None, None).
path = area_grid_path(market_area)
# Composing this into a single global position is a future renderer's job,
# not this helper's — each entry is only meaningful among its own siblings.
```

### Ancestry Queries

```python
from world.areas.services import (
    containing_areas,
    get_ancestry,
    get_ancestor_at_level,
    get_effective_realm,
)
from world.areas.constants import AreaLevel

# Get full ancestry, root first. It walks parent links, which each area keeps once
# read, so a second call for the same area asks the database nothing (#5557).
ancestry = get_ancestry(market_area)
# Returns: [Plane, World, Continent, Kingdom, County, Barony, Ward, Market District]

# Find the barony (the city) this area belongs to
city = get_ancestor_at_level(market_area, AreaLevel.BARONY)

# The same chain the other way round: self first, then each parent
chain = containing_areas(market_area)

# Walk up to find the nearest realm assignment
realm = get_effective_realm(market_area)
```

### Room Queries

```python
from world.areas.services import get_rooms_in_area

# Get all rooms in an area and everything beneath it
rooms = get_rooms_in_area(city_area)
# Returns list of RoomProfile instances with objectdb and area select_related
```

---

### Direction aliases on exits

An exit named for a direction in `constants.DIRECTIONS` ("north", "Northwest", "up") always
gets that direction's short alias ("n", "nw", "u"), whatever surface named it. The shared
`grid_services._create_exit` adds it, so the Atlas's free-typed link names, the dig paths
and the story builder all agree. Aliases a caller passes are kept alongside it.

### One-way exits and unfiled rooms (#3860, ADR-0301)

Every exit-minting surface makes a symmetric pair through `grid_services.create_exit_pair`,
except the two staff tools that may leave the return out on purpose:
`StaffLinkRoomsAction` with `one_way=True` (through the public `grid_services.create_exit`,
one direction, no `name_ba` needed; the message reads `Linked A -> B (one way).`) and the
Atlas's exit dialog (`atlas/AddDialog.tsx` exit mode, and the canvas's `LinkRoomsDialog`),
where "Both ways" is pressed by default and "One way" hides the return name and says
nothing leads back. The owner's building `link_rooms` and a GM's `story_link_rooms` stay
two-way. Exit rows in the area manager (`WorldBuilderExitSerializer`) and the room detail
(`WorldBuilderExitDetailSerializer`) carry `one_way`, from `grid_services.one_way_exit_ids`
(one query per payload); the room document's exit chip tags it, and
`StaffUnlinkRoomsAction` already removes an exit with no sibling.

Rooms with no `Area` (Limbo, and anything minted outside the builder) sit on no grid.
`GET /api/world-builder/areas/unfiled-rooms/` lists them (`WorldBuilderRoomHitSerializer`
rows; staff only in effect, since a warrant covers areas and an area-less room lies under
none, so a grant holder gets `[]`), and the Atlas's index rail shows them under "Unfiled
rooms" (`atlas/IndexRail.tsx`), each opening the room's document. The room search already
found them by name; the rail is how a staffer reaches one without knowing to search.

## World map (`worldmap/`, #4242, ADR-0328)

The continent at pip resolution. A **pip** is a 10-mile square; ten a side make the
100-mile **cell** the Atlas views the map through. Everything stored is pips; the cell is
only a lens. A **barony is one pip**; a county is roughly a hundred and may spill over a
cell edge; boundaries and coastlines are never cell-shaped.

| Model | Role | Key fields |
|---|---|---|
| `RegionMap` | A region on the one world grid | `name`, `area` (nullable FK to the CONTINENT-level Area it is the geography of), `anchor_x`/`anchor_y` (world cells), `width_cells`, `height_cells` (from the first upload's aspect), `created_by`/`created_at`; `pip_x0`/`pip_y0` properties give the first pip |
| `RegionMapUpload` | One uploaded generator file, kept whole | `region`, `file_name`, `file_bytes` (gzip `BinaryField`), `byte_size`, `generator_version`, `source_width_px`/`source_height_px`, `uploaded_by`/`uploaded_at`, `rasterized_at`. Append-only: every file is kept |
| `TerrainPip` | One pip of ground | `region` (PROTECT), `x`/`y` (world pips, unique together), `terrain` (`Terrain`), `height` (the generator's 0-100), `has_river`, `source` (`PipSource`: generator or staff) |
| `AreaFootprintPip` | One pip of ground and the lowest area holding it | `area` (CASCADE), `x`/`y` (unique together: one holder per pip); every ancestor's footprint is derived by walking `Area.parent` from the holders, so containment holds by construction |

**Enums** (`worldmap/constants.py`): `Terrain` (water, lake, plain, forest, hill,
mountain, marsh, desert, tundra, glacier; the coast is derived from neighbours, never
stored) and `PipSource` (generator, staff). `PIPS_PER_CELL = 10`, `MILES_PER_PIP = 10`.
`Terrain` is geography; `battles.TerrainType` is a battlefield's tactical shape and the
two share nothing. `LandShape` on a domain is flavour prose, not this.

**The rasterizer** (`worldmap/azgaar.py`): `parse_map(text)` reads a Fantasy Map
Generator `.map` file by content (the params line, then the grid block beginning
`{"spacing":` and the five grid arrays after it, then the feature list; rivers from the
SVG's river layer); `rasterize(gmap, width_cells, height_cells)` returns one `RasterPip`
per pip, scaling the file to the region's width and finding each pip's grid cell the
generator's own way. Terrain: sea below height 20 (lake when the feature is a lake),
mountain from 71, hill from 50, otherwise the generator's biome matrix over temperature
and moisture (its own rule: four plus the mean precipitation of the cell and its land
neighbours, plus two on a river). Only the grid arrays are read; the generator's states,
provinces and burgs are ignored by ruling.

**Rivers** (#5189, ADR-5189). Every river path in the file wets the ground it crosses, but
only the **major rivers** become river pips: the `MAJOR_RIVER_COUNT` (20) longest main stems,
read from the file's river records (`GeneratorRiver`: id, length, parent; a main stem has no
parent). `river_chain` turns a river's outline into its course, the line midway between the
banks, as pips one wide from source to mouth. A file with no river records draws no river.
The file only seeds rivers: a region's first upload takes them from the file, and every later
upload carries each pip's river over by coordinate, so rivers staff drew or erased stay.
`reset_rivers` is the deliberate way back to the file. Rivers do not use `PipSource`: drawing
one does not make the ground staff-painted.

**Services** (`worldmap/services.py`), each refusing with `WorldMapServiceError.user_message`:

```python
create_region_map(*, name, anchor_x, anchor_y, width_cells, area=None, new_continent=False, actor=None)  # refuses overlap; new_continent links the CONTINENT rung by the region's name, creating an authored one when there is none
import_region_map_file(*, region, file_name, data, actor=None)  # parse, keep, rasterize
rasterize_upload(upload)  # re-run the rasterize step from a kept file
paint_terrain(*, region, pips, terrain)  # staff pips, survive every upload; painting water ends a river there
paint_river(*, region, pips, river) -> int  # draw (or erase) a river through land pips; water pips in the stroke are passed over; terrain and source untouched (#5189)
reset_rivers(*, region) -> int  # every river replaced by the latest file's major rivers plus the river within CAPITAL_RIVER_REACH (3) pips of each inland capital of a kingdom or above, down to its mouth; a mouth a few pips short of water is carried on to it (#5189)
set_footprint(*, area, add=(), remove=()) -> FootprintChange  # takes what it may and skips the rest: carving inside an ancestor moves its row down, shrinking hands it back up; another domain's pip and a descendant's pip are skipped and counted by holder name; water is taken like land; `changed` names every pip moved as (x, y, holder before, holder after)
clear_footprint(*, area) -> FootprintChange  # every row the area itself holds, on every region map, to its ladder parent or open ground; descendants' rows stay (#4905)
restore_pips(*, pips) -> int  # give each (x, y, area_id | None) its named holder: the staff undo and redo write one column of a `changed` list back (#4905)
footprint_of(area)  # every pip inside an area: its own rows and its descendants'
holder_at(x, y)  # the area whose row holds the pip, or None (open ground)
region_read(region)  # the pips payload: terrain rows + footprints with holder, title, seat
```

A re-rasterize deletes the region's generator pips and writes the new raster, skipping
any square a staff pip holds (ruling 5 on #4242); the new pips keep the rivers the old ones
had (#5189). A footprint below BARONY is refused. A pip has one row naming its lowest holder: a barony
carved inside a county takes the county's row, and the county's footprint still contains the pip
because ancestors are derived from the holders; a barony claiming open ground grows every
ancestor with it. A carve is a drag, and a drag takes what it may (#4317): a pip another domain
holds, or one a descendant stands on when shrinking, is skipped rather than refusing the whole
sweep, and the `FootprintChange` names the holders skipped so the action's message can say so.
Water is a pip like any other: a realm's footprint includes its territorial waters (ApostateCD,
2026-10-12, reversing the spec's land-only rule on #4242). The page's fills honour that by
staying out of it: Fill and Loop take land only, and water joins a footprint by Brush, on
purpose (ApostateCD, 2026-11-01, #4905). **Undo restores, it does not invert** (ADR-4905): a
carve and a clear report each pip's holder before and after, and `restore_pips` writes one
column back, because `_release` hands a pip to the ladder parent rather than to whoever held
it, so an inverse carve of a county cut from kingdom-held land would leave the pip with the
duchy.

**Actions** (`actions/definitions/atlas_map.py`, `category="almanach"`, staff only):
`atlas_create_region_map`, `atlas_carve_footprint` (`area_id` or `title_id`, `add`/`remove`
as `[x, y]` lists; its result `data.changed` is `[[x, y, before, after], ...]`),
`atlas_clear_footprint` (`area_id` or `title_id`; same `changed` shape, #4905),
`atlas_restore_footprint` (`pips` as `[[x, y, area_id | null], ...]`, #4905),
`atlas_paint_terrain` (`region_id`, `pips`, `terrain`), `atlas_paint_river` (`region_id`,
`pips`, `river`: false erases, #5189), `atlas_reset_rivers` (`region_id`, #5189). Create Domain from the
map is `almanach_plant_rung` then `atlas_carve_footprint`; nothing here mints a rung.

**API** (`worldmap/views.py`, on the world-builder router, `IsAdminUser`):
`GET /api/world-builder/region-maps/`, `GET .../<id>/`, `GET .../<id>/pips/` (the
`region_read` payload: `pips` rows are `[x, y, terrain, river]`, `footprints` carry
`holder_org_id`, `title_id` for the Almanach link, `seat` (the pip of the footprint's capital,
the barony its title is seated in; the first barony found inside it when no title stands there
or the capital holds no pip yet, #5157), and `charters`, the ids of the titles
whose charters hold this footprint's title; `landless_titles` lists the realm rungs with no land
on the map, titular and potential crowns, each with `station` and `fief_ids`, #4983; the
read is a fixed handful of queries however many areas hold land, holders coming from one
Domain query and the titles already loaded, `_holders_by_area`, #5214),
`POST .../<id>/upload/`
(multipart `file`; the one write that is not an action), `GET .../<id>/file/` (the latest
upload, decompressed, under its original name).

**Frontend:** the Atlas's region-map view (`frontend/src/world-builder/atlas/RegionMapPage.tsx`,
view kind `regionmap`, reached from the index rail's Maps section; the header's maximize
button opens the same page in its own tab at `/staff/world-builder/map/:regionId`,
`RegionMapTabPage.tsx`, with `?focus=<area id>` carrying the selection and `Layout` dropping the
site chrome, #4993): pips on one canvas
in flat colour, a river as one unbroken 2px line joining the centres of neighbouring river
pips (`riverSegments` in `regionMapCanvas.ts`, pure: right and down neighbours join, a diagonal
joins only when no river pip lies between, a lone pip is a dash, #5189), cell lines every ten
pips, footprints as holder-coloured fills, the seat
as a dot; modes select, carve and paint; writes dispatch through `runAction`. Paint mode's
dropdown lists the terrains and then **River** and **Erase river** (#5189): a stroke one pip
wide whatever the width control says (it is hidden), joined between pointer samples by
`linePips` so a fast drag leaves no gap; Shift erases too. **Reset rivers** shows beside them,
behind a confirm. River strokes are not on the undo stack; erasing is the way back. Carve mode
has three tools (#4905, `regionMapFill.ts`, pure), disabled until a domain is picked (a gesture
on the map without one is refused with "Pick a domain to carve." before any drag starts,
#4935): **Brush** drags a 1, 3 or 7-pip square
(shift takes pips out; Paint mode shares the width), **Fill** floods the landmass under a
click, stopping at water and at any domain not on the target's ladder line (shift floods
the pips the target holds, as a removal), **Loop** joins the drag's samples into a closed
line and fills the land inside. A big fill goes out in batches of the server's cap. Every
gesture is one entry in the page's undo and redo stacks (`carveHistory.ts`, pure; cleared on
unmount), undone and redone through `atlas_restore_footprint` with the entry's before or
after holders; Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z or Ctrl/Cmd+Y while in Carve mode. **Clear**
confirms, then `atlas_clear_footprint`, also an undo entry. Only the domain being carved
(Carve mode) or the selected one (Select mode) draws an outline; every other footprint is
shading, since the owner ruled there are no enclaves to disambiguate. In Carve mode the side
panel follows the domain being carved (picking or planting one selects it too), and its
"Open in the Almanach" link opens the title page in its own tab, so the map and its undo
history stay put (#5011). Changing the realm in either mode's picker drops the carve target
and the selection, since both belong to the realm they were picked in, and Create domain
plants beneath the carve target only when it is a rung of the picked realm's ladder, else at
the top (#5058). The rail's
New region form carries a continent choice: a new CONTINENT rung by the region's name
(the default, `new_continent`), an existing continent (`area_id`), or none; an area page's
On the map prefers the region linked to that area.

The side panel (`RegionMapPanel.tsx`) and the realm and domain pickers each fold away (`useRegionMapLayout.ts`,
remembered per account in `localStorage`, shared by the Atlas view and the tab); folded pickers
still name the picked domain. Over the map, plain scroll moves the map and Ctrl or Cmd+scroll zooms it
around the cursor, as does a trackpad pinch; the handler prevents the default, so the page neither
scrolls nor zooms. The map has its own zoom range (#5009, `MAP_ZOOM` in `latticeState.ts`, 0.05 to
8, against the lattice's 0.25 to 1.5: `clampZoom`, `zoomAround`, `fitView` and `readLatticeView`
take the range), pips stay crisp squares (`image-rendering: pixelated`), and the per-cell lines are
not drawn below `MAP_CELL_LINES_HIDE_BELOW` (0.3).

**Views (#5030, #5056).** The side panel's picker, in the owner's words, says what the map draws:
**Geography** (terrain, rivers and coast only), **Domain** (the anchor and the tier below it, each
child with a border line, since the lines between a duchy's counties are what the owner reads the
map for), **Domain-Vassal** (the anchor and everything beneath it on the ladder, every tier
bordered, one step lighter per tier: `BORDER_WIDTHS` 2, 1, 0.5) and **All** (fills by holder, no
tier borders; every view but Geography still draws the county lines below). The anchor is the selected domain at any tier, or the domain being carved; with none,
the picked realm's roots (`mapViews.ts`: `rootsOf`, `visibleFootprints`, `borderWidths`,
`placeNames`, pure). Borders are `drawRegionMap`'s `borderWidths`, drawn after every fill,
lightest first; the selected or carved footprint keeps its own outline and emphasis, and the
viewport exposes `data-bordered`. The choice is
remembered per account with the fold state (`useRegionMapLayout.ts`); Carve mode starts on
Domain-Vassal as a default only and keeps a change until the mode is left, without touching the
remembered view. Seats and names are drawn on a screen-space canvas over the viewport
(`drawNamesLayer`), redrawn on every view, zoom or pan change, so they are crisp at every zoom
and never stack: Domain and Domain-Vassal name the anchor's direct children always and never an
anchor that has children (its name is the panel's heading); a childless anchor is named itself in
Domain; Domain-Vassal names deeper tiers where they fit; All names what fits, top tiers placed first, a name whose box would cross a placed one
skipped. "Fits" is the footprint's projected width against the measured name. A click selects
through every footprint whatever the view, which is how the anchor is chosen.

**Names by tier and county lines (owner ruling 2026-12-07).** Each tier's name reads as that
tier's at a glance (`nameStyles.ts`: `NAME_STYLES`, `nameTierOfLevel`, by `AreaLevel` 65 and
above, 60, 56, 53, and below). Every tier is set in Brygada 1918. Empire and
kingdom names sprawl: capitals set wide (34px
and 24px), in translucent crimson and blue, drawn first so everything else lies over them, and
kept clear only of each other, a kingdom's name moving a row up or down off its empire's while
it stays over its own land. Duchy names are solid and bold at 18px, county names
italic at 16px, barony and capital names at 13px; those three share one layer and
never cross. `placeNames` measures each name in its own style (`Label.tier`), and the page loads
the faces before redrawing, since a canvas never asks for a web font. Every county the view
draws has its edge line, in every view but Geography, while County is on or the county is the
anchor (`countyLines`, `edgeSegments`): drawn on the names layer at `COUNTY_LINE_PX` (1.5) at
every zoom, because a line on the map canvas grows with the zoom and vanished far out, and a
duchy's colour alone never told its counties apart. The viewport exposes `data-county-lines`.

**Tiers, capitals and baronies (#5157).** Under the view picker sit four toggles, any mix:
**Kingdom**, **Duchy**, **County**, **Barony** (`mapViews.ts`: `MAP_TIERS`, matched on
`RegionMapFootprint.level` 60, 56, 53, 40; remembered per account beside the view; not offered
in Geography). The first three start on and Barony off, because 400 barony names at once would
cover the map. A tier that is off draws no border, no name and no seat marker for its
footprints; fills and click-to-select are untouched, and a level outside the four (Empire and
above) always draws. Two things draw whatever the toggles say, because the selection asks for
them: the anchor itself, and in Domain and Domain-Vassal a selected county's own baronies.
`seatMarkers` gives one marker per seat pip with a `rank`: 0 for a plain barony and one step
larger for each of county, duchy and kingdom whose capital the pip is, among the tiers that are
on (`SEAT_MARKER_PX` 3, 4.5, 6, 7.5). A barony is one pip, so its name never fits its footprint;
`placeNames` puts it under its marker instead (over it, beside it or a row further out when
that place is taken), for every barony that is drawn. A capital is named the same way whatever
the Barony toggle says, while its domain is named or is the anchor: Domain on a duchy names the
duchy's capital and each county's and no other barony, and All from far away names none. A
capital's name places after the domain names of its tier and before plain baronies. An
undefined barony (its area still named "Undefined") is marked and never named. The viewport
exposes `data-map-tiers`, `data-seat-markers` and `data-capital-markers`. The pips query refetches whenever its tab regains focus, so a carve in another
tab shows on return. Undo stays per tab: an undo restores the holders it recorded, so it can
overwrite a newer edit to the same pips from another tab.

Select mode (#4983) carries a realm and a domain picker over the realm ladder, so a title with
no land, a titular or potential crown, can be selected; its panel reads "holds nothing", links
the Almanach page, and a **Historical Charter** toggle (`aria-pressed`) ghosts the union of the
footprints whose `charters` name the selected title, a dashed outline over the de facto shading,
never a fill (`drawRegionMap`'s `ghostPips`; the viewport exposes `data-ghost-pips`). The
Almanach title page's globe ("View on the map", #5017) writes the Atlas's last-location key
and a one-shot `sessionStorage` focus (`mapFocus.ts`), which the region map page takes on mount.

**Regional events (#5080).** The region map page reads the picked realm's open events
(`GET /api/almanach/regional-events/?realm=&active=true`) and tints every footprint under a
struck area (`mapViews.struckFootprints`, walked through `parent_id` within the map's rows)
with `STRIKE_COLOR` over the holder's colour, after every fill and before the charter ghost
(`drawRegionMap`'s `struckAreaIds`; the viewport exposes `data-struck`). The legend names each
event, "Blight over Vampa", with the tint's swatch.

**Border tools (#4988, slice 3 of #4983).** `set_footprint(..., take_from_siblings=True)` is
the map's **Adjust**: a pip held by any rung of the carved area's kingdom (#5157, ADR-5157;
`_adjust_scope`) moves sideways into the carved area instead of being skipped, so a border is
corrected in one stroke along a river, and a county reaches a coast another duchy held with
both duchy lines following, since an ancestor's footprint is derived from its children's. A
kingdom, or an area with no kingdom above it, takes only from beneath its own ladder parent.
A barony's single pip is its seat and is never taken this way; the moves ride in `changed` like any carve, so undo puts them back on
the sibling. `move_seat(*, area, pip)` moves a barony's seat onto another pip its own county
holds (refused: not a barony, a pip another barony holds, open ground, a cousin's land, its
own pip), in one transaction whose `changed` holds both moves. Actions: `atlas_carve_footprint`
reads `take_from_siblings`; `atlas_move_seat` (`area_id` or `title_id`, `pip` `[x, y]`). In
Carve mode the page has an **Adjust** toggle (`aria-pressed`, sends the kwarg while on) and a
press on a barony's seat marker starts a seat drag whose drop dispatches `atlas_move_seat`; both
land in the undo history. The handle is the marker as drawn plus `SEAT_GRAB_PAD_PX`, in screen
space, and only a marker the view draws can be grabbed (#5157). While the drag is held the pips
the barony's county holds itself are outlined as the drop targets (`seatDropTargets`; the
viewport exposes `data-seat-drag` and `data-drop-targets`) and a ghost marker follows the
pointer; a drop anywhere else dispatches nothing.

The layout tool (#4986, `world/societies/houses/layout.py`, see `docs/systems/houses.md`
"Laying out a realm") writes land only through `set_footprint`: it tiles a kingdom's
`footprint_of` into even counties, groups them into duchies (a county or a duchy may span
water, #5029), seats a single-pip barony in each county and carves each child's pips, so the
kingdom's rows move down by the containment rule above; nothing here draws a kingdom's
outline, that stays the owner's Brush and Loop.

## Area quality (#1889)

`AreaQuality` is a per-area sidecar, 0 to 5, with 3 ("Ordinary") the normal value
(`world/areas/cleanup_services.py`).

- **Raised** by a `CLEANUP` TIERED_PERIOD project on a NEIGHBORHOOD area: players contribute,
  and the deadline grades progress into a tier whose `quality_delta` is added. Contributions
  earn resonance through `ProjectKindResonanceAward`.
- **Eroded** by crime heat (`accrue_heat` calls `erode_area_quality`).
- **Drifts back** in the weekly `areas.quality_decay` task: above normal it drops a step after
  `CLEANUP_DWELL_DAYS`, below normal it regains one after `CLEANUP_REGAIN_WEEKS`.
- **Shows** as a suffix on room descriptions in the area (see "Room descriptions").

Not wired: no action, command or endpoint calls `start_cleanup_project`;
`combat_erosion.erode_on_encounter_completed` (erosion by an `OPEN_ENCOUNTER` fight) has no
trigger that calls it; and `_maybe_grant_cleanup_society_reputation` (reputation with the
area's `dominant_society`) has no caller.

## Room descriptions (#4329, ADR-4329; variants #3291)

Each kind of object has one store for its base description: a room, plain object or exit uses
`ObjectDisplayData.permanent_description`, a character its sheet's `additional_desc`, an item
its `ItemInstance` (`custom_description`, else the template's). `BaseState.description` reads
the right one. Walking into a room runs `LookAction` at the room
(`Character._send_arrival_look`), never Evennia's stock look.

The staff commands in `commands/evennia_overrides/builder.py` write those same stores: `desc`
and `@set <obj>/desc` go through `write_description`, `@name` through `write_name`, and
`@sethome` on a character through `set_primary_home`. Evennia's `desc` Attribute is retired
(the `evennia-desc-attribute` hook), and `setdesc`, `@spawn` and `@copy` are removed.

`evennia_extensions.RoomDescVariant` is optional prose for an IC season, time-of-day phase or
both. `resolve_room_description` picks `(season, phase)`, then season only, then phase only,
else the base text. An event's `temporary_description` overlay always wins over a variant, and
the area-quality suffix is added after either. Staff author variants in
`RoomDescVariantInline` on the Room profile admin or with `staff_set_room_desc_variant` /
`staff_remove_room_desc_variant`.

## Staff world-builder (#2449, epic #2436)

The staff canvas is the Atlas (`/staff/world-builder`, `frontend/src/world-builder/atlas/`).
It writes through the `world_builder` registry actions
(`actions/definitions/world_builder.py`): areas; rooms and exits; a room's stats, places,
ambient lines and their conditions, description variants, features, functionaries, travel hub,
blueprint and starting-room mark; promotion to AUTHORED; and clues, clue triggers and portal
anchors (`install_portal_anchor_as_staff`, no standing check and no cost). The room-graph core
is `world/areas/grid_services.py`, shared with the owner's Room Builder
(`world.buildings.room_services`).

- **Who may build:** `BuildWarrantPrerequisite` passes staff, and a GM whose `AreaBuildGrant`
  covers every area the action touches. `author_clue` needs a SENIOR GM instead.
- **Publishing:** `staff_dig_room` works only in an AUTHORED area, and the room is born
  unpublished (`RoomProfile.published_at` null). Until `staff_publish_room` stamps it, only
  story runners can enter it or see its exits. The Atlas's Publish button saves the typed name
  and description first, and its Nearby rooms panel lists the exits to rooms that are not on a
  neighboring square (#6097). There is no unpublish, so the button
  goes once the room is open (#6177). Publishing an outdoor room
  also opens the ward's owned buildings that had no street (#5766, [buildings.md](buildings.md)).
- **Reads:** `WorldBuilderViewSet` (`/api/world-builder/areas/`, `IsStaffOrGrantHolder`, scoped
  to the caller's grants). Its `manager/` endpoint returns an area's rooms and exits, private
  rooms included.
- **One map for a city (#6002, ADR-6002):** a room in a building is on that building's map. Any
  other room is on the map of its city: the highest area above it that is no larger than a barony
  (`grid_services.map_root`). `RoomProfile.grid_x`/`grid_y` number squares on that map, so one
  square holds one room whatever its neighborhood. They place the drawing and never decide where
  a character can walk. `GET /api/world-builder/areas/<id>/city-map/` returns the whole map in a
  fixed number of queries (`city_map.city_map_payload`); a building or a kingdom answers 404.
- **Finding the place in the list:** a click on the map picks a room and a double-click opens it.
  The list on the left (`atlas/IndexRail.tsx`) unfolds to the area or room the viewer is on, a
  picked room included, and marks it (#6085).
- **Building on it:** `staff_dig_room` takes `from_room_id` and `direction`, also from a room of
  the next neighborhood. The direction `in` makes a room inside that room's square (#6095): it
  has no square of its own, its exits are its name and `out`, and the Atlas lists it under "Rooms
  inside" with that square picked. A star on the picked square asks for one. `staff_insert_room` makes a room on the street between two joined rooms:
  the two exits lead to the new room, so their names and locks stay, and everything beyond moves
  over by one when there is no open square between them. `staff_move_room` keeps the room's square
  when both neighborhoods are on one map. Interiors never move the city's map.
- **Placing rooms by their exits:** `map_layout.lay_out` is arithmetic with no database.
  `city_map.settle_new_rooms` runs it when rooms join a map: after a Grid paste, and when an area
  moves to another city or becomes a barony (`settle_edited_area`). Rooms already on the map stay
  where they are. A grid export file written before #6002 numbers each area apart, and the
  importer takes squares as they are written: export again before importing one.
- **Colors on it:** `Area.map_color`, set by hand (`edit_area`, `""` clears), wins. Otherwise the
  page shades the main color of the organization that owns the land (`LocationOwnership`, nearest
  area up), or a default color. Nothing copies a house's color onto an area.
- **Area art (#3477, #3535):** `Area.art` resolves most-specific-wins up the hierarchy; a
  room's own thumbnail beats it (`locations.services.resolve_area_art`). Set with the `art_id`
  kwarg of `edit_area` / `staff_edit_room`.
- **Export:** the grid bundle carries `clues`, `clue_triggers` and `portal_anchors` sections.

GMs build story areas on the same substrate; see [gm.md](gm.md#story-areas--story-rooms).

## AreaClosure Materialized View

The `AreaClosure` model is backed by a Postgres materialized view that stores every ancestor-descendant pair with depth. This enables efficient ancestry and descendant queries without recursive CTEs at query time.

- **Refreshed automatically** when any `Area` is saved or deleted via `refresh_area_closure()`
- **Not Django-managed** (`managed = False`), created via migration with raw SQL
- Enables single-query descendant lookups and joins across the tree. A read of one
  area's ancestors uses `containing_areas` or `get_ancestry` instead: both walk
  `Area.parent` in memory, cost nothing once the areas are read, and work on the
  SQLite test tier, where the view is an empty table (#5557)

```python
from world.areas.models import AreaClosure, refresh_area_closure

# Direct query: find all ancestors of an area
AreaClosure.objects.filter(descendant=area).order_by("-depth")

# Direct query: find all descendants
AreaClosure.objects.filter(ancestor=area, depth__gt=0)

# Manual refresh (normally automatic)
refresh_area_closure()
```

---

## Admin

- `AreaAdmin` - List with name, level, parent, realm; filterable by level and realm; autocomplete for parent and realm
- `AreaElevationRequirementAdmin` - List with to_level, min_held_buildings, min_order_stat, cost_coppers; filterable by to_level

---

## Elevation (`elevation_services.py`, #696 gap 3)

The **earned, player-declared** path to raise an `Area`'s `level` one rung, distinct
from the staff/GM-warrant-gated `EditAreaAction` level edit
(`actions/definitions/world_builder.py`), which can still set `area.level` directly
regardless of these thresholds. "Elevation" is the canonical term for this earned
path; "promotion" already means origin promotion (`GridOrigin` PLAYER/STORY ->
AUTHORED) elsewhere in this app, so the two never overlap.

```python
from world.areas.elevation_services import (
    declare_elevation,
    elevation_eligibility,
    held_building_count,
    next_level,
)

next_level(area)  # -> the AreaLevel value one rung above area.level, or None at PLANE

result = elevation_eligibility(area, declarer=persona)
# ElevationEligibility(eligible, held_buildings, order_stat, requirement, reasons)

area = declare_elevation(area, declarer=persona, treasury_or_purse=purse_or_treasury)
# Re-checks eligibility inside a transaction, sinks cost_coppers via
# currency.services.transfer (no destination - a pure coin sink), writes
# area.level, raises ValidationError (carrying `reasons`) when ineligible.
```

`elevation_eligibility` checks two thresholds from the `AreaElevationRequirement` row
keyed on `next_level(area)`:

- **Held buildings** - how many of the area's BUILDING-level descendants the declarer
  effectively holds. "Effectively holds" reuses Task 1's
  `locations.services.effective_owner_for_area`: the declarer's own persona, or an
  organization they lead (`houses.services.is_org_leader`) - not
  `can_administer_domain`, which also accepts the `domain-steward` office but requires
  a `Domain` instance, and a BUILDING-level area's owner need not be a `Domain` at all.
  BUILDING is `AreaLevel`'s floor (no level exists below it), so a BUILDING-level area
  is always a leaf and can never itself have BUILDING descendants - the held-buildings
  threshold only bites at NEIGHBORHOOD+ areas elevating into WARD+.
- **Area order** - `locations.services.area_stat_total(area, StatKey.ORDER)`, summed
  across the area's own + ancestor `LocationValueModifier` rows.
  `locations.services.area_order_difficulty(area, level)` turns order versus crime into a
  check difficulty (Normal at `level`, moved by CRIME minus ORDER with each point a
  tenth of a level, held between Trivial and Harrowing at that level, #5405): the
  collection run and a task's issue-time check both read it (#696).

`DeclareElevationAction` (`actions/definitions/areas.py`, REGISTRY key
`declare_elevation`) is the in-play entry point: it gates on the declarer's active
persona being the AREA's own effective owner (not just its buildings'), resolves an
optional `organization_id` kwarg to spend from that org's treasury instead of the
declarer's own purse (mirrors `events._resolve_grandeur_source`, gated on
`can_spend_treasury`), then defers to `declare_elevation`'s own re-check.

Only one `AreaElevationRequirement` row is seeded (`world.areas.seeds.
ensure_area_elevation_content`): `to_level=NEIGHBORHOOD` with `min_held_buildings=0`
(BUILDING areas can never hold BUILDING descendants, so this threshold is a no-op at
the first rung) and PLACEHOLDER `min_order_stat`/`cost_coppers`. Higher tiers (WARD+,
where held buildings become meaningful) are unseeded pending a staff authoring pass.

---

## Finding people and places (`where`, the city map, directions; #1463, #6062)

A player sees who is out in public and where, looks at the map of a city, and asks for the way
to a room. Nothing here moves a character: directions name the next exit and the player takes
it (ADR-6062). All of it reads one rule for a room open to everybody,
`world.areas.public_rooms.open_rooms()`: published, publicly listed, and nobody's home.

### `where_listing` (`src/world/areas/services.py`)

`where_listing(viewer_account, viewer_tenure)` returns one `WhereRoom` for each public room with
somebody in it, sorted by its place: `room_id`, `room_name`, its `areas` from the outermost in,
and its `people`. A `WherePerson` has the worn face's `persona_id` and `name`, a `first_name`, and
`is_friend` for the character looking. Names of rooms and areas carry the color codes set on the
areas. Somebody hidden from lists or concealed is left out here and is still seen in the room.
The number of queries does not grow with the crowd.

- Web: `GET /api/areas/presence/` gives it to the Who section, where `WhereList` folds it by
  place and narrows it by a name or to friends.
- Typed: `where`, `where friends`, `where <name>`.

### The city map for players (`player_map_payload`, `src/world/areas/city_map.py`)

`GET /api/areas/<id>/city-map/` answers from any area in a city, a building included, with the
areas, the open street rooms on their squares, the streets between them, and the buildings off
each square with their open rooms. A room in the city with no square of its own is inside the
square it opens off by an exit that names no direction (`_inside_squares`, #6095): the map lists
it there, with any building off it, and draws a character in it at that square. It carries no description, and gives no sign of a draft, a
private room or an exit to one. An area in no city answers 404. The Atlas has its own payload
with the staff's facts (`city_map_payload`); both are drawn by `CityMap.tsx`.

`GET /api/areas/rooms/?search=` finds an open room by its name, its building's or its
neighborhood's.

### Directions (`src/world/areas/directions.py`)

`start_directions(character, destination)` keeps the way on `ndb.directions` until the character
logs out. `follow_directions` runs in `Character.at_post_move`: the exit it named takes a step
off, any other way finds a new path, and the destination ends it. The page reads them from the
`directions` key of `room_state`; telnet reads one line after each room.

The `directions` action takes a room id (`target`) from the web, or a typed `place`: somebody on
the where list first, then a room, a building or a neighborhood. A name that fits several is
answered with the list. `stop_directions` puts them away. Typed: `directions <place or person>`,
`directions`, `directions stop`.

`travel_to` (`TravelAction`) only steps through a portal ([magic.md](magic.md)). Typed:
`portal to <room or portal>`. A name that fits none is answered with where their portals lead.

### `find_route()` (`src/world/areas/positioning/travel.py`, #2163)

```python
from world.areas.positioning.travel import find_route

route = find_route(origin_room, destination_room)
# -> list[ObjectDB] (an ordered list of Exit objects) | None
```

Frontier-batched BFS: each level fetches every outbound exit for the *entire*
current frontier in one query (mirroring `area_subtree_pks`'s
`parent_id__in=[...]` batching over the Area tree above), rather than one room
at a time — the fix for the per-room-query blowup that breaks naive BFS at
scale. Crosses Area boundaries freely (#2223, ADR-0120): the exit graph IS the
connectivity — any room-level `Exit` is a valid hop whatever Area it lands in,
with no separate Area-to-Area adjacency model to consult. It goes
through published, publicly listed rooms only (#1287) and takes no locked or secret exit, so a route never
reveals a private room, a draft or a secret way (#6300). Capped at `settings.TRAVEL_MAX_HOPS` (default 50), hop-counted across
Area boundaries the same as within one. Returns `None` when unreachable, the
destination isn't public, or the route would exceed the hop cap; returns `[]`
when already at the destination.

### Frontend (`frontend/src/directions/`)

`CityMapPanel` is the Map section beside the room: the map, a search for a place, and the public
buildings of the square pressed. `DirectionsLine` says the next exit and holds Stop;
`DirectionsButton` asks for the way from the map, the where list and the scene browser.
`ExitsList` marks the exit to take.

---

## Positioning Submodule (`src/world/areas/positioning/`)

Room-anchored spatial graph: named position nodes, traversable edges, per-object occupancy, capability-gated movement, and GM terrain blueprints for non-combat scene staging.

### Enums

```python
from world.areas.positioning.constants import PositionKind
# PRIMARY, FEATURE (authored regions: balcony, altar, pit),
# ELEVATED (catwalk, balcony rim),
# AERIAL (auto-created by flight services; exists only while airborne objects occupy the room),
# BARRIER_SIDE (reserved; dynamic carving),
# CHASM (below-ground level; entering one emits EventName.FELL)

AERIAL_PROPERTY_NAME = "aerial"  # ObjectProperty tag set on airborne objects
```

### Models [BUILT & WIRED]

**Abstract bases** (`models.py`):

| Base | Purpose |
|------|---------|
| `PositionNodeBase` | `name`, `kind` (`PositionKind`), `description`, and the cover facts `is_roofed` / `screens_ranged` (#4608, ADR-4608-A) — shared by `Position` and `BlueprintPosition`; `instantiate_blueprint` copies all of them, and the blueprint admin lists and filters both flags |
| `PositionEdgeBase` | `is_passable`; `_validate_canonical()` helper (self-loop + pk-ascending canonical-order) — shared by `PositionEdge` and `BlueprintEdge` |

**Live room graph** (room-anchored):

| Model | Purpose | Key Fields / Constraints |
|-------|---------|--------------------------|
| `Position` | Named tactical region in a room | `room` FK → `objects.ObjectDB`; unique per room+name; `elevation_anchor` (self-referential FK → `Position`, null=floor/top-level) — the ground `Position` this AERIAL or CHASM node is anchored to (**omitted from `MODEL_MAP.md`** — the auto-generation tool skips self-referential FKs); `layout_x`/`layout_y` (nullable small integers) — cosmetic tactical-map coordinates (#2006); `null` on both means "let the frontend auto-layout" (`computeTacticalLayout`'s BFS-ring placement) rather than "place at the origin" |
| `PositionEdge` | Traversable adjacency between two `Position` nodes | `position_a` / `position_b` FK (canonical pk order); `is_passable`; `flight_ward_level` (`PositiveSmallIntegerField`, #5350) — an anti-air ward's level; the aerial mirror carries it to the air over the edge, and a flier crosses only when her flying level out-levels it (`flight_passes`); `0` is no ward; the old `blocks_flight` boolean is superseded and unread (0202 copied it; its column is dropped in the next deploy); `gating_challenge` FK → `mechanics.ChallengeInstance` (nullable, `SET_NULL`); `duration_rounds` / `created_by_sheet` (a conjured wall's lifetime and caster); `integrity` / `max_integrity` (nullable `PositiveSmallIntegerField`, #4606 — a conjured wall's strength; both null = indestructible; `CheckConstraint` both-or-neither and `integrity <= max_integrity`); `source_rampart` FK → `Rampart` (nullable, `SET_NULL`, `related_name="sealed_edges"`, #4606 — the Rampart whose seal this is; a `CheckConstraint` forbids it together with `integrity`, since the Rampart holds that pool); `barrier_integrity` property → `(integrity, max_integrity)` from the Rampart or the edge, else `None` |
| `ObjectPosition` | One-to-one occupancy record | `objectdb` OneToOne PK; `position` FK — mirrors `db_location` |
| `PositionFeature` | A feature standing in a place (#4675) | `position` FK (`CASCADE`); `feature_type` FK → `FeatureType` (`PROTECT`); `square_x`/`square_y` both or neither, inside the place's area; see "Features and stunts" |

**Rampart — living barriers** (#2209, room-anchored; see the dedicated section below):

| Model | Purpose | Key Fields / Constraints |
|-------|---------|--------------------------|
| `Rampart` | A projected barrier covering one `Position` | `position` `OneToOneField` → `Position` (`related_name="rampart"`, one rampart per position); `element_profile` FK → `RampartElementProfile` (`PROTECT`); `integrity` / `max_integrity` (`PositiveSmallIntegerField`); `created_by_sheet` FK → `CharacterSheet` (`SET_NULL`, null=staff-authored); `duration_rounds` (null=until collapse or scene end); `crack_state` property (INTACT/CRACKED/CRUMBLING band read off `integrity`/`max_integrity`) |
| `RampartElementProfile` | An authored, reusable element (Stone/Wind/Fire/Thorn) | `name` (unique); `signature_behavior` (`RampartSignature`: SEAL_EDGES, MISSILE_WARD, MELEE_RETALIATION, GRASPING); `signature_value`; `signature_damage_type` / `signature_condition` FK (nullable, behavior-specific) |
| `RampartElementResistance` | Per-damage-type resist/vulnerability row for a profile | `profile` FK → `RampartElementProfile` (`CASCADE`); `damage_type` FK (`PROTECT`); `value` (signed — positive resists, negative is a vulnerability); unique per (profile, damage_type) |

**Blueprint template graph** (room-independent):

| Model | Purpose | Key Fields / Constraints |
|-------|---------|--------------------------|
| `PositionBlueprint` | GM-authored reusable terrain layout | `name` (unique), `description` |
| `BlueprintPosition` | Position node template inside a blueprint | `blueprint` FK; name unique per blueprint; `layout_x`/`layout_y` (nullable small integers, #2006) |
| `FeatureType` | Catalog row for a feature (#4675) | `name` unique; `art` FK → `Media`; `reach` (`FeatureReach`); `challenge_template` FK → `ChallengeTemplate` (`PROTECT`) |
| `BlueprintFeature` | A feature a blueprint place carries (#4675) | `blueprint_position` FK (`CASCADE`); `feature_type` FK; `square_x`/`square_y`; copied to `PositionFeature` on staging |
| `BlueprintEdge` | Edge template inside a blueprint | `blueprint` FK; `position_a` / `position_b` FK → `BlueprintPosition` (canonical pk order); `is_passable`; `gating_challenge_template` FK → `mechanics.ChallengeTemplate` (nullable, `on_delete=PROTECT`) |

**Room profile link** (in `evennia_extensions.RoomProfile`):

- `default_blueprint` — nullable FK → `areas.PositionBlueprint`; used by the "Set the Stage" quick action.

### Services [BUILT & WIRED]

**`src/world/areas/positioning/services.py`**

*Live room graph authoring:*

| Function | Summary |
|----------|---------|
| `create_position(room, name, *, kind, description)` | Create a `Position` in a room |
| `remove_position(position)` | Delete (cascades edges + occupancy) |
| `connect_positions(a, b, *, is_passable, gating_challenge)` | Create a canonical `PositionEdge` (auto-reorders pk) |
| `disconnect_positions(a, b)` | Remove the edge between two positions |

*Blueprint authoring:*

| Function | Summary |
|----------|---------|
| `create_blueprint(name, *, description)` | Create a `PositionBlueprint` |
| `add_blueprint_position(blueprint, name, *, kind, description)` | Create a `BlueprintPosition` |
| `connect_blueprint_positions(a, b, *, is_passable, gating_challenge_template)` | Create a `BlueprintEdge` (raises `PositionError` for cross-blueprint) |
| `remove_blueprint(blueprint)` | Delete blueprint and its positions/edges (cascade) |

*Staging:*

| Function | Summary |
|----------|---------|
| `instantiate_blueprint(blueprint, room, *, replace=False)` | Clone a blueprint's position graph into a room (returns new `Position` list). For each gated `BlueprintEdge` (`gating_challenge_template` set), mints a live `ChallengeInstance` via `instantiate_challenge` (`world.mechanics.challenge_resolution`) and sets it on the cloned `PositionEdge.gating_challenge`. Raises `PositionError` if already staged and `replace=False`; raises `PositionError` if occupied when `replace=True`. Runs atomically. |

*Query:*

| Function | Summary |
|----------|---------|
| `position_reachable(origin, target, reach)` | Reach-semantics check (SAME / ADJACENT / REACH_N / ANY). The cover rules come first (#4608): `roof_between` refuses every reach, and ANY at a screened target needs the same or an adjacent position (`screen_blocks`) |
| `roof_between(a, b) -> bool` | True when exactly one of the two is AERIAL and the other is a roofed ground position (#4608). No strike crosses it, whatever the reach or delivery, even across the passable vertical edge; the route search and `move_to_position` close that edge too |
| `screen_blocks(origin, target) -> bool` | True when `target.screens_ranged` and `origin` is neither the target nor joined to it by a passable edge (#4608): a missile or ANY strike cannot come in from further away |
| `set_position_cover(position, *, roofed, screens_ranged)` | Set a live position's cover facts and drop the room's cached graph (#4608). The aerial layer is not touched: the reach and route rules read the flags directly |
| `edge_between(a, b)` | Single edge lookup, order-independent |
| `position_of(objectdb)` | Current `Position` for an object or `None` |
| `room_position_adjacency(room)` | Full ADJACENT-reach adjacency map for a room. Reads `room.positions_cached` — the Prefetch/query shared interface (`ObjectParent.positions_cached`, a `cached_property` a viewset's `Prefetch(to_attr=...)` may pre-fill); no probing, no fallback branch. |
| `edge_blocks_crossing(edge) -> bool` | The walker rule (#4606), read off the edge row alone: an active gating challenge blocks; a sealed edge with no challenge is a hard seal and blocks; a sealed edge whose challenge is no longer active is open (a climbed wall keeps `is_passable=False`); a deleted challenge (`SET_NULL`) leaves a hard seal. Reach (`position_reachable`) ignores gates. |
| `adjacent_open_positions(position)` | Edges a walker can cross from `position` (`edge_blocks_crossing`) |
| `reachable_positions(objectdb)` | Multi-hop BFS over the edges a walker can cross |
| `edge_crossing_cost(edge, traversal) -> int \| None` | The traversal rule (#4607): hops a mover of `CreatureTraversal` pays to cross an edge, None when closed. The vertical edge between a roofed position and the air above it is closed to everyone (#4608). An edge touching an AERIAL node is open to FLIES only; an open ground edge costs 1; a wall with an active gating challenge costs CLIMBS/LEAPS `GATED_CROSSING_HOPS` (2) and is closed to WALKS/FLIES; PHASES (#5066) crosses such a wall at 1 hop when its challenge's template carries a Phase Through application's target property (`_phases_through`, `phase_target_property_ids`: the target properties of every application whose `way_of_moving` is Phases), and nothing else; a hard seal is closed to all. |
| `find_path(origin, goal_test, *, traversal, through_barriers=False, stop_at=frozenset()) -> list[Position] \| None` | Cheapest route (Dijkstra over `edge_crossing_cost`, ties to fewer steps then lower pk) from `origin` to the first position `goal_test` accepts, origin included (`[origin]` when it already passes). Reads the room's positions and edges from the database (two queries), never the prefetched `positions_cached`/`all_edges_as_a` lists, which a long-running server can hold from before the aerial layer was built. Only a FLIES mover enters AERIAL nodes, and only through a layer already materialized (it never builds one). No capacity limit. `through_barriers` (#4609) treats a ground wall damage can bring down (`is_breakable_barrier`) as open at 1 hop: the route an NPC weighs before it bashes. `stop_at` (#4663, held ground) is a set of position pks that may end a route but are never expanded past; `path_costs_from` takes it too. |
| `step_costs(path, *, traversal, through_barriers=False) -> list[int]` | Hop cost of each step of a route, so a caller can cut it to a hop budget; `PositionError` on a step with no open edge. `through_barriers` prices a barrier-ignoring route as `find_path` does. |
| `path_costs_from(origin, *, traversal) -> dict[int, int]` | Hops from `origin` to every position a mover of `traversal` can reach, keyed by pk (#4609; the same costs `find_path` routes over). An NPC retreating measures path distance from its enemies with it. |
| `first_closed_edge(path, *, traversal) -> PositionEdge \| None` | The first edge along a route that is closed to the mover: on a barrier-ignoring route, the wall an NPC would bash (#4609). |
| `is_breakable_barrier(edge) -> bool` / `barrier_integrity(edge) -> int \| None` | Whether damage can bring the wall on an edge down (a plain conjured wall with integrity, or a Rampart's seal), and its live strength (the Rampart's integrity for a seal). A staff-authored seal is indestructible (#4609). |
| `strike_reaches(attacker_pos, target_pos, delivery) -> bool` | The reach rule by `StrikeDelivery` (#4607): MELEE = `position_reachable` ADJACENT, MISSILE = ANY, both after the cover rules (#4608: no strike across a roof, and a MISSILE at a screened target only from the same or an adjacent position); either position None = reachable (lenient); an unknown delivery is MELEE. Reads the edge from the same database-built room graph as `find_path`; callers memoize it per pass (`ReachMemo`). Used by NPC selection, advance and re-fit. |
| `aerial_layer_for_route(room)` | Context manager (#4607): builds the room's aerial layer for a flier's route search and walk when none exists, and tears it down on exit unless someone ended up airborne, so planning never leaves "Above" positions on the map. |
| `position_graph(room) -> PositionGraph` | Full node+edge graph for the tactical map (#2006) — every position and every edge (unlike `room_position_adjacency`, keeps impassable/gated edges so the UI can render them). `PositionGraph` is `{nodes: list[PositionNode], edges: list[PositionEdgeInfo]}`; `PositionNode` is `{id, name, kind, elevation_anchor_id, layout_x, layout_y, rampart_element, rampart_integrity, rampart_max_integrity, rampart_crack_state}` (the last four, #2209, are `None` on an uncovered position), `PositionEdgeInfo` is `{position_a_id, position_b_id, is_passable, flight_ward_level, gating_challenge_name, integrity, max_integrity}` (the last two, #4606, read through `PositionEdge.barrier_integrity`, so a Rampart's seal shows the Rampart's pool; `None` on an indestructible edge). Since #4606 the edge shows what a walker meets: `is_passable` is the walker rule (`not edge_blocks_crossing(edge)`, so a climbed wall reads passable though its row stays sealed) and `gating_challenge_name` names only a gate that is still active. Reads `room.positions_cached` (shared interface): zero extra queries when the caller's queryset pre-filled it via `Prefetch(to_attr=...)` with edges on `all_edges_as_a` + `select_related("rampart__element_profile")` (the combat viewset does both); otherwise the lazy `ObjectParent.positions_cached` runs the same shape in 4 bounded queries (positions+rampart join, plus the three edge prefetches). Cache invalidation is targeted: `Position`/`PositionEdge` `save()`/`delete()` pop only the graph caches, and bulk mutation paths call `invalidate_position_graph_caches(room)` explicitly (never a blanket cached-property clear — the identity-mapped Room also caches live state like `scene_data`). |

*Conjured walls (#2019, #4606):*

| Function | Summary |
|----------|---------|
| `create_conjured_obstacle(a, b, *, caster_sheet, integrity, source_rampart=None, duration_rounds=None, gating_challenge=None, flight_ward_level=0)` | Seal the edge (`update_or_create`, last writer wins). A caster wall passes an integer `integrity` (written to both `integrity` and `max_integrity`); a Rampart's seal passes `source_rampart` and stores no integrity; neither is a `ValueError`. Overwriting an edge takes it over (integrity, Rampart link, gate) and releases the gate it displaced. |
| `restore_edge(edge)` | The one way a wall ends: passable again, duration/caster/integrity/Rampart link/gate cleared. The gate is deactivated (never deleted) once no other edge gates on it, so a Rampart's shared challenge goes quiet with its last edge. |
| `damage_barrier(edge, chip, *, damage_type=None) -> bool` | The one mutation seam for wall integrity; True when the wall fell. A Rampart's seal routes to `damage_rampart` after the element's resist row for `damage_type` (`RampartElementProfile.base_resist`, the same term interception reads), floored at 1. A plain wall loses `chip` and is restored at 0; an indestructible edge takes nothing. Its plain-edge caller is the NPC bash step (`npc_tactics._run_bash`, #4609); a PC beats a conjured wall through its challenge. |
| `expire_obstacle_rounds(room)` / `teardown_conjured_obstacles(room)` | Per-round duration tick and scene-end teardown; both end a wall through `restore_edge`. |

**Spell walls.** `world.magic.services.effect_handlers.create_obstacle` (reached from the
Barricade marker's `create_obstacle_on_condition`) gives every spell wall integrity
`CONJURED_WALL_BASE_INTEGRITY` (10) plus the cast's power term (the marker's power-scaled
`severity`), and gates it with a fresh instance of the authored "Conjured Barrier"
`ChallengeTemplate` (`CONJURED_BARRIER_CHALLENGE_NAME`; climbed over, or broken by damage,
ADR-0109), held by the room. `world.areas.positioning.barrier_content
.ensure_conjured_barrier_content` seeds that template and its one approach (Climb Over:
traversal vs elevated, on Athletics) through the `conjured_barrier` Big Button cluster; in
production the default-rows button makes both (#5662). The Required content dashboard lists it. A
success resolves the challenge (DESTROY), which opens the wall through the walker rule.
The action list shows a sealed, gated edge as "Move to X (blocked: <challenge>)" with the
challenge's approaches beside it.

*Ramparts (#2209):*

| Function | Summary |
|----------|---------|
| `raise_rampart(position, *, caster_sheet, element_profile, integrity, duration_rounds=None, gating_challenge=None)` | Create (or replace, `update_or_create` keyed on `position`) the `Rampart` covering `position`. When `element_profile.signature_behavior == SEAL_EDGES`, also seals every `PositionEdge` touching the position via `create_conjured_obstacle(source_rampart=rampart)` — Stone is a wall, not just a ward; the sealed edges share one optional `gating_challenge` and carry no integrity of their own (#4606). |
| `rampart_at(position) -> Rampart \| None` | The `Rampart` covering a position, or `None` |
| `damage_rampart(rampart, chip) -> bool` | The single mutation seam for rampart integrity — chips `integrity` down by `chip`; at 0 opens every edge the Rampart sealed (`unseal_rampart_edges`), deletes the row (collapse) and returns `True`. Both combat interception and WARD-Clash progress sync funnel through here so the two paths never drift apart. |
| `expire_rampart_rounds(room)` | Per-round duration tick (mirrors `expire_obstacle_rounds`) — decrements `duration_rounds` on the room's ramparts, unsealing and deleting at 0; staff-authored (`duration_rounds=None`) ramparts are never decremented |
| `teardown_ramparts(room)` | Unseal and delete every `Rampart` in the room (scene end; mirrors `teardown_conjured_obstacles`). Loops the rows, since a queryset delete would skip the unseal. |
| `unseal_rampart_edges(rampart)` | `restore_edge` on every edge whose `source_rampart` is this Rampart (#4606). `Rampart.delete()` runs it first, so a collapse, an expiry, a teardown and any other single delete all open the seal (live Ramparts are not registered in the admin); `raise_rampart` runs it when a recast picks an element that does not seal. An edge a later spell took over has no link and stays sealed. `source_rampart` is `SET_NULL` only so a bulk queryset delete does not fail; an edge orphaned that way stays a hard seal, so code that deletes Ramparts loops the rows. |

*Placement + movement:*

| Function | Summary |
|----------|---------|
| `place_in_position(objectdb, position)` | Idempotent unconditional placement (staff / setup); the UNCHECKED primitive — bypasses entry-kind + mobility (#2005) |
| `take_position(objectdb, position)` | Voluntary entry onto the position graph for an UNPLACED actor — restricted to PRIMARY/FEATURE entry kinds + MOVEMENT capability (#2005) |
| `move_to_position(objectdb, target, *, traversals=frozenset({WALKS}))` | Voluntary move (#4663: `traversals` is the mover's set, from `traversal.player_traversals`; the action passes it): validates same room, current placement, adjacency, the walker rule (`edge_blocks_crossing`: an active gate answers "Crossing that requires getting past <challenge>.", a hard seal "The way is blocked."), an AERIAL target needs the `aerial` property ("You cannot fly.", #4607), no roof between the two positions ("A roof is in the way.", #4608), MOVEMENT capability. A walled edge passes when `best_crossing_cost(edge, traversals)` is not None. The validation is `check_move_to_position(objectdb, target, *, traversals)` (raises `PositionError`, changes nothing), which `move_to_position` calls before `_commit_position`, and which the held-ground pass calls before it rolls. Like `place_in_position` and `force_move_to_position` it writes through `_commit_position`, the one position writer, which also drops the identity-mapped `current_position` cache of the object's `CombatOpponent`/`CombatParticipant` rows (#4607) and, once the move commits, pings each open combat encounter in the room so its battle maps refetch (`notify_room_encounters_on_commit`, #4644) |
| `matched_movement(objectdb) -> list[MovementSource]` / `player_traversals(sheet) -> frozenset[str]` | `world/areas/positioning/traversal.py`, #4663, #5066. `matched_movement` pairs each of her capability sources with every movement application (`Application.way_of_moving` set or `dodges`) it matches by `source_matches_application`, strongest source first; a `MovementSource` carries the source, the application, its `way`, `standing_strength` (the source's value) and `technique_id`. `player_traversals` is WALKS plus the way of moving of each matched application without `dodges`. `traversals_of(objectdb)` is the same for any object (WALKS only without a sheet) |
| `reachable_landings(current, reach, *, way="") -> list[Position]` / `REACH_ORDER` | Positioning services (moved from `combat/services/reactions.py`, #5019; `way` #5066). The places one use of a movement power with a `ReactionReach` can land in, her own place first: ADJACENT one step, TWO_PLACES two, ANY_PLACE the room. Blinks and Phases step across any edge, walls included; other ways (and a dodge that lands by walking, `way` blank) cross open edges only; Flies also reaches the air above an unroofed place |
| `reach_for_strength(strength) -> str` | `traversal.py`, #5066. The one shared set of bands every movement power uses, dodge landing and turn move alike: below `MovementConfig.reach_neighbour_at` in place, then a neighbouring place, `reach_two_places_at` two places away, `reach_anywhere_at` anywhere in the room (field defaults 1, 5, 10 with no config row) |
| `blink_landings(objectdb, reach)` / `check_blink_to_position(objectdb, target, *, reach)` / `blink_to_position(objectdb, target, *, reach, square=None)` | #5019. Where a turn blink reaches (her layer only, her place excluded, roofed air closed); the validation ("You are already there.", "Your blink can't reach X.", "You cannot fly.", "You are in the air; land first.", MOVEMENT); the edge-free move through `_commit_position`. Paying is the caller's |
| `turn_movement_sources(objectdb, way) -> list[MovementSource]` / `blink_source_to(actor, target)` | `traversal.py` and `actions/definitions/positioning.py`, #5066. Her sources that move `way` on her turn (matched applications without `dodges`), one per source, strongest first (player characters only); the strongest Blinks source whose standing reach (`reach_for_strength`) lands on `target` |
| `cheapest_crossing(edge, traversals) -> tuple[int, str] \| None` / `best_crossing_cost(edge, traversals) -> int \| None` | #4663. The cheapest `edge_crossing_cost` over the mover's traversals and which traversal gave it (ties go to declaration order, so CLIMBS before LEAPS); None when none crosses. The move list's "Climb over" / "Leap over" label reads it |
| `force_move_to_position(objectdb, target)` | Bypass capability + edge checks (staff/consequence) |

### Actions [BUILT & WIRED]

**`src/actions/definitions/positioning.py`**

| Action | Registry Key | Prerequisite | Notes |
|--------|-------------|--------------|-------|
| `MoveToPositionAction` | `move_to_position` | `CombatMovementPrerequisite` (#4607: in an active encounter, only while DECLARING and with a hop left; the move spends one, or the crossing cost over a wall, #4663: "That crossing takes N hops; you have M left." when short) | Dispatched with `ActionRef(registry_key="move_to_position", position_id=<pk>)`; surfaced via `get_player_actions`. Where the walk is refused and one of her Blinks sources reaches the place, it blinks instead (#5019, #5066, see "Blinking"). A wall crossed by climbing, leaping or phasing is one use of the source that gives that way (`_pay_for_crossing`) |
| `TakeFlightAction` | `take_flight` | `CombatMovementPrerequisite` + `CanFlyPrerequisite` ("You cannot fly." without FLIES among her traversals, "You are already in the air.", "A roof is in the way." under a roofed position) | #4663. Calls `enter_aerial`; spends one hop in a DECLARING round; no kwargs. Taking off is one use of her flying source (#5066: a technique's cast, else physical fatigue in a fight); flying from place to place after is free. The move list offers "Take flight" to a ground flier |
| `LandAction` | `land` | `CombatMovementPrerequisite` + `AirbornePrerequisite` ("You are not in the air.", "A roof is in the way." over a roofed anchor) | #4663. Calls `leave_aerial`; one hop in a DECLARING round; no kwargs |
| `PassHeldGroundAction` | `pass_held_ground` | `CombatMovementPrerequisite` | #4663. Kwargs `position_id`, optional `approach_id`. Rolls to get past the enemy holding an adjacent place (see "Held ground" below); costs what a walk to that place costs (1 hop, or the crossing cost over a wall) and is refused with fewer hops left |
| `PerformStuntAction` | `perform_stunt` | `CombatMovementPrerequisite` | #4675. Kwargs `feature_id`, `position_id` (destination), optional `approach_id`. Rolls the feature's challenge from the feature's own place; one hop in a declaring round, a miss included; see "Features and stunts" |
| `GMAttachFeatureAction` / `GMDetachFeatureAction` | `gm_attach_feature` / `gm_detach_feature` | none (gate `_actor_may_gm_place` in `execute`) | #4675. Attach takes `position_id`, `feature_type_id`, optional `square_x`/`square_y`; detach takes `feature_id` |
| `TakePositionAction` | `take_position` | none | Voluntary entry for an UNPLACED actor; dispatched with `ActionRef(registry_key="take_position", position_id=<pk>)`; surfaced via `get_player_actions` for PRIMARY/FEATURE positions only (#2005) |
| `GMPlaceInPositionAction` | `gm_place_in_position` | none (gate is in-body, not a `Prerequisite`) | Staff OR active-scene GM (mirrors `_actor_may_gm_battle`; no active scene means staff-only) — wraps the unchecked `place_in_position`. `ActionRef(registry_key="gm_place_in_position", position_id=<pk>, target_object_id=<ObjectDB pk co-located with actor>)` (#2005) |
| `SetTheStageAction` | `set_the_stage` | `MinimumGMLevelPrerequisite(GMLevel.STARTING)` (staff bypass preserved, #2117) | Dispatched with `ActionRef(registry_key="set_the_stage", blueprint_id=<pk>, replace=False)`; surfaced via `get_player_actions` when the room's `RoomProfile.default_blueprint` is set. `ActionRef` carries a `blueprint_id` field for this. |

The `_set_the_stage_actions(character)` helper in `src/actions/player_interface.py` surfaces one quick-action using the room's `default_blueprint` for any actor who passes `MinimumGMLevelPrerequisite(GMLevel.STARTING)` (STARTING-tier GM trust or higher, staff bypass preserved, #2117) — the same gate `SetTheStageAction` itself enforces, so a caller who can see the quick action can always execute it.

**`_gm_place_in_position_actions(character)` (#3385)** — the analogous adapter for
`GMPlaceInPositionAction`, wired into `get_player_actions()` alongside
`_set_the_stage_actions`. Returns `[]` when `character.location is None` or
`_actor_may_gm_place(character)` (imported directly from `actions.definitions.positioning`)
is `False`; otherwise emits one `PlayerAction` per `Position` in the room, each
`ActionRef(registry_key="gm_place_in_position", position_id=<pk>)` — deliberately no
`target_object_id` on the ref, since `_dispatch_registry` merges caller-supplied `kwargs`
(including `target_object_id`) before overlaying `ref.position_id`, so the web UI supplies
the target at dispatch time.

### Telnet [BUILT & WIRED]

**`src/commands/positions.py`** — `CmdPosition` (`position`, #2005), the telnet face of the
position graph, mirroring `CmdPlaces`' shape:

- Bare `position` — lists the caller's current room's staged positions with their kind,
  occupants, and ADJACENT-reach adjacency (via `room_position_adjacency`), or reports
  `"This room has no positions staged."` when the room has none.
- `position <name>` — resolves a `Position` by name scoped to the caller's room
  (case-insensitive exact match, falling back to a unique prefix match) and calls
  `TakePositionAction().run(caller, position_id=...)` when the caller is unplaced
  (`position_of(caller) is None`), else `MoveToPositionAction().run(caller, position_id=...)`.
  Ineligible-kind, non-adjacent, and gated/immobile failures surface the action's own
  `ActionResult.message` verbatim (no separate telnet error copy).
- `position/fly`, `position/land` (#4663): dispatch `TakeFlightAction` / `LandAction`.
  `position/pass <name>` (#4663): resolves the place with `resolve_position_by_name` and
  dispatches `PassHeldGroundAction` (no `approach_id`: the best matching approach is rolled).
- `position/place <target>=<position name>` (#3385) — dispatches `GMPlaceInPositionAction`.
  `<target>` resolves via `self.caller.search(target_name, location=self.caller.location)`
  (co-located search only); `<position name>` resolves via the shared
  `resolve_position_by_name` helper (`commands/utils/gm_resolution.py`) — the same one bare
  `position <name>` uses. No gate in the command itself — the Action re-checks
  `_actor_may_gm_place` server-side regardless of what a forged dispatch claims.

Registered in `commands/default_cmdsets.py` alongside `CmdPlaces`.

**`src/commands/encounter.py`** — `CmdEncounter add [tier=<tier>] [pool=<number>]
[level=<number>] [<position>=]<name>` (#3385, level #5405, forms #5350)
takes a position name before the equals sign, found by exact name in the room by the same
`PositionHere` input `CmdPosition` reads, and forwarded as `position_id` to `AddOpponentAction` —
closing telnet's gap with the web `AddOpponentDialog`, which has taken a position since #2005.

### Shared Serializers [BUILT & WIRED]

**`src/world/areas/positioning/serializers.py`** — imported by both combat and scenes layers:

| Serializer | Output |
|------------|--------|
| `PositionSummarySerializer` | `{id, name}` |
| `PersonaPositionSerializer` | `{persona_id, position: {id, name} | null}` |
| `PositionAdjacencyItemSerializer` | `{position_id, adjacent_position_ids: [int]}` |
| `PositionNodeSerializer` | `{id, name, kind, elevation_anchor_id, layout_x, layout_y, rampart_element, rampart_integrity, rampart_max_integrity, rampart_crack_state, is_roofed, screens_ranged, area_x, area_y, area_w, area_h, terrain_name, terrain_art_url, features}` — tactical-map node shape (#2006; rampart fields added #2209, all four `None` when uncovered) |
| `PositionEdgeSerializer` | `{position_a_id, position_b_id, is_passable, flight_ward_level, gating_challenge_name, integrity, max_integrity}` — tactical-map edge shape (#2006; wall integrity added #4606, `None` when indestructible) |

### Scene API Extension [BUILT & WIRED]

`SceneDetailSerializer` (`src/world/scenes/serializers.py`) exposes fields on the scene detail endpoint:

| Field | Type | Content |
|-------|------|---------|
| `positions` | `[{id, name}]` | All positions in the scene's room |
| `position_adjacency` | `[{position_id, adjacent_position_ids}]` | ADJACENT-reach adjacency map |
| `persona_positions` | `[{persona_id, position}]` | Per-participant position (null if unplaced) |
| `position_nodes` | `[PositionNode]` | Full tactical-map graph nodes for the scene's room, via `position_graph(obj.location)` (#2006) |
| `position_edges` | `[PositionEdgeInfo]` | Full tactical-map graph edges for the scene's room, via `position_graph(obj.location)` (#2006) |

### Combat API Extension [BUILT & WIRED]

`EncounterDetailSerializer` (`src/world/combat/serializers.py`) exposes the same two graph fields on the combat encounter detail endpoint, sourced from `position_graph(obj.room)`:

| Field | Type | Content |
|-------|------|---------|
| `position_nodes` | `[PositionNode]` | Full tactical-map graph nodes for the encounter's room (#2006) |
| `position_edges` | `[PositionEdgeInfo]` | Full tactical-map graph edges for the encounter's room (#2006) |

`Participant.current_position` / `Opponent.current_position` (both `PositionSummarySerializer` — `{id, name} | null`) locate each combatant on the graph; unlike the scene side's `persona_positions` list, combat tracks position directly on the participant/opponent row.

### Frontend [BUILT & WIRED]

- `TacticalMap` (`frontend/src/areas/components/TacticalMap.tsx`) — shared read-only `@xyflow/react` canvas rendering a Position graph: occupant avatars per node (`PositionMapNode.tsx`), edges styled by passability/gating (`edgeStyle`; a conjured wall's label carries its strength, "Conjured Barrier 7/12", #4606), click-to-move via the caller-supplied `moveActions`/`onDispatchMove`. Auto-layout (`tacticalLayout.ts`'s `computeTacticalLayout`, a pure BFS-ring placement) is used per-node when `layout_x`/`layout_y` are both null; explicit cosmetic coordinates take precedence. Dragging is disabled — coordinate authoring is out of scope for #2006. The canvas opens with `fitView` and a `minZoom` of 0.1 (React Flow's default floor of 0.5 stopped the fit at half scale, so a room wider than twice the sidebar never fit, on open or from the fit button, #4641). `PositionMapNode` also renders a rampart ring overlay when a node carries `rampart_element` (#2209): solid border when INTACT, dashed when CRACKED, faint pulsing dashed when CRUMBLING, colored by element (stone=slate, wind=sky, fire=orange, thorn=green, neutral fallback for unrecognized elements), with a `title` tooltip (`"Stone Rampart 18/24"`). Optional `onGMPlace?: (positionId) => boolean` prop (#3385) — consumed in `handleClick` right after the #2206 `onPickPosition` cast-targeting hook and before move-dispatch; a `true` return consumes the click. **Tactical overlays (#3555):** each occupant avatar can carry `marks` (`OccupantMark {kind: 'locked' | 'covering' | 'covered', title}`), rendered as small titled glyphs on the avatar, and every occupant of a node with a rampart gets a behind-cover glyph derived from the node's own `rampart_element` (a `Rampart` is deleted at zero integrity, so present means still cover). An optional `links?: OccupantLink[]` prop (`{id, positionAId, positionBId, label}`) draws an animated rose overlay edge (`link-<id>`) between two positions; a same-position pair draws no edge since both marks already sit on one node. `CombatTacticalMap` builds both from `EncounterDetail.engagement_locks` (both sides marked, link between their positions) and `current_round_actions` rows with `maneuver: 'cover'` (coverer and covered ally marked; visibility is whatever the backend's covenant/GM scoping already returns). `SceneTacticalMap` passes neither.
- `SceneTacticalMap` (`frontend/src/scenes/components/SceneTacticalMap.tsx`) — non-combat wrapper; builds `occupantsByPosition` from the scene's `persona_positions`, renders nothing when the room has no positions. Replaced the old `RoomPositionsPanel` text-list UI (#2006). GM-place picker (#3385): when `gm_place_in_position` `PlayerAction`s are present in the scene's available actions (the same "am I GM" signal `setTheStageAction` already uses — no separate prop), a "Place" toggle + target `<select>` appear above the map; targets are built from `persona_positions`' co-located personas via `character_sheet` (the persona's character ObjectDB pk); selecting a target and clicking a node dispatches `gm_place_in_position` with `target_object_id` in the kwargs.
- `CombatTacticalMap` (`frontend/src/combat/components/CombatTacticalMap.tsx`): combat wrapper; builds `occupantsByPosition` from `Participant.current_position`/`Opponent.current_position` instead of `persona_positions`. Since #4670 it renders `BattleMap` (an SVG, not `TacticalMap`) and is the main view of a fight: `CombatMainMap` mounts it in the wide column of `SceneDetailPage` and `GamePage` while an encounter is on, and `CombatRail` keeps only "Turn" (and "GM" for a scene GM). `CombatRail` renders in-scene on `/scenes/:id`, not a dedicated route (#2197). Same GM-place picker as `SceneTacticalMap` (#3385); targets are built from `encounter.participants` (`character_sheet_id`) and `encounter.opponents` (`objectdb_id`), both already on `EncounterDetail`.
- While an encounter is active `SceneDetailPage` does not mount `SceneTacticalMap`, so
  `CombatTacticalMap` is the page's only map (#3557, ADR-0274). It takes `sceneId` and draws
  the scene's non-combatant personas as dimmed bystanders.
- `MovementActions` — shared component (extracted from combat; lives in `frontend/src/combat/components/`); renders adjacent-position move buttons (a non-map fallback list still used elsewhere). Since #4663 it lists every move entry `roundActionHelpers.isMoveAction` admits (`move_to_position`, `take_flight`, `land`, `pass_held_ground`), keyed by `registry_key` and position (a step and a pass roll can name the same place), shows each entry's note (e.g. "Held by Bandit: you'd stop there.", a pass's approach) and toasts the result's message on success. `hopsLeftLine` finds the "N hops left this round." line on any move entry. On the map a click on a held place takes the plain step; the pass roll stays a panel choice.

### Features and stunts [BUILT & WIRED] (#4675, slice 3 of #4651, ADR-4675)

A place can hold a feature (a chandelier, a rope, a balcony rail). A character in that place
can use it to reach another place with a roll. A stunt moves a character; it is not a wall
crossing and it changes no hop cost or held-ground rule.

**Models** (`world/areas/positioning/models.py`, migration 0298).
- `FeatureType`: the catalog staff author in admin (`FeatureTypeAdmin`). `name` (unique), `art`
  (FK to `Media`, null allowed, `SET_NULL`), `reach` (`FeatureReach`) and `challenge_template`
  (FK to `ChallengeTemplate`, `PROTECT`). The template decides who can use the feature (its
  approaches, matched to capabilities) and what a miss costs (its consequences).
- `FeatureReach` (`constants.py`) has four values. `ADJACENT`: any place joined to the
  feature's place by an edge, passable or not, so a swing goes over a wall; aerial places are
  left out. `ANY_PLACE`: every non-aerial place in the room except her own. `SAME_TYPE`: other
  places that hold a feature of the same type. `ELEVATED_ADJACENT`: neighbours of kind
  `ELEVATED`.
- `PositionFeature` (live): `position` FK (`CASCADE`), `feature_type` FK (`PROTECT`),
  `square_x`/`square_y`. `BlueprintFeature` is the same on a `BlueprintPosition`. The square is
  both numbers or neither (`position_feature_square_both_or_none`,
  `blueprint_feature_square_both_or_none`). `clean()` refuses a square on a place with no drawn
  area ("... has no drawn area, so a feature there cannot sit on a square.") and a square outside
  the place's area ("That square is outside <place>."). A blueprint feature whose area shrank
  later is tolerated and drawn at the area corner.
- `Position.features_cached` is a `PrunedCachedProperty` (the `to_attr` of the prefetch the
  position nodes use, ADR-0263), dropped by `invalidate_position_graph_caches` and by a
  feature's own save and delete.

**Services.**
- `instantiate_blueprint` copies each `BlueprintFeature` to a `PositionFeature` in one bulk
  insert; `replace=True` removes the old places and their features.
- `attach_feature(position, feature_type, *, square=None)` runs `full_clean`, saves and
  invalidates the room's graph caches. `detach_feature(feature)` deletes and invalidates.
- `stunt_options(character, *, with_cards=False) -> list[StuntOption]` (`positioning/stunts.py`,
  `StuntOption` in `positioning/types.py`): one option per feature in her own place and per
  destination its reach allows. The approach is the strongest one on the feature's challenge
  template that she holds a capability for (value above 0, ties by approach pk). She sees no
  stunt when she has no capability for any approach. With `with_cards`, each option carries a
  check card previewed against the template's severity; without it `check_card` is `None`.
- `perform_stunt(character, feature, destination, approach=None) -> StuntOutcome`: re-checks
  the stunt (the feature is in her place, the destination is within reach, the approach is one
  she qualifies for; otherwise `PositionError("You can't do that from here.")`), mints a
  one-shot challenge instance in the room, rolls it, deactivates it, and moves her unless she
  missed. All in one transaction. `StuntOutcome` is `CLEAN` (success level above 0), `PARTIAL`
  (0) or `MISSED` (below 0, or no roll). A clean or partial stunt moves her with
  `force_move_to_position`, which clears the square (the map arranges the token). A miss leaves
  her where she was and the template's consequences for the outcome have already applied.

**Actions** (`actions/definitions/positioning.py`).
- `perform_stunt` (`PerformStuntAction`, `CombatMovementPrerequisite`): kwargs `feature_id`,
  `position_id` (the destination), optional `approach_id`. In a declaring round it spends one
  hop, a miss included. Landing in ground an enemy holds stops her there, as any ground move
  does (`_stop_in_held_ground`: "You are stopped by Bandit."). The room is told by persona name.
  Outside a fight it moves her with no hop.
- `gm_attach_feature` (kwargs `position_id` in the actor's room, `feature_type_id`, optional
  `square_x`/`square_y`) and `gm_detach_feature` (kwargs `feature_id`). Both are gated inside
  `execute` by `_actor_may_gm_place` (staff or the active scene's GM).
- The available-actions list carries one `perform_stunt` entry per option ("<Feature> to
  <Place>", note "<approach> - <difficulty label>") and, for a GM, one "Add feature" entry
  (`gm_attach_feature`, no place on the ref). There is no detach entry in the list.
- Telnet: bare `position` appends "; features: <names>" to each place; `position/stunt
  <feature> to <place>` runs the first matching option.

**Payload and endpoint.**
- Each `position_nodes` entry (scene and encounter) carries `features[]`:
  `{id, name, art_url, square_x, square_y}` (`PositionFeatureInfo`,
  `PositionFeatureSerializer`). The query count does not grow with the number of features.
- `GET /api/areas/feature-types/` (`FeatureTypeViewSet`, `world/areas/views.py`): read-only,
  `IsAuthenticated` and `IsGMOrStaff`, filter by `reach` and `search`, 100 per page (up to
  200). Rows are `{id, name, reach, art_url}`. It feeds the GM control.

**Frontend.** `battleMapFeatures.tsx` draws the feature layer on `BattleMap`: after the routes,
before places and tokens, pointer events off so squares stay clickable. Art is clipped to one
square (or to the place's ring with the initial when there is no art). A feature with no square,
or one outside the area, sits on the area's top row from the right. Aerial places group by their
anchor's area. Names show through `<title>` only. `MovementActions` keys each entry
`<registry_key>-<position>[-feature_id][-approach_id]`, so two stunts to one place do not
collide, and lists stunts beside moves. `isMapOnlyAction` (`combat/roundActionHelpers.ts`)
hides registry entries that carry `position_id` or `feature_id`, and `gm_attach_feature`, from
the generic buttons of `ActionPanel` and `ActionAttachment`. `fetchAvailableActions` asks for
`page_size=100` so a big room's GM tools stay on the first page. `GMFeatureControls.tsx` (in the
GM tab) picks a place, a feature type and an optional square and dispatches the attach entry;
each feature has a Remove button that dispatches `gm_detach_feature`. It shows "Feature types
could not be loaded." when the list call fails.

**Rulings.** NPCs do not use features: NPC movement is `CreatureTraversal` based, not
capability based. There is no prone condition in code: a miss is whatever consequences the
template authors. A feature is used from the place it stands in. A miss still spends the hop,
since it was an attempt.

Journeys: `src/integration_tests/test_features_and_stunts_journeys.py` and the feature cases in
`test_battle_map_drawing_journeys.py`.

### Movement by capability and held ground [BUILT & WIRED] (#4663, slice 2 of #4651)

**Player traversal** (#4663, reworked by #5066, ADR-5066). A player character's ways of moving
come from the four layers, not from the capability row. Each `Application` with a `way_of_moving`
(Climbs, Leaps, Flies, Blinks, Phases) says what a matching source lets her do on her turn; one
with `dodges` lets her dodge automatically (`docs/systems/COMBAT_DEFENSES.md`). A source matches
when it raises the application's capability above its `innate_baseline` and carries the
application's required effect property (`source_matches_application`): a technique by its own
`Technique.properties`, a condition by its template's and current stage's properties; trained
ability, species and distinctions carry none. So a technique marked `aerial` that grants
`traversal` flies, one marked `teleport` blinks, on any gift. `matched_movement` lists the pairs;
`player_traversals` is WALKS plus each matched turn-move way. The roll for a wall's gating
challenge is unchanged; what changed is that a climber, leaper or phaser's crossing is priced and
offered: the move list gives "Climb over to X (N hops)" for a gated edge she can cross, and "Move
to X (blocked: ...)" stays for a mover who cannot. A wall crossed only by a power (climbing,
leaping, phasing) is one use of the source that gives that way (`_pay_for_crossing`). Taking off
and landing are `take_flight` and `land`; both refuse under a roof, as `edge_crossing_cost` does,
and taking off is one use of her flying source.

**Phasing** (#5066). `CreatureTraversal.PHASES` crosses, at one hop, a wall whose active gating
challenge's template carries the target property of a Phase Through application (`solid` in the
example; `_phases_through`), and nothing else: a hard seal with no challenge stays shut. It is a
player-only way of moving like Blinks (`PLAYER_ONLY_TRAVERSALS`).

**One use, one cast** (#5066). Every use of a movement power (a dodge, a blink, a wall phased or
climbed, a take-off) goes through `use_movement_source`
(`world/combat/services/movement_use.py`). With a technique source it is a `use_technique` cast of
that technique, in a fight or out of one: its own anima cost, paid through the deficit and
Soulfray path, its own cast check rolled unopposed, and its power plus the round's related pulls.
The roll sets the use's strength (`scaled_strength`: the grant's value at that power, raised by
`MovementConfig.strength_per_success_level_percent` per success level above a bare success; a
failure gives none), and the strength sets how far she reaches through the shared bands
(`reach_for_strength`: `MovementConfig.reach_neighbour_at`, `reach_two_places_at`,
`reach_anywhere_at`). Out of a fight the normal cost path applies her out-of-combat control, so
most uses are free until intensity brings the cost back; there is no separate free blink. Any
other source pays `MovementConfig.dodge_fatigue_cost` physical fatigue in a fight and nothing
outside one, and its strength is its value. Nothing lasts past the use: the standing capability is
never raised (ADR-0248 stands).

**Blinking** (#5019, #5066). `CreatureTraversal.BLINKS` crosses edges as a walker does, and on her
turn it also lets her move straight to any place one blink reaches
(`reachable_landings(current, reach, way=BLINKS)`), crossing no edge, so walls, seals and enemies
between do not matter. Her own place is excluded, she stays in her layer (a grounded blinker
reaches ground places, an airborne one places in the air; taking off and landing stay their own
moves), and the air over a roofed place stays closed. The move list offers the places her Blinks
sources reach at their standing strength (`turn_movement_sources`, `blink_landings`), labelled
with what one use costs now (`movement_use_cost`: "Blink to X (4 anima)", "Blink to X (1
fatigue)", or plain "Blink to X" when it costs nothing). `MoveToPositionAction` walks wherever
`check_move_to_position` passes and blinks only where it refuses and a blink reaches
(`blink_source_to`, `_blink`). The blink is one use of its source: her roll decides the reach,
she lands on her choice when it is in reach, else at the reachable place nearest it, and a failed
roll leaves her in place, paid. In a declaring round it also costs one hop; it is not a reaction,
so it leaves `reactions_used` alone. **Lack of anima never greys out or refuses a blink** (owner
ruling 2026-11-08): the cast overspends into Soulfray, exactly as an unaffordable cast does, and a
technique blink carries her current Soulfray stage warning (`PlayerAction.soulfray_warning`),
which the move list shows under the button, never as a block. Landing in held ground stops her as
any entry does. The room is told "<name> blinks to X.". Telnet `position X` blinks the same way. A
bestiary entry's `traversal` excludes Blinks and Phases (`NPC_TRAVERSAL_CHOICES`): NPCs do not
blink or phase.

**Held ground** (`world/combat/services/held_ground.py`). In a live encounter a place is held
against a mover when a ready enemy stands in it: for a PC, the places of ACTIVE ENEMY opponents;
for an ENEMY opponent, the places of ACTIVE participants who can act plus ACTIVE ALLY opponents;
for an ALLY opponent, ACTIVE ENEMY opponents (by stored `allegiance`). The mover's own place is
never held against her, so starting in held ground and leaving costs a normal hop.
`held_position_ids_against(mover)` returns the set; `encounter_holds(encounter)` returns an
`EncounterHolds` read once per planning pass, from which `against_opponent(opponent)` derives an
opponent's set. A player character is stopped however she moves on the ground (walking, climbing or leaping),
and her way past is the pass roll; only NPCs skip the roll, so an NPC walker or climber stops
and an NPC flier or leaper passes. Entering a held place stops her: a PC's `hops_used` becomes `hops_for(sheet)` and she is told "You are stopped
by <name>.". She is not stopped by ground held below her while she is in the air; landing in
a held place is an entry and stops her like any other. NPC routing uses
`routing_profile(opponent, holds)` (the opponent's `MovementProfile` with `stop_at` filled by
`npc_stop_at`), so `find_path`, `path_costs_from` and the tactics ladder treat a held place as
the end of a route. A walker whose every route is closed by held ground this round walks the
unheld route up to the first held place and goes on next round. Planning and resolution read the
same holders: `encounter_holds` takes the planning pass's PCs (`NpcRoundContext.active_participants`)
or, at resolution, the same filter (`npc_targeting._targetable_participants`: able to act and not
intangible). `held_place_holders(mover)` names who holds each place held against a PC; the move
list's "Held by <name>: you'd stop there." note (on a step and on a climb or leap alike) and
telnet's bare `position` listing ("; held by <name>") read it.

**The pass** (`world/combat/services/held_ground_pass.py`). `MovementConfig` is a singleton
(pk 1, `cached_singleton()`, admin under combat) whose `held_ground_challenge` is the
`ChallengeTemplate` rolled to get past held ground; with no row or no template no pass is
offered. `pass_choices(actor)` pairs each approach on the template whose capability the actor
holds with her strongest source for that capability, best value first; `pass_options(actor,
target)` adds the held check. `attempt_pass(actor, target, *, approach_id)` checks everything
first (live fight, the walk check `check_move_to_position`, template present, place held,
capability, approach), then inside one transaction mints the challenge instance against the
holder, resolves it with the chosen source, deactivates it, and moves her with
`force_move_to_position`. Outcome by success level: above 0 `CLEAN` ("You get past <name>."),
0 `PARTIAL` ("You get past <name>, but not cleanly."), below 0 or no check result `STOPPED`
("<name> stops you."; she is in the held place with no hops left, as after a plain walk in).
Constants: `HeldGroundPassOutcome` and the `HELD_GROUND_*` messages in
`world/combat/constants.py`; result types `PassOption` and `PassResult` in `combat/types.py`.
Refusals, in check order: "There is no fight here to get past anyone in.", the walk check's own
message, "There is no way past them.", "No one holds that place.", "You have no way past them.",
"You cannot get past them that way.".

**Authoring the pass template** (staff, `ChallengeTemplate` in admin, then set it on
`MovementConfig`). Give it an approach for each capability that should get past (acrobatics,
a flight capability, and so on). The partial outcome's consequence is whatever the template's
partial effect authors, and the challenge instance targets the holder, so a `DEAL_DAMAGE`
effect meant to hit the roller must have its target set to `self`; left on the target it
damages the holder. A `DEAL_DAMAGE` at or above `sudden_harm_interpose_threshold` (10) can be
held for an Interpose beat instead of applying at once.

**Capability sources.** `CapabilitySourceType.MODIFIER` (`world/mechanics/constants.py`):
`_get_modifier_sources` (`world/mechanics/services.py`) turns a sheet's `CharacterModifier`
rows on a capability target into one source per capability, summing live rows
(`CharacterModifierQuerySet.active()`: `expires_at` null or in the future, the one expiry rule
`get_effective_capability_value` shares). `get_available_actions` keeps one action per approach,
the one from the strongest source (`_strongest_source_per_action`, ranked by
`(prerequisite_met, value)`), so a technique and a trait that reach the same approach offer
one entry carrying the higher value.

Journeys: `src/integration_tests/test_moving_by_capability_journeys.py`,
`test_holding_ground_journeys.py`, `test_crossing_a_wall_journeys.py`; fuzz in
`integration_tests/fuzz/test_path_service_fuzz.py`.

### The battle map drawing [BUILT & WIRED] (#4670, slice 1 of #4651, ADR-4670)

The combat map is a drawing of the position graph. The place is still the rule: hops, held
ground, walls and reach read places and edges, never squares. Nothing below changes a roll,
a cost or a reach.

**Columns** (`world/areas/positioning/models.py`, migration 0297).
- `PositionNodeBase.area_x`, `area_y`, `area_w`, `area_h` (`Position` and `BlueprintPosition`):
  the rectangle a place is drawn as, in map squares. All four are set or all four are null,
  and a set width and height are at least 1 (`_area_constraint`, one `CheckConstraint` per
  table). A place with no area is drawn as a derived 3x2 area at its layout point by the
  frontend (`battleMapLayout.ts`), and takes no square.
- `PositionNodeBase.terrain`: FK to `MapTerrain`, null allowed, `SET_NULL`.
- `MapTerrain` (`name` unique, `art` FK to `Media`): a named ground look staff author in admin
  (`MapTerrainAdmin`, `world/areas/admin.py`). It is drawing only: no rule, roll or cost reads
  it.
- `ObjectPosition.square_x`, `square_y`: the square a token stands on inside the place's area.
  Both set or both null (`object_position_square_both_or_neither`). Null means the map arranges
  the token itself.
- `instantiate_blueprint` copies `area_*` and `terrain` from each `BlueprintPosition` to the live
  `Position`.

**Services** (`world/areas/positioning/services.py`).
- `validate_square(position, square, *, mover)` refuses a square the mover cannot stand on:
  "{place} has no squares to pick." (the place has no area), "That square is outside {place}.",
  "Someone is standing there." (another `ObjectPosition` holds it; the mover's own row is
  excluded).
- `place_in_position`, `take_position` and `move_to_position` take an optional `square`,
  validated before the commit. `_commit_position` stores it. Any move without a square clears
  the stored square, so a plain move never leaves a stale one.
- `step_to_square(objectdb, square)` stands the actor on another square of the place she
  already holds. It costs no hop and works in any phase. It needs the actor to be placed
  ("You aren't standing anywhere.") and able to move (`_can_move`, so a rooted or defeated actor
  cannot re-tile).
- `square_of(objectdb)` reads the stored square from the loaded `object_position`.

**Actions** (`actions/definitions/positioning.py`). `MoveToPositionAction` and
`TakePositionAction` accept `square_x` and `square_y` kwargs (both or neither, else "Pick a
square with both coordinates."; `MoveToPositionAction` validates the square before it spends a
hop). `StepToSquareAction` (key `step_to_square`) is dispatched by registry key from the map and
is not in the available-actions list. Squares have no telnet verb.

**Payload fields.**
- Each `position_nodes` entry (`PositionNodeSerializer`, scene and encounter): `area_x`,
  `area_y`, `area_w`, `area_h`, `terrain_name`, `terrain_art_url` (the terrain art's Cloudinary
  URL).
- Encounter `participants[]` and `opponents[]`: `current_square` (`{x, y}` or null).
- Encounter `held_positions[]`: `{position_id, holder_names}` for each place a ready enemy
  holds (`held_ground.enemy_held_places`). The same for every viewer, since the holders stand
  in plain sight.
- Scene `persona_positions[]`: `square_x`, `square_y` beside `position`.

**Frontend.** `BattleMap` (`frontend/src/combat/components/BattleMap.tsx`, pieces in
`battleMapPieces.tsx`, palette in `combat/battleMapPalette.ts`) is a plain SVG: place areas over
tiled terrain art, a grid, gated and impassable routes with labels, lock links, rampart rings,
held places tinted with "Held by ...", and tokens on squares. `battleMapLayout.ts` places
derived areas (`placeAreas`), fills token squares (`tokenSquares`, an occupant without a stored
square gets a free one) and computes the viewBox. A click on a square in the viewer's own place
dispatches `step_to_square`; a click on a square in another place dispatches the move with
`square_x`/`square_y`. A place with no area moves without a square.

Journeys: `src/integration_tests/test_battle_map_drawing_journeys.py`.

### Rampart — Living Barriers [BUILT & WIRED] (#2209, epic #2040 decision 3)

A `Rampart` is a projected barrier entity covering a single `Position` — see ADR-0125 for
why it's a position-anchored entity (one shared integrity pool, map-renderable crack state,
a WARD-Clash meter subject, faction-blind coverage matching ADR-0109) rather than a
`ConditionInstance` applied per-bearer. Models + services above; the cross-app pieces:

- **Interception (combat-owned).** `world.combat.services.apply_rampart_interception`
  resolves the target's `Position`, looks up its `Rampart` (`rampart_at`), and — unless a
  WARD `Clash` is already ACTIVE and bound to it (the no-double-drain rule) — chips
  `integrity` via `damage_rampart`. It runs at the very top of both damage-application
  seams, **before** the `DAMAGE_PRE_APPLY` event emits: `apply_damage_to_participant`
  (PC target) and `_resolve_opponent_pre_apply` (NPC/summon target). Firing order:
  **Rampart → personal reactive interceptors (force-field/reflect/blink) → Guardian
  reactions.** `chip = max(1, damage - resist)` (min-1 floor — a barrage always cracks a
  rampart eventually); overflow beyond remaining `integrity` passes through to the normal
  pipeline. A melee strike against a MELEE_RETALIATION (Fire) profile burns the NPC striker
  back for `signature_value`; GRASPING (Thorn) is handled at the forced-move landing seam
  instead (`force_move_to_position`), not here.
- **Strike delivery** (`StrikeDelivery`: MELEE/MISSILE, `world/combat/constants.py` — also
  the field the wind-as-mechanic combat consumer reads, #1555/ADR-0129, see
  [combat.md](combat.md#damage)) and `is_area` (`targeting_mode != SINGLE`) feed
  a Wind (MISSILE_WARD) profile's resist adjustment: bonus against MISSILE, penalty against
  area strikes.
- **WARD Clash meter sync.** `Clash.rampart` (nullable FK) binds a sustained-attack WARD
  clash to the covered position's `Rampart`; `world.combat.clash._sync_rampart_progress`
  mirrors each round's progress delta onto `rampart.integrity` via the same
  `damage_rampart` seam (a decrease drains it; an increase strengthens it, capped at
  `max_integrity`), so interception and clash-progress never drift apart.
- **Palette content** (`world.magic.effect_palette_content.ensure_rampart_content`) seeds
  the four elemental `RampartElementProfile` rows (Stone/seal_edges, Wind/missile_ward,
  Fire/melee_retaliation, Thorn/grasping) with their `RampartElementResistance` rows, plus
  one "Raise Rampart (\<Element\>)" Technique + FlowDefinition + TriggerDefinition + marker
  `ConditionTemplate` per element (Thorn also seeds the "Entangled" condition its GRASPING
  behavior applies). `raise_rampart_on_condition`
  (`world.magic.services.effect_handlers`) is the `CONDITION_APPLIED` adapter that reads
  the cast destination and calls `raise_rampart`.
- **Lifecycle.** `expire_rampart_rounds`/`teardown_ramparts` ride the same per-round tick
  and scene-end teardown as conjured obstacles (`world.vitals.services`,
  `world.scenes.scene_admin_services`).

### Exceptions

```python
from world.areas.positioning.exceptions import PositionError, PositionTransitionError
```

`PositionTransitionError` (subclass of `PositionError`) carries `user_message` for move failures; actions surface it directly.

### Aerial and Chasm Vertical Layer [BUILT & WIRED]

**`src/world/areas/positioning/services.py`**

The vertical layer adds a two-tier depth model on top of the ground graph.

**AERIAL layer (flight):**

Each non-AERIAL position in a room has an AERIAL twin named `"Above <name>"` with
`elevation_anchor` pointing to its ground counterpart.  Vertical edges connect each ground
position to its twin.  Horizontal edges in the aerial layer mirror the ground adjacency graph
but are all passable and ungated, so airborne objects fly over walls, locked gates, and chasm
edges that would block ground movement.

| Function | Summary |
|----------|---------|
| `materialize_aerial_layer(room)` | Build the full AERIAL twin graph over every ground position (idempotent; no-op when already present). Ends by dropping every in-room position's cached edge lists (`invalidate_position_graph_caches`), so a map or route read after it sees the new edges (#4607) |
| `teardown_aerial_layer(room)` | Delete all AERIAL positions in the room (cascades edges + occupancy); called when the last airborne occupant lands |
| `enter_aerial(objectdb)` | Move `objectdb` to the AERIAL twin above its current ground position; materializes the layer if needed, and draws a twin (a vertical edge plus aerial edges over neighbours whose edge does not block flight) for a ground position staged after the layer was built (#4663, `_aerial_twin`); sets the `"aerial"` `ObjectProperty` on the object |
| `leave_aerial(objectdb)` | Return `objectdb` to its `elevation_anchor` ground position; clears the `"aerial"` property; tears down the layer when no AERIAL node retains occupants. The voluntary, soft landing |
| `ground_flier(objectdb, *, allow_catch=True, source_character=None) -> int \| None` | `plummet.py`, #4608. Knock a flier out of the air: no-op unless it stands on an AERIAL position; clears the `"aerial"` property and hands it to `begin_plummet` from there, so it falls (catch window for a character with someone present; `allow_catch=False`, a combat opponent, lands at once). Returns the impact damage when the fall resolved in the call. `REMOVE_FLIGHT` calls it; for an opponent the handler applies the returned damage to its health (`apply_damage_to_opponent`, fall damage type, soak bypassed) |

The `"aerial"` `Property` (value=1) is the runtime tag: while present, `objectdb` is
airborne.  `AerialPropertyFactory` in `src/world/mechanics/factories.py` provides the
seed/test factory for this property row (get-or-create by name).

**CHASM (below-ground vertical drop):**

A `CHASM` position is a below-ground region reached by falling.  Its `elevation_anchor`
points to the ground position above it.  Entering a CHASM — via a consequence effect or a
direct `force_move_to_position` — calls `maybe_emit_fall`, which emits `EventName.FELL`
(`FallEvent(faller, position, source_character)`) into the reactive layer.
`source_character` is who sent the faller down (`None` for their own step), and the
Plummeting condition and the impact damage carry it (#5664).

| Function | Summary |
|----------|---------|
| `maybe_emit_fall(objectdb, position, *, source_character=None)` | Emit `EventName.FELL` when `position.kind == CHASM`; idempotently installs the room-owned `fall_to_plummet` trigger first (so the consumer is always present at the fall choke point), then emits. Returns `True` if the event was emitted, `False` otherwise |

**FELL consumer (`world/areas/positioning/plummet.py`, #1228).** A room-owned system
trigger (`fall_to_plummet`, `source_condition=None`) dispatches `EventName.FELL` to
`begin_plummet_handler` via a CALL_SERVICE_FUNCTION flow step. `begin_plummet(faller,
position, *, allow_catch=True) -> int | None` applies the seeded `Plummeting` condition, then
branches on whether anyone is present who could catch the faller (`_potential_catcher_present`
— a non-faller in the room who `can_act`; `allow_catch=False` skips the catch window, #4608).
It returns the impact damage when the fall resolved in the call, and a faller that drops out
of the air takes the empty aerial layer down as a landing does (`_settle_aerial_layer`):

- **a potential catcher is present** → instantiate the seeded **"Catch the Faller"**
  `ChallengeInstance` bound to the faller via `target_object` and ensure an AFK-safe STRICT
  `SceneRound(start_reason=DANGER)` with present characters enrolled
  (`ensure_round_for_acute_condition`). The descent then advances one level per round
  resolution (below), keeping the catch window open;
- **nobody present to catch** → the fall is environmental and self-completing, so it is
  **resolved immediately** to the floor + impact in this call (`_descend_to_floor`) rather
  than freezing in a danger round nothing will drive (ADR-0004: action-driven tempo, no wall
  clock). A falling character is **never paused mid-air** (#1479).

`begin_plummet` is idempotent — a no-op when the faller already carries the Plummeting
condition. The trigger definition is seeded by `wire_fall_triggers()` (positioning
factories); `install_fall_triggers(room)` installs it (called from `maybe_emit_fall`). The
bystander catch resolution (Task 7) is below.

**Per-round descent + impact (`plummet.py`, #1228, Task 6).** `advance_plummet(targets)`
is wired into the END-OF-ROUND block of `tick_round_for_targets` (`world/vitals/services.py`),
beside `advance_bleed_out` / `tick_fatigue_collapse_for_targets`. For each target carrying
the Plummeting condition it walks one `elevation_anchor` level down via `force_move_to_position`
and accumulates depth on the `Plummeting` `ConditionInstance.severity` (one per round — the
standard severity→consequence scaling). The round the target lands on solid ground (the new
position's `elevation_anchor is None`) `_apply_fall_impact` fires: `damage = severity *
settings.FALL_IMPACT_PER_LEVEL` (env-backed config, default 5). It lands through `deal_harm` with
the `Fall` `DamageType` (null pools → config-default survivability). It does nothing for a faller
without a `CharacterVitals` row. A fall can kill (#5664, ADR-5664), but one softened to no damage
calls for no death check. It stops at 1 health when the faller's player is not connected, or when
the faller could act and took no action in the round they land. A fight reads that before the round's
blows, so a faller those blows knock out is still spared, and an action on an object counts as an
action. The round passes those ids as `advance_plummet(targets, *, spared=frozenset())`. `end_plummet(faller, *, caught=False)` then removes the Plummeting condition
and deactivates the bound catch `ChallengeInstance`. `caught` is **not inert** — it selects
the terminal room narration via `_narrate_plummet_end` (relieved safe-landing line when
`caught=True`, grim impact line when `caught=False`), so the catch path (no impact) reads
differently from the floor impact. The descent is **AFK-safe**: empty
`tick_round_for_targets` targets ⇒ no tick ⇒ no descent. The danger round is an ordinary
STRICT round (#1466): the descent advances at round resolution (presence-gated
`maybe_resolve_scene_round`), and `_danger_persists` (`world/scenes/round_services.py`),
checked in `resolve_scene_round`, keeps the round going while any participant is Bleeding-Out
**or** Plummeting — the round auto-ends (COMPLETED) once the fall resolves.

**Bystander catch resolution (`plummet.py`, #1228, Task 7).** A bystander with a qualifying
catch capability resolves the faller's catch challenge. The catch reuses existing machinery —
no new dispatch surface: `dispatch_catch(catcher, faller, *, approach)` calls
`get_available_actions(catcher, location)` (which surfaces only the catch approaches the
catcher's capabilities qualify for — a catcher with no catch capability gets nothing, so it
raises `LookupError`), selects the catch action bound to the faller, resolves it directly via
`resolve_challenge` (a synchronous immediate-challenge call — `dispatch_catch` bypasses the
round-declaration seam entirely, so it resolves now regardless of the round's mode), then
translates the graded outcome through `resolve_catch(faller, catcher, resolution_result)`:

- **clean catch** (a SUCCESS check outcome, or any `ResolutionType.DESTROY` resolution): set
  the faller down on the catcher's safe non-CHASM position, or — when the catcher is themselves
  in a CHASM and has none — fall back to the room's PRIMARY ground (`_primary_landing_for`,
  mirroring `leave_aerial`'s ground fallback), then `end_plummet`. `caught` reflects whether the
  faller was actually placed, so a caught faller is never left in the pit while the narration
  claims a safe landing (#1284);
- **partial** (a neutral / zero-success outcome that did not destroy the challenge): soften —
  decrement the accumulated `Plummeting` `ConditionInstance.severity` (floored at 0) — but let
  the descent continue;
- **failure** (a negative outcome): no-op; the plummet continues.

**Plummet is exempt from the #1479 bleed-out hold/abandonment.** Falling is environmental, so
the descent **always advances** — it must never be paused mid-air waiting for "who is menacing
you":

- `resolve_scene_round` leaves a conscious faller who did not declare out of the main tick (the
  #1480 AFK own-peril skip), so their other peril holds, and advances their descent on its own
  (`_plummeting_character_ids`). The descent therefore advances every round regardless of who drove
  it;
- `world.vitals.peril_resolution.acute_peril_condition_ids()` (the HOLD/ABANDONMENT
  classification) is **BLEED_OUT only** — a plummeting victim is never a "held downed victim,"
  is never `abandoned_since_round`-marked, and is never resolved through an abandonment
  consequence pool (`resolve_abandonment` / `resolve_solo_abandoned_victims` skip it). This is
  deliberately narrower than `_danger_persists`, which still keys a DANGER round on Bleeding-Out
  **or** Plummeting so the round keeps ticking the descent until impact;
- when a departure removes the last potential catcher, `Room.at_object_leave` calls
  `resolve_unattended_plummets(room, departing=)`, which descends any now-unattended faller to
  the floor + impact immediately. Whether that faller took an action, and so may die, is read from
  the fight's round when they are in one (`idle_participant_character_ids`), otherwise from the room's
  scene round (the gravity counterpart to `resolve_solo_abandoned_victims`,
  which handles bleed-out via the abandonment pool). An impact-caused bleed-out then follows the
  normal bleed-out hold/abandonment rules — only the fall itself is exempt.

**Plummet + catch content seed (`world/areas/positioning/plummet_content.py`).**
`ensure_fall_content()` idempotently seeds all plummet + catch content (it calls
`ensure_catch_content()`); it runs in production via the `reactive_challenges`
cluster in `world.seeds.clusters` (#2636), alongside the Interpose/Succor/redirect
siblings:

- the `Fall` `DamageType` (null pools → config-default survivability) and the `Plummeting`
  `ConditionTemplate` — a simple non-progressive, `PERMANENT`-duration marker (no stages,
  no DoT). Depth is tracked solely by the instance's per-round `severity` accumulator
  (`advance_plummet` does `severity += 1` per level descended), which feeds the impact
  `damage = severity * FALL_IMPACT_PER_LEVEL`. `PERMANENT` keeps the descent loop the sole
  authority over its lifetime: the end-of-round duration countdown never expires it mid-air,
  so deep falls always reach impact — only `advance_plummet`/`end_plummet` remove it;
- the capability-gated **"Catch the Faller"** `ChallengeTemplate` (authored `severity` on
  the row). Its approaches are gated by catch capabilities — the seed examples are the four
  `CapabilityType` rows `fly` / `teleport` / `telekinesis` / `acrobatics`. Every catch
  `Application` shares one target `Property` (`catchable`, linked to the template so the
  approaches surface in `_match_approaches`), and every `ChallengeApproach` reuses one
  `Reflexes` `CheckType`. A SUCCESS-tier `ResolutionType.DESTROY` consequence resolves the
  challenge on a clean catch.

Adding a new catch capability is **pure data** — one `CapabilityType` +
`Application(target_property=catchable)` + `ChallengeApproach` row, with zero engine code.
Identity-key names live in `world/areas/positioning/constants.py`.

**Gated-edge crossing and `MOVE_TO_POSITION`:**

A gated `PositionEdge` (`gating_challenge` IS NOT NULL, and its `gating_challenge.is_active`
is True on the `ChallengeInstance`) blocks `move_to_position` for normal traversal.  Players who approach via a `ChallengeApproach`
using `PERSONAL` resolution mode cross the gate for themselves only (the
`ChallengeInstance` remains active for other characters).  A `MOVE_TO_POSITION` /
`GATING_FAR_SIDE` `ConsequenceEffect` on the approach's consequence pool executes
`force_move_to_position` to the far side; `_gating_far_side()` in
`world/mechanics/effect_handlers.py` resolves the far side from the edge whose
`gating_challenge` matches the active `ChallengeInstance`.  Gated edges appear as locked
entries in the player's move list until the gating challenge is resolved.

`PositionDestination` (`world/checks/constants.py`) sets where a `MOVE_TO_POSITION` effect
lands: the actor's position, the gating edge's far side, a named position, or
`AWAY_FROM_ACTOR`, combat's knockback (#1317). Spatial obstacles are `ChallengeInstance` rows;
there is no separate obstacle model.

Blueprint-authored gated edges work the same way as hand-authored ones:
`BlueprintEdge.gating_challenge_template` + `instantiate_challenge` mint the live
`ChallengeInstance` on staging, so an instantiated blueprint's gated edges block
`move_to_position` identically to a gate authored directly on a room's `Position` graph.

### Deferred (follow-up required)

- **Reactive fall catch + multi-round plummet (built — #1228):** `EventName.FELL` is consumed
  by `begin_plummet` (`plummet.py`), which ensures the STRICT danger round, applies `Plummeting`, and
  binds the catch challenge to the faller (Task 5); `advance_plummet` walks the descent down
  the `elevation_anchor` chain with impact consequences in the round tick (Task 6); and
  `dispatch_catch` → `resolve_catch` lets a capability-gated bystander catch the faller —
  clean catch ends the plummet with no impact and places the faller safely (Task 7). The whole
  #1228 series is now built.
- Zone-aware targeting (#533), POV visibility (#531), combat-UI positioning rendering (#532)
- Occupancy-screening reachability (crowded-position filtering)
- **World-builder completeness (#3269) — all three phases shipped** (Phase A:
  relational dig + recoverability + navigation/search, ADR-0219/0220; Phase B: the
  full room-authoring set + durable grid-bundle export of places/emits/hubs/
  functionaries/features/blueprint refs; Phase C: area metadata + the ward
  arrange canvas). Deliberately NOT built: staff authoring for VAULT (founder-
  persona-owned) and ward/alarm defenses (their own seam), travel routes/methods
  and Realm/Climate catalogs (admin/content-owned prerequisites), and
  BlueprintPosition/Edge canvas editing (rows round-trip as content; authoring
  stays admin).
