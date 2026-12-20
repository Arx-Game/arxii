/**
 * Saving one feature's coloring from the Customize panel (#5611).
 *
 * The page does no color work of its own: every change sends the feature's whole
 * coloring, and the server names each color and answers with the words. So a save is
 * the only way the page learns what a color is called, and these rules keep that honest:
 *
 * - One save at a time for a feature. A change made while a save is out waits, and
 *   only the newest waiting change is sent (dragging the color wheel sends the color
 *   it stops on, not every color it passed). Two saves in flight could land on the
 *   server in either order.
 * - A change made while a save is out is built on the coloring that save asked for,
 *   never on the older one the page still shows. `asked` is that coloring.
 * - A save that was accepted while a newer change waited is not drawn, because the
 *   newer answer replaces it. If the newer change is then refused, the accepted one is
 *   what the server holds, so it is drawn after all.
 * - A coloring and a save of the draft itself are never out together. Pressing a
 *   swatch saves the draft, and that save's answer replaces the draft the page holds:
 *   sent beside it, a coloring could be answered first and then undone on the page by
 *   an answer made before it existed. So a coloring waits for draft saves, and it runs
 *   under `COLORING_SAVE_MUTATION_KEY` so that the stage can make a pick wait for it
 *   (`savesAnswered`): a coloring can move the pick, and a pick sent from the older
 *   draft would move it back.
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

/** Every coloring save runs under this key, so other saves can tell one is out. */
export const COLORING_SAVE_MUTATION_KEY = ['character-creation', 'save-coloring'] as const;

type SaveKey = readonly string[];

/** Whether a save under `key` is out. */
export const savesOut = (queryClient: QueryClient, key: SaveKey) =>
  queryClient.isMutating({ mutationKey: key }) > 0;

/** Resolves once no save under `key` is out. */
export function savesAnswered(queryClient: QueryClient, key: SaveKey): Promise<void> {
  if (!savesOut(queryClient, key)) return Promise.resolve();
  return new Promise((resolve) => {
    const stop = queryClient.getMutationCache().subscribe(() => {
      if (savesOut(queryClient, key)) return;
      stop();
      resolve();
    });
  });
}

interface ColoringSave {
  /** Send a coloring. Returns at once; the draft changes when the server answers. */
  save: (write: DraftColoringWrite) => void;
  /** The coloring asked for and not answered yet, null when nothing is out. */
  asked: DraftColoringWrite | null;
  /** Why the last save was refused, null after one that was accepted. */
  refused: string | null;
}

/** One save's answer: the stored coloring, or why the server refused it. */
interface Answer {
  row: DraftColoring | null;
  refusal: string | null;
}

/** Send one coloring under the key the draft's own save waits on. Never throws. */
async function send(queryClient: QueryClient, write: DraftColoringWrite): Promise<Answer> {
  try {
    const row = await queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationKey: COLORING_SAVE_MUTATION_KEY,
        mutationFn: () => saveDraftColoring(write),
      })
      .execute(undefined);
    return { row, refusal: null };
  } catch (error) {
    return {
      row: null,
      refusal: error instanceof Error ? error.message : 'That color did not save.',
    };
  }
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
    // Accepted by the server and not drawn, because a newer change was waiting.
    let undrawn: DraftColoring | null = null;
    while (waiting.current) {
      if (savesOut(queryClient, DRAFT_UPDATE_MUTATION_KEY)) {
        await savesAnswered(queryClient, DRAFT_UPDATE_MUTATION_KEY);
      }
      // The newest change, which may have arrived during that wait.
      const write = waiting.current;
      if (!write) break;
      waiting.current = null;
      const answer = await send(queryClient, write);
      undrawn = answer.row ?? undrawn;
      if (!waiting.current) {
        // The last answer is the one drawn: the newest accepted coloring, and why this
        // save was refused when it was.
        if (undrawn) apply(undrawn);
        undrawn = null;
        if (mounted.current) setRefused(answer.refusal);
      }
    }
    busy.current = false;
    if (mounted.current) setAsked(null);
  }, [apply, queryClient]);

  const save = useCallback(
    (write: DraftColoringWrite) => {
      waiting.current = write;
      setAsked(write);
      setRefused(null);
      void run();
    },
    [run]
  );

  return { save, asked, refused };
}
