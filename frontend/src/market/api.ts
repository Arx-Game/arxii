/**
 * Market center API (#2066): read the squares/listings/directory; every
 * mutation dispatches a REGISTRY action — the same seam telnet uses.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { parseDispatchBody } from '@/lib/errors';

export interface StockListing {
  id: number;
  template: number;
  template_name: string;
  price: number;
}

export interface WareListing {
  id: number;
  item_instance: number;
  item_name: string;
  seller_name: string;
  price: number;
  open_style_slot: boolean;
  open_facet_slot: boolean;
  listed_at: string;
}

export interface MarketStall {
  id: number;
  name: string;
  owner_name: string;
  stock_listings: StockListing[];
  ware_listings: WareListing[];
}

export interface MarketSquare {
  id: number;
  name: string;
  realm: number | null;
  stalls: MarketStall[];
}

export interface ServiceOffer {
  id: number;
  crafter_name: string;
  recipe_kind: string;
  fee: number;
  shop_room_id: number;
}

/** A bought piece that still waits for the buyer to name it (#5757). */
export interface FinishingPass {
  id: number;
  listing: number;
  item_instance: number;
  item_name: string;
}

/** What the form needs to name a piece. A purchase answers with it. */
export type UnnamedPiece = Pick<FinishingPass, 'id' | 'item_name'>;

interface Paginated<T> {
  results: T[];
}

export async function getMarketSquares(): Promise<MarketSquare[]> {
  const res = await apiFetch('/api/items/market-squares/');
  if (!res.ok) {
    throw new Error('Failed to load market squares');
  }
  const data = (await res.json()) as Paginated<MarketSquare> | MarketSquare[];
  return Array.isArray(data) ? data : data.results;
}

export async function getServiceOffers(): Promise<ServiceOffer[]> {
  const res = await apiFetch('/api/items/service-offers/');
  if (!res.ok) {
    throw new Error('Failed to load the shop directory');
  }
  const data = (await res.json()) as Paginated<ServiceOffer> | ServiceOffer[];
  return Array.isArray(data) ? data : data.results;
}

/** The pieces the character of this tab has bought and not named yet. */
export async function getFinishingPasses(): Promise<FinishingPass[]> {
  const res = await apiFetch('/api/items/finishing-passes/');
  if (!res.ok) {
    throw new Error('Failed to load the pieces waiting for a name');
  }
  return ((await res.json()) as Paginated<FinishingPass>).results;
}

/** The query for a character's unnamed pieces: the page reads it, a purchase refreshes it. */
export function finishingPassesQuery(characterId: number | undefined) {
  return {
    queryKey: ['market-finishing-passes', characterId ?? -1] as const,
    queryFn: getFinishingPasses,
  };
}

export type MarketActionKey =
  'market_buy_stock' | 'market_buy_ware' | 'market_finish_ware' | 'market_service_craft';

/**
 * Dispatch a market REGISTRY action. `DispatchActionView` resolves HTTP 200
 * even for a business-rule rejection (e.g. insufficient funds) — `success ===
 * false` (not `res.ok` alone) is the signal the purchase was refused (#3155).
 */
export async function runMarketAction(
  characterId: number,
  registryKey: MarketActionKey,
  kwargs: Record<string, unknown>
): Promise<{ message: string; data: Record<string, unknown> | undefined }> {
  const res = await apiFetch(`/api/actions/characters/${characterId}/dispatch/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ref: { backend: 'registry', registry_key: registryKey }, kwargs }),
  });
  const { success, message, data } = await parseDispatchBody(res);
  if (!res.ok || success === false) throw new Error(message ?? 'The action failed.');
  return { message: message ?? 'Done.', data };
}

/** The same for a caller that needs only the sentence. */
export async function dispatchMarketAction(
  ...args: Parameters<typeof runMarketAction>
): Promise<string> {
  return (await runMarketAction(...args)).message;
}
