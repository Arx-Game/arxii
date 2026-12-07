import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';

type WoundPage = components['schemas']['PaginatedWoundSummaryList'];

/**
 * The wounds of one character a heal can name (#5436), major first.
 * GET /api/vitals/wounds/?character_sheet=<id>; the viewer's own character rides the
 * `X-Character-ID` header.
 */
export async function fetchWounds(
  characterSheetId: number,
  viewerCharacterId: number
): Promise<WoundPage> {
  const res = await apiFetch(`/api/vitals/wounds/?character_sheet=${characterSheetId}`, {
    headers: { 'X-Character-ID': String(viewerCharacterId) },
  });
  if (!res.ok) throw new Error('Failed to load wounds');
  return res.json() as Promise<WoundPage>;
}

/**
 * The wounds of a patient. Disabled until a patient is picked. `round` is the fight's round,
 * kept in the key so each round reads the wounds again: the healable amounts change with it.
 */
export function useWounds(
  characterSheetId: number | null,
  viewerCharacterId: number,
  round: number | null
) {
  return useQuery({
    queryKey: ['vitals', 'wounds', characterSheetId, viewerCharacterId, round],
    queryFn: () => fetchWounds(characterSheetId as number, viewerCharacterId),
    enabled: characterSheetId !== null && viewerCharacterId > 0,
    staleTime: 5_000,
  });
}
