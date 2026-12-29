import { toast } from 'sonner';

import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import { plainText } from '@/lib/formatParser';

/** Ask for directions to a public room, or put them away (#6062). Neither moves the character. */
export function useDirections(characterId: number | null) {
  const { mutate, isPending } = useDispatchPlayerAction(characterId ?? 0);
  const dispatch = (registry_key: string, kwargs: Record<string, unknown>) =>
    mutate(
      { ref: { backend: 'registry', registry_key }, kwargs },
      {
        // The endpoint answers 200 for a refusal too, such as no way there (#3155).
        onSuccess: (result) => {
          if (isDispatchFailure(result))
            toast.error(result.message ?? "Couldn't find a way there.");
          else if (result.message) toast.success(plainText(result.message));
        },
        onError: (error: Error) => toast.error(error.message),
      }
    );
  return {
    start: (roomId: number) => dispatch('directions', { target: roomId }),
    stop: () => dispatch('stop_directions', {}),
    isPending,
  };
}
