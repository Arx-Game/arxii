import { useState } from 'react';
import { HiddenDivider } from '@/components/HiddenDivider';
import { PoseUnit } from './PoseUnit';
import { fetchInteraction } from '../queries';
import { isGameWritten } from '../hooks/useThreading';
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
export type Revealed = Pick<Interaction, 'content' | 'line'>;

/**
 * A thin divider shown for a run of consecutive muted interactions (#2087).
 * Click to expand — fetches the full content via the interaction detail endpoint.
 */
export function MutedDivider({
  count,
  ids,
  onReveal,
}: {
  count: number;
  ids: number[];
  onReveal: (rows: Record<number, Revealed>) => void;
}) {
  const [loading, setLoading] = useState(false);
  // A temporary scene keeps no poses (its live ids are negative), so there is nothing to fetch.
  const canOpen = ids.every((id) => id > 0);
  const label = canOpen ? `Show ${count} hidden` : `${count} hidden`;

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
      label={loading ? 'Loading…' : label}
      onClick={handleExpand}
      disabled={loading || !canOpen}
      testId="muted-divider"
    />
  );
}

type RenderItem =
  { type: 'interaction'; msg: Interaction } | { type: 'divider'; count: number; ids: number[] };

/**
 * The ACTION interaction IDs that are already embedded inside a POSE via action_links.
 * These are rendered inside their parent PoseUnit and are skipped at the top level to
 * avoid duplication.
 */
function linkedActionIdsOf(interactions: Interaction[]): Set<number> {
  const linked = new Set<number>();
  for (const msg of interactions) {
    for (const link of msg.action_links ?? []) {
      linked.add(link.action_interaction.id);
    }
  }
  return linked;
}

/** A run of muted interactions as the feed draws it: a divider, then its actions. */
function mutedItems(run: Interaction[]): RenderItem[] {
  if (run.length === 0) return [];
  // An action still shows, without its words, so that the scene stays coherent.
  return [
    { type: 'divider', count: run.length, ids: run.map((m) => m.id) },
    ...run.filter(isGameWritten).map((msg): RenderItem => ({ type: 'interaction', msg })),
  ];
}

/** Group consecutive muted interactions and insert dividers (#2087). */
function renderItems(
  interactions: Interaction[],
  revealed: Record<number, Revealed>
): RenderItem[] {
  // A hidden pose draws no actions, so each of its actions keeps a row of its own.
  const linkedActionIds = linkedActionIdsOf(
    interactions.filter((msg) => !msg.is_muted || msg.id in revealed)
  );
  const items: RenderItem[] = [];
  let mutedRun: Interaction[] = [];

  for (const msg of interactions) {
    if (msg.mode === 'action' && linkedActionIds.has(msg.id)) {
      continue;
    }
    if (msg.is_muted && !(msg.id in revealed)) {
      mutedRun.push(msg);
      continue;
    }
    items.push(...mutedItems(mutedRun), {
      type: 'interaction',
      msg: msg.id in revealed ? { ...msg, ...revealed[msg.id] } : msg,
    });
    mutedRun = [];
  }
  items.push(...mutedItems(mutedRun));
  return items;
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

  const items = renderItems(filteredInteractions, revealed);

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
