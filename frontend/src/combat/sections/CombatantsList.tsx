import { ChallengeMeter } from '@/components/ChallengeMeter';
/**
 * CombatantsList — rail section showing PC and NPC combatant rows.
 *
 * PC rows: PersonaAvatar resolving the participant's primary-persona thumbnail
 *   (serializer `thumbnail_url` / `thumbnail_media_url`; resolved server-side with
 *   select_related, no per-PC query), falling back to a name-derived initial letter.
 *   Source: EncounterDetail.participants.
 *
 * NPC rows: PersonaAvatar resolving the opponent's persona thumbnail (serializer
 *   `thumbnail_url` / `thumbnail_media_url`), falling back to a name-derived initial
 *   letter when the opponent has no persona. Source: EncounterDetail.opponents.
 *
 * An opponent row that fights for the players, such as a companion, is listed under Allies.
 *
 * NPCs are visually distinct from PCs via a destructive-tinted border + background.
 *
 * Condition badges: each row renders its `active_conditions` as ConditionBadge
 *   chips that deep-link to the shared condition-detail modal on click.
 *
 * Opponent click-menu (#3381): each opponent row carries a kebab-trigger
 * dropdown (Radix, mirrors PersonaContextMenu.tsx's pattern) offering
 * Taunt/Demoralize/Parley/Mark: a kebab icon rather than the row itself as the
 * trigger, so it doesn't collide with the condition-badge deep-link already
 * on the row. Only rendered when the caller passes `canDeclareManeuvers`
 * (derived by CombatTurnPanel from `is_participant && status === 'declaring'`
 * — GM/observer rows never get the menu) and a `characterId` to dispatch as.
 *
 * Ally click-menu (#4737): an active ally's row (never the viewer's own) carries the same
 * kebab with Taunt, dispatched with `ally_participant_id` instead of `opponent_id`. The
 * target is goaded into a rolled surge at round resolution; exactly one id is ever sent.
 *
 * Engagement-lock badge (#3386): an opponent row shows "Locked: <PC name>" when
 * an active EngagementLock names them. The kebab menu additionally offers
 * "Engage in a duel" (hidden while anyone holds the lock) and "Disengage"
 * (only when the viewer's own participant holds it) since #3447 — dispatching
 * combat_engage/combat_disengage through the same generic registry seam.
 *
 * Opponent state badges (#3552): the public phase/enraged/wall-broken badges
 * come from state the room has already been narrated for (a phase transition,
 * an enrage line firing, a break celebration). The GM boss-state chip row
 * renders only when the GM-gated fields are non-null - the server sends
 * `null` for those fields to players, and always sends them together, so
 * `opponent.morale != null` alone gates the whole chip row.
 *
 * Mark badge (#4603): an opponent row shows "Marked by <name>" once per participant
 * whose mark currently sits on it (`encounter.marks`; a participant holds one mark, so
 * it moves when they mark someone else). The badge renders on every row, GM and
 * observer included; only the kebab menu's "Mark" item is gated by `canDeclareManeuvers`.
 *
 * Harvest (#5125): a slain opponent row carries the Primum the viewer's characters perceive on
 * it (`opponent.harvest_offers`, each naming the character who takes it) and offers Harvest.
 *
 * Phase 8, Task 8.3 — unified-combat-ui plan.
 */

import {
  COMPULSION_ITEM_CLASS,
  CompulsionCostTag,
  compulsionCost,
  type Compulsion,
} from '@/combat/components/CompulsionBanner';
import { MoraleStateChip } from '@/combat/standoff/MoraleStateChip';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { MoreVertical } from 'lucide-react';
import { toast } from 'sonner';
import { HarvestRow } from '@/scenes/components/HarvestRow';
import type { HarvestAnswer } from '@/scenes/harvestAnswer';
import { cn } from '@/lib/utils';
import { PersonaAvatar } from '@/components/PersonaAvatar';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ConditionBadge } from '../components/ConditionBadge';
import { shownHealth, sideOfOpponent } from '../duelSides';
import { combatKeys, useRegistryDispatch } from '../queries';
import { isDispatchFailure, shownLabel } from '../types';
import type { EncounterDetail, Participant, Opponent } from '../types';
import type { components } from '@/generated/api';

type ConditionInstance = components['schemas']['ConditionInstance'];

// ---------------------------------------------------------------------------
// ConditionRow — flex row of condition badges for a combatant
// ---------------------------------------------------------------------------

interface ConditionRowProps {
  /**
   * active_conditions is typed loosely as `{[key: string]: unknown}[]` on the
   * generated Participant/Opponent schemas (it's a SerializerMethodField); each
   * entry is really a ConditionInstance. Cast at the boundary.
   */
  conditions?: { [key: string]: unknown }[];
}

function ConditionRow({ conditions }: ConditionRowProps) {
  if (!conditions || conditions.length === 0) {
    return null;
  }
  // Backend already orders by display_priority desc; be defensive and re-sort.
  const sorted = [...(conditions as ConditionInstance[])].sort(
    (a, b) => b.display_priority - a.display_priority
  );
  return (
    <div className="mt-1 flex flex-wrap gap-1" data-testid="condition-row">
      {sorted.map((condition) => (
        <ConditionBadge key={condition.id} condition={condition} />
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export interface CombatantsListProps {
  encounter: EncounterDetail;
  /** The viewer's own compulsion (#4802), marked on the opponent menu's maneuvers. */
  compulsion?: Compulsion | null;
  /** Whether the section is collapsed. Controlled by parent (Task 8.6). */
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  /**
   * The viewer's character id — required to dispatch a maneuver from the
   * opponent click-menu (#3381). Omitted/0 for a GM/observer, who never gets
   * the menu regardless (see `canDeclareManeuvers`).
   */
  characterId?: number;
  /**
   * True when the viewer may declare a maneuver this round — mirrors
   * `isDeclaringPhase` in YourTurn.tsx (`encounter.status === 'declaring'`)
   * ANDed with `encounter.is_participant`. Threaded down from CombatTurnPanel
   * (the shared parent that mounts both YourTurn and CombatantsList) rather
   * than re-derived here, per #3381's leak-analysis: a GM/observer row must
   * never render the menu.
   */
  canDeclareManeuvers?: boolean;
}

// ---------------------------------------------------------------------------
// HP mini-bar
// ---------------------------------------------------------------------------

interface HpBarProps {
  health: number | null;
  maxHealth: number | null;
  className?: string;
}

function HpBar({ health, maxHealth, className }: HpBarProps) {
  if (health == null || !maxHealth) return null;
  return (
    <div className={className}>
      <ChallengeMeter
        compact
        meter={{
          label: 'Health',
          low: 0,
          high: maxHealth,
          value: health,
          lower_label: '',
          upper_label: '',
          two_way: false,
        }}
      />
    </div>
  );
}

/** What a participant row's click-menu offers against another player (#4737). It stays on the
 * rival's row in a duel: a taunted player rolls Composure, and the Taunt on an opponent row
 * would treat the rival as an NPC. */
const ALLY_MANEUVERS: { key: 'taunt'; label: string }[] = [{ key: 'taunt', label: 'Taunt' }];

interface AllyMenuProps {
  participant: Participant;
  encounterId: number;
  characterId: number;
}

/** Kebab menu on an ally row (#4737). Its own component so the dispatch hook mounts only
 * on rows that can be acted on. */
function AllyMenu({ participant, encounterId, characterId }: AllyMenuProps) {
  const { mutateAsync, isPending } = useRegistryDispatch(encounterId, characterId);

  async function handleManeuver(registryKey: string, label: string) {
    try {
      const result = await mutateAsync({
        registryKey,
        kwargs: {
          ally_participant_id: participant.id,
          ...shownLabel('ally_participant_id', participant.character_name),
        },
      });
      if (isDispatchFailure(result)) {
        toast.error(result.message ?? `Failed to ${label.toLowerCase()}.`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : `Failed to ${label.toLowerCase()}.`);
    }
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          data-testid={`participant-menu-trigger-${participant.id}`}
          aria-label={`Actions on ${participant.character_name}`}
          className="shrink-0 rounded p-1 text-muted-foreground hover:bg-accent/50 hover:text-foreground"
        >
          <MoreVertical className="h-4 w-4" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {ALLY_MANEUVERS.map(({ key, label }) => (
          <DropdownMenuItem
            key={key}
            disabled={isPending}
            data-testid={`participant-${key}-${participant.id}`}
            onClick={() => {
              handleManeuver(key, label).catch(() => {});
            }}
          >
            {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// ---------------------------------------------------------------------------
// ParticipantRow — one PC combatant row
// ---------------------------------------------------------------------------

interface ParticipantRowProps {
  participant: Participant;
  encounterId: number;
  characterId?: number;
  /** True when this row is the viewer's own participant: you cannot taunt yourself (#4737). */
  isViewer?: boolean;
  canDeclareManeuvers?: boolean;
  /** Name of the opponent this PC is engagement-locked to, if any (#3555). */
  lockedToName?: string;
  /** Names of companions currently ordered to defend this participant (#3576). */
  guardedByNames?: string[];
}

function ParticipantRow({
  participant,
  encounterId,
  characterId,
  isViewer = false,
  canDeclareManeuvers = false,
  lockedToName,
  guardedByNames = [],
}: ParticipantRowProps) {
  const showMenu =
    canDeclareManeuvers && characterId != null && !isViewer && participant.status === 'active';

  return (
    <div
      className="flex items-center gap-2 rounded p-1.5 hover:bg-accent/30"
      data-testid={`participant-row-${participant.id}`}
    >
      {/* Avatar — portrait resolves via the PC's primary persona thumbnail;
       * falls back to an initial-letter avatar when there is none (#630).
       */}
      <PersonaAvatar
        source={{
          name: participant.character_name,
          thumbnailUrl: participant.thumbnail_url,
          thumbnailMediaUrl: participant.thumbnail_media_url,
        }}
        size="sm"
      />

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="truncate text-xs font-medium text-foreground">
            {participant.character_name}
          </p>
          {participant.current_position && (
            <span
              data-testid="position-badge"
              className="shrink-0 rounded bg-muted px-1 py-0.5 text-[10px] text-muted-foreground"
            >
              {participant.current_position.name}
            </span>
          )}
          {lockedToName && (
            <span
              data-testid="engagement-lock-badge"
              className="shrink-0 rounded bg-primary/10 px-1 py-0.5 text-[10px] text-primary"
            >
              Locked: {lockedToName}
            </span>
          )}
          {guardedByNames.map((name) => (
            <span
              key={name}
              data-testid="companion-guard-badge"
              className="shrink-0 rounded bg-emerald-500/15 px-1 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300"
            >
              Guarded by {name}
            </span>
          ))}
        </div>
        {/* HP mini-bar */}
        <HpBar
          health={participant.health}
          maxHealth={participant.max_health ?? null}
          className="mt-0.5"
        />
        {/* Condition badges — deep-link to the condition-detail modal on click. */}
        <ConditionRow conditions={participant.active_conditions} />
      </div>

      {/* Ally click-menu (#4737) - a kebab, like the opponent rows'. */}
      {showMenu && (
        <AllyMenu participant={participant} encounterId={encounterId} characterId={characterId} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// OpponentRow — one NPC combatant row
// ---------------------------------------------------------------------------

interface OpponentRowProps {
  opponent: Opponent;
  encounterId: number;
  characterId?: number;
  canDeclareManeuvers?: boolean;
  /** Name of the PC this opponent is engagement-locked to, if any (#3386). */
  lockedToName?: string;
  /** True when the active lock on this opponent belongs to the viewer (#3447). */
  lockedToViewer?: boolean;
  /** Participants whose mark currently sits on this opponent, by mark id (#4603). */
  markedBy?: { id: number; name: string }[];
  /** The viewer's own compulsion, when she has one (#4802). */
  compulsion?: Compulsion | null;
}

/** Label for the GM boss-state morale chip (#3552) - defaults to "Steady". */
const MORALE_STATE_LABELS: Record<string, string> = {
  falter: 'Falter',
  break: 'Break',
};

function moraleStateLabel(state: string | null | undefined): string {
  return (state && MORALE_STATE_LABELS[state]) ?? 'Steady';
}

/** One opponent-targeted maneuver offered by the click-menu (#3381). */
const OPPONENT_MANEUVERS: {
  key: 'taunt' | 'combat_demoralize' | 'combat_parley' | 'combat_mark';
  label: string;
  /** The compulsion payload's key for this maneuver; Mark is free, so it has none. */
  compulsionKey?: string;
}[] = [
  { key: 'taunt', label: 'Taunt', compulsionKey: 'taunt' },
  { key: 'combat_demoralize', label: 'Demoralize', compulsionKey: 'demoralize' },
  { key: 'combat_parley', label: 'Parley', compulsionKey: 'parley' },
  { key: 'combat_mark', label: 'Mark' },
];

function OpponentRow({
  opponent,
  encounterId,
  characterId,
  canDeclareManeuvers = false,
  lockedToName,
  lockedToViewer = false,
  markedBy = [],
  compulsion = null,
}: OpponentRowProps) {
  // The viewer's own body stays in the list: a duel is decided by the health shown on it.
  const showMenu = canDeclareManeuvers && characterId != null && !opponent.is_viewer;
  const { mutateAsync, isPending } = useRegistryDispatch(encounterId, characterId ?? 0);
  // The answer is held here so it stays once the foe is no longer offered (#5125).
  const [harvestAnswer, setHarvestAnswer] = useState<HarvestAnswer | null>(null);
  const queryClient = useQueryClient();
  // Offers come one row per character who can take them; this viewer's own when she can.
  const actingCharacterId =
    opponent.harvest_offers.find((offer) => offer.character_id === characterId)?.character_id ??
    opponent.harvest_offers[0]?.character_id ??
    characterId ??
    0;
  const harvestOffers = opponent.harvest_offers.filter(
    (offer) => offer.character_id === actingCharacterId
  );

  async function handleManeuver(registryKey: string, label: string) {
    try {
      const result = await mutateAsync({
        registryKey,
        kwargs: { opponent_id: opponent.id, ...shownLabel('opponent_id', opponent.name) },
      });
      if (isDispatchFailure(result)) {
        toast.error(result.message ?? `Failed to ${label.toLowerCase()}.`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : `Failed to ${label.toLowerCase()}.`);
    }
  }

  return (
    <div
      className={cn(
        'flex items-center gap-2 rounded border border-destructive/30 bg-destructive/5 p-1.5',
        'hover:bg-destructive/10'
      )}
      data-testid={`opponent-row-${opponent.id}`}
    >
      {/* Avatar — portrait resolves via the opponent's persona thumbnail; falls
       * back to an initial-letter avatar when the opponent is persona-less.
       */}
      <PersonaAvatar
        source={{
          name: opponent.name,
          thumbnailUrl: opponent.thumbnail_url,
          thumbnailMediaUrl: opponent.thumbnail_media_url,
        }}
        size="sm"
      />

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="truncate text-xs font-medium text-foreground">{opponent.name}</p>
          {opponent.current_position && (
            <span
              data-testid="position-badge"
              className="shrink-0 rounded bg-muted px-1 py-0.5 text-[10px] text-muted-foreground"
            >
              {opponent.current_position.name}
            </span>
          )}
          {lockedToName && (
            <span
              data-testid="engagement-lock-badge"
              className="shrink-0 rounded bg-primary/10 px-1 py-0.5 text-[10px] text-primary"
            >
              Locked: {lockedToName}
            </span>
          )}
          {(opponent.current_phase ?? 1) > 1 && (
            <span
              data-testid="phase-badge"
              className={cn(
                'shrink-0 rounded bg-amber-500/15 px-1 py-0.5 text-[10px]',
                'text-amber-700 dark:text-amber-300'
              )}
            >
              Phase {opponent.current_phase}
            </span>
          )}
          {opponent.is_enraged && (
            <span
              data-testid="enraged-badge"
              className={cn(
                'shrink-0 rounded bg-destructive/15 px-1 py-0.5 text-[10px]',
                'text-destructive'
              )}
            >
              Enraged
            </span>
          )}
          <MoraleStateChip state={opponent.morale_state} />
          {opponent.is_wall_broken && (
            <span
              data-testid="wall-broken-badge"
              className={cn(
                'shrink-0 rounded bg-emerald-500/15 px-1 py-0.5 text-[10px]',
                'text-emerald-700 dark:text-emerald-300'
              )}
            >
              Wall broken
            </span>
          )}
        </div>
        {/* Mark badges (#4603) get their own wrapping row so a narrow rail never
         * squeezes the opponent's name to nothing. */}
        {markedBy.length > 0 && (
          <div className="mt-0.5 flex flex-wrap gap-1" data-testid="mark-badges">
            {markedBy.map(({ id, name }) => (
              <span
                key={id}
                data-testid="mark-badge"
                className={cn(
                  'shrink-0 rounded bg-sky-500/15 px-1 py-0.5 text-[10px]',
                  'text-sky-700 dark:text-sky-300'
                )}
              >
                Marked by {name}
              </span>
            ))}
          </div>
        )}
        {/* HP mini-bar */}
        <HpBar health={opponent.health} maxHealth={opponent.max_health} className="mt-0.5" />
        {/* Condition badges — deep-link to the condition-detail modal on click. */}
        <ConditionRow conditions={opponent.active_conditions} />
        {(harvestOffers.length > 0 || harvestAnswer) && (
          <div className="mt-1">
            <HarvestRow
              offers={harvestOffers}
              characterId={actingCharacterId}
              answer={harvestAnswer}
              onAnswer={(answer) => {
                setHarvestAnswer(answer);
                void queryClient.invalidateQueries({ queryKey: combatKeys.encounter(encounterId) });
              }}
            />
          </div>
        )}
        {/* GM boss-state chips (#3552) - the server sends every GM field together,
         * so `morale != null` alone gates the row. Hidden entirely for players. */}
        {opponent.morale != null && (
          <div
            data-testid="gm-boss-state"
            className="mt-1 flex flex-wrap gap-1 text-[10px] text-muted-foreground"
          >
            {opponent.phase_count != null && (
              <span className="rounded bg-muted px-1 py-0.5">
                Phase {opponent.current_phase}/{opponent.phase_count}
              </span>
            )}
            {opponent.damage_multiplier != null && Number(opponent.damage_multiplier) !== 1 && (
              <span className="rounded bg-muted px-1 py-0.5">x{opponent.damage_multiplier}</span>
            )}
            {opponent.break_bar_threshold != null &&
              opponent.break_bar_threshold > 0 &&
              opponent.break_bar_current != null && (
                <ChallengeMeter
                  compact
                  meter={{
                    label: 'Wall',
                    low: 0,
                    high: opponent.break_bar_threshold,
                    value: opponent.break_bar_current,
                    lower_label: 'Vulnerable',
                    upper_label: '',
                    two_way: false,
                  }}
                />
              )}
            {opponent.max_morale != null && (
              <ChallengeMeter
                compact
                meter={{
                  label: 'Morale',
                  low: 0,
                  high: opponent.max_morale,
                  value: opponent.morale,
                  lower_label: moraleStateLabel(opponent.morale_state),
                  upper_label: '',
                  two_way: false,
                }}
              />
            )}
          </div>
        )}
      </div>

      {/* Opponent click-menu (#3381) — Taunt/Demoralize/Parley. A kebab trigger
       * (not the row itself) avoids colliding with the condition-badge deep-link. */}
      {showMenu && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              data-testid={`opponent-menu-trigger-${opponent.id}`}
              aria-label={`Actions on ${opponent.name}`}
              className="shrink-0 rounded p-1 text-muted-foreground hover:bg-accent/50 hover:text-foreground"
            >
              <MoreVertical className="h-4 w-4" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {OPPONENT_MANEUVERS.map(({ key, label, compulsionKey }) => {
              const cost = compulsionKey ? compulsionCost(compulsion, compulsionKey) : null;
              return (
                <DropdownMenuItem
                  key={key}
                  disabled={isPending}
                  data-testid={`opponent-${key}-${opponent.id}`}
                  className={cost ? COMPULSION_ITEM_CLASS : undefined}
                  onClick={() => {
                    handleManeuver(key, label).catch(() => {});
                  }}
                >
                  {label}
                  {cost && <CompulsionCostTag cost={cost} />}
                </DropdownMenuItem>
              );
            })}
            {/* Engagement lock (#2020/#3447) — the web half #3396 deferred.
             * Engage offers when nobody holds the lock; Disengage when the
             * viewer holds it. A locked-to-someone-else opponent gets neither
             * (the backend would reject Engage with its own message anyway). */}
            {!lockedToName && (
              <DropdownMenuItem
                disabled={isPending}
                data-testid={`opponent-combat_engage-${opponent.id}`}
                onClick={() => {
                  handleManeuver('combat_engage', 'Engage').catch(() => {});
                }}
              >
                Engage in a duel
              </DropdownMenuItem>
            )}
            {lockedToViewer && (
              <DropdownMenuItem
                disabled={isPending}
                data-testid={`opponent-combat_disengage-${opponent.id}`}
                onClick={() => {
                  handleManeuver('combat_disengage', 'Disengage').catch(() => {});
                }}
              >
                Disengage
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// CombatantsList
// ---------------------------------------------------------------------------

export function CombatantsList({
  encounter,
  collapsed = false,
  onToggleCollapse,
  characterId,
  canDeclareManeuvers = false,
  compulsion = null,
}: CombatantsListProps) {
  const {
    participants,
    opponents,
    engagement_locks: engagementLocks,
    companion_orders: companionOrders,
    marks,
  } = encounter;

  // Map opponent id -> names of the participants whose mark sits on it (#4603).
  // A mark whose marker is not in the roster cannot be named, so it is skipped.
  const markedByOpponent = new Map<number, { id: number; name: string }[]>();
  for (const mark of marks ?? []) {
    const markerName = participants.find((p) => p.id === mark.participant_id)?.character_name;
    if (markerName === undefined) continue;
    const markers = markedByOpponent.get(mark.opponent_id) ?? [];
    markers.push({ id: mark.id, name: markerName });
    markedByOpponent.set(mark.opponent_id, markers);
  }

  // Map participant id -> companion names currently ordered to defend them (#3576).
  const guardedByNames = new Map<number, string[]>();
  for (const order of companionOrders ?? []) {
    if (order.defending_participant_id === null) continue;
    const names = guardedByNames.get(order.defending_participant_id) ?? [];
    names.push(order.companion_name);
    guardedByNames.set(order.defending_participant_id, names);
  }

  // Map opponent id -> locked PC's display name (#3386, read-only visibility),
  // and participant id -> locked opponent's name for the PC row (#3555).
  const lockedOpponentNames = new Map<number, string>();
  const lockedParticipantNames = new Map<number, string>();
  for (const lock of engagementLocks ?? []) {
    const pc = participants.find((p) => p.id === lock.participant_id);
    if (pc) {
      lockedOpponentNames.set(lock.opponent_id, pc.character_name);
    }
    const npc = opponents.find((o) => o.id === lock.opponent_id);
    if (npc) {
      lockedParticipantNames.set(lock.participant_id, npc.name);
    }
  }

  // #3447 — the viewer's own participant (CharacterSheet shares ObjectDB's pk,
  // so character_sheet_id compares directly against the characterId prop) and
  // the opponent ids whose active lock the viewer holds, for the Disengage item.
  const viewerParticipantId =
    characterId != null
      ? (participants.find((p) => p.character_sheet_id === characterId)?.id ?? null)
      : null;
  const viewerLockedOpponentIds = new Set<number>(
    (engagementLocks ?? [])
      .filter((lock) => viewerParticipantId !== null && lock.participant_id === viewerParticipantId)
      .map((lock) => lock.opponent_id)
  );

  return (
    <div className="rounded-md border border-border bg-card" data-testid="combatants-list-section">
      {/* Section header */}
      <button
        type="button"
        onClick={onToggleCollapse}
        className="flex w-full items-center justify-between px-3 py-2 text-left"
        aria-expanded={!collapsed}
        data-testid="combatants-list-toggle"
      >
        <span className="section-label">Combatants</span>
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
        <div className="space-y-2 border-t border-border px-3 py-2">
          {/* PC section */}
          {participants.length > 0 && (
            <div className="space-y-1">
              <p className="section-label">Players</p>
              {participants.map((p) => (
                <ParticipantRow
                  key={p.id}
                  participant={{ ...p, ...shownHealth(p, opponents) }}
                  encounterId={encounter.id}
                  characterId={characterId}
                  isViewer={p.id === viewerParticipantId}
                  canDeclareManeuvers={canDeclareManeuvers}
                  lockedToName={lockedParticipantNames.get(p.id)}
                  guardedByNames={guardedByNames.get(p.id)}
                />
              ))}
            </div>
          )}

          {/* NPC section: those who fight for the players, then those who fight them */}
          {(['ally', 'enemy'] as const).map((side) => {
            const rows = opponents.filter(
              (o) => sideOfOpponent(o, opponents, participants) === side
            );
            if (rows.length === 0) return null;
            return (
              <div key={side} className="space-y-1">
                <p className="section-label">{side === 'ally' ? 'Allies' : 'Opponents'}</p>
                {rows.map((o) => (
                  <OpponentRow
                    key={o.id}
                    opponent={o}
                    encounterId={encounter.id}
                    characterId={characterId}
                    canDeclareManeuvers={canDeclareManeuvers}
                    lockedToName={lockedOpponentNames.get(o.id)}
                    lockedToViewer={viewerLockedOpponentIds.has(o.id)}
                    markedBy={markedByOpponent.get(o.id)}
                    compulsion={compulsion}
                  />
                ))}
              </div>
            );
          })}

          {participants.length === 0 && opponents.length === 0 && (
            <p className="text-xs text-muted-foreground" data-testid="combatants-empty">
              No combatants yet.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
