/** The shared `RenownPayload` builder. */

import type { RenownPayload } from '@/renown/types';

/** A persona nobody has heard of. */
export function makeRenown(overrides: Partial<RenownPayload> = {}): RenownPayload {
  return {
    persona_id: 1,
    persona_name: 'Alice',
    prestige: { dwellings: 0, items: 0, orgs: 0, deeds: 0, fashion: 0, total: 0 },
    fame: {
      points: 0,
      tier: 'unknown',
      tier_label: 'Unknown',
      tier_multiplier: 1,
      next_tier: null,
      next_tier_threshold: null,
    },
    reputation: [],
    recent_deeds: [],
    owned_dwellings: [],
    tenanted_rooms: [],
    ...overrides,
  };
}
