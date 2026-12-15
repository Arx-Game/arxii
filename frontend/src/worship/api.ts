/**
 * Worship API client (#3779) — prayers and visions.
 *
 * Both lists are IC knowledge: the server scopes them to the characters the requesting
 * account plays, and to everyone for staff. Praying is an action (`pray`), dispatched through
 * the shared REGISTRY seam as the character; sending a vision is a staff POST.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import { dispatchCanvasAction, type DispatchResult } from '@/map-canvas/dispatch';
import type {
  HolySite,
  InvocationOptions,
  OwedFavor,
  PactCard,
  Pledge,
  PledgeCard,
  Prayer,
  ServiceTerms,
  Vision,
  VisionCreate,
} from './types';

interface Paginated<T> {
  results: T[];
}

function unwrap<T>(data: Paginated<T> | T[]): T[] {
  return Array.isArray(data) ? data : data.results;
}

/** GET /api/worship/visions/?recipient={sheetId} — newest first. */
export async function fetchVisions(recipientSheetId: number): Promise<Vision[]> {
  const res = await apiFetch(`/api/worship/visions/?recipient=${recipientSheetId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load visions.');
  return unwrap((await res.json()) as Paginated<Vision> | Vision[]);
}

/** GET /api/worship/prayers/?character_sheet={sheetId} — newest first. */
export async function fetchPrayers(sheetId: number): Promise<Prayer[]> {
  const res = await apiFetch(`/api/worship/prayers/?character_sheet=${sheetId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load prayers.');
  return unwrap((await res.json()) as Paginated<Prayer> | Prayer[]);
}

/** POST /api/worship/visions/ (staff): the service spends the being's pool and delivers. */
export async function sendVision(payload: VisionCreate): Promise<Vision> {
  const res = await apiFetch('/api/worship/visions/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) await throwApiError(res, 'The vision could not be sent.');
  return (await res.json()) as Vision;
}

/** What a prayer can carry beyond its words (#4349). */
export interface PrayOptions {
  /** Action points spent praying at a holy site of the being; earns favor. */
  ap?: number;
  /** The persona of a character present in dire straits, prayed for. */
  onBehalfOfPersonaId?: number;
}

/** Dispatch `pray` as `characterId`: `{ being_id, text, ap?, on_behalf_of_persona_id? }`. */
export function pray(
  characterId: number,
  being: number,
  text: string,
  options: PrayOptions = {}
): Promise<DispatchResult> {
  const payload: Record<string, unknown> = { being_id: being, text };
  if (options.ap) payload.ap = options.ap;
  if (options.onBehalfOfPersonaId != null) {
    payload.on_behalf_of_persona_id = options.onBehalfOfPersonaId;
  }
  return dispatchCanvasAction(characterId, 'pray', payload);
}

/** GET /api/worship/owed-favor/ (#4349): the beings a character owes favor to. */
export async function fetchOwedFavor(sheetId: number): Promise<OwedFavor[]> {
  const res = await apiFetch(`/api/worship/owed-favor/?character_sheet=${sheetId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load what you owe.');
  return unwrap((await res.json()) as Paginated<OwedFavor> | OwedFavor[]);
}

/**
 * GET /api/worship/beings/invocation-options/ (#4333) — the Call on favor picker for the
 * character this tab acts as: each being they hold a standing with, whether it can be invoked
 * now (and why not), uses left this week, the difficulty with each ease, and the bonus by result.
 */
export async function fetchInvocationOptions(entryId?: number | null): Promise<InvocationOptions> {
  const query = entryId != null ? `?entry_id=${entryId}` : '';
  const res = await apiFetch(`/api/worship/beings/invocation-options/${query}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the beings you can call on.');
  return (await res.json()) as InvocationOptions;
}

function entryQuery(entryId?: number | null): string {
  return entryId != null ? `?entry_id=${entryId}` : '';
}

/** GET /api/worship/pledges/?being={id} (#4333): the pledge types a being offers. */
export async function fetchPledges(beingId: number): Promise<Pledge[]> {
  const res = await apiFetch(`/api/worship/pledges/?being=${beingId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the pledges.');
  return unwrap((await res.json()) as Paginated<Pledge> | Pledge[]);
}

/**
 * GET /api/worship/beings/{id}/service-terms/ (#4333): what earns favor with the being for a
 * character, and their earning rate. System-generated. `sheetId` names a sheet the requester
 * plays (the sheet page); otherwise the character this tab acts as (`entryId`) answers.
 */
export async function fetchServiceTerms(
  beingId: number,
  { sheetId, entryId }: { sheetId?: number | null; entryId?: number | null } = {}
): Promise<ServiceTerms> {
  const query = sheetId != null ? `?character_sheet=${sheetId}` : entryQuery(entryId);
  const res = await apiFetch(`/api/worship/beings/${beingId}/service-terms/${query}`);
  if (!res.ok) await throwApiError(res, 'Failed to load what earns favor.');
  return (await res.json()) as ServiceTerms;
}

/** GET /api/worship/beings/holy-site/ (#4333): the beings holy where the character stands. */
export async function fetchHolySites(entryId?: number | null): Promise<HolySite[]> {
  const res = await apiFetch(`/api/worship/beings/holy-site/${entryQuery(entryId)}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the holy site here.');
  return (await res.json()) as HolySite[];
}

/** GET /api/worship/pledge-cards/?character_sheet={sheetId} (#4333): newest first. */
export async function fetchPledgeCards(sheetId: number): Promise<PledgeCard[]> {
  const res = await apiFetch(`/api/worship/pledge-cards/?character_sheet=${sheetId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the pledge.');
  return unwrap((await res.json()) as Paginated<PledgeCard> | PledgeCard[]);
}

/** GET /api/pacts/cards/?character_sheet={sheetId} (#4341): her pacts with beings, newest
 * first, active ones and ended ones still easing out. Owner and staff only. */
export async function fetchPactCards(sheetId: number): Promise<PactCard[]> {
  const res = await apiFetch(`/api/pacts/cards/?character_sheet=${sheetId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the pacts.');
  return unwrap((await res.json()) as Paginated<PactCard> | PactCard[]);
}

/** Dispatch `pact_renounce` as `characterId`: `{ being_id }` (#4341). */
export function renouncePact(characterId: number, beingId: number): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, 'pact_renounce', { being_id: beingId });
}

/** Dispatch `pledge_take` as `characterId`: `{ pledge_id, prayer }`. */
export function takePledge(
  characterId: number,
  pledge: number,
  prayer: string
): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, 'pledge_take', { pledge_id: pledge, prayer });
}

/** Dispatch `pledge_close` as `characterId`: perform the open pledge's closing rite, giving
 * up `itemIds` (#4530) during it: their meaning eases the rite's roll. `acceptPact` accepts
 * the pact the pledge offers (#4341), signed if the rite resolves it at Success or better. */
export function closePledge(
  characterId: number,
  { itemIds = [], acceptPact = false }: { itemIds?: number[]; acceptPact?: boolean } = {}
): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, 'pledge_close', {
    ...(itemIds.length > 0 ? { item_ids: itemIds } : {}),
    ...(acceptPact ? { accept: true } : {}),
  });
}

/** Dispatch `sacrifice` as `characterId`: `{ item_ids, being_id?, line? }`. The optional
 * line is the giver's own, heard in the room after the system line (#4530). */
export function sacrifice(
  characterId: number,
  itemIds: number[],
  being?: number | null,
  playerLine?: string
): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, 'sacrifice', {
    item_ids: itemIds,
    ...(being != null ? { being_id: being } : {}),
    ...(playerLine ? { line: playerLine } : {}),
  });
}
