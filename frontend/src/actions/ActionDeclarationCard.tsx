/**
 * ActionDeclarationCard — shared core action-declaration UI.
 *
 * Used by both scenes and combat. Contract per spec §4 of
 * docs/superpowers/specs/2026-05-23-unified-combat-ui-design.md.
 *
 * Props:
 * - characterId     — Evennia ObjectDB pk. NOT characterSheetId. Used with
 *                     useAvailableActionsQuery (scenes/actionQueries).
 * - characterSheetId — CharacterSheet pk. Used by the applicable-pulls API
 *                      (POST /api/magic/applicable-pulls/). The two IDs are
 *                      different objects; the parent supplies both. Phase 7
 *                      CombatTurnPanel knows both.
 *
 * Deferred (not in this phase):
 * - `onSubmit` — wired by the combat panel in Phase 7.
 * - Real target picker with combatants list — deferred to Phase 7.
 */

import { useEffect, useMemo, useState } from 'react';
import { Flame } from 'lucide-react';
import { cn } from '@/lib/utils';
import { SetOffRow } from '@/actions/SetOffRow';
import { SET_OFF_META, setOffLabel } from '@/combat/setOff';
import { useAvailableActionsQuery } from '@/scenes/actionQueries';
import { SurroundingsLines } from '@/magic/components/SurroundingsLines';
import { surroundingsForPick } from '@/magic/surroundingsForPick';
import type { CastPreview, PlayerAction } from '@/scenes/actionTypes';
import { useCharacterResonances, useThreads } from '@/magic/queries';
import { ThreadPullPicker } from '@/magic/components/threads/ThreadPullPicker';
import { PullBurnInput } from '@/magic/components/threads/PullBurnInput';
import type { StrainBurn } from '@/magic/burn';
import {
  keepOneTier,
  picksOf,
  pullFromPicks,
  pullWithPayer,
  type PullLookup,
  type TierPicks,
} from '@/magic/pullSelection';
import type { PullSelection } from '@/magic/components/threads/ThreadPullDialog';
import type { ApplicablePullsRequest, CastResonanceOption } from '@/magic/types';
import type {
  ActionContext,
  CastPosition,
  EffortLevel,
  PositionTargetShape,
  TargetOption,
} from './types';
import type { PositionAdjacencyItem, PositionNode } from '@/combat/types';
import { CheckContext } from '@/quirks/components/CheckContext';
import { NO_CHECK_CONTEXT } from '@/quirks/checkContext';
import { hopDistance, isPositionReachable, isTargetReachable } from '@/combat/reach';

// ---------------------------------------------------------------------------
// Public props contract
// ---------------------------------------------------------------------------

export interface ActionDeclarationCardProps {
  /** Evennia ObjectDB pk for the character. NOT characterSheetId. */
  characterId: number;
  /**
   * CharacterSheet pk. Used by the applicable-pulls API. Different from
   * characterId (ObjectDB). Phase 7 CombatTurnPanel supplies both.
   */
  characterSheetId: number;
  actionContext: ActionContext;
  onContextChange: (next: ActionContext) => void;
  readOnly?: boolean;
  /**
   * Selectable combatants for the focused-target picker (#1001a). When provided
   * (combat), the picker lists real opponents/allies; when omitted (scenes), it
   * falls back to the kind-only selector.
   */
  targets?: TargetOption[];
  /**
   * Reach pre-filter props (#532). When all three are provided, the target
   * picker disables options that are out of range for the selected technique.
   */
  /** The selected technique's reach constraint ("same" | "adjacent" | "any" | null). */
  reach?: string | null;
  /** The acting participant's current position PK, or null if unplaced. */
  actorPositionId?: number | null;
  /** The encounter's position adjacency graph. */
  positionAdjacency?: PositionAdjacencyItem[];
  /**
   * Cast-time position-targeting props (#2206). When the selected technique's
   * `positionTargetShape` is "single" or "pair", the card renders a Position
   * group. `positions` is the same position-node source `CombatTacticalMap`
   * uses (`EncounterDetail.position_nodes`), threaded down by the caller.
   */
  /** The selected technique's cast-time position-targeting shape. */
  positionTargetShape?: PositionTargetShape;
  /** The encounter's position nodes (id/name/kind) to pick from. */
  positions?: PositionNode[];
  /** Lifted position selection state (owned by the caller, e.g. YourTurn). */
  castPosition?: CastPosition;
  /** Setter for the lifted position selection state. */
  onCastPositionChange?: (next: CastPosition) => void;
  /**
   * The resonance the player picked to work the cast in (#5231), or null for her usual one.
   * The cost preview shows the place's warnings for that pick (#3771).
   */
  castResonanceId?: number | null;
  /**
   * Strain slider max (#3446) — ParticipantSerializer.available_strain,
   * threaded by YourTurn. Omitted = no strain control rendered (the scene
   * ActionPanel carries its own slider; passive slots never overcommit).
   */
  strainMax?: number;
  /** Server-derived ordinary-cast preview. Omitted for scene actions. */
  strainPreview?: PlayerAction['strain'];
  /**
   * Resonance burn on this round's thread pull (#4736), shown in the Strain area
   * beside the anima strain. Omitted when no pull is chosen.
   */
  strainBurn?: StrainBurn;
  /**
   * The round's thread pull, owned by the caller that sends it (#3771): the Thread Pulls
   * list shows it and writes it, once a technique is chosen. Omitted (a passive card, whose
   * declaration carries no pull), the card offers none.
   */
  threadPull?: ThreadPullBinding;
  /**
   * A pick shown first in the action pick row, ahead of the techniques (combat's Strike,
   * #4858). Picked, its panel sits directly under the row and the technique-only sections
   * (effort, cost, thread pulls) step aside; the target selection stays shared.
   */
  leadingPick?: LeadingPick;
  /**
   * Highlighted rows listed under the pick row in "Your action" (combat's "Set off", #4154).
   * Each one is an action in itself: choosing it declares it.
   */
  rowPicks?: RowPick[];
}

export interface RowPick {
  key: string;
  label: string;
  /** Second line under the label. */
  detail?: string;
  /** Right-hand tag. */
  meta: string;
  selected: boolean;
  disabled?: boolean;
  title?: string;
  onSelect: () => void;
}

export interface ThreadPullBinding {
  selection: PullSelection | null;
  onChange: (update: (current: PullSelection | null) => PullSelection | null) => void;
}

export interface LeadingPick {
  label: string;
  selected: boolean;
  onSelect: () => void;
  /** Shown under the pick row while the pick is selected. */
  panel: React.ReactNode;
}

// ---------------------------------------------------------------------------
// Effort pills sub-component
// ---------------------------------------------------------------------------

function strainPowerBonus(
  preview: NonNullable<PlayerAction['strain']>,
  commitment: number
): number {
  let remaining = Math.max(commitment, 0);
  let rate = preview.conversion_base;
  let bonus = 0;
  const step = Math.max(preview.diminishing_step, 1);
  while (remaining > 0) {
    const take = Math.min(remaining, step);
    bonus += take * rate;
    remaining -= take;
    rate = Math.max(rate - 1, preview.diminishing_floor);
  }
  return bonus;
}

const EFFORT_LABELS: Record<EffortLevel, string> = {
  VERY_LOW: 'Very Low',
  LOW: 'Low',
  MEDIUM: 'Medium',
  HIGH: 'High',
  VERY_HIGH: 'Very High',
};

const EFFORT_ORDER: EffortLevel[] = ['VERY_LOW', 'LOW', 'MEDIUM', 'HIGH', 'VERY_HIGH'];

interface EffortSelectorProps {
  selected: EffortLevel;
  onChange: (effort: EffortLevel) => void;
  disabled?: boolean;
}

function EffortSelector({ selected, onChange, disabled }: EffortSelectorProps) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {EFFORT_ORDER.map((level) => (
        <button
          key={level}
          type="button"
          disabled={disabled}
          onClick={() => onChange(level)}
          className={cn(
            'rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            selected === level
              ? 'border-primary bg-primary text-primary-foreground'
              : 'border-border bg-background text-muted-foreground hover:border-primary/50 hover:text-foreground'
          )}
        >
          {EFFORT_LABELS[level]}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Technique picker sub-component
// ---------------------------------------------------------------------------

interface TechniquePickerProps {
  techniques: PlayerAction[];
  selectedId: number | undefined;
  onSelect: (techniqueId: number) => void;
  disabled?: boolean;
  leadingPick?: LeadingPick;
}

function TechniquePicker({
  techniques,
  selectedId,
  onSelect,
  disabled,
  leadingPick,
}: TechniquePickerProps) {
  if (techniques.length === 0 && leadingPick === undefined) {
    return <p className="text-xs text-muted-foreground">No techniques available.</p>;
  }

  // Ultimates sort first (#4098) so a readied ultimate isn't buried in the
  // ordinary technique list.
  const ordered = [...techniques].sort((a, b) => Number(!!b.is_ultimate) - Number(!!a.is_ultimate));

  return (
    <div className="flex flex-wrap gap-1.5">
      {leadingPick !== undefined && (
        <button
          type="button"
          disabled={disabled}
          onClick={leadingPick.onSelect}
          aria-pressed={leadingPick.selected}
          data-testid="leading-pick"
          className={cn(
            'rounded border px-2.5 py-1 text-left text-xs font-medium transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            leadingPick.selected
              ? 'border-primary bg-primary/10 text-primary'
              : 'border-border bg-background text-foreground hover:border-primary/50'
          )}
        >
          {leadingPick.label}
        </button>
      )}
      {ordered.map((action) => {
        const techId = action.ref.technique_id;
        if (techId === null) return null;
        const isSelected = selectedId === techId;
        return (
          <button
            key={techId}
            type="button"
            disabled={disabled || !action.prerequisite_met}
            onClick={() => onSelect(techId)}
            title={
              action.prerequisite_reasons.length > 0
                ? action.prerequisite_reasons.join('; ')
                : action.description
            }
            className={cn(
              'rounded border px-2.5 py-1 text-left text-xs font-medium transition-colors',
              'disabled:cursor-not-allowed disabled:opacity-50',
              action.is_ultimate && 'border-fuchsia-500/60 text-fuchsia-300',
              action.is_ultimate && (isSelected ? 'bg-fuchsia-900/50' : 'bg-fuchsia-950/30'),
              !action.is_ultimate &&
                (isSelected
                  ? 'border-primary bg-primary/10 text-primary'
                  : 'border-border bg-background text-foreground hover:border-primary/50')
            )}
          >
            {action.is_ultimate && (
              <Flame data-testid="ultimate-chip-mark" className="mr-1 inline h-3 w-3" aria-hidden />
            )}
            {action.display_name}
          </button>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Target picker sub-component (placeholder — real picker wired in Phase 7)
// ---------------------------------------------------------------------------

interface TargetPickerProps {
  targetId: number | undefined;
  targetKind: ActionContext['targetKind'];
  onTargetChange: (targetKind: ActionContext['targetKind'], targetId: number | undefined) => void;
  disabled?: boolean;
  /** Real combatants (combat). When undefined, render the kind-only fallback. */
  targets?: TargetOption[];
  /** Reach pre-filter — technique's reach constraint (#532). */
  reach?: string | null;
  /** Actor's current position PK for the reach check. */
  actorPositionId?: number | null;
  /** Room's position adjacency graph for the reach check. */
  positionAdjacency?: PositionAdjacencyItem[];
}

/**
 * The fallback selector only picks a kind; the combatant list, reach and position
 * graph belong to the richer `TargetPicker` and are deliberately not in scope here.
 */
type TargetKindSelectProps = Pick<
  TargetPickerProps,
  'targetId' | 'targetKind' | 'onTargetChange' | 'disabled'
>;

/** Kind-only fallback selector used in scenes (no combatant list available). */
function TargetKindSelect({
  targetId,
  targetKind,
  onTargetChange,
  disabled,
}: TargetKindSelectProps) {
  return (
    <select
      disabled={disabled}
      value={targetKind ?? ''}
      onChange={(e) => {
        const kind = e.target.value as ActionContext['targetKind'];
        onTargetChange(kind || undefined, targetId);
      }}
      className="rounded border border-border bg-background px-2 py-1 text-xs text-foreground"
    >
      <option value="">(no target)</option>
      <option value="opponent">Opponent</option>
      <option value="ally">Ally</option>
      <option value="social">Social</option>
      <option value="self">Self</option>
    </select>
  );
}

/** One combatant button. */
/**
 * Out-of-reach explanation for a disabled target/position (#3555): the hop
 * count when a path exists, "no path" when the graph does not connect them.
 * `distance` is `hopDistance`'s result; null means unplaced or unconnected.
 */
function outOfReachHint(distance: number | null): { title: string; chip: string | null } {
  if (distance == null) {
    return { title: 'Out of reach for this technique (no path)', chip: null };
  }
  const away = distance === 1 ? '1 position away' : `${distance} positions away`;
  return { title: `Out of reach for this technique (${away})`, chip: away };
}

function TargetButton({
  option,
  selected,
  disabled,
  title,
  hint,
  onSelect,
}: {
  option: TargetOption;
  selected: boolean;
  disabled?: boolean;
  title?: string;
  /** Muted suffix shown after the name, e.g. the hop distance (#3555). */
  hint?: string | null;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onClick={onSelect}
      className={cn(
        'rounded border px-2.5 py-1 text-left text-xs font-medium transition-colors',
        'disabled:cursor-not-allowed disabled:opacity-50',
        selected
          ? 'border-primary bg-primary/10 text-primary'
          : 'border-border bg-background text-foreground hover:border-primary/50'
      )}
    >
      {option.name}
      {hint && (
        <span className="ml-1 font-normal text-muted-foreground" data-testid="reach-distance">
          {hint}
        </span>
      )}
    </button>
  );
}

function TargetPicker(props: TargetPickerProps) {
  const {
    targetId,
    targetKind,
    onTargetChange,
    disabled,
    targets,
    reach,
    actorPositionId,
    positionAdjacency,
  } = props;

  // Scenes: no combatant list → kind-only selector.
  if (targets === undefined) {
    return (
      <div className="flex items-center gap-2">
        <TargetKindSelect {...props} />
      </div>
    );
  }

  const opponents = targets.filter((t) => t.kind === 'opponent');
  const allies = targets.filter((t) => t.kind === 'ally');
  // Volatile objects the cast can set off (#4154). The server lists only those the technique's
  // reach covers, so no reach pre-filter applies.
  const volatiles = targets.filter((t) => t.kind === 'volatile');
  const hasSelection = targetKind !== undefined && targetId !== undefined;

  const renderGroup = (label: string, options: TargetOption[]) =>
    options.length > 0 && (
      <div className="space-y-1">
        <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
        <div className="flex flex-wrap gap-1.5">
          {options.map((option) => {
            // Reach pre-filter (#532): disable targets out of range for the selected technique.
            const reachable = isTargetReachable(
              reach,
              actorPositionId,
              option.positionId,
              positionAdjacency ?? []
            );
            const isDisabledByReach = !reachable;
            // Hop distance (#3555): "two away" and "five away" no longer look the same.
            const hint = isDisabledByReach
              ? outOfReachHint(
                  hopDistance(positionAdjacency ?? [], actorPositionId, option.positionId)
                )
              : null;
            return (
              <TargetButton
                key={`${option.kind}-${option.id}`}
                option={option}
                selected={targetKind === option.kind && targetId === option.id}
                disabled={disabled || isDisabledByReach}
                title={hint?.title}
                hint={hint?.chip}
                onSelect={() => onTargetChange(option.kind, option.id)}
              />
            );
          })}
        </div>
      </div>
    );

  return (
    <div className="space-y-2" data-testid="combatant-target-picker">
      {targets.length === 0 ? (
        <p className="text-xs text-muted-foreground">No targets available.</p>
      ) : (
        <>
          {renderGroup('Opponents', opponents)}
          {renderGroup('Allies', allies)}
          {volatiles.length > 0 && (
            <div className="space-y-1">
              {volatiles.map((option) => (
                <SetOffRow
                  key={`volatile-${option.id}`}
                  label={setOffLabel(option.name)}
                  detail={option.detail}
                  meta={SET_OFF_META}
                  selected={targetKind === 'volatile' && targetId === option.id}
                  disabled={disabled}
                  testId={`cast-set-off-${option.id}`}
                  onSelect={() => onTargetChange('volatile', option.id)}
                />
              ))}
            </div>
          )}
          <button
            type="button"
            disabled={disabled || !hasSelection}
            onClick={() => onTargetChange(undefined, undefined)}
            className={cn(
              'text-[11px] underline-offset-2 transition-colors',
              hasSelection
                ? 'text-muted-foreground hover:text-foreground hover:underline'
                : 'cursor-not-allowed text-muted-foreground/50'
            )}
          >
            Clear target
          </button>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Position picker sub-component (#2206) — cast-time position targeting
// ---------------------------------------------------------------------------

/** One position button — position name + kind label, styled like TargetButton. */
function PositionSlotButton({
  node,
  selected,
  disabled,
  title,
  onSelect,
}: {
  node: PositionNode;
  selected: boolean;
  disabled?: boolean;
  title?: string;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onClick={onSelect}
      className={cn(
        'rounded border px-2.5 py-1 text-left text-xs font-medium transition-colors',
        'disabled:cursor-not-allowed disabled:opacity-50',
        selected
          ? 'border-primary bg-primary/10 text-primary'
          : 'border-border bg-background text-foreground hover:border-primary/50'
      )}
    >
      {node.name} <span className="text-[10px] text-muted-foreground">({node.kind})</span>
    </button>
  );
}

interface PositionPickerProps {
  shape: PositionTargetShape;
  positions: PositionNode[];
  castPosition: CastPosition;
  onCastPositionChange: (next: CastPosition) => void;
  disabled?: boolean;
  /** Reach pre-filter — technique's reach constraint (#532), single-shape only. */
  reach?: string | null;
  actorPositionId?: number | null;
  positionAdjacency?: PositionAdjacencyItem[];
}

function PositionPicker({
  shape,
  positions,
  castPosition,
  onCastPositionChange,
  disabled,
  reach,
  actorPositionId,
  positionAdjacency,
}: PositionPickerProps) {
  if (positions.length === 0) {
    return <p className="text-xs text-muted-foreground">No positions available.</p>;
  }

  if (shape === 'single') {
    const hasSelection = castPosition.destinationId !== undefined;
    return (
      <div className="space-y-1" data-testid="position-picker-single">
        <div className="flex flex-wrap gap-1.5">
          {positions.map((node) => {
            // Reach pre-filter (#2206): disable positions out of range for the technique.
            const reachable = isPositionReachable(
              reach,
              actorPositionId,
              node.id,
              positionAdjacency ?? []
            );
            const isDisabledByReach = !reachable;
            const hint = isDisabledByReach
              ? outOfReachHint(hopDistance(positionAdjacency ?? [], actorPositionId, node.id))
              : null;
            return (
              <PositionSlotButton
                key={node.id}
                node={node}
                selected={castPosition.destinationId === node.id}
                disabled={disabled || isDisabledByReach}
                title={hint?.title}
                onSelect={() => onCastPositionChange({ ...castPosition, destinationId: node.id })}
              />
            );
          })}
        </div>
        <button
          type="button"
          disabled={disabled || !hasSelection}
          onClick={() => onCastPositionChange({ ...castPosition, destinationId: undefined })}
          className={cn(
            'text-[11px] underline-offset-2 transition-colors',
            hasSelection
              ? 'text-muted-foreground hover:text-foreground hover:underline'
              : 'cursor-not-allowed text-muted-foreground/50'
          )}
        >
          Clear position
        </button>
      </div>
    );
  }

  // shape === 'pair' — two labelled slots (A/B); no reach pre-filter (#2206 brief §Step 2).
  // A barrier needs two different endpoints — disable whichever node is already picked
  // in the OTHER slot so the pair can't collapse onto a single position.
  const renderSlot = (
    label: string,
    selectedId: number | undefined,
    otherSelectedId: number | undefined,
    onPick: (id: number) => void
  ) => (
    <div className="space-y-1">
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <div className="flex flex-wrap gap-1.5">
        {positions.map((node) => {
          const isDisabledByPair = otherSelectedId !== undefined && node.id === otherSelectedId;
          return (
            <PositionSlotButton
              key={node.id}
              node={node}
              selected={selectedId === node.id}
              disabled={disabled || isDisabledByPair}
              title={isDisabledByPair ? 'Already selected as the other endpoint' : undefined}
              onSelect={() => onPick(node.id)}
            />
          );
        })}
      </div>
    </div>
  );

  const hasSelection = castPosition.pairA !== undefined || castPosition.pairB !== undefined;

  return (
    <div className="space-y-2" data-testid="position-picker-pair">
      {renderSlot('Position A', castPosition.pairA, castPosition.pairB, (id) =>
        onCastPositionChange({ ...castPosition, pairA: id })
      )}
      {renderSlot('Position B', castPosition.pairB, castPosition.pairA, (id) =>
        onCastPositionChange({ ...castPosition, pairB: id })
      )}
      <button
        type="button"
        disabled={disabled || !hasSelection}
        onClick={() =>
          onCastPositionChange({ ...castPosition, pairA: undefined, pairB: undefined })
        }
        className={cn(
          'text-[11px] underline-offset-2 transition-colors',
          hasSelection
            ? 'text-muted-foreground hover:text-foreground hover:underline'
            : 'cursor-not-allowed text-muted-foreground/50'
        )}
      >
        Clear positions
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// I/C chip sub-component
// ---------------------------------------------------------------------------

interface ICChipProps {
  intensity: number;
  control: number;
}

function ICChip({ intensity, control }: ICChipProps) {
  const isOverburn = intensity > control;

  return (
    <span
      data-testid="ic-chip"
      title={
        isOverburn
          ? 'Intensity exceeds Control: overburn risk'
          : 'Control meets or exceeds Intensity: comfortable cast'
      }
      className={cn(
        'inline-flex items-center rounded border px-2 py-0.5 font-mono text-xs',
        isOverburn
          ? 'border-amber-500/40 bg-amber-500/20 text-amber-700 dark:text-amber-300'
          : 'border-border bg-muted text-muted-foreground'
      )}
    >
      I:{intensity} / C:{control}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Cost preview sub-component
//
// The server's own runtime numbers for this cast (#4799): the engagement's
// modifiers (Dig deep, Fury) included, so the card never estimates them.
// ---------------------------------------------------------------------------

function CostPreview({
  preview,
  resonanceOptions,
  castResonanceId,
}: {
  preview: CastPreview;
  resonanceOptions: CastResonanceOption[];
  castResonanceId: number | null;
}) {
  return (
    <div className="space-y-0.5">
      <p
        className={cn(
          'text-xs',
          preview.intensity > preview.control
            ? 'text-amber-700 dark:text-amber-400'
            : 'text-muted-foreground'
        )}
      >
        Cost: {preview.effective_anima_cost} anima
      </p>
      <SurroundingsLines
        lines={surroundingsForPick(preview.surroundings ?? [], resonanceOptions, castResonanceId)}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Section wrapper
// ---------------------------------------------------------------------------

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{label}</p>
      {children}
    </div>
  );
}

// ---------------------------------------------------------------------------
// ActionDeclarationCard
// ---------------------------------------------------------------------------

export function ActionDeclarationCard({
  characterId,
  characterSheetId,
  actionContext,
  onContextChange,
  readOnly = false,
  targets,
  reach,
  actorPositionId,
  positionAdjacency,
  positionTargetShape,
  positions,
  castPosition,
  onCastPositionChange,
  strainMax,
  strainPreview,
  strainBurn,
  threadPull,
  leadingPick,
  rowPicks,
  castResonanceId = null,
}: ActionDeclarationCardProps) {
  // Fetch available techniques for this character.
  const { data, isLoading } = useAvailableActionsQuery(characterId);

  // A weapon technique is cast into a Strike from its "Enchant with" row, never picked
  // on its own (#5026).
  const techniques = (data?.results ?? []).filter(
    (a) => a.ref.technique_id !== null && !a.enchants_strike
  );
  // What the chosen cast would run at, from the server (#4799).
  const chosenCast = techniques.find((a) => a.ref.technique_id === actionContext.techniqueId);
  const castPreview = chosenCast?.cast_preview ?? null;
  const castResonanceOptions = chosenCast?.cast_resonance_options ?? [];

  // Thread pull picks: the paid ones are the caller's pull; only the tier-0 rows she has
  // clicked are the card's own.
  const [passivePulls, setPassivePulls] = useState<TierPicks>({});
  const selectedPulls: TierPicks = {
    ...passivePulls,
    ...picksOf(threadPull?.selection ?? null),
  };
  const [showInapplicable, setShowInapplicable] = useState(false);
  const [revertNotice, setRevertNotice] = useState<string | null>(null);

  // Resonance balances — used by ThreadPullPicker to display unaffordable-tier tooltips.
  const { data: resonances } = useCharacterResonances(
    characterSheetId > 0 ? characterSheetId : undefined
  );
  const balanceByResonanceId = useMemo<Record<number, number>>(() => {
    if (!resonances) return {};
    return Object.fromEntries(resonances.map((cr) => [cr.resonance, cr.balance ?? 0]));
  }, [resonances]);

  // The threads and payer names a pull is described with.
  const { data: threadsData } = useThreads({ enabled: characterSheetId > 0 });
  const pullLookup = useMemo<PullLookup>(
    () => ({
      threadById: new Map((threadsData?.results ?? []).map((thread) => [thread.id, thread])),
      nameOf: (id) => resonances?.find((cr) => cr.resonance === id)?.resonance_name,
    }),
    [threadsData, resonances]
  );

  function handlePullsChange(next: TierPicks) {
    // A locked declaration keeps its pull, as the pull dialog's buttons do.
    if (readOnly) return;
    const { picks, notice } = keepOneTier(selectedPulls, next);
    if (notice) setRevertNotice(notice);
    setPassivePulls(Object.fromEntries(Object.entries(picks).filter(([, tier]) => tier === 0)));
    threadPull?.onChange((current) => pullFromPicks(current, picks, pullLookup));
  }

  function handlePayer(threadId: number, resonanceId: number | null) {
    if (readOnly) return;
    threadPull?.onChange((current) => pullWithPayer(current, threadId, resonanceId, pullLookup));
  }

  // Build applicable-pulls context from current card state.
  //
  // Id-space note (#1001a): in combat (`targets` provided) actionContext.targetId
  // is the dispatch PK (CombatOpponent / CombatParticipant), which is NOT the
  // applicable-pulls id-space. The pulls API wants the opponent's ObjectDB pk
  // (target_object_id) — carried on the selected TargetOption.objectId — and a
  // persona id for allies, which the combat list does not carry (left null; no
  // regression — combat ally pulls were never scoped). In scenes (no `targets`)
  // the legacy mapping stands: targetId is the object/persona id directly.
  const pullsContext = useMemo<ApplicablePullsRequest | null>(() => {
    if (characterSheetId <= 0) return null;
    const isCombatTargeting = targets !== undefined;
    const selectedTarget = targets?.find(
      (t) => t.kind === actionContext.targetKind && t.id === actionContext.targetId
    );

    let targetObjectId: number | null = null;
    let targetPersonaId: number | null = null;
    if (isCombatTargeting) {
      targetObjectId =
        actionContext.targetKind === 'opponent' ? (selectedTarget?.objectId ?? null) : null;
      // Combat allies carry no persona id; opponent scoping uses target_object_id.
    } else {
      targetObjectId =
        actionContext.targetKind === 'opponent' ? (actionContext.targetId ?? null) : null;
      targetPersonaId =
        actionContext.targetKind === 'social' || actionContext.targetKind === 'ally'
          ? (actionContext.targetId ?? null)
          : null;
    }

    return {
      character_sheet_id: characterSheetId,
      technique_id: actionContext.techniqueId ?? null,
      target_persona_id: targetPersonaId,
      target_object_id: targetObjectId,
      scene_id: null, // wired in Phase 7 when CombatTurnPanel passes scene context
      effect_type_id: null,
    };
  }, [
    characterSheetId,
    actionContext.techniqueId,
    actionContext.targetKind,
    actionContext.targetId,
    targets,
  ]);

  // Clear revert notice after 4 seconds
  useEffect(() => {
    if (!revertNotice) return;
    const t = setTimeout(() => setRevertNotice(null), 4_000);
    return () => clearTimeout(t);
  }, [revertNotice]);

  function handleTechniqueSelect(techniqueId: number) {
    onContextChange({ ...actionContext, techniqueId });
  }

  function handleTargetChange(
    targetKind: ActionContext['targetKind'],
    targetId: number | undefined
  ) {
    onContextChange({ ...actionContext, targetKind, targetId });
  }

  function handleEffortChange(effort: EffortLevel) {
    onContextChange({ ...actionContext, effort });
  }

  const hasTechnique = actionContext.techniqueId !== undefined;
  const leadingPicked = leadingPick?.selected === true;
  const hasRowPicks = rowPicks !== undefined && rowPicks.length > 0;

  const renderTechniqueDetail = () => {
    if (castPreview) {
      return (
        <CostPreview
          preview={castPreview}
          resonanceOptions={castResonanceOptions}
          castResonanceId={castResonanceId}
        />
      );
    }
    if (hasTechnique) {
      return <p className="text-xs text-muted-foreground">Cost unavailable</p>;
    }
    return <p className="text-xs text-muted-foreground">(select a technique first)</p>;
  };

  const renderTechniquePicker = () => {
    if (isLoading) {
      return <p className="text-xs text-muted-foreground">Loading techniques...</p>;
    }
    const picker = (
      <TechniquePicker
        techniques={techniques}
        selectedId={actionContext.techniqueId}
        onSelect={handleTechniqueSelect}
        disabled={readOnly}
        leadingPick={leadingPick}
      />
    );
    if (leadingPicked) {
      return (
        <div className="space-y-2">
          {picker}
          {leadingPick?.panel}
        </div>
      );
    }
    if (!hasTechnique) {
      return (
        <div className="space-y-2">
          <p className="text-xs italic text-muted-foreground">
            {leadingPick === undefined && !hasRowPicks ? 'Pick a technique' : 'Pick an action'}
          </p>
          {picker}
        </div>
      );
    }
    return picker;
  };

  return (
    <div className="space-y-4 rounded-lg border border-border bg-card p-4 shadow-sm">
      {/* Header */}
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold capitalize">
          {actionContext.slot.replace(/-/g, ' ')}
        </h3>
        {castPreview && <ICChip intensity={castPreview.intensity} control={castPreview.control} />}
      </div>

      {/* Technique section: "Your action" when a leading pick (Strike) joins the row */}
      <Section label={leadingPick === undefined && !hasRowPicks ? 'Technique' : 'Your action'}>
        {renderTechniquePicker()}
        {hasRowPicks && (
          <div className="mt-2 space-y-1" data-testid="row-picks">
            {rowPicks.map((pick) => (
              <SetOffRow
                key={pick.key}
                label={pick.label}
                detail={pick.detail}
                meta={pick.meta}
                selected={pick.selected}
                disabled={readOnly || pick.disabled}
                title={pick.title}
                testId={`row-pick-${pick.key}`}
                onSelect={pick.onSelect}
              />
            ))}
          </div>
        )}
      </Section>

      {/* Target section */}
      <Section label="Target">
        <TargetPicker
          targetId={actionContext.targetId}
          targetKind={actionContext.targetKind}
          onTargetChange={handleTargetChange}
          disabled={readOnly}
          targets={targets}
          reach={reach}
          actorPositionId={actorPositionId}
          positionAdjacency={positionAdjacency}
        />
      </Section>

      {/* Position section (#2206) — only when the selected technique targets positions */}
      {hasTechnique && positionTargetShape != null && positionTargetShape !== 'none' && (
        <Section label="Position">
          <PositionPicker
            shape={positionTargetShape}
            positions={positions ?? []}
            castPosition={castPosition ?? {}}
            onCastPositionChange={onCastPositionChange ?? (() => {})}
            disabled={readOnly}
            reach={reach}
            actorPositionId={actorPositionId}
            positionAdjacency={positionAdjacency}
          />
        </Section>
      )}

      {/* Effort section */}
      {!leadingPicked && (
        <Section label="Effort">
          <EffortSelector
            selected={actionContext.effort}
            onChange={handleEffortChange}
            disabled={readOnly}
          />
          {/* Strain (#3446): the push-yourself anima overcommit on an ordinary
           * declared cast. Mirrors the per-clash strain slider in YourTurn;
           * capped by available_strain, validated again server-side. */}
          {strainMax !== undefined && actionContext.techniqueId !== undefined && (
            <div className="mt-2 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Strain commitment
                </span>
                <span className="font-mono text-xs text-foreground">
                  {actionContext.strainCommitment}
                </span>
                {strainPreview && (
                  <span className="text-[10px] text-muted-foreground">
                    +{strainPowerBonus(strainPreview, actionContext.strainCommitment)} power
                  </span>
                )}
              </div>
              <input
                type="range"
                min={0}
                max={strainMax}
                value={actionContext.strainCommitment}
                disabled={readOnly}
                onChange={(e) =>
                  onContextChange({ ...actionContext, strainCommitment: Number(e.target.value) })
                }
                data-testid="focused-strain-slider"
                className="w-full accent-primary"
                aria-label="Strain commitment"
              />
              {strainPreview && (
                <div className="space-y-0.5 text-[10px] text-muted-foreground">
                  <div>
                    {actionContext.strainCommitment === 0
                      ? 'No push: baseline power'
                      : `Projected cost: ${strainPreview.base_effective_cost + actionContext.strainCommitment} anima (base ${strainPreview.base_effective_cost})`}
                  </div>
                  {strainPreview.base_effective_cost + actionContext.strainCommitment >
                    strainPreview.cap && (
                    <div className="text-amber-500">
                      This push empties anima and can add Soulfray and fatigue-collapse risk when
                      resolved.
                    </div>
                  )}
                </div>
              )}
              {strainBurn && <PullBurnInput {...strainBurn} disabled={readOnly} />}
            </div>
          )}
        </Section>
      )}

      {/* Cost section */}
      {!leadingPicked && <Section label="Cost">{renderTechniqueDetail()}</Section>}

      {/* Thread pulls section — Phase 6.4 */}
      {!leadingPicked && threadPull && hasTechnique && (
        <Section label="Thread Pulls">
          {/* Auto-revert notice */}
          {revertNotice && (
            <p className="mb-1 text-xs text-amber-400" data-testid="revert-notice">
              {revertNotice}
            </p>
          )}
          {pullsContext !== null ? (
            <ThreadPullPicker
              characterSheetId={characterSheetId}
              actionContext={pullsContext}
              selectedPulls={selectedPulls}
              onPullsChange={handlePullsChange}
              payers={threadPull.selection?.payers}
              onPayerChange={handlePayer}
              onPayerResolve={handlePayer}
              showInapplicable={showInapplicable}
              onToggleInapplicable={setShowInapplicable}
              onAutoRevertNotice={setRevertNotice}
              balanceByResonanceId={balanceByResonanceId}
            />
          ) : (
            <p className="text-xs text-muted-foreground">(no sheet context)</p>
          )}
        </Section>
      )}

      {/* The Context of the focused action's roll (#5381): a goal, a like or a struggle and a
          reverie, beside the pull. Only the focused slot's declaration takes one. */}
      {!leadingPicked && hasTechnique && actionContext.slot === 'focused' && (
        <CheckContext
          characterId={characterId}
          value={actionContext.checkContext ?? NO_CHECK_CONTEXT}
          onChange={(checkContext) => onContextChange({ ...actionContext, checkContext })}
          disabled={readOnly}
          defaultOpen
        />
      )}
    </div>
  );
}
