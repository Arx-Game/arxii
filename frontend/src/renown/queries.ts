import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/evennia_replacements/api';
import type { RenownCardPayload, RenownEligiblePersona, RenownPayload } from './types';

async function fetchPersonasForSheet(characterSheetId: number): Promise<RenownEligiblePersona[]> {
  // Fetch every persona on this sheet, then filter client-side to the
  // two types that have renown panels. PersonaFilter supports
  // ``character_sheet`` but not multi-type IN; the result set per body
  // is small enough that one extra round-trip would cost more than the
  // client-side filter.
  const res = await apiFetch(`/api/personas/?character_sheet=${characterSheetId}&page_size=50`);
  if (!res.ok) {
    throw new Error('Failed to load personas for renown tab.');
  }
  const data = (await res.json()) as {
    results?: Array<{ id: number; name: string; persona_type: string }>;
  };
  return (data.results ?? [])
    .filter((p) => p.persona_type === 'primary' || p.persona_type === 'established')
    .map((p) => ({
      id: p.id,
      name: p.name,
      persona_type: p.persona_type as 'primary' | 'established',
    }));
}

async function fetchPersonaRenown(personaId: number): Promise<RenownPayload> {
  const res = await apiFetch(`/api/personas/${personaId}/renown/`);
  if (!res.ok) {
    throw new Error('Failed to load renown.');
  }
  return res.json();
}

export function useRenownEligiblePersonasQuery(characterSheetId: number | null) {
  return useQuery({
    queryKey: ['renown-personas', characterSheetId],
    queryFn: () => fetchPersonasForSheet(characterSheetId as number),
    enabled: characterSheetId !== null,
  });
}

export function usePersonaRenownQuery(personaId: number | null) {
  return useQuery({
    queryKey: ['renown', personaId],
    queryFn: () => fetchPersonaRenown(personaId as number),
    enabled: personaId !== null,
  });
}

async function fetchPersonaRenownCard(targetPersonaId: number): Promise<RenownCardPayload> {
  // The server reads the viewer from the tab's X-Character-ID header, which apiFetch sends.
  const res = await apiFetch(`/api/personas/${targetPersonaId}/renown-card/`);
  if (!res.ok) {
    throw new Error('Failed to load renown card.');
  }
  return res.json();
}

/**
 * Renown card for a foreign character. The backend reads the viewer from the tab's
 * character header and returns the anonymous-viewer subset (tier label only, no visible
 * deeds/reputation) when the viewer has no character. ``viewerPersonaId`` only keys the
 * cache, so a tab that changes its worn face reads a fresh card.
 */
export function usePersonaRenownCardQuery(
  targetPersonaId: number | null,
  viewerPersonaId: number | null
) {
  return useQuery({
    queryKey: ['renown-card', targetPersonaId, viewerPersonaId],
    queryFn: () => fetchPersonaRenownCard(targetPersonaId as number),
    enabled: targetPersonaId !== null,
  });
}

// ---------------------------------------------------------------------------
// #761 — diegetic ranking boards.
// ---------------------------------------------------------------------------

export interface RankingBoardRow {
  persona_name: string;
  band_label: string;
}

export interface RankingBoard {
  display_id: number;
  ranking_type: string;
  title: string;
  cloaked: boolean;
  rows: RankingBoardRow[];
}

async function fetchRankingBoard(objectId: number): Promise<RankingBoard | null> {
  const res = await apiFetch(`/api/societies/rankings/${objectId}/`);
  if (res.status === 404) return null; // not a ranking display — render nothing
  if (!res.ok) throw new Error('Failed to load the ranking board.');
  return res.json();
}

/** The ranking board carried by an in-world object, or null when it has none. */
export function useRankingBoard(objectId: number | undefined) {
  return useQuery({
    queryKey: ['ranking-board', objectId],
    queryFn: () => fetchRankingBoard(objectId as number),
    enabled: objectId !== undefined,
  });
}
