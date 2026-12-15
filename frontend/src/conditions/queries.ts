/**
 * Conditions React Query hooks.
 *
 * Backs the condition-detail modal deep link (#551).
 */

import { useQuery, type QueryClient } from '@tanstack/react-query';
import { readAgain } from '@/lib/readAgain';
import {
  fetchAwaitingConsentConditions,
  fetchConditionInstance,
  fetchDamageTypes,
  fetchOwnConditions,
  fetchTreatmentCandidates,
} from './api';

export const ownConditionsKey = (characterId: number) =>
  ['conditions', 'own', characterId] as const;

/** How often the own-conditions list is read again: others (a Rally, a treatment) change it. */
const OWN_CONDITIONS_REFETCH_MS = 15_000;

/**
 * Re-read what a place's hold on her shows (#3771): her own conditions, an open condition
 * box (#5560), the scene's cast cards and the combat cards' surroundings. Call it after a
 * room change, a cast, a Break Free or a Rally.
 */
export function refreshPlaceState(queryClient: QueryClient): void {
  for (const queryKey of [
    ['conditions', 'own'],
    ['conditionInstance'],
    ['castable-techniques'],
    ['available-actions'],
  ]) {
    readAgain(queryClient, queryKey);
  }
}

/** The acting character's own conditions; disabled until a character is known. */
export function useOwnConditions(characterId: number) {
  return useQuery({
    queryKey: ownConditionsKey(characterId),
    queryFn: () => fetchOwnConditions(characterId),
    enabled: characterId > 0,
    refetchInterval: OWN_CONDITIONS_REFETCH_MS,
  });
}

/**
 * Fetch a single condition instance by pk.
 * Disabled when id is null (modal closed). Read again each time the box opens (#5560): its
 * stage and points move while the box is closed.
 */
export function useConditionInstance(id: number | null) {
  return useQuery({
    queryKey: ['conditionInstance', id],
    queryFn: () => fetchConditionInstance(id as number),
    enabled: id != null,
    staleTime: 0,
  });
}

/** Damage types are staff-authored lookup data — cache aggressively. */
export function useDamageTypes() {
  return useQuery({
    queryKey: ['conditions', 'damage-types'],
    queryFn: fetchDamageTypes,
    staleTime: 5 * 60_000,
  });
}

/**
 * Fetch treatments the helper may offer a target persona (#1486).
 * Disabled when either id is null: targetPersonaId (no target chosen) or
 * characterId (no active character resolved for the X-Character-ID header).
 */
export function useTreatmentCandidates(targetPersonaId: number | null, characterId: number | null) {
  return useQuery({
    // characterId is IN the key (2026-07 audit): the fetch sends it as the
    // X-Character-ID header, so an account switching active characters was
    // served the previous character's cached candidates for the same target.
    queryKey: ['conditions', 'treatment-candidates', targetPersonaId, characterId],
    queryFn: () => fetchTreatmentCandidates(targetPersonaId as number, characterId as number),
    enabled: targetPersonaId != null && characterId != null,
  });
}

/** The key of the nudges held for a character's answer; an answer invalidates it. */
export function awaitingConsentKey(characterId: number | null) {
  return ['conditions', 'awaiting-consent', characterId] as const;
}

/**
 * The nudges a vow perk offered the character that wait for her to accept or decline (#5347).
 * Polled, because the offer arrives while another player casts. Disabled with no character.
 */
export function useAwaitingConsentConditions(characterId: number | null) {
  return useQuery({
    queryKey: awaitingConsentKey(characterId),
    queryFn: () => fetchAwaitingConsentConditions(characterId as number),
    enabled: characterId != null && characterId > 0,
    refetchInterval: 5_000,
  });
}
