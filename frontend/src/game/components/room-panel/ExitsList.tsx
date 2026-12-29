import { DoorOpen } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { TargetMenu } from '@/game/target-menu/TargetMenu';
import { dbrefToId } from '@/lib/dbref';
import type { PlacedRoomObject } from '@/hooks/types';

interface ExitsListProps {
  exits: PlacedRoomObject[];
  onExit: (exit: PlacedRoomObject) => void;
  partition: string;
  actorId: number | null;
  /** The exit the directions being followed take next (#6062). */
  nextExitId?: number;
}

export function ExitsList({ exits, onExit, partition, actorId, nextExitId }: ExitsListProps) {
  return (
    <div className="border-b px-3 py-2">
      <div className="section-label mb-1 flex items-center gap-1">
        <DoorOpen className="h-3 w-3" />
        Exits
      </div>
      {exits.length > 0 ? (
        <div className="flex flex-wrap gap-1">
          {exits.map((exit) => (
            <TargetMenu
              key={exit.dbref}
              partition={partition}
              actorId={actorId}
              target={{ kind: 'exits', target_id: dbrefToId(exit.dbref) }}
            >
              <Button
                variant={dbrefToId(exit.dbref) === nextExitId ? 'default' : 'outline'}
                title={dbrefToId(exit.dbref) === nextExitId ? 'Next on your way' : undefined}
                size="sm"
                className="h-auto min-h-11 max-w-full whitespace-normal break-words px-3 text-left text-xs"
                onClick={() => onExit(exit)}
              >
                {exit.name}
              </Button>
            </TargetMenu>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">No obvious exits.</p>
      )}
    </div>
  );
}
