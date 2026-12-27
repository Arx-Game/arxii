/** Shared builders for character creation: the offers shown and the picks held on the draft. */

import type { VisibleOffer } from '@/character-creation/types';
import type { GlimpseTagOption } from '@/magic/components/glimpse/glimpseTypes';
import type { DraftDistinctionEntry } from '@/types/distinctions';

/** The slug the server makes from a name: lower case, with hyphens between the words. */
const slugOf = (name: string): string => name.toLowerCase().replace(/\W+/g, '-');

/** An offer to choose on the Appearance page (#3739); it carries its distinction's name. */
export function makeVisibleOffer(overrides: Partial<VisibleOffer> = {}): VisibleOffer {
  const name = overrides.name ?? 'An Offer';
  return {
    offer_id: 1,
    distinction_id: 1,
    name,
    distinction_name: name,
    distinction_description: '',
    player_line: '',
    chapter: 'appearance',
    arrives_as: 'choice',
    opener_label: '',
    cost_per_rank: 1,
    max_rank: 1,
    is_locked: false,
    lock_reason: '',
    opener_key: '',
    first_look: false,
    held: false,
    effect_line: '',
    // The life page (#4872): no heading, no figure, no effect rows unless a test says.
    group: '',
    asks_figure_name: false,
    effects: [],
    ...overrides,
  };
}

/** A free distinction the player chose, held on the draft at rank 1. */
export function makeDraftDistinction(
  overrides: Partial<DraftDistinctionEntry> = {}
): DraftDistinctionEntry {
  const name = overrides.distinction_name ?? 'Keen Senses';
  return {
    distinction_id: 1,
    distinction_name: name,
    distinction_slug: slugOf(name),
    category_slug: 'social',
    rank: 1,
    max_rank: 1,
    cost: 0,
    notes: '',
    offer_ids: [],
    sources: [],
    arrivals: ['choice'],
    ...overrides,
  };
}

/** A Glimpse answer that grants no offers and can be picked with others. */
export function makeGlimpseTag(overrides: Partial<GlimpseTagOption> = {}): GlimpseTagOption {
  const name = overrides.name ?? 'Wonder';
  return {
    id: 1,
    axis: 'TONE',
    name,
    slug: slugOf(name),
    description: '',
    example: '',
    sort_order: 1,
    stands_alone: false,
    offers: [],
    ...overrides,
  };
}
