/** Shared builders for the wardrobe: an item someone owns and an outfit made of items. */

import type { ItemInstance, Outfit } from '@/inventory/types';

/**
 * A fine garment; its template follows its id and shown name. The game object's id is
 * deliberately not the item's id: the action dispatcher expects the game object's (#1909).
 */
export function makeItemInstance(overrides: Partial<ItemInstance> = {}): ItemInstance {
  const { id = 1, display_name = 'Linen Tunic' } = overrides;
  return {
    id,
    game_object_id: id + 1000,
    access_policy: 'open',
    carries: [],
    is_gem: false,
    gem_room: 0,
    is_currency_instrument: false,
    suggested_value: 0,
    can_steal: false,
    crafted_provenance: null,
    custom_name: '',
    custom_description: '',
    dedicated_to_name: null,
    designer_is_holder: false,
    crafter_name: null,
    designer_name: null,
    facet_workers: [],
    silhouette: null,
    accents: [],
    template: {
      id: id + 100,
      name: display_name,
      weight: '1.00',
      size: 1,
      value: 0,
      is_container: false,
      is_stackable: false,
      is_consumable: false,
      is_craftable: true,
      image_url: '',
    },
    quality_tier: {
      id: 1,
      name: 'Fine',
      color_hex: '#4ade80',
      numeric_min: 0,
      numeric_max: 100,
      stat_multiplier: '1.00',
      sort_order: 1,
    },
    display_name,
    display_description: '',
    display_image_url: null,
    contained_in: 1,
    quantity: 1,
    charges: 0,
    is_open: false,
    is_usable: false,
    ...overrides,
  };
}

/** An outfit with no items in it yet. */
export function makeOutfit(overrides: Partial<Outfit> = {}): Outfit {
  return {
    id: 1,
    name: 'Court Attire',
    description: '',
    character_sheet: 5,
    wardrobe: 99,
    acclaim: 0,
    accent_bonus: 0,
    is_worn: false,
    is_showcased: false,
    shown_pieces: [],
    shown_count: 0,
    last_showcased: null,
    symbols: [],
    threads: [],
    slots: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}
