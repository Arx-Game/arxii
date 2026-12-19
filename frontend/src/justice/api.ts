/**
 * Justice API client (#1765) — the crime tab's warrant rows.
 *
 * Reads `/api/justice/heat/` — where the viewer's active persona is wanted, and for what.
 * Self-only: the backend scopes to a character the requester plays and returns
 * tiers, never raw heat numbers.
 */

import { aboutSheet } from '@/evennia_replacements/aboutSheet';
import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import type { components } from '@/generated/api';

export type PersonaHeatRow = components['schemas']['PersonaHeat'];

interface PaginatedHeat {
  results: PersonaHeatRow[];
}

/**
 * Fetch the warrant rows of the character the page is about (their active persona's
 * pursuit picture).
 * GET /api/justice/heat/?character_sheet={sheetId}
 *
 * Names the character, because the character sheet's tabs read the heat of the sheet's own
 * character, which can be another of the player's characters than the one this tab plays
 * (`ReputationTab`, `CrimeTab`).
 */
export async function fetchPersonaHeat(characterSheetId: number): Promise<PersonaHeatRow[]> {
  const res = await apiFetch(aboutSheet('/api/justice/heat/', characterSheetId));
  if (!res.ok) throw new Error('Failed to load crime records');
  const data = (await res.json()) as PaginatedHeat | PersonaHeatRow[];
  return Array.isArray(data) ? data : data.results;
}

export interface WantedRow {
  persona_id: number;
  persona_name: string;
  tier: string;
  tier_label: string;
  society_name: string;
  crimes: string[];
}

/** An awaiting-trial captive in the area — the help-the-accused discovery seam (#2378). */
export interface HeldRow {
  case_id: number;
  persona_name: string;
}

/**
 * One row of the wanted board's public record (#2378 Task 5/8) — a standing
 * sentence still in effect: an active humiliation mark, an exile/banishment
 * decree, or a pending terminal sentence's visible countdown. `until=null`
 * means permanent (an unbounded banishment decree).
 */
export interface PublicMarkRow {
  kind: string;
  persona_name: string;
  until: string | null;
}

export interface WantedBoardData {
  wanted: WantedRow[];
  held: HeldRow[];
  /** Whether the viewer holds pardon power here (magistrate office / org leadership). */
  viewer_can_pardon: boolean;
  /** The area's standing sentences (#2378 Task 5) — derived on read, not stored rows. */
  records: PublicMarkRow[];
}

/** The public wanted board for an area (#1826) — tiers, never numbers. */
export async function fetchWantedList(areaId: number): Promise<WantedBoardData> {
  const res = await apiFetch(`/api/justice/wanted/?area=${areaId}`);
  if (!res.ok) await throwApiError(res, 'Failed to load the wanted board');
  return (await res.json()) as WantedBoardData;
}

/**
 * The captive's own case picture (#2378).
 *
 * `sentence_kind` is blank until a verdict is reached; once tried, the
 * my-case endpoint keeps surfacing the case as long as it still has an
 * active countdown — `sentence_ends_at` (brig_term serving a term, or exile
 * pinned until a date) or `terminal_due_at` (execution/banishment's rescue
 * window, still open) — Task 8's countdown source (#2378 Task 5/8).
 */
export interface MyCase {
  id: number;
  area_name: string;
  society_name: string;
  opened_at: string;
  evidence_total: number;
  release_threshold: number;
  failed_outs: number;
  sentence_kind: string;
  sentence_amount: number;
  sentence_ends_at: string | null;
  terminal_due_at: string | null;
}

/** GET /api/justice/my-case/ — null when the acting character has no open case. */
export async function fetchMyCase(): Promise<MyCase | null> {
  const res = await apiFetch('/api/justice/my-case/');
  if (!res.ok) await throwApiError(res, 'Failed to load your case');
  const data = (await res.json()) as { case: MyCase | null };
  return data.case;
}

/** Submit exculpatory evidence for a held friend — help only, never hurt (#2378). */
export async function postEvidence(
  caseId: number,
  manufactured: boolean
): Promise<{ status: string; evidence_total: number }> {
  const res = await apiFetch('/api/justice/cases/evidence/', {
    method: 'POST',
    body: JSON.stringify({ case: caseId, manufactured }),
  });
  if (!res.ok) await throwApiError(res, 'The evidence submission failed');
  return res.json();
}

export interface TrialOutcome {
  verdict: string;
  sentence_kind: string | null;
  sentence_amount: number;
}

/** The captive calls their moment before the NPC judge (#2378). */
export async function postTrial(caseId: number): Promise<TrialOutcome> {
  const res = await apiFetch('/api/justice/cases/trial/', {
    method: 'POST',
    body: JSON.stringify({ case: caseId }),
  });
  if (!res.ok) await throwApiError(res, 'The trial could not proceed');
  return res.json();
}

/** A lord's grant: clear a persona's heat with the enforcing society (#1826). */
export async function postPardon(
  areaId: number,
  targetPersonaId: number
): Promise<{ heat_cleared: number }> {
  const res = await apiFetch('/api/justice/pardon/', {
    method: 'POST',
    body: JSON.stringify({ area: areaId, target_persona: targetPersonaId }),
  });
  if (!res.ok) await throwApiError(res, 'The pardon was refused');
  return res.json();
}

/** Declare (or end) lying low in an area (#1826). */
export async function postLieLow(areaId: number, end = false): Promise<{ active: boolean }> {
  const res = await apiFetch('/api/justice/lie-low/', {
    method: 'POST',
    body: JSON.stringify({ area: areaId, end }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to change lie-low state');
  return res.json();
}

export interface BribeOutcome {
  success_level: number;
  cleared_pct: number;
  coin_spent: number;
  crime_minted: boolean;
}

/** Bribe the hunters in an area; pass preview to fetch the cost only (#1826). */
export async function postBribe(
  areaId: number,
  preview = false
): Promise<BribeOutcome | { cost_coppers: number }> {
  const res = await apiFetch('/api/justice/bribe/', {
    method: 'POST',
    body: JSON.stringify({ area: areaId, preview }),
  });
  if (!res.ok) await throwApiError(res, 'The bribe approach failed');
  return res.json();
}

// ---------------------------------------------------------------------------
// Witness reaction windows (#2987)
// ---------------------------------------------------------------------------

export type PendingReactionWindow = components['schemas']['PendingReactionWindow'];
export type PaginatedPendingReactionWindowList =
  components['schemas']['PaginatedPendingReactionWindowList'];

/**
 * GET /api/reaction-windows/pending/
 *
 * Open witness-kind reaction windows the caller's active persona can still
 * react to (kind defaults to witness server-side). The payload is
 * deliberately thin (window identity + choices): no reactor list, no
 * counts - witness reactions stay anonymous end to end. Backend:
 * ReactionWindowViewSet.pending (src/world/scenes/reaction_views.py).
 */
export async function getPendingWitnessWindows(): Promise<PaginatedPendingReactionWindowList> {
  const res = await apiFetch('/api/reaction-windows/pending/');
  if (!res.ok) throw new Error('Failed to load pending witness reactions');
  return res.json() as Promise<PaginatedPendingReactionWindowList>;
}
