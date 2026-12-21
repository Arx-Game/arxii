/** Helpers for digging deep (#4738): the dispatch request and the cost label. */

import type { components } from '@/generated/api';
import type { DispatchActionRequest } from './types';

type DigDeepOffer = components['schemas']['DigDeepOffer'];

export const DIG_DEEP_REGISTRY_KEY = 'combat_dig_deep';

/** A `combat_dig_deep` registry dispatch, naming one of her own resonances when one is chosen. */
export function digDeepRequest(resonanceId?: number | null): DispatchActionRequest {
  return {
    ref: { backend: 'registry', registry_key: DIG_DEEP_REGISTRY_KEY },
    kwargs: resonanceId != null ? { resonance_id: resonanceId } : {},
  };
}

/** "Free" while a free dig deep is held, else "Costs: 3 mental fatigue". */
export function digDeepCostLabel(offer: DigDeepOffer): string {
  if (offer.free_dig_deeps > 0) return 'Free';
  return `Costs: ${offer.fatigue_cost} ${offer.fatigue_category} fatigue`;
}

/** "1 free dig deep from Bram's encouragement", or "2 free dig deeps" when no giver is known. */
export function digDeepChipLabel(offer: DigDeepOffer): string {
  const count =
    offer.free_dig_deeps === 1 ? '1 free dig deep' : `${offer.free_dig_deeps} free dig deeps`;
  return offer.given_by ? `${count} from ${offer.given_by}'s encouragement` : count;
}
