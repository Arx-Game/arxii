import { useMutation, useQueryClient } from '@tanstack/react-query';
import { isWornKit } from '@/game/detailsBoxQueries';
import { postUseItem } from '../api';
import { inventoryKeys } from './useInventory';

export function useUseItem(characterId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (itemId: number) => {
      const result = await postUseItem(itemId);
      // A disguise kit opens its editor on use (#5403).
      return { ...result, wears_this_kit: await isWornKit(characterId, itemId) };
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: inventoryKeys.inventory(characterId) }).catch(() => {});
    },
  });
}
