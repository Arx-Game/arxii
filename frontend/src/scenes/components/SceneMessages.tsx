import { useState } from 'react';
import { HiddenDivider } from '@/components/HiddenDivider';
import { PoseUnit } from './PoseUnit';
import { fetchInteraction } from '../queries';
import type { PoseUnitAvatarClickPersona } from './PoseUnit';
import type { Interaction } from '../types';
import type { ActionAttachmentInfo } from '../actionTypes';

interface Props {
  sceneId: string;
  filteredInteractions: Interaction[];
  onAddTarget?: (personaName: string) => void;
  onAttachAction?: (action: ActionAttachmentInfo) => void;
  /** When true, shows the GM dramatic-moment tagging control on each pose (#1139). */
  canGm?: boolean;
  /** Avatar identity-click affordance passthrough to PoseUnit (#2156). */
  onAvatarClick?: (persona: PoseUnitAvatarClickPersona) => void;
  readOnly?: boolean;
  /** Reply to a pose (#4128): the avatar's play menu offers it. */
  onReply?: (interaction: Interaction) => void;
  /** Passthrough to PoseUnit's parent-reply chip (#3787) -- see its own doc comment. */
  interactionsById?: ReadonlyMap<number, Interaction>;
}

/** What the feed leaves blank for a muted row: its words, and the line that names the speaker. */
type Revealed = Pick<Interaction, 'content' | 'line'>;

/**
 * A thin divider shown for a run of consecutive muted interactions (#2087).
 * Click to expand — fetches the full content via the interaction detail endpoint.
 */
function MutedDivider({
  count,
  ids,
  onReveal,
}: {
  count: number;
  ids: number[];
  onReveal: (rows: Record<number, Revealed>) => void;
}) {
  const [loading, setLoading] = useState(false);

  async function handleExpand() {
    setLoading(true);
    try {
      const rows = await Promise.all(ids.map(fetchInteraction));
      onReveal(
        Object.fromEntries(
          rows.map((row) => [row.id, { content: row.content ?? '', line: row.line }])
        )
      );
    } catch {
      // Silently fail — the divider stays collapsed.
    } finally {
      setLoading(false);
    }
  }

  return (
    <HiddenDivider
      label={loading ? 'Loading…' : `${count} hidden · click to expand`}
      onClick={handleExpand}
      disabled={loading}
      testId="muted-divider"
    />
  );
}

export function SceneMessages({
  sceneId,
  filteredInteractions,
  onAddTarget,
  onAttachAction,
  canGm,
  onAvatarClick,
  readOnly = false,
  onReply,
  interactionsById,
}: Props) {
  // The muted rows the reader has expanded, by interaction id.
  const [revealed, setRevealed] = useState<Record<number, Revealed>>({});

  // Collect the set of ACTION interaction IDs that are already embedded inside
  // a POSE via action_links. These are rendered inside their parent PoseUnit
  // and should be skipped at the top-level iteration to avoid duplication.
  const linkedActionIds = new Set<number>();
  for (const msg of filteredInteractions) {
    if (msg.action_links && msg.action_links.length > 0) {
      for (const link of msg.action_links) {
        linkedActionIds.add(link.action_interaction.id);
      }
    }
  }

  // Group consecutive muted interactions and insert dividers (#2087).
  type RenderItem =
    { type: 'interaction'; msg: Interaction } | { type: 'divider'; count: number; ids: number[] };

  const items: RenderItem[] = [];
  let mutedRun: Interaction[] = [];

  function flushMutedRun() {
    if (mutedRun.length > 0) {
      items.push({
        type: 'divider',
        count: mutedRun.length,
        ids: mutedRun.map((m) => m.id),
      });
      // Also push the muted interactions themselves (with blanked content) so the
      // action/mode still shows. The divider is visual grouping, not exclusion.
      for (const m of mutedRun) {
        items.push({ type: 'interaction', msg: m });
      }
      mutedRun = [];
    }
  }

  for (const msg of filteredInteractions) {
    if (msg.mode === 'action' && linkedActionIds.has(msg.id)) {
      continue;
    }
    if (msg.is_muted && !(msg.id in revealed)) {
      mutedRun.push(msg);
    } else {
      flushMutedRun();
      items.push({
        type: 'interaction',
        msg: msg.id in revealed ? { ...msg, ...revealed[msg.id] } : msg,
      });
    }
  }
  flushMutedRun();

  return (
    <div>
      {items.map((item) => {
        if (item.type === 'divider') {
          return (
            <MutedDivider
              key={`divider-${item.ids[0]}`}
              count={item.count}
              ids={item.ids}
              onReveal={(rows) => setRevealed((before) => ({ ...before, ...rows }))}
            />
          );
        }
        const msg = item.msg;
        return (
          <PoseUnit
            key={msg.id}
            interaction={msg}
            sceneId={sceneId}
            onAddTarget={onAddTarget}
            onAttachAction={onAttachAction}
            canGm={canGm}
            onAvatarClick={onAvatarClick}
            readOnly={readOnly}
            onReply={onReply}
            interactionsById={interactionsById}
          />
        );
      })}
    </div>
  );
}
