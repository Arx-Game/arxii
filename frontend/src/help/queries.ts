import { useQuery } from '@tanstack/react-query';
import { fetchCGCopyVersions, fetchHelpEntry, fetchHelpIndex, fetchHelpVersions } from './api';
import { fetchCardWords, fetchCardWordVersions, fetchTargetWordVersions } from './cardWordsApi';

export const helpKeys = {
  all: ['help'] as const,
  index: () => [...helpKeys.all, 'index'] as const,
  entry: (id: number) => [...helpKeys.all, 'entry', id] as const,
  versions: (id: number) => [...helpKeys.all, 'versions', id] as const,
  copyVersions: (key: string) => [...helpKeys.all, 'copy-versions', key] as const,
  cardWords: (id: number) => [...helpKeys.all, 'card-words', id] as const,
  cardWordVersions: (id: number) => [...helpKeys.all, 'card-word-versions', id] as const,
  targetWordVersions: (id: number) => [...helpKeys.all, 'target-word-versions', id] as const,
};

/** The list every linked word looks itself up in. Loaded once and kept for the session. */
export function useHelpIndex(enabled: boolean) {
  return useQuery({
    queryKey: helpKeys.index(),
    queryFn: fetchHelpIndex,
    enabled,
    staleTime: 5 * 60 * 1000,
  });
}

/** One entry's full text, loaded when it is opened. */
export function useHelpEntry(id: number | null) {
  return useQuery({
    queryKey: helpKeys.entry(id ?? 0),
    queryFn: () => fetchHelpEntry(id as number),
    enabled: id !== null,
  });
}

/** The texts a help entry held before each save. Staff only; the server refuses others. */
export function useHelpVersions(id: number | null, enabled: boolean) {
  return useQuery({
    queryKey: helpKeys.versions(id ?? 0),
    queryFn: () => fetchHelpVersions(id as number),
    enabled: enabled && id !== null,
  });
}

/** The texts a row of CG copy held before each save. Staff only. */
export function useCGCopyVersions(key: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: helpKeys.copyVersions(key ?? ''),
    queryFn: () => fetchCGCopyVersions(key as string),
    enabled: enabled && !!key,
  });
}

/** A card's words as the card editor reads them (#5654). Staff only. */
export function useCardWords(distinctionId: number) {
  return useQuery({
    queryKey: helpKeys.cardWords(distinctionId),
    queryFn: () => fetchCardWords(distinctionId),
  });
}

/** The names and descriptions a card held before each save. Staff only. */
export function useCardWordVersions(distinctionId: number) {
  return useQuery({
    queryKey: helpKeys.cardWordVersions(distinctionId),
    queryFn: () => fetchCardWordVersions(distinctionId),
  });
}

/** The words and hover texts one effect's target held before each save. Staff only. */
export function useTargetWordVersions(targetId: number) {
  return useQuery({
    queryKey: helpKeys.targetWordVersions(targetId),
    queryFn: () => fetchTargetWordVersions(targetId),
  });
}
