/**
 * StoryTray — the persistent "your active stories" panel (#885).
 *
 * Lives as the Stories tab of the game sidebar. One row per active
 * mission: name, a live dot when options are actionable in the current
 * room, and the compass line (where this beat can happen). Expanding a
 * row opens its BeatCard. The tray never hosts non-live options — the
 * journal page carries the full ledger/history. A mission that just ended
 * keeps its last result here until the player dismisses it (#5746). Invitations waiting for an
 * answer come first, and whoever holds a mission can invite from its row.
 */
import { useState } from 'react';
import { Link } from 'react-router-dom';

import { Button } from '@/components/ui/button';

import { useResultHeld } from '@/checks/wheelHold';

import { BeatCard, BeatResult } from './BeatCard';
import { GroupBeatCard } from './GroupBeatCard';
import { AwaitingReport } from './ReportMissionDialog';
import { InvitePicker } from './InvitePicker';
import { PendingInvitesSection } from './PendingInvitesSection';
import {
  useBeat,
  useEndedMissions,
  useJournal,
  usePendingInvites,
  type EndedMission,
} from '../queries';
import type { JournalEntry } from '../types';

interface StoryTrayProps {
  /** Stable identifier of the player's current room (refetch key). */
  roomKey: string;
}

export function StoryTray({ roomKey }: StoryTrayProps) {
  const { data, isLoading } = useJournal();
  const { data: invites = [] } = usePendingInvites();
  const [openId, setOpenId] = useState<number | null>(null);
  const { ended, dismiss } = useEndedMissions();
  const active = (data?.results ?? []).filter((entry) => entry.status === 'active');
  // While the row is still listed, its own card shows the result.
  const over = ended.filter(
    (ending) => !active.some((entry) => entry.instance_id === ending.instanceId)
  );
  // A run whose result is still on show waits for Continue before it asks for the report.
  const unpaid = (data?.results ?? []).filter(
    (entry) =>
      entry.status === 'resolved' &&
      !ended.some((ending) => ending.instanceId === entry.instance_id)
  );

  if (isLoading) {
    return <div className="p-3 text-sm text-muted-foreground">…</div>;
  }
  if (active.length === 0 && unpaid.length === 0 && over.length === 0 && invites.length === 0) {
    return (
      <div className="space-y-2 p-3 text-sm text-muted-foreground" data-testid="story-tray-empty">
        <p>No active stories.</p>
        <Link to="/missions/journal" className="text-xs underline">
          Open the journal
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-2 p-2" data-testid="story-tray">
      <PendingInvitesSection invites={invites} />
      {over.map((ending) => (
        <EndedRow
          key={ending.instanceId}
          ending={ending}
          onContinue={() => dismiss(ending.instanceId)}
        />
      ))}
      {active.map((entry) => (
        <StoryRow
          key={entry.instance_id}
          entry={entry}
          roomKey={roomKey}
          open={openId === entry.instance_id}
          onToggle={() => setOpenId(openId === entry.instance_id ? null : entry.instance_id)}
        />
      ))}
      {unpaid.map((entry) => (
        <div
          key={entry.instance_id}
          className="space-y-2 rounded border p-2"
          data-testid={`story-unpaid-${entry.instance_id}`}
        >
          <p className="text-sm font-medium">{entry.template_name}</p>
          <AwaitingReport entry={entry} />
        </div>
      ))}
      <div className="px-1">
        <Link to="/missions/journal" className="text-xs text-muted-foreground underline">
          Full journal →
        </Link>
      </div>
    </div>
  );
}

function EndedRow({ ending, onContinue }: { ending: EndedMission; onContinue: () => void }) {
  const held = useResultHeld();
  return (
    <div className="rounded border" data-testid={`story-ended-${ending.instanceId}`}>
      <p className="px-2 py-1.5 text-sm font-medium">{ending.templateName}</p>
      <BeatResult result={ending.result} held={held} onContinue={onContinue} />
    </div>
  );
}

function StoryRow({
  entry,
  roomKey,
  open,
  onToggle,
}: {
  entry: JournalEntry;
  roomKey: string;
  open: boolean;
  onToggle: () => void;
}) {
  const { data: beat } = useBeat(entry.instance_id, roomKey);
  const liveHere = (beat?.options.length ?? 0) > 0;

  const renderOpen = () => {
    if (open) {
      return entry.participant_count > 1 ? (
        <GroupBeatCard
          instanceId={entry.instance_id}
          roomKey={roomKey}
          isContractHolder={entry.is_contract_holder}
        />
      ) : (
        <>
          <BeatCard instanceId={entry.instance_id} roomKey={roomKey} />
          {entry.is_contract_holder ? (
            <div className="px-2 pb-2">
              <InvitePicker instanceId={entry.instance_id} />
            </div>
          ) : null}
        </>
      );
    }
    return null;
  };

  return (
    <div className="rounded border" data-testid={`story-row-${entry.instance_id}`}>
      <Button
        variant="ghost"
        className="h-auto w-full justify-between whitespace-normal px-2 py-1.5 text-left"
        onClick={onToggle}
      >
        <span className="text-sm font-medium">{entry.template_name}</span>
        {liveHere ? (
          <span
            className="ml-2 h-2 w-2 shrink-0 rounded-full bg-primary"
            data-testid="story-live-dot"
            title="Active here"
          />
        ) : null}
      </Button>
      {!open ? <CompassLine entry={entry} /> : null}
      {renderOpen()}
    </div>
  );
}

function CompassLine({ entry }: { entry: JournalEntry }) {
  if (entry.compass_anywhere) {
    return (
      <p className="px-2 pb-1.5 text-xs text-muted-foreground">You can continue this anywhere.</p>
    );
  }
  if (entry.compass_rooms.length === 0) {
    return null;
  }
  return (
    <p className="px-2 pb-1.5 text-xs text-muted-foreground" data-testid="story-compass">
      {entry.compass_rooms.join(', ')}
    </p>
  );
}
