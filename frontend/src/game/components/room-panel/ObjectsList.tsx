import { useState } from 'react';
import { ChevronDown, ChevronRight, Package } from 'lucide-react';
import { toast } from 'sonner';

import type { RoomStateObject } from '@/hooks/types';
import { Button } from '@/components/ui/button';
import { FormattedContent } from '@/components/FormattedContent';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import { dbrefToId, roomRowKey } from '@/lib/dbref';
import { MissionBoardDialog } from '@/missions/components/MissionBoardDialog';
import { TargetMenu } from '@/game/target-menu/TargetMenu';

interface ObjectsListProps {
  objects: RoomStateObject[];
  /** The active puppet's ObjectDB pk — required to dispatch examine (#3044). */
  characterId?: number | null;
  accountId?: number | null;
}

/**
 * Room objects panel (#3044). Rows expand on click to dispatch `look` through
 * the same `action.run()` seam telnet's `CmdLook` uses — the object's own
 * `maybe_dispatch_on_examine`/mission hooks fire identically to telnet, and
 * the returned description renders in place. A row flagged `is_mission_board`
 * (an object with an active BOARD-kind MissionGiver, #2044) also gets a
 * "View Board" button opening `MissionBoardDialog` — the notice-board front
 * door, kept separate from plain examine so taking a posting doesn't require
 * parsing free text out of the description.
 */
/** The examine pane: the text once it arrives, otherwise why it has not. */
function examineBody(text: string | undefined, isPending: boolean) {
  if (text !== undefined) return <FormattedContent content={text} />;
  return isPending ? 'Looking…' : 'Cannot examine right now.';
}

export function ObjectsList({ objects, characterId, accountId = null }: ObjectsListProps) {
  const [expandedDbref, setExpandedDbref] = useState<string | null>(null);
  const [examineText, setExamineText] = useState<Record<string, string>>({});
  const [boardDbref, setBoardDbref] = useState<string | null>(null);
  const { mutate: dispatchLook, isPending } = useDispatchPlayerAction(characterId ?? 0);

  if (objects.length === 0) return null;

  const boardObject = objects.find((obj) => roomRowKey(obj) === boardDbref) ?? null;

  const handleToggle = (obj: RoomStateObject) => {
    const key = roomRowKey(obj);
    const nowOpen = expandedDbref !== key;
    setExpandedDbref(nowOpen ? key : null);
    if (!nowOpen || examineText[key] !== undefined || characterId == null) {
      return;
    }
    dispatchLook(
      {
        ref: { backend: 'registry', registry_key: 'look' },
        // A character nobody is playing is listed here too, and is named by their face. The
        // label is the name the row shows: a refusal quotes it back.
        kwargs:
          obj.persona_id != null
            ? { target_persona_id: obj.persona_id, labels: { target_persona_id: obj.name } }
            : { target_id: dbrefToId(obj.dbref ?? ''), labels: { target_id: obj.name } },
      },
      {
        onSuccess: (result) => {
          if (isDispatchFailure(result)) {
            toast.error(result.message ?? `Couldn't examine ${obj.name}.`);
            return;
          }
          setExamineText((prev) => ({ ...prev, [key]: result.message ?? '' }));
        },
        onError: () => toast.error(`Couldn't examine ${obj.name}.`),
      }
    );
  };

  return (
    <div className="px-3 py-2">
      <div className="mb-1 flex items-center gap-1 text-xs font-semibold uppercase text-muted-foreground">
        <Package className="h-3 w-3" />
        Objects ({objects.length})
      </div>
      <ul className="space-y-1">
        {objects.map((obj) => {
          const key = roomRowKey(obj);
          const isExpanded = expandedDbref === key;
          const toggle = (
            <button
              type="button"
              className="flex min-h-11 flex-1 items-center gap-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => handleToggle(obj)}
              data-testid={`examine-toggle-${key}`}
            >
              {isExpanded ? (
                <ChevronDown className="h-3 w-3 shrink-0" />
              ) : (
                <ChevronRight className="h-3 w-3 shrink-0" />
              )}
              {obj.thumbnail_url ? (
                <img
                  src={obj.thumbnail_url}
                  alt={obj.name}
                  className="h-5 w-5 rounded object-cover"
                />
              ) : (
                <div className="h-5 w-5 shrink-0 rounded bg-muted" />
              )}
              <span className="text-xs">{obj.name}</span>
            </button>
          );
          return (
            <li key={key} className="flex flex-col gap-1">
              <div className="flex items-center gap-2">
                {obj.dbref ? (
                  <TargetMenu
                    partition={accountId === null ? '' : `account-${accountId}`}
                    actorId={characterId ?? null}
                    target={{ kind: 'objects', target_id: dbrefToId(obj.dbref) }}
                  >
                    {toggle}
                  </TargetMenu>
                ) : (
                  toggle
                )}
                {obj.is_mission_board ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="min-h-11 shrink-0 px-2 text-xs"
                    onClick={() => setBoardDbref(key)}
                    data-testid={`open-board-${key}`}
                  >
                    View Board
                  </Button>
                ) : null}
              </div>
              {isExpanded ? (
                <div
                  className="ml-5 whitespace-pre-wrap text-xs text-muted-foreground"
                  data-testid={`examine-text-${key}`}
                >
                  {examineBody(examineText[key], isPending)}
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {boardObject ? (
        <MissionBoardDialog
          boardObjectId={dbrefToId(boardObject.dbref ?? '')}
          boardName={boardObject.name}
          open
          onOpenChange={(next) => {
            if (!next) setBoardDbref(null);
          }}
        />
      ) : null}
    </div>
  );
}
