import { useMutation, useQueryClient } from '@tanstack/react-query';
import { openKitEditor } from '@/game/kitEditor';
import { postUseItem } from '../api';
import { inventoryKeys } from './useInventory';

export function useUseItem(characterId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (itemId: number) => postUseItem(itemId),
    onSuccess: (result) => {
      // A disguise kit opens its editor on use (#5403).
      if (result.wears_kit_disguise) openKitEditor(characterId);
      qc.invalidateQueries({ queryKey: inventoryKeys.inventory(characterId) }).catch(() => {});
    },
  });
}
