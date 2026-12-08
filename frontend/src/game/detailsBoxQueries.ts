/**
 * The persona details editor's requests (#5403).
 *
 * A `personaId` of null means the persona the character's worn kit disguise is worn as. The acting character is
 * named by the `X-Character-ID` header, so each tab edits its own character.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';
import { readErrorDetail } from '@/lib/errors';

export type DetailsEditor = components['schemas']['DetailsEditor'];
export type DetailsEdit = components['schemas']['DetailsEditRequest'];

export const detailsKeys = {
  box: (characterSheetId: number, personaId: number | null) =>
    ['details-box', characterSheetId, personaId ?? 'kit'] as const,
  kitWorn: (characterSheetId: number) => ['details-box', characterSheetId, 'kit-worn'] as const,
};

function detailsUrl(personaId: number | null): string {
  return personaId === null
    ? '/api/forms/details-box/kit/'
    : `/api/forms/details-box/persona/${personaId}/`;
}

/** Null when `personaId` is null and no kit disguise is worn as a persona. */
export async function getDetails(
  characterSheetId: number,
  personaId: number | null
): Promise<DetailsEditor | null> {
  const res = await apiFetch(detailsUrl(personaId), {
    headers: { 'X-Character-ID': String(characterSheetId) },
  });
  if (res.status === 404 && personaId === null) return null;
  if (!res.ok) await readErrorDetail(res, 'The details could not be loaded.');
  return (await res.json()) as DetailsEditor;
}

/** The persona the worn kit disguise is worn as, or null. */
export type KitPersona = { id: number; name: string } | null;

async function getKitWorn(characterSheetId: number): Promise<KitPersona> {
  const res = await apiFetch('/api/forms/details-box/kit/worn/', {
    headers: { 'X-Character-ID': String(characterSheetId) },
  });
  if (!res.ok) await readErrorDetail(res, 'The details could not be loaded.');
  const kit = (await res.json()) as components['schemas']['KitWorn'];
  return kit.persona_id === null ? null : { id: kit.persona_id, name: kit.persona_name };
}

/** The persona the character's worn kit disguise is worn as. Never held: it comes off in
 * other places. */
export function useKitWorn(characterSheetId: number) {
  return useQuery({
    queryKey: detailsKeys.kitWorn(characterSheetId),
    queryFn: () => getKitWorn(characterSheetId),
    staleTime: 0,
  });
}

async function postDetails(
  characterSheetId: number,
  personaId: number | null,
  body: DetailsEdit
): Promise<DetailsEditor> {
  const res = await apiFetch(detailsUrl(personaId), {
    method: 'POST',
    headers: { 'X-Character-ID': String(characterSheetId) },
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'The details could not be saved.');
  return (await res.json()) as DetailsEditor;
}

/** One editor's contents, read afresh each time it is opened. */
export function useDetails(characterSheetId: number, personaId: number | null, enabled = true) {
  return useQuery({
    queryKey: detailsKeys.box(characterSheetId, personaId),
    queryFn: () => getDetails(characterSheetId, personaId),
    gcTime: 0,
    enabled,
  });
}

export function useSaveDetails(characterSheetId: number, personaId: number | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DetailsEdit) => postDetails(characterSheetId, personaId, body),
    onSuccess: (saved) => {
      qc.setQueryData(detailsKeys.box(characterSheetId, personaId), saved);
    },
  });
}
