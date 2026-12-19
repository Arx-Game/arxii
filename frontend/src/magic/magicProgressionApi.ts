import { apiFetch } from '@/evennia_replacements/api';

import type { MagicProgressionResponse } from './magicProgressionTypes';

const MAGIC_PROGRESSION_URL = '/api/magic/progression/';

/** The progression of the character this tab plays; the request names no character. */
export async function getMagicProgression(): Promise<MagicProgressionResponse> {
  const res = await apiFetch(MAGIC_PROGRESSION_URL);
  if (!res.ok) throw new Error('Failed to load magic progression');
  return res.json() as Promise<MagicProgressionResponse>;
}
