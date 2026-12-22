import { useQuery } from '@tanstack/react-query';

import * as api from './magicProgressionApi';

export const magicProgressionKeys = {
  all: ['magic', 'progression'] as const,
  view: (characterSheetId?: number) =>
    [...magicProgressionKeys.all, characterSheetId ?? null] as const,
};

export function useMagicProgression(characterSheetId?: number) {
  return useQuery({
    queryKey: magicProgressionKeys.view(characterSheetId),
    // The id only splits the cache per character: the request is the tab's own.
    queryFn: () => api.getMagicProgression(),
    throwOnError: true,
  });
}
