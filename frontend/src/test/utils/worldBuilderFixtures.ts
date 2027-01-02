/** Shared builders for the world builder: an area, a room in it and the page that shows both. */

import type {
  WorldBuilderArea,
  WorldBuilderAreaManager,
  WorldBuilderRoom,
} from '@/world-builder/types';

/** An authored ward at the top of its tree. */
export function makeWorldBuilderArea(overrides: Partial<WorldBuilderArea> = {}): WorldBuilderArea {
  return {
    id: 1,
    name: 'Central Ward',
    slug: null,
    level: 30,
    level_display: 'Ward',
    origin: 'authored',
    parent: null,
    children_count: 1,
    grid_x: null,
    grid_y: null,
    realm: null,
    climate: null,
    season: '',
    phase: '',
    drawn_with: null,
    dominant_society: null,
    effective_climate: null,
    art_url: null,
    description: '',
    color: '',
    map_color: '',
    permit_eligibility: 'open',
    ...overrides,
  };
}

/** A public indoor room at the middle of the grid. */
export function makeWorldBuilderRoom(overrides: Partial<WorldBuilderRoom> = {}): WorldBuilderRoom {
  return {
    id: 100,
    name: 'The Grand Foyer',
    description: '',
    is_public: true,
    is_social_hub: false,
    is_outdoor: false,
    enclosure: 'walled',
    size_name: null,
    grid_x: 0,
    grid_y: 0,
    floor: 0,
    fixture_key: null,
    origin: 'authored',
    exported_at: null,
    published_at: null,
    needs_prose: false,
    art_url: null,
    stats: [],
    area_id: 1,
    size_units: null,
    default_blueprint: null,
    places: [],
    feature: null,
    functionaries: [],
    ambient_counts: { lines: 0, emits: 0 },
    travel_hub: null,
    starting_bindings: [],
    occupant_count: 0,
    clues: [],
    clue_triggers: [],
    portal_anchors: [],
    desc_variants: [],
    ...overrides,
  };
}

/** An area's page with empty catalogs and no rooms; the breadcrumb is the area itself. */
export function makeWorldBuilderAreaManager(
  overrides: Partial<WorldBuilderAreaManager> = {}
): WorldBuilderAreaManager {
  const area = overrides.area ?? makeWorldBuilderArea();
  return {
    area,
    catalogs: {
      species: [],
      resonances: [],
      distinctions: [],
      fame_tiers: [],
      realms: [],
      climates: [],
      seasons: [],
      phases: [],
      cities: [],
      societies: [],
      permit_options: [],
      feature_kinds: [],
      npc_roles: [],
      blueprints: [],
      size_tiers: [],
      starting_areas: [],
      beginnings: [],
    },
    breadcrumb: [
      {
        id: area.id,
        name: area.name,
        level: area.level,
        level_display: area.level_display,
        grid_x: area.grid_x,
        grid_y: area.grid_y,
      },
    ],
    rooms: [],
    resonances: [],
    exits: [],
    ...overrides,
  };
}
