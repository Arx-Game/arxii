/**
 * Conditions React Query hooks.
 *
 * Backs the condition-detail modal deep link (#551).
 */

import { useQuery } from '@tanstack/react-query';
import {
  fetchAwaitingConsentConditions,
  fetchConditionInstance,
  fetchDamageTypes,
  fetchTreatmentCandidates,
} from './api';

/**
 * Fetch a single condition instance by pk.
 * Disabled when id is null (modal closed).
 */
export function useConditionInstance(id: number | null) {
  return useQuery({
    queryKey: ['conditionInstance', id],
    queryFn: () => fetchConditionInstance(id as number),
    enabled: id != null,
    staleTime: 30_000,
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
