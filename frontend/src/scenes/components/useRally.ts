import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { toastAfterWheel } from '@/checks/toastAfterWheel';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import { refreshPlaceState } from '@/conditions/queries';
import { extractErrorMessage } from '@/lib/errors';

/** Send the registry action `rally` at a persona, against one condition when one is named. */
export function useRally(characterId: number | null, targetPersonaId: number) {
  const queryClient = useQueryClient();
  const { mutateAsync: dispatch, isPending } = useDispatchPlayerAction(characterId ?? 0);

  function rally(conditionId?: number): Promise<void> {
    return dispatch({
      ref: { backend: 'registry', registry_key: 'rally' },
      kwargs: {
        target: targetPersonaId,
        ...(conditionId === undefined ? {} : { condition_id: conditionId }),
      },
    })
      .then((result) => {
        if (result.message) {
          const { message } = result;
          toastAfterWheel(() => {
            if (isDispatchFailure(result)) toast.error(message);
            else toast.success(message);
          });
        }
        // The target's stage, and so this menu's list, may have changed.
        queryClient.invalidateQueries({ queryKey: ['persona-menu'] }).catch(() => {});
        refreshPlaceState(queryClient);
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
        throw err;
      });
  }

  return { rally, isPending };
}
