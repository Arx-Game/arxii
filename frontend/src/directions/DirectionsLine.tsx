import { Route } from 'lucide-react';

import { Button } from '@/components/ui/button';
import type { DirectionsBlock } from '@/hooks/types';

import { useDirections } from './useDirections';

interface DirectionsLineProps {
  directions: DirectionsBlock;
  characterId: number | null;
}

/** Where the directions lead, the exit to take next and how far is left (#6062). */
export function DirectionsLine({ directions, characterId }: DirectionsLineProps) {
  const { stop, isPending } = useDirections(characterId);
  const { destination, steps } = directions;
  return (
    <div
      className="flex items-center gap-2 border-b bg-accent/40 px-3 py-2 text-xs"
      data-testid="directions-line"
    >
      <Route className="h-3 w-3 shrink-0" aria-hidden="true" />
      <p className="min-w-0 flex-1 break-words">
        <span className="font-medium">{destination}</span>
        {steps.length > 0 ? (
          <>
            : <span className="font-semibold text-primary">{steps[0].exit_name}</span>
            {`, ${steps.length} ${steps.length === 1 ? 'room' : 'rooms'} away`}
          </>
        ) : (
          ': no clear public path from here'
        )}
      </p>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-7 px-2 text-xs"
        aria-label="Stop directions"
        disabled={isPending}
        onClick={stop}
      >
        Stop
      </Button>
    </div>
  );
}
