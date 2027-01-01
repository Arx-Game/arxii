/**
 * Item lifecycle mutations (#2886): accent removal, recycling and setting a gem (#6158).
 *
 * All are irreversible — callers confirm in a dialog before firing.
 * Invalidate the whole inventory key family: removal changes the item's
 * serialized accents; recycling removes the item and may add salvage rows.
 */

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { postRecycleItem, postRemoveAccent, postRequestRecycleApproval, postSetGem } from '../api';
import { outfitKeys } from './useOutfits';

export function useRemoveAccent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ itemId, accentTarget }: { itemId: number; accentTarget: number }) =>
      postRemoveAccent(itemId, accentTarget),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['inventory'] }).catch(() => {});
      qc.invalidateQueries({ queryKey: outfitKeys.all }).catch(() => {});
    },
  });
}

export function useRecycleItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ itemId }: { itemId: number }) => postRecycleItem(itemId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['inventory'] }).catch(() => {});
    },
  });
}

export function useSetGem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ itemId, gems }: { itemId: number; gems: number[] }) => {
      for (const gem of gems) await postSetGem(itemId, gem);
    },
    // Gems before one that is refused are already in the piece.
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['inventory'] }).catch(() => {});
    },
  });
}

export function useRequestRecycleApproval() {
  return useMutation({
    mutationFn: ({ itemId }: { itemId: number }) => postRequestRecycleApproval(itemId),
  });
}
