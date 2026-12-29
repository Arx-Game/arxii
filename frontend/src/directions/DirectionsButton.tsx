import { Button } from '@/components/ui/button';

import { useDirections } from './useDirections';

interface DirectionsButtonProps {
  characterId: number | null;
  roomId: number;
  /** The place's name, for a reader who hears the button alone. */
  place: string;
}

export function DirectionsButton({ characterId, roomId, place }: DirectionsButtonProps) {
  const { start, isPending } = useDirections(characterId);
  return (
    <Button
      type="button"
      variant="link"
      size="sm"
      className="h-auto shrink-0 p-0 text-xs"
      aria-label={`Directions to ${place}`}
      disabled={isPending || characterId == null}
      onClick={() => start(roomId)}
    >
      Directions
    </Button>
  );
}
