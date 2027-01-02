# Weather

Region-scoped, authored weather that moves on the IC clock, shelters the things
standing in it, and is readable from both telnet and the web.

**Source:** `src/world/weather/`
**ADRs:** ADR-0180 (cloud cover is area-wide hazard shelter), ADR-0181 (weather
walks an authored transition graph)

---

## Models

- **`Climate`** — the regional band a `RegionWeatherState` rolls within, set on
  `Area.climate`. It also adds to felt exposure (see [locations.md](locations.md)).
- **`WeatherType`** — one authored condition (clear, overcast, storm…) with its
  climate temperature band and whether the ambient roll may pick it.
- **`WeatherTypeExposure`** — `(weather_type, stat_key) → value`: how a condition
  pushes a location's comfort-relevant stats (COLD/HEAT/WET/WIND, and LIGHTING for a dark
  night, #5018). Materialized as decaying `LocationValueModifier` rows on the STAT axis,
  source `weather:<area pk>`. A room's enclosure keeps out exactly these rows: a roof the
  wet, walls the wet, wind and lighting; the room's own rows still count (#5018).
- **`WeatherTypeShelter`** (ADR-0180) — `(weather_type, damage_type) → value`:
  how a condition *shelters* against a hazard axis. **Cloud cover IS area-wide
  shelter**: overcast writes a radiant-shelter row, which the sunlight system's
  existing shade term reads with zero sun-side code. The same rows dampen the
  moon's pull (#2845).
- **`WeatherTransition`** (ADR-0181) — the authored Markov edge
  `(from_type → to_type, weight)`. Weather walks this graph instead of rolling
  independently, so a clear day trends to overcast before it storms; a sparse
  graph falls back to an unweighted roll rather than freezing.
- **`WeatherEmit`** — the season/phase-appropriate flavor line pushed on change.
  Identified by a stable `key` (`<weather-type-slug>-<nnn>`, #2980), not by its
  `text`: the text is a writer-replaceable PLACEHOLDER line, and an identity
  derived from it would fork the row on every rewrite instead of updating it in
  place. A null `key` means the row predates the re-key and the content
  pipeline cannot address it yet.
- **`RegionWeatherState`** — the live per-region row (current type, last roll).
- **`FeastDay`** — authored calendar days with their own weather flavor.

## Which weather a place has

A place has **one** weather: that of the nearest area, going up, that has weather of its own
(`Area.has_own_weather`: a climate, a held season or a held time of day). The regions beyond that area lend it
nothing (#6056): `world.locations.services` leaves their `weather:` rows out of every reading,
and a player is told one line, not one for each region. A character who is dreaming is not told
the weather of the waking room, as with room-texture lines.

**A held season** (`Area.season`, blank by default, #6056) keeps an area in one season all
year. Areas inside inherit it, nearest first (`get_held_season`). It decides:

- the temperature shift: that of the season's middle month (`HELD_SEASON_MONTH`);
- which weather may come: a type that has lines, none of them for that season, does not;
- which `WeatherEmit` and `AmbientEmit` lines are shown.

It also picks a room's description variant (`resolve_room_description`, #6267). The date and
season that `time` tells stay the calendar's, and a feast day's weather still comes everywhere.
Staff set it in the Atlas's area dialog, beside Climate (`edit_area`, `season=`).

**A held time of day** (`Area.phase`, blank by default, #6267) keeps an area at dawn, day, dusk
or night at every hour: Ariwn lies in eternal night. Areas inside inherit it, nearest first
(`get_held_phase`). It decides:

- the sun and the moon: at night there is no sun (`species.sun_exposure`) and the moon pulls
  at every hour (`species.moon_pull`);
- which weather may come, by the same rule as a held season;
- which `WeatherEmit` and `AmbientEmit` lines and which room description variant are shown;
- the time of day that `time` and the web page tell a character who stands there.

The hour and the date stay the clock's, and so do the tick that rolls weather and how busy a
room is (`room_activity_band`), so an area in eternal night keeps its busy hours. Staff set it
beside Season (`edit_area`, `phase=`).

An area that loses its climate, its held season and its held time of day drops the weather it
last rolled at the next tick and has its region's again.

## Movement

`weather.roll` (game-clock cron) advances the state of each area with weather of its own at IC
phase boundaries — `_phase_transitioned_since_last_run` compares the IC phase at
`last_ic_run_at` against now, so weather changes line up with dawn/day/dusk/night
rather than drifting on wall-clock time. Clockless worlds fall back to a legacy
2-hour cadence.

## Reading it

- **Telnet:** `time` (alias `weather`) — IC time, server time, the local weather
  state, and (at night) the moon phase. `weather squelch` / `unsquelch` toggles the
  periodic echo.
- **Web:** `GET /api/weather/conditions/` → `WeatherWidget` in the top bar. This is
  the only REST surface in the celestial/weather family; `moon_phase` is exposed
  here rather than on the clock endpoint. It reads the request's acting persona (#5593,
  ADR-5593), so the Hall's docked-room weather follows the tab's browsing identity;
  with no tab identity, the account's durable selection.

Battles read a region's weather (`get_effective_weather(battle.region)`) as their ambient
weather; `Battle.weather_override` and `BattlePlace.weather_override` belong to the battle
and never write into `world.weather` (#1715, [battles.md](battles.md)).

Fields, services and the comfort integration are described in
[the weather folder guide](../../src/world/weather/CLAUDE.md).

## Moon

The moon is a **pure IC-time derivation** — no state, no cron writer:
`game_clock.services.get_moon_phase` / `get_moon_illumination` compute from a fixed
epoch (`MOON_SYNODIC_IC_DAYS`, PLACEHOLDER 30 IC days), so a staff time-skip moves
the moon with it. Consumers: the weather readout above, and the lycan control
window (`species.moon_pull.felt_moon_pull` — illumination × sky exposure − shade,
the shade term being the same radiant-shelter read the sun uses).

## Content

Authored corpus (types, exposures, shelters, transitions, feast days) lives in the
content repo and loads via the **`weather` seed cluster**
(`world/seeds/weather_content.py`), which resolves the fixtures directory from
`WEATHER_SEED_PATH` or `<content repo>/weather`. The cluster does nothing once a weather type
or feast day exists (#6203), so a later press never replaces what staff edited. A missing corpus logs a warning
and no-ops — the cron then runs against an empty transition graph, which is a
content-authoring gap rather than a seeder bug. `tools/load_weather_seed.py`
remains for out-of-band reloads. A credited `WeatherEmit` (`written_by` set) whose incoming
corpus content or credit differs is frozen rather than overwritten - `seed.upsert_weather_emits`
reports the conflict instead of writing it (#3017, ADR-0201). This freeze is reported by the seed
loader itself (its return value, surfaced via log/CLI), not the admin's Load Conflicts page:
that page's scan (`core_management.load_conflicts.scan_load_conflicts`) only reads the
content-repo's exported `fixtures/`/markdown corpus, so a weather-seed conflict shows there only
when the divergent value also lives in that exported copy. The override is deleting the row and
re-running the seed (or the delete-then-reload flow on the admin page, when the row does surface
there).
