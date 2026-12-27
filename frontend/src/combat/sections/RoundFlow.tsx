/**
 * RoundFlow — rail section showing round status, declarations count,
 * and per-participant initiative chips.
 *
 * Data sources: EncounterDetail
 * - round_number
 * - participants[]
 * - participants[].is_ready, and current_round_actions[] (the viewer's own), for who has acted
 *
 * Chips are ordered by `resolution_order` (the server's PC initiative order).
 * Initiative chip states:
 * - Acted (✓): participant has a row in current_round_actions
 * - On deck (▶): the first not-yet-acted participant in resolution order while
 *   the round is declaring — the next PC to resolve
 * - Pending (…): a later not-yet-acted participant
 *
 * Phase 8, Task 8.5 — unified-combat-ui plan.
 * GM end-encounter control (#876): when the viewer is the scene GM and the
 * encounter is still live, an "End Encounter" button (AlertDialog-confirmed)
 * calls POST /api/combat/{id}/end/ via useEndEncounter.
 */

import { LabelParts } from '@/components/LabelParts';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { useEndEncounter } from '../queries';
import type { EncounterDetail, Participant, RoundAction, SurgeBeatTyped } from '../types';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface RoundFlowProps {
  encounter: EncounterDetail;
  /** Whether the section is collapsed. Controlled by parent (Task 8.6). */
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Build a set of participant IDs that have acted this round.
 *
 * `is_ready` covers everybody and says nothing of the choice. current_round_actions holds
 * only what this viewer may read, so on its own it counts the viewer alone.
 *
 * current_round_actions has shape {[key: string]: unknown}[]. The backend's
 * RoundActionSerializer includes `participant` (the CombatParticipant PK).
 * We read it safely with a type guard.
 */
function buildActedSet(participants: Participant[], roundActions: RoundAction[]): Set<number> {
  const acted = new Set<number>(participants.filter((p) => p.is_ready).map((p) => p.id));
  for (const action of roundActions) {
    const pid = action['participant'];
    if (typeof pid === 'number') {
      acted.add(pid);
    }
  }
  return acted;
}

// ---------------------------------------------------------------------------
// EscalationStrip — pressure level + tick narration for escalating encounters
// ---------------------------------------------------------------------------

const ROMAN = ['0', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];

/** Highest escalation level among participants (encounter-wide ramp). */
function escalationLevel(participants: Participant[]): number {
  return Math.max(0, ...participants.map((p) => p.escalation_level ?? 0));
}

function EscalationStrip({ encounter }: { encounter: EncounterDetail }) {
  if (!encounter.escalation_curve_name) {
    return null;
  }
  const level = escalationLevel(encounter.participants);
  return (
    <div
      className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1.5"
      data-testid="escalation-strip"
    >
      <span className="section-label text-amber-300">
        Escalation {ROMAN[Math.min(level, ROMAN.length - 1)]}
      </span>
      {encounter.escalation_tick_narration && (
        <p className="mt-0.5 text-xs italic text-muted-foreground">
          {encounter.escalation_tick_narration}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// SurgeBeats — dramatic surge lines for this round (#2013)
// ---------------------------------------------------------------------------

function SurgeBeats({ encounter }: { encounter: EncounterDetail }) {
  const beats: SurgeBeatTyped[] = encounter.surge_beats ?? [];
  // A beat with neither a narration line nor a roll line has nothing to show.
  const shown = beats.filter((beat) => beat.cause || beat.narration || beat.roll);
  if (shown.length === 0) {
    return null;
  }
  return (
    <div className="space-y-1" data-testid="surge-beats">
      {shown.map((beat) => (
        <div
          key={beat.id}
          className="rounded-r-md border-l-[3px] border-rose-500 bg-rose-500/10 px-2.5 py-1.5"
          data-testid="surge-beat-line"
        >
          {/* The surged player, GMs and staff read what caused the surge; everyone else
              reads the generic line. */}
          {(beat.cause || beat.narration) && (
            <p
              className="text-xs italic text-rose-800 dark:text-rose-300"
              data-testid="surge-beat-narration"
            >
              {beat.cause || beat.narration}
            </p>
          )}
          {beat.roll && (
            <p className="mt-0.5 text-[10px] text-muted-foreground" data-testid="surge-beat-roll">
              {beat.roll}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// InitiativeChip — one participant's acted/pending indicator
// ---------------------------------------------------------------------------

type ChipState = 'acted' | 'current' | 'pending';

interface ChipProps {
  participant: Participant;
  state: ChipState;
}

const CHIP_STYLES: Record<ChipState, string> = {
  acted: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-400',
  current: 'border-primary/60 bg-primary/15 text-primary',
  pending: 'border-border bg-muted text-muted-foreground',
};
const CHIP_GLYPH: Record<ChipState, string> = { acted: '✓', current: '▶', pending: '…' };
const CHIP_TITLE: Record<ChipState, string> = {
  acted: 'Acted this round',
  current: 'Next to resolve',
  pending: 'Pending',
};

function InitiativeChip({ participant, state }: ChipProps) {
  return (
    <div
      className={cn(
        'flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-medium',
        CHIP_STYLES[state]
      )}
      data-testid={`initiative-chip-${participant.id}`}
      data-state={state}
      title={CHIP_TITLE[state]}
    >
      <span className="shrink-0">{CHIP_GLYPH[state]}</span>
      <span className="max-w-[80px] truncate">{participant.character_name}</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// RoundFlow
// ---------------------------------------------------------------------------

export function RoundFlow({ encounter, collapsed = false, onToggleCollapse }: RoundFlowProps) {
  const {
    round_number: roundNumber,
    participants,
    current_round_actions: roundActions,
  } = encounter;

  const actedSet = buildActedSet(participants, roundActions);
  const actedCount = participants.filter((p) => actedSet.has(p.id)).length;
  const totalCount = participants.length;

  // Order chips by server initiative (resolution_order); participants not in it
  // (e.g. dead/unconscious — they can't act) trail in their original order.
  const resolutionOrder = encounter.resolution_order ?? [];
  const byId = new Map(participants.map((p) => [p.id, p]));
  const orderedParticipants: Participant[] = [
    ...resolutionOrder.map((id) => byId.get(id)).filter((p): p is Participant => p !== undefined),
    ...participants.filter((p) => !resolutionOrder.includes(p.id)),
  ];
  // On-deck actor: the first not-yet-acted participant in initiative order,
  // only meaningful while the round is still declaring.
  const currentActorId =
    encounter.status === 'declaring'
      ? (resolutionOrder.find((id) => !actedSet.has(id)) ?? null)
      : null;

  function chipState(p: Participant): ChipState {
    if (actedSet.has(p.id)) return 'acted';
    if (p.id === currentActorId) return 'current';
    return 'pending';
  }

  // GM end-encounter control (#876).
  const endEncounter = useEndEncounter(encounter.id);
  const showEndControl = encounter.is_gm && encounter.status !== 'completed';

  function handleEndEncounter() {
    endEncounter.mutate(undefined, {
      onError: (error: Error) => {
        toast.error(error.message || 'Failed to end encounter.');
      },
    });
  }

  return (
    <div className="rounded-md border border-border bg-card" data-testid="round-flow-section">
      {/* Section header */}
      <button
        type="button"
        onClick={onToggleCollapse}
        className="flex w-full items-center justify-between px-3 py-2 text-left"
        aria-expanded={!collapsed}
        data-testid="round-flow-toggle"
      >
        <span className="section-label">Round Flow</span>
        <span
          className={cn(
            'text-muted-foreground transition-transform',
            collapsed ? '-rotate-90' : 'rotate-0'
          )}
          aria-hidden="true"
        >
          ▾
        </span>
      </button>

      {/* Content */}
      {!collapsed && (
        <div className="space-y-3 border-t border-border px-3 py-2">
          {/* Round summary line */}
          <p className="text-xs text-muted-foreground" data-testid="round-flow-summary">
            <LabelParts>
              {`Round ${roundNumber ?? 0}`}
              {`${actedCount}/${totalCount} acted`}
            </LabelParts>
          </p>

          {/* Escalation strip (escalating encounters only) */}
          <EscalationStrip encounter={encounter} />

          {/* Dramatic surge beats this round (#2013) */}
          <SurgeBeats encounter={encounter} />

          {/* Declarations counter */}
          <div
            className="flex items-center justify-between rounded border border-border bg-muted/30 px-2 py-1"
            data-testid="declarations-counter"
          >
            <span className="text-xs text-muted-foreground">Declarations ready</span>
            <span className="text-xs font-semibold text-foreground">
              {actedCount} / {totalCount}
            </span>
          </div>

          {/* Initiative order chips */}
          {participants.length > 0 && (
            <div className="flex flex-wrap gap-1.5" data-testid="initiative-chips">
              {orderedParticipants.map((p) => (
                <InitiativeChip key={p.id} participant={p} state={chipState(p)} />
              ))}
            </div>
          )}

          {participants.length === 0 && (
            <p className="text-xs text-muted-foreground" data-testid="round-flow-empty">
              No participants yet.
            </p>
          )}

          {/* GM end-encounter control (#876) — confirm before the curtain falls. */}
          {showEndControl && (
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button
                  variant="destructive"
                  size="sm"
                  className="w-full"
                  disabled={endEncounter.isPending}
                  data-testid="end-encounter-trigger"
                >
                  {endEncounter.isPending ? 'Ending…' : 'End Encounter'}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>End this encounter?</AlertDialogTitle>
                  <AlertDialogDescription>
                    The outcome goes in the scene log. This cannot be undone.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction
                    onClick={handleEndEncounter}
                    disabled={endEncounter.isPending}
                    data-testid="end-encounter-confirm"
                  >
                    End Encounter
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          )}
        </div>
      )}
    </div>
  );
}
