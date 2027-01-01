/** Shared builders for the magic pages: threads, resonances and the pulls they pay for. */

import type {
  CharacterResonance,
  PayerOption,
  PullPreviewResponse,
  ThreadDetail,
  ThreadHubSummary,
} from '@/magic/types';

/** A trait thread at level 10, shown by its own name. */
export function makeThread(overrides: Partial<ThreadDetail> = {}): ThreadDetail {
  const name = overrides.name ?? 'Test Thread';
  return {
    id: 1,
    owner: 100,
    resonance: 1,
    resonance_name: 'Bene',
    resonances: [],
    target_kind: 'TRAIT',
    target_trait_id: null,
    target_technique_id: null,
    name,
    display_name: name,
    description: '',
    level: 10,
    developed_points: 20,
    level_cap: 30,
    anchor_cap: 30,
    effective_cap: 30,
    next_level_cost: 40,
    move_cost: null,
    retired_at: null,
    created_at: '2025-01-01T00:00:00Z',
    updated_at: '2025-01-02T00:00:00Z',
    ...overrides,
  };
}

/** The thread hub of a character with nothing ready, near a lock or blocked. */
export function makeThreadHubSummary(overrides: Partial<ThreadHubSummary> = {}): ThreadHubSummary {
  return {
    balances: [],
    ready_thread_ids: [],
    near_xp_lock_thread_ids: [],
    blocked_thread_ids: [],
    weaving_eligibility: {},
    weavable_traits: [],
    weavable_techniques: [],
    weavable_relationship_type_ids: [],
    ...overrides,
  };
}

/** A claimed resonance with a balance to spend. */
export function makeCharacterResonance(
  overrides: Partial<CharacterResonance> = {}
): CharacterResonance {
  return {
    id: 10,
    character_sheet: 5,
    resonance: 1,
    resonance_name: 'Bene',
    resonance_detail: {
      id: 1,
      name: 'Bene',
      affinity: 1,
      affinity_name: 'Celestial',
      description: 'A celestial resonance.',
      codex_entry_id: null,
      color_hex: '#8C8C8C',
    },
    balance: 42,
    lifetime_earned: 100,
    claimed_at: '2025-01-01T00:00:00Z',
    flavor_text: '',
    ...overrides,
  };
}

/** A resonance that can pay for a pull. */
export function makePayerOption(overrides: Partial<PayerOption> = {}): PayerOption {
  const { cost = 3, balance = 14 } = overrides;
  return {
    resonance_id: 1,
    resonance_name: 'Bene',
    cost,
    balance,
    affordable: balance >= cost,
    effects: [],
    level_read: 3,
    place_hint: '',
    place_hint_stage: null,
    stronger: false,
    ...overrides,
  };
}

/** The preview of an affordable pull that resolves no effects. */
export function makePullPreview(overrides: Partial<PullPreviewResponse> = {}): PullPreviewResponse {
  return {
    resonance_cost: 3,
    anima_cost: 1,
    affordable: true,
    capped_intensity: false,
    resolved_effects: [],
    per_thread: [],
    burn: null,
    safe: null,
    power: null,
    ...overrides,
  };
}
