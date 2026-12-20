/**
 * Saving one feature's coloring from the Customize panel (#5611).
 *
 * The page does no color work of its own: every change sends the feature's whole
 * coloring, and the server names each color and answers with the words. So a save is
 * the only way the page learns what a color is called, and two rules keep that honest:
 *
 * - One save at a time for a feature. A change made while a save is out waits, and
 *   only the newest waiting change is sent (dragging the color wheel sends the color
 *   it stops on, not every color it passed). Two saves in flight could land on the
 *   server in either order.
 * - A change made while a save is out is built on the coloring that save asked for,
 *   never on the older one the page still shows. `current` is that coloring.
 * - A coloring is sent only once no save of the draft itself is out. Pressing a swatch
 *   saves the draft, and that save's answer replaces the draft the page holds. Sent
 *   beside it, a coloring could be answered first and then undone on the page by an
 *   answer made before it existed. A draft save that starts while a coloring is out
 *   can do the same, so the draft is read again once that save has answered.
 *
 * The answer is written into the draft the page holds: the feature's row, and the pick
 * in `draft_data.form_traits`, which a color off the wheel can move to another option.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import type { QueryClient } from '@tanstack/react-query';
import { saveDraftColoring } from './api';
import type { DraftColoringWrite } from './api';
import { DRAFT_UPDATE_MUTATION_KEY, characterCreationKeys } from './queries';
import type { CharacterDraft, DraftColoring } from './types';

interface ColoringSave {
  /** Send a coloring. Returns at once; the draft changes when the server answers. */
  save: (write: DraftColoringWrite) => void;
  /** The coloring asked for and not answered yet, null when nothing is out. */
  asked: DraftColoringWrite | null;
  /** Why the last save was refused, null after one that was accepted. */
  refused: string | null;
}

const draftSavesOut = (queryClient: QueryClient) =>
  queryClient.isMutating({ mutationKey: DRAFT_UPDATE_MUTATION_KEY }) > 0;

/** Resolves once no save of the draft itself is out. */
function draftSavesAnswered(queryClient: QueryClient): Promise<void> {
  if (!draftSavesOut(queryClient)) return Promise.resolve();
  return new Promise((resolve) => {
    const stop = queryClient.getMutationCache().subscribe(() => {
      if (draftSavesOut(queryClient)) return;
      stop();
      resolve();
    });
  });
}

export function useColoringSave(draftId: number): ColoringSave {
  const queryClient = useQueryClient();
  const waiting = useRef<DraftColoringWrite | null>(null);
  const busy = useRef(false);
  const mounted = useRef(true);
  const [asked, setAsked] = useState<DraftColoringWrite | null>(null);
  const [refused, setRefused] = useState<string | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const apply = useCallback(
    (row: DraftColoring) => {
      queryClient.setQueryData<CharacterDraft>(characterCreationKeys.draft(), (draft) =>
        draft
          ? {
              ...draft,
              colorings: [...(draft.colorings ?? []).filter((c) => c.trait !== row.trait), row],
              draft_data: {
                ...draft.draft_data,
                form_traits: {
                  ...(draft.draft_data.form_traits ?? {}),
                  [row.trait_name]: row.base_color.option,
                },
              },
            }
          : draft
      );
      // The waiting sheet and Review read the same coloring.
      void queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(draftId) });
    },
    [queryClient, draftId]
  );

  const run = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    while (waiting.current) {
      if (draftSavesOut(queryClient)) await draftSavesAnswered(queryClient);
      // The newest change, which may have arrived during that wait.
      const write = waiting.current;
      if (!write) break;
      waiting.current = null;
      try {
        const row = await saveDraftColoring(write);
        // A newer change is waiting: its answer is the one to show.
        if (!waiting.current) {
          apply(row);
          if (mounted.current) setRefused(null);
          if (draftSavesOut(queryClient)) {
            void draftSavesAnswered(queryClient).then(() =>
              queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() })
            );
          }
        }
      } catch (error) {
        if (!waiting.current && mounted.current) {
          setRefused(error instanceof Error ? error.message : 'That color did not save.');
        }
      }
    }
    busy.current = false;
    if (mounted.current) setAsked(null);
  }, [apply, queryClient]);

  const save = useCallback(
    (write: DraftColoringWrite) => {
      waiting.current = write;
      setAsked(write);
      void run();
    },
    [run]
  );

  return { save, asked, refused };
}
