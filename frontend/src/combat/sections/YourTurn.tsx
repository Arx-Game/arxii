/**
 * YourTurn — the "Your Turn" section of the combat right rail.
 *
 * Hosts the focused slot + passive slots, combo upgrade row, clash contribution
 * subsection, and the Submit declarations button.
 *
 * Slot composition rules (spec §6, plan Task 7.1):
 * - One focused-slot ActionDeclarationCard.
 * - Passive cards ONLY for categories NOT used by focused. When focused=Physical,
 *   render Social + Mental passives. No disabled-placeholder for the focused category.
 *
 * Phase 7 of the unified-combat-ui plan.
 */

import { LabelParts } from '@/components/LabelParts';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { SetStateAction } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { cn } from '@/lib/utils';
import { PersonaAvatar } from '@/components/PersonaAvatar';
import {
  ActionDeclarationCard,
  type LeadingPick,
  type RowPick,
} from '@/actions/ActionDeclarationCard';
import type {
  ActionContext,
  ActionSlot,
  CastPosition,
  EffortLevel,
  PositionTargetShape,
  TargetOption,
} from '@/actions/types';
import type { PlayerAction, SoulfrayWarningData, VolatileObjectOption } from '@/scenes/actionTypes';
import { AreaAttackWarning } from '@/combat/components/AreaAttackWarning';
import { DodgePlanPanel } from '@/combat/components/DodgePlanPanel';
import { RoundThreadPull } from '@/combat/components/RoundThreadPull';
import {
  ATTACK_OPPONENT_WANT,
  CompulsionBanner,
  CompulsionChosenLine,
  CompulsionDeclareNote,
  CompulsionMark,
  NO_TARGET_TECHNIQUE_KEY,
  type Compulsion,
} from '@/combat/components/CompulsionBanner';
import { ConjureInFight } from '@/combat/components/ConjureInFight';
import { DigDeep } from '@/combat/components/DigDeep';
import { RallyDeclaration } from '@/combat/components/RallyDeclaration';
import { ConditionRow } from '@/conditions/components/ConditionRow';
import { refreshPlaceState } from '@/conditions/queries';
import { WoundPicker } from '@/vitals/components/WoundPicker';
import { useWoundChoice } from '@/vitals/useWoundChoice';
import { KindledResonancesPanel } from '@/magic/components/KindledResonancesPanel';
import { MovementActions } from '../components/MovementActions';
import { availableActionsKeys } from '@/scenes/actionQueries';
import { WaitingStrikeControl } from '../components/WaitingStrikeControl';
import {
  StrikeControl,
  type StrikeDraft,
  type StrikeWeaponOption,
} from '../components/StrikeControl';
import { ownSide, sideOfOpponent, targetsFor } from '../duelSides';
import { isMoveAction, waitingStrikeTechniques } from '../roundActionHelpers';
import {
  SET_OFF_META,
  compareVolatileNames,
  isSetOffBackend,
  setOffActions,
  setOffDetail,
  setOffFailureLine,
  setOffLabel,
  volatileKey,
  volatileObjectByKey,
  volatileTargetKwarg,
  type SetOffAction,
} from '../setOff';
import { PendingAttacks } from '../components/PendingAttacks';
import { SoulfrayAcceptGate } from '../components/SoulfrayAcceptGate';
import { FuryDeclaration } from '../components/FuryDeclaration';
import { CastResonancePicker } from '@/magic/components/CastResonancePicker';
import {
  ThreadPullDialog,
  type PullSelection,
  type ThreadPullDialogProps,
} from '@/magic/components/threads/ThreadPullDialog';
import {
  useCharacterAnima,
  useCharacterResonances,
  useKindledResonances,
  usePullBurnPreview,
} from '@/magic/queries';
import {
  burnPartRequests,
  effectiveBurn,
  heldResonances as burnableResonances,
  type BurnPoints,
} from '@/magic/burn';
import type { BurnPartRequest, KindledResonance, PullPreviewRequest } from '@/magic/types';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useInventory } from '@/inventory/hooks/useInventory';
import {
  combatKeys,
  invalidateConsequenceOutcomes,
  useAvailableCombos,
  useCoverMutation,
  useDispatchPlayerAction,
  useFleeMutation,
  useGuardMutation,
  useRallyResonances,
  useRegistryDispatch,
  useUpgradeCombo,
} from '../queries';
import { isDispatchFailure, shownLabel } from '../types';
import { hopDistance } from '../reach';
import type {
  DispatchActionRequest,
  DispatchResult,
  EncounterDetail,
  Participant,
  PositionAdjacencyItem,
  PositionNode,
  RoundActionTyped,
  RoundCombo,
  RoundComboSlot,
} from '../types';
import type { components } from '@/generated/api';
import { NO_CHECK_CONTEXT, checkContextFields } from '@/quirks/checkContext';

const NO_RESONANCES: KindledResonance[] = [];

type ConditionInstance = components['schemas']['ConditionInstance'];

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface YourTurnProps {
  encounterId: number;
  characterId: number;
  characterSheetId: number;
  /** Current encounter round number — resets the submitted state when it changes. */
  roundNumber: number;
  /** Available PlayerActions for the character — caller filters COMBAT backend. */
  availableActions: PlayerAction[];
  readOnly?: boolean;
  /**
   * Full encounter detail — used to gate flee/cover controls on declaring phase
   * and to resolve ally names for the cover picker. Optional so callers that
   * don't have encounter data yet can still render the slot composition.
   */
  encounter?: EncounterDetail | null;
  /**
   * Cast-time position selection, controlled by the caller (#2206). CombatTurnPanel/
   * CombatRail lift this above the rail tabs so the tactical-map tab can share
   * it with this panel. Optional and falls back to local `useState` when the caller
   * doesn't provide it (e.g. tests rendering YourTurn standalone) — unlike
   * ActionDeclarationCard's castPosition prop, which has no such local-state
   * fallback and simply no-ops without a caller-supplied setter.
   */
  castPosition?: CastPosition;
  onCastPositionChange?: (next: CastPosition) => void;
  /**
   * Reports the currently-selected focused technique's position-targeting shape
   * to the caller (#2206) — lets a sibling tab (the tactical map) know whether
   * map-click position-picking should be active, even after this panel unmounts
   * (rail tabs unmount their inactive TabsContent).
   */
  onPositionShapeChange?: (shape: PositionTargetShape) => void;
}

// ---------------------------------------------------------------------------
// Passive slot categories
// ---------------------------------------------------------------------------

const PASSIVE_SLOTS: ActionSlot[] = ['passive-physical', 'passive-social', 'passive-mental'];

/**
 * Map the UI's uppercase EffortLevel to the backend's lowercase
 * fatigue.EffortLevel TextChoices value (the value stored on CombatRoundAction
 * and keyed in EFFORT_CHECK_MODIFIER). The COMBAT dispatch requires
 * `effort_level` in kwargs on every declaration (focused + each passive) or it
 * rejects with UNKNOWN_ACTION_REF. The UI's 'VERY_HIGH' tier maps to the
 * backend's 'extreme'.
 */
const EFFORT_TO_BACKEND: Record<EffortLevel, string> = {
  VERY_LOW: 'very_low',
  LOW: 'low',
  MEDIUM: 'medium',
  HIGH: 'high',
  VERY_HIGH: 'extreme',
};

/**
 * Display labels for `PlayerAction.protective_flavor` (#2207) — mirrors
 * PROTECTIVE_FLAVOR_BARRIER/_BLINK/_REDIRECT in
 * world/magic/services/targeting.py. Purely cosmetic (Guard technique picker).
 */
const PROTECTIVE_FLAVOR_LABELS: Record<string, string> = {
  barrier: 'Barrier',
  blink: 'Blink',
  redirect: 'Redirect',
};

/** Sentinel Select values — Radix Select disallows an empty-string item value. */
const GUARD_ANYONE_VALUE = '__anyone__';
const GUARD_NO_TECHNIQUE_VALUE = '__none__';
/** Redirect destination sentinel (#2210) — the universal fallback; also the
 *  default when the picker's kwargs are omitted entirely. */
const GUARD_DESTINATION_AWAY = '__away__';
/** Redirect destination Select value prefixes (#2210) — parsed in handleGuard. */
const GUARD_DESTINATION_OPPONENT_PREFIX = 'opponent:';
const GUARD_DESTINATION_OBJECT_PREFIX = 'object:';

/**
 * Use Item target sentinel/prefixes (#3381) — mirrors the guard-redirect
 * sentinel pattern above. `on_use_target_kind` isn't exposed on any item
 * serializer (verified against code — the anti-reinvention ledger's premise
 * that it was already serialized turned out false), so rather than add a
 * backend field this always offers an optional self/ally/opponent target and
 * lets the backend accept or reject it, the same backend-trusting philosophy
 * the spec already applies to Charge/Joust (Decision 4).
 */
const USE_ITEM_TARGET_SELF = '__self__';
const USE_ITEM_TARGET_ALLY_PREFIX = 'ally:';
const USE_ITEM_TARGET_OPPONENT_PREFIX = 'opponent:';
/** Condition name gating the Mounted Maneuvers mini-panel (#3381, #1843). */
const MOUNTED_CONDITION_NAME = 'Mounted';

/**
 * Derive the focused slot's category from the selected technique's
 * `action_category` (#614), surfaced on the PlayerAction descriptor. The
 * matching passive slot is hidden (spec §6). Returns null when no focused
 * technique is selected or its category is unset.
 */
function resolveFocusedCategory(
  context: ActionContext,
  availableActions: PlayerAction[]
): ActionSlot | null {
  if (context.techniqueId === undefined) return null;
  const selected = availableActions.find((a) => a.ref.technique_id === context.techniqueId);
  if (!selected?.action_category) return null;
  return `passive-${selected.action_category}` as ActionSlot;
}

/**
 * Return the passive slot names that should be rendered given the focused
 * category. The focused category's passive slot is hidden entirely (spec §6).
 */
function passiveSlotsToRender(focusedCategory: ActionSlot | null): ActionSlot[] {
  if (focusedCategory === null) return PASSIVE_SLOTS;
  return PASSIVE_SLOTS.filter((s) => s !== focusedCategory);
}

// ---------------------------------------------------------------------------
// Initial context factory
// ---------------------------------------------------------------------------

function initialContext(slot: ActionSlot): ActionContext {
  return {
    slot,
    effort: 'MEDIUM',
  };
}

// ---------------------------------------------------------------------------
// Round-scoped state (#2423 finding 4) — consolidated into one object so a
// round advance resets it WHOLESALE, making "forgot to reset one atom" bugs
// structurally impossible (previously selectedClashRef/
// focusedContext/passiveContexts/submitError survived a round advance and
// leaked a stale clash selection into the next round's submit).
// ---------------------------------------------------------------------------

interface RoundScopedState {
  focusedContext: ActionContext;
  passiveContexts: Partial<Record<ActionSlot, ActionContext>>;
  selectedClashRef: PlayerAction['ref'] | null;
  submitted: boolean;
  submitError: string | null;
  pullDialogOpen: boolean;
  selectedPull: PullSelection | null;
  /** Points to burn with the pull, by resonance id (#4736, #5347); entered beside the thread pull. */
  pullBurn: BurnPoints;
  /**
   * True once the dispatch carrying the pull succeeded this round. A retried submit
   * (a later job failed) then leaves the pull off, so it is never sent twice.
   */
  pullCommitted: boolean;
  soulfrayAccepted: boolean;
  furyTierId: number | null;
  furyResonanceId: number | null;
  /** The resonance the focused cast is worked in (#5231); null = her usual one. */
  castResonanceId: number | null;
  coverAllyId: string;
  maneuverError: string | null;
  guardAllyId: string;
  guardTechniqueId: string;
  guardDestination: string;
  /** Guardian's consent (#3573) to keep a technique-guardian's ward alive
   *  past zero anima by drawing on Soulfray. Reset to false whenever
   *  guardTechniqueId switches to mundane (no protective technique). */
  guardSoulfrayAccepted: boolean;
  // #3381 additions — rally/succor ally pickers, use-item declaration,
  // charge/joust mini-panel. Each control's own error is tracked separately
  // from `maneuverError` since these render outside the Maneuvers cluster
  // (except succor, which shares it, mirroring Cover). The Rally sits beside
  // the main action since it takes only the social action (#3771).
  rallyAllyId: string;
  /** One of the rallied ally's resonances the Rally names (#5124); '' = none. */
  rallyResonanceId: string;
  rallyError: string | null;
  succorAllyId: string;
  useItemInstanceId: string;
  useItemTargetValue: string;
  useItemError: string | null;
  chargeOpponentId: string;
  chargeTechniqueId: string;
  chargeError: string | null;
  joustTechniqueId: string;
  joustError: string | null;
  /** Strike is the focused pick this round (#4858), in place of a technique. */
  strikePicked: boolean;
}

/** Everything a new round must wipe — reset WHOLESALE so a missed atom is impossible (#2423). */
function initialRoundState(): RoundScopedState {
  return {
    focusedContext: initialContext('focused'),
    passiveContexts: {
      'passive-physical': initialContext('passive-physical'),
      'passive-social': initialContext('passive-social'),
      'passive-mental': initialContext('passive-mental'),
    },
    selectedClashRef: null,
    submitted: false,
    submitError: null,
    pullDialogOpen: false,
    selectedPull: null,
    pullBurn: {},
    pullCommitted: false,
    soulfrayAccepted: false,
    furyTierId: null,
    furyResonanceId: null,
    castResonanceId: null,
    coverAllyId: '',
    maneuverError: null,
    guardAllyId: GUARD_ANYONE_VALUE,
    guardTechniqueId: GUARD_NO_TECHNIQUE_VALUE,
    guardDestination: GUARD_DESTINATION_AWAY,
    guardSoulfrayAccepted: false,
    rallyAllyId: '',
    rallyResonanceId: '',
    rallyError: null,
    succorAllyId: '',
    useItemInstanceId: '',
    useItemTargetValue: USE_ITEM_TARGET_SELF,
    useItemError: null,
    chargeOpponentId: '',
    chargeTechniqueId: '',
    chargeError: null,
    joustTechniqueId: '',
    strikePicked: false,
    joustError: null,
  };
}

// ---------------------------------------------------------------------------
// Dispatch-job builders (extracted from handleSubmit to flatten its branching)
// ---------------------------------------------------------------------------

type DispatchFn = (params: DispatchActionRequest) => Promise<DispatchResult>;

type DispatchJob = () => Promise<DispatchResult>;

/** Stop on the first refused declaration, preserving an already committed pull. */
async function runDispatchJobs(
  jobs: DispatchJob[],
  pullJob: DispatchJob | null,
  onPullCommitted: () => void
): Promise<string | null> {
  for (const job of jobs) {
    const result = await job();
    if (isDispatchFailure(result)) return result.message ?? 'Submit failed. Try again.';
    if (job === pullJob) onPullCommitted();
  }
  return null;
}

/** READY-paced encounters resolve only after the participant is marked ready. */
async function markReadyIfNeeded(
  paceMode: string | undefined,
  dispatchAction: ReturnType<typeof useDispatchPlayerAction>['mutateAsync']
): Promise<string | null> {
  if (paceMode !== 'ready') return null;
  const result = await dispatchAction({
    ref: { backend: 'registry', registry_key: 'combat_ready' },
    kwargs: {},
  });
  return isDispatchFailure(result) ? (result.message ?? 'Submit failed. Try again.') : null;
}

/** The pull a submit sends: the selection plus the burn, or null for none (#4736). */
interface PullDispatch {
  selection: PullSelection;
  /** The burn parts, one per resonance burned; empty for none. */
  burn: BurnPartRequest[];
}

/**
 * pull_tier / pull_thread_ids (of any resonances, #5066), and pull_burn (a list of
 * {resonance_id, points}, #5347), for one dispatch.
 */
function pullKwargsFor(
  pull: PullDispatch | null
): Record<string, number | number[] | Record<number, number> | BurnPartRequest[]> {
  const pullKwargs: Record<string, number | number[] | Record<number, number> | BurnPartRequest[]> =
    {};
  if (pull === null) return pullKwargs;
  pullKwargs.pull_tier = pull.selection.tier;
  pullKwargs.pull_thread_ids = pull.selection.thread_ids;
  // The resonance the player picked to pay a thread (#5123); a thread left out is paid by
  // its leading resonance.
  if (Object.keys(pull.selection.payers).length > 0) {
    pullKwargs.pull_payers = pull.selection.payers;
  }
  if (pull.burn.length > 0) pullKwargs.pull_burn = pull.burn;
  return pullKwargs;
}

/**
 * The focused job of a picked Strike (#4858), or the sentence that says what it still needs.
 */
function buildStrikeJob(
  draft: StrikeDraft | null,
  context: ActionContext,
  opponentName: (id: number) => string | undefined,
  dispatchManeuver: (params: {
    registryKey: string;
    kwargs: Record<string, unknown>;
  }) => Promise<DispatchResult>
): DispatchJob | string | null {
  if (draft?.choice == null) return null;
  const { itemInstanceId, thrown, techniqueId, confirmSoulfrayRisk } = draft.choice;
  const opponentId = focusedOpponentId(context);
  if (opponentId === null) return 'Choose a target for the Strike.';
  if (draft.needsSoulfrayAccept) return 'Accept the Soulfray risk to proceed.';
  const kwargs: Record<string, unknown> = { opponent_id: opponentId };
  if (itemInstanceId !== null) kwargs.weapon_id = itemInstanceId;
  if (thrown) kwargs.thrown = true;
  if (techniqueId !== null) {
    kwargs.technique_id = techniqueId;
    kwargs.confirm_soulfray_risk = confirmSoulfrayRisk;
  }
  return () =>
    dispatchManeuver({
      registryKey: 'combat_strike',
      kwargs: { ...kwargs, ...shownLabel('opponent_id', opponentName(opponentId)) },
    });
}

/**
 * Build the focused-slot dispatch job (if a technique is selected). Threads the
 * chosen single target onto the focused declaration (#1001a); the backend
 * resolves these PKs to instances scoped to the encounter.
 *
 * `pull` is the round's thread pull when it rides this job (#4736): a pull is one
 * per round, so the caller hands it to the clash job when a clash is selected and to
 * this job otherwise, never both. Its kwargs make the backend commit a CombatPull.
 *
 * When a cast-time position is selected (#2206), `position_params` is merged
 * into kwargs: `{ destination_position_id }` for a "single"-shape technique,
 * or `{ position_a_id, position_b_id }` for a "pair"-shape technique.
 * Shape-aware per the selected action's `position_target_shape` — a
 * "none"/undefined-shape technique never gets `position_params`, even if
 * stale castPosition state is present (#2206 review finding).
 *
 * `isWardBearing` (#3573) - true when the selected technique carries a
 * protective ward (`reactive_anima_cost != null`). `confirm_soulfray_risk` is
 * sent when `soulfrayAccepted` is true AND either a Soulfray warning is active
 * OR the cast is ward-bearing - the lighter ward-cast toggle (rendered when no
 * warning is present) reuses the same `soulfrayAccepted` state as the
 * SoulfrayAcceptGate.
 */
/** How a pull preview names the focused target: its face for a character, else its object. */
function previewTarget(
  target: TargetOption | undefined
): Pick<PullPreviewRequest, 'target_id' | 'action_context'> {
  if (target?.objectId != null) return { target_id: target.objectId };
  if (target?.personaId != null) return { action_context: { target_persona_id: target.personaId } };
  return {};
}

/** The dispatch kwarg that names the focused target, by what kind of target it is. */
function focusedTargetKwargs(focusedContext: ActionContext): Record<string, number> {
  const { targetId, targetKind, woundId } = focusedContext;
  if (targetId === undefined) return {};
  if (targetKind === 'opponent') return { focused_opponent_target_id: targetId };
  if (targetKind === 'ally') {
    // A heal names the ally's wound it mends (#5436).
    return {
      focused_ally_target_id: targetId,
      ...(woundId !== undefined ? { focused_wound_id: woundId } : {}),
    };
  }
  // #4154: a cast at a volatile object names the object, never an opponent.
  if (targetKind === 'volatile') {
    return volatileTargetKwarg('volatile_object_target', targetId);
  }
  return {};
}

function buildFocusedJob(
  focusedContext: ActionContext,
  effortLevel: string,
  dispatchAction: DispatchFn,
  pull: PullDispatch | null,
  soulfrayAccepted: boolean,
  soulfrayWarning: SoulfrayWarningData | null,
  furyTierId: number | null,
  furyResonanceId: number | null,
  castResonanceId: number | null,
  castPosition: CastPosition,
  positionTargetShape: PositionTargetShape,
  isWardBearing: boolean
): DispatchJob | null {
  if (focusedContext.techniqueId === undefined) return null;

  const targetKwargs = focusedTargetKwargs(focusedContext);

  const pullKwargs = pullKwargsFor(pull);

  const furyKwargs: Record<string, number> = {};
  // Hold steady (no step chosen) gives in to nothing, so no resonance goes with it.
  if (furyTierId !== null && furyResonanceId !== null) {
    furyKwargs.fury_commitment_id = furyTierId;
    furyKwargs.fury_resonance_id = furyResonanceId;
  }
  // The chosen resonance rides the cast only once she has picked one (#5231); sending
  // nothing works the usual one.
  const castResonanceKwargs: Record<string, number> =
    castResonanceId !== null ? { preferred_resonance_id: castResonanceId } : {};
  const soulfrayKwarg =
    soulfrayAccepted && (soulfrayWarning !== null || isWardBearing)
      ? { confirm_soulfray_risk: true }
      : {};

  // What the roll is about and the reverie spent on it (#5381); the server reads these on
  // the focused declaration.
  const checkContextKwargs = checkContextFields(focusedContext.checkContext ?? NO_CHECK_CONTEXT);

  // Strictly per-shape — never derive position_params from mere presence of
  // castPosition fields, since stale state from a previously-selected
  // technique can otherwise leak into a differently-shaped technique's
  // dispatch (#2206 review finding).
  type PositionParams =
    { destination_position_id: number } | { position_a_id: number; position_b_id: number };
  const positionKwargs: Record<string, PositionParams> = {};
  if (positionTargetShape === 'single' && castPosition?.destinationId !== undefined) {
    positionKwargs.position_params = { destination_position_id: castPosition.destinationId };
  } else if (
    positionTargetShape === 'pair' &&
    castPosition?.pairA !== undefined &&
    castPosition?.pairB !== undefined
  ) {
    positionKwargs.position_params = {
      position_a_id: castPosition.pairA,
      position_b_id: castPosition.pairB,
    };
  }

  return () =>
    dispatchAction({
      ref: {
        backend: 'combat',
        technique_id: focusedContext.techniqueId ?? null,
        action_slot: 'focused',
      },
      kwargs: {
        effort_level: effortLevel,
        ...targetKwargs,
        ...pullKwargs,
        ...soulfrayKwarg,
        ...furyKwargs,
        ...castResonanceKwargs,
        ...positionKwargs,
        ...checkContextKwargs,
      },
    });
}

/**
 * Build a dispatch job for each visible passive slot that has a technique.
 * Passives inherit the round effort declared on the focused slot.
 */
function buildPassiveJobs(
  visiblePassiveSlots: ActionSlot[],
  passiveContexts: Partial<Record<ActionSlot, ActionContext>>,
  effortLevel: string,
  dispatchAction: DispatchFn
): DispatchJob[] {
  const jobs: DispatchJob[] = [];
  for (const slot of visiblePassiveSlots) {
    const ctx = passiveContexts[slot];
    if (ctx != null && ctx.techniqueId !== undefined) {
      jobs.push(() =>
        dispatchAction({
          ref: {
            backend: 'combat',
            technique_id: ctx.techniqueId ?? null,
            // `slot` is already the 'passive-<category>' string the backend's
            // CombatActionSlot expects — pass it straight through.
            action_slot: slot,
          },
          kwargs: { effort_level: effortLevel },
        })
      );
    }
  }
  return jobs;
}

/**
 * Build the clash-contribution dispatch job. technique_id goes in kwargs (NOT on
 * the ref) per plan Task 7.3: ActionRef.__post_init__ rejects both clash_id and
 * technique_id being set; see src/actions/types.py:137-155.
 *
 * `pull` is the round's thread pull when a clash is selected: it rides this job
 * alone, so its burn strains the clash and the pull commits once (#4736).
 */
function buildClashJob(
  selectedClashRef: PlayerAction['ref'] | null,
  focusedContext: ActionContext,
  dispatchAction: DispatchFn,
  pull: PullDispatch | null
): DispatchJob | null {
  if (selectedClashRef === null || selectedClashRef.clash_id == null) return null;

  const clashId = selectedClashRef.clash_id;

  const pullKwargs = pullKwargsFor(pull);

  return () =>
    dispatchAction({
      ref: {
        backend: 'combat',
        clash_id: clashId,
        clash_action_slot: selectedClashRef.clash_action_slot ?? null,
      },
      kwargs: {
        // technique_id belongs here for clash contributions, not on the ref.
        technique_id: focusedContext.techniqueId,
        ...pullKwargs,
      },
    });
}

// ---------------------------------------------------------------------------
// ComboRow — one combo taking shape this round: slot strip, rider, and either
// the upgrade button (complete) or what it still needs (partial) (#3553)
// ---------------------------------------------------------------------------

/** "Attack", "Attack (Fire)", "Attack (Fire, Shield role)" — mirrors ComboSlot.requirement_label. */
function slotRequirementLabel(slot: RoundComboSlot): string {
  const qualifiers: string[] = [];
  if (slot.resonance) qualifiers.push(slot.resonance);
  if (slot.archetype) {
    qualifiers.push(`${slot.archetype.charAt(0).toUpperCase()}${slot.archetype.slice(1)} role`);
  }
  return qualifiers.length > 0
    ? `${slot.effect_type} (${qualifiers.join(', ')})`
    : slot.effect_type;
}

/** "+5 damage, bypasses soak" or null when the combo carries no rider. */
function comboRiderLabel(combo: RoundCombo): string | null {
  const parts: string[] = [];
  if (combo.bonus_damage > 0) parts.push(`+${combo.bonus_damage} damage`);
  if (combo.bypass_soak) parts.push('bypasses soak');
  return parts.length > 0 ? parts.join(', ') : null;
}

interface ComboSlotChipProps {
  comboId: number;
  slot: RoundComboSlot;
  participant: Participant | null;
  isSelf: boolean;
}

function ComboSlotChip({ comboId, slot, participant, isSelf }: ComboSlotChipProps) {
  const filled = slot.participant_id !== null;
  return (
    <div
      data-testid={`combo-slot-${comboId}-${slot.slot_number}`}
      className={cn(
        'flex min-w-0 items-center gap-1.5 rounded border px-1.5 py-1 text-[11px]',
        filled ? 'border-border bg-background' : 'border-dashed border-border bg-muted/40'
      )}
    >
      {filled && slot.character_name !== null ? (
        <PersonaAvatar
          source={{
            name: slot.character_name,
            thumbnailUrl: participant?.thumbnail_url ?? null,
            thumbnailMediaUrl: participant?.thumbnail_media_url ?? null,
          }}
          size="sm"
        />
      ) : (
        <span
          aria-hidden="true"
          className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-dashed border-muted-foreground/50 text-muted-foreground"
        >
          ?
        </span>
      )}
      <div className="min-w-0">
        <p className="truncate font-medium text-foreground">
          {filled ? slot.character_name : 'Open'}
          {isSelf ? ' (you)' : ''}
        </p>
        <p className="truncate text-muted-foreground">
          <LabelParts>
            {slotRequirementLabel(slot)}
            {slot.technique_name}
          </LabelParts>
        </p>
      </div>
    </div>
  );
}

interface ComboRowProps {
  combo: RoundCombo;
  participants: Participant[];
  myParticipantId: number | null;
  onUpgrade: (comboId: number) => void;
  isLoading: boolean;
}

function ComboRow({ combo, participants, myParticipantId, onUpgrade, isLoading }: ComboRowProps) {
  const isDisabled = !combo.known_by_participant || isLoading;
  const title = !combo.known_by_participant ? 'Combo not known' : undefined;
  const rider = comboRiderLabel(combo);
  const openSlots = combo.slots.filter((slot) => slot.participant_id === null);
  const needs = openSlots.map(slotRequirementLabel).join(', ');
  const needsCount = openSlots.length === 1 ? 'one more' : `${openSlots.length} more`;

  return (
    <div
      data-testid={`combo-row-${combo.combo_id}`}
      className="space-y-1.5 rounded border border-border p-2"
    >
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-xs font-semibold text-foreground">
          {combo.combo_name}
          {!combo.known_by_participant && (
            <span className="ml-1 font-normal text-muted-foreground">(not known)</span>
          )}
        </p>
        {rider && (
          <p
            className="text-[11px] text-muted-foreground"
            data-testid={`combo-rider-${combo.combo_id}`}
          >
            {rider}
          </p>
        )}
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        {combo.slots.map((slot) => (
          <ComboSlotChip
            key={slot.slot_number}
            comboId={combo.combo_id}
            slot={slot}
            participant={participants.find((p) => p.id === slot.participant_id) ?? null}
            isSelf={slot.participant_id !== null && slot.participant_id === myParticipantId}
          />
        ))}
      </div>
      {combo.complete ? (
        <button
          type="button"
          disabled={isDisabled}
          title={title}
          onClick={() => onUpgrade(combo.combo_id)}
          data-testid={`combo-upgrade-btn-${combo.combo_id}`}
          className={cn(
            'w-full rounded border px-3 py-1.5 text-left text-xs font-medium transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            isDisabled
              ? 'border-border bg-muted text-muted-foreground'
              : 'border-primary/40 bg-primary/5 text-primary hover:bg-primary/10'
          )}
        >
          Upgrade to {combo.combo_name} ({combo.slot_count} slots)
        </button>
      ) : (
        <p
          className="text-[11px] text-muted-foreground"
          data-testid={`combo-hint-${combo.combo_id}`}
        >
          Needs {needsCount}: {needs}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// ClashContributionRow — renders one clash PlayerAction as a commit button
// ---------------------------------------------------------------------------

interface ClashContributionRowProps {
  action: PlayerAction;
  onSelectClash: (ref: PlayerAction['ref']) => void;
  isSelected: boolean;
}

function ClashContributionRow({ action, onSelectClash, isSelected }: ClashContributionRowProps) {
  return (
    <div
      className="space-y-2 rounded border border-border bg-card/60 p-2"
      data-testid={`clash-contribution-row-${action.ref.clash_id ?? 'unknown'}`}
    >
      <button
        type="button"
        onClick={() => onSelectClash(action.ref)}
        className={cn(
          'w-full rounded px-2 py-1 text-left text-xs font-medium transition-colors',
          isSelected
            ? 'border border-primary bg-primary/10 text-primary'
            : 'border border-border bg-background text-foreground hover:border-primary/50'
        )}
        data-testid={`clash-commit-btn-${action.ref.clash_id ?? 'unknown'}`}
      >
        Commit to clash {action.display_name}
      </button>
    </div>
  );
}

/**
 * Resolve the ally name attached to a declared maneuver (cover/interpose), or
 * null when a different maneuver is declared or no ally target is set (a null
 * focused_ally_target on interpose means "guard whoever is hit", #2207).
 */
function maneuverAllyName(
  expectedManeuver: string,
  declaredManeuver: string | null,
  ownRoundAction: RoundActionTyped | null,
  participants: Participant[]
): string | null {
  if (declaredManeuver !== expectedManeuver || ownRoundAction?.focused_ally_target == null) {
    return null;
  }
  const ally = participants.find((p) => p.id === ownRoundAction.focused_ally_target);
  return ally?.character_name ?? `participant #${ownRoundAction.focused_ally_target}`;
}

/**
 * The reason the submit button must refuse, or null when clear to dispatch —
 * mirrors the required-declaration gating (#1543/#2206).
 */
function submitBlockReason(args: {
  soulfrayWarning: SoulfrayWarningData | null;
  soulfrayAccepted: boolean;
  furyOverCap: boolean;
  positionRequirementMet: boolean;
}): string | null {
  if (args.soulfrayWarning !== null && !args.soulfrayAccepted) {
    return 'Accept the Soulfray risk to proceed.';
  }
  if (args.furyOverCap) {
    return 'That resonance is not kindled enough to give in that far.';
  }
  if (!args.positionRequirementMet) {
    return 'Select a position target for this technique.';
  }
  return null;
}

/**
 * The compulsion key of a focused technique that names no opponent (a heal, a defend).
 * A technique that takes a target and has none picked yet is still being set up, so it
 * is not marked until she picks something other than an opponent.
 */
function noTargetTechniqueKey(
  context: ActionContext,
  descriptor: PlayerAction | undefined | null
): string {
  if (context.techniqueId === undefined || !descriptor) return '';
  if (context.targetKind === 'opponent' && context.targetId !== undefined) return '';
  if (descriptor.target_spec !== null && context.targetId === undefined) return '';
  return NO_TARGET_TECHNIQUE_KEY;
}

/** The action her compulsion is judging right now: her declared maneuver, else the technique. */
function chosenActionKey(
  compulsion: Compulsion | null,
  declaredManeuver: string | null,
  noTargetKey: string
): string {
  if (declaredManeuver && compulsion?.against.some((c) => c.action_key === declaredManeuver)) {
    return declaredManeuver;
  }
  return noTargetKey;
}

type Opponent = NonNullable<EncounterDetail['opponents']>[number];
type InventoryItem = NonNullable<ReturnType<typeof useInventory>['data']>[number];

interface UseItemSectionProps {
  usableItems: InventoryItem[];
  coverableAllies: Participant[];
  activeOpponents: Opponent[];
  instanceId: string;
  targetValue: string;
  error: string | null;
  /** Every control is inert: locked, out of the declaring phase, or mid-dispatch. */
  disabled: boolean;
  /** Locked or out of phase, ignoring dispatch — drives the confirm button's styling. */
  inactive: boolean;
  pending: boolean;
  onInstanceChange: (value: string) => void;
  onTargetChange: (value: string) => void;
  onConfirm: () => void;
  compulsion: Compulsion | null;
}

/**
 * Declare a held on-use item as this round's action (#3381, #2023/#2120).
 *
 * A primary maneuver, mutually exclusive with the focused technique slot.
 */
function UseItemSection({
  usableItems,
  coverableAllies,
  activeOpponents,
  instanceId,
  targetValue,
  error,
  disabled,
  inactive,
  pending,
  onInstanceChange,
  onTargetChange,
  onConfirm,
  compulsion,
}: UseItemSectionProps) {
  if (usableItems.length === 0) return null;
  return (
    <CompulsionMark compulsion={compulsion} actionKey="use_item">
      <div
        className="space-y-1.5 rounded border border-border bg-card/60 p-2"
        data-testid="use-item-section"
      >
        <p className="section-label">Use Item</p>
        <Select value={instanceId} onValueChange={onInstanceChange} disabled={disabled}>
          <SelectTrigger data-testid="use-item-select" className="h-8 text-xs">
            <SelectValue placeholder="Choose an item…" />
          </SelectTrigger>
          <SelectContent>
            {usableItems.map((item) => (
              <SelectItem key={item.id} value={String(item.id)}>
                {item.display_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={targetValue} onValueChange={onTargetChange} disabled={disabled}>
          <SelectTrigger data-testid="use-item-target-select" className="h-8 text-xs">
            <SelectValue placeholder="Target" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={USE_ITEM_TARGET_SELF}>Self or no target</SelectItem>
            {coverableAllies.map((ally) => (
              <SelectItem
                key={`use-item-ally-${ally.id}`}
                value={`${USE_ITEM_TARGET_ALLY_PREFIX}${ally.id}`}
              >
                {ally.character_name}
              </SelectItem>
            ))}
            {activeOpponents.map((opponent) => (
              <SelectItem
                key={`use-item-opponent-${opponent.id}`}
                value={`${USE_ITEM_TARGET_OPPONENT_PREFIX}${opponent.id}`}
              >
                {opponent.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <button
          type="button"
          disabled={disabled || instanceId === ''}
          onClick={onConfirm}
          data-testid="use-item-confirm-btn"
          className={cn(
            'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            inactive || instanceId === ''
              ? 'border-border bg-muted text-muted-foreground'
              : 'border-primary/40 bg-primary/5 text-primary hover:bg-primary/10'
          )}
        >
          {pending ? 'Using item…' : 'Use Item'}
        </button>
        {error !== null && (
          <p role="alert" className="text-sm text-destructive" data-testid="use-item-error">
            {error}
          </p>
        )}
      </div>
    </CompulsionMark>
  );
}

interface MountedManeuversProps {
  activeOpponents: Opponent[];
  physicalTechniques: PlayerAction[];
  chargeOpponentId: string;
  chargeTechniqueId: string;
  chargeError: string | null;
  joustTechniqueId: string;
  joustError: string | null;
  /** Joust is offered only in a duel. */
  isDuelEncounter: boolean;
  /** Every control is inert: locked, out of the declaring phase, or mid-dispatch. */
  disabled: boolean;
  /** Locked or out of phase, ignoring dispatch — drives the buttons' styling. */
  inactive: boolean;
  pending: boolean;
  onChargeOpponentChange: (value: string) => void;
  onChargeTechniqueChange: (value: string) => void;
  onJoustTechniqueChange: (value: string) => void;
  onCharge: () => void;
  onJoust: () => void;
}

/**
 * Mounted-only declarations: close distance with a Charge, or Joust a duel
 * opponent (#3381, #1843).
 *
 * Backend-trusting per Decision 4: no client-side reach or Lance re-validation.
 * A rejected declaration surfaces the backend's own message inline.
 */
function MountedManeuvers({
  activeOpponents,
  physicalTechniques,
  chargeOpponentId,
  chargeTechniqueId,
  chargeError,
  joustTechniqueId,
  joustError,
  isDuelEncounter,
  disabled,
  inactive,
  pending,
  onChargeOpponentChange,
  onChargeTechniqueChange,
  onJoustTechniqueChange,
  onCharge,
  onJoust,
}: MountedManeuversProps) {
  return (
    <div
      className="space-y-2 rounded border border-border bg-card/60 p-2"
      data-testid="mounted-maneuvers-section"
    >
      <p className="section-label">Mounted Maneuvers</p>

      {/* Charge — close distance to an opponent, then attack with the chosen technique. */}
      <div className="space-y-1.5" data-testid="charge-control">
        <Select value={chargeOpponentId} onValueChange={onChargeOpponentChange} disabled={disabled}>
          <SelectTrigger data-testid="charge-opponent-select" className="h-8 text-xs">
            <SelectValue placeholder="Charge which opponent…" />
          </SelectTrigger>
          <SelectContent>
            {activeOpponents.map((opponent) => (
              <SelectItem key={opponent.id} value={String(opponent.id)}>
                {opponent.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={chargeTechniqueId}
          onValueChange={onChargeTechniqueChange}
          disabled={disabled}
        >
          <SelectTrigger data-testid="charge-technique-select" className="h-8 text-xs">
            <SelectValue placeholder="With which technique…" />
          </SelectTrigger>
          <SelectContent>
            {physicalTechniques.map((action) => (
              <SelectItem
                key={action.ref.technique_id ?? action.display_name}
                value={String(action.ref.technique_id)}
              >
                {action.display_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <button
          type="button"
          disabled={disabled || chargeOpponentId === '' || chargeTechniqueId === ''}
          onClick={onCharge}
          data-testid="charge-confirm-btn"
          className={cn(
            'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            inactive || chargeOpponentId === '' || chargeTechniqueId === ''
              ? 'border-border bg-muted text-muted-foreground'
              : 'border-orange-500/60 bg-orange-500/10 text-orange-300 hover:bg-orange-500/20'
          )}
        >
          {pending ? 'Charging…' : 'Charge'}
        </button>
        {chargeError !== null && (
          <p role="alert" className="text-sm text-destructive" data-testid="charge-error">
            {chargeError}
          </p>
        )}
      </div>

      {/* Joust — duel-only, opponent implied by the 2-participant duel. */}
      {isDuelEncounter && (
        <div className="space-y-1.5" data-testid="joust-control">
          <Select
            value={joustTechniqueId}
            onValueChange={onJoustTechniqueChange}
            disabled={disabled}
          >
            <SelectTrigger data-testid="joust-technique-select" className="h-8 text-xs">
              <SelectValue placeholder="Joust with which technique…" />
            </SelectTrigger>
            <SelectContent>
              {physicalTechniques.map((action) => (
                <SelectItem
                  key={action.ref.technique_id ?? action.display_name}
                  value={String(action.ref.technique_id)}
                >
                  {action.display_name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <button
            type="button"
            disabled={disabled || joustTechniqueId === ''}
            onClick={onJoust}
            data-testid="joust-confirm-btn"
            className={cn(
              'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
              'disabled:cursor-not-allowed disabled:opacity-50',
              inactive || joustTechniqueId === ''
                ? 'border-border bg-muted text-muted-foreground'
                : 'border-orange-500/60 bg-orange-500/10 text-orange-300 hover:bg-orange-500/20'
            )}
          >
            {pending ? 'Jousting…' : 'Joust'}
          </button>
          {joustError !== null && (
            <p role="alert" className="text-sm text-destructive" data-testid="joust-error">
              {joustError}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/**
 * Standing warning that the guardian cannot pay their protective technique's
 * next fire (#3574): the guard will fizzle (no roll, no charge, ally takes the
 * hit) unless they hold the line into Soulfray. Rendered from the anima and
 * fee the panel already has; hidden once consent is given.
 */
function GuardUnaffordableHint({
  technique,
  animaCurrent,
  soulfrayAccepted,
}: {
  technique: PlayerAction | undefined;
  animaCurrent: number | null;
  soulfrayAccepted: boolean;
}) {
  const fee = technique?.reactive_anima_cost ?? null;
  if (fee == null || animaCurrent == null || animaCurrent >= fee || soulfrayAccepted) {
    return null;
  }
  return (
    <p
      className="rounded-md border border-amber-500/60 bg-amber-950/40 px-2 py-1.5 text-xs text-amber-200"
      data-testid="guard-unaffordable-hint"
    >
      You cannot pay for this technique the next time it fires (anima {animaCurrent}, fee {fee}). It
      will fizzle unless you hold the line into Soulfray.
    </p>
  );
}

/**
 * The name a declared taunt is aimed at (#4737): an ally participant (focused_ally_target)
 * or an opponent (focused_opponent_target). Null when no taunt is declared.
 */
function tauntTargetName(
  declaredManeuver: string | null,
  ownRoundAction: RoundActionTyped | null,
  participants: Participant[],
  opponents: Opponent[]
): string | null {
  if (declaredManeuver !== 'taunt' || ownRoundAction == null) {
    return null;
  }
  if (ownRoundAction.focused_ally_target != null) {
    const ally = participants.find((p) => p.id === ownRoundAction.focused_ally_target);
    return ally?.character_name ?? `participant #${ownRoundAction.focused_ally_target}`;
  }
  if (ownRoundAction.focused_opponent_target != null) {
    const foe = opponents.find((o) => o.id === ownRoundAction.focused_opponent_target);
    return foe?.name ?? `opponent #${ownRoundAction.focused_opponent_target}`;
  }
  return null;
}

/** What this round's already-declared maneuver is, when there is one. */
function DeclaredManeuverBadge({
  declaredManeuver,
  coveredAllyName,
  guardedAllyName,
  tauntedName,
  guardTechnique,
  animaCurrent,
  guardSoulfrayAccepted,
}: {
  declaredManeuver: string | null;
  coveredAllyName: string | null | undefined;
  guardedAllyName: string | null | undefined;
  tauntedName: string | null | undefined;
  guardTechnique: PlayerAction | undefined;
  animaCurrent: number | null;
  guardSoulfrayAccepted: boolean;
}) {
  if (declaredManeuver === 'taunt') {
    return (
      <div
        className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300"
        data-testid="taunt-declared-badge"
      >
        Taunting {tauntedName ?? 'a foe'}
      </div>
    );
  }
  if (declaredManeuver === 'flee') {
    return (
      <div
        className="rounded border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-300"
        data-testid="flee-declared-badge"
      >
        Fleeing at the end of the round
      </div>
    );
  }
  if (declaredManeuver === 'cover') {
    return (
      <div
        className="rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-300"
        data-testid="cover-declared-badge"
      >
        Covering {coveredAllyName ?? 'ally'}
      </div>
    );
  }
  if (declaredManeuver === 'interpose') {
    return (
      <div className="space-y-1.5">
        <div
          className="rounded border border-violet-500/40 bg-violet-500/10 px-3 py-2 text-xs text-violet-300"
          data-testid="guard-declared-badge"
        >
          Guarding {guardedAllyName ?? 'any ally hit this round'}
        </div>
        <GuardUnaffordableHint
          technique={guardTechnique}
          animaCurrent={animaCurrent}
          soulfrayAccepted={guardSoulfrayAccepted}
        />
      </div>
    );
  }
  return null;
}

interface CoverControlProps {
  declaredManeuver: string | null;
  coverableAllies: Participant[];
  coverAllyId: string;
  coverPending: boolean;
  isLocked: boolean;
  isDeclaringPhase: boolean;
  setCoverAllyId: (value: string) => void;
  handleCover: () => void;
}

/** Cover an ally, taking hits aimed at them. Hidden once cover is declared. */
function CoverControl({
  declaredManeuver,
  coverableAllies,
  coverAllyId,
  coverPending,
  isLocked,
  isDeclaringPhase,
  setCoverAllyId,
  handleCover,
}: CoverControlProps) {
  if (declaredManeuver === 'cover') return null;
  return (
    <div className="space-y-1.5" data-testid="cover-control">
      <Select
        value={coverAllyId}
        onValueChange={setCoverAllyId}
        disabled={isLocked || !isDeclaringPhase || coverPending}
      >
        <SelectTrigger data-testid="cover-ally-select" className="h-8 text-xs">
          <SelectValue placeholder="Cover an ally…" />
        </SelectTrigger>
        <SelectContent>
          {coverableAllies.map((ally) => (
            <SelectItem key={ally.id} value={String(ally.id)}>
              {ally.character_name}
            </SelectItem>
          ))}
          {coverableAllies.length === 0 && (
            <SelectItem value="__none__" disabled>
              No allies available
            </SelectItem>
          )}
        </SelectContent>
      </Select>
      <button
        type="button"
        disabled={isLocked || !isDeclaringPhase || coverPending || coverAllyId === ''}
        onClick={handleCover}
        data-testid="cover-confirm-btn"
        className={cn(
          'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
          'disabled:cursor-not-allowed disabled:opacity-50',
          isLocked || !isDeclaringPhase || coverAllyId === ''
            ? 'border-border bg-muted text-muted-foreground'
            : 'border-sky-500/60 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20'
        )}
      >
        {coverPending ? 'Declaring cover…' : 'Confirm Cover'}
      </button>
    </div>
  );
}

interface GuardControlProps {
  declaredManeuver: string | null;
  encounter: EncounterDetail | null | undefined;
  guardControlRef: React.RefObject<HTMLDivElement | null>;
  coverableAllies: Participant[];
  protectiveTechniques: PlayerAction[];
  selectedGuardTechnique: PlayerAction | undefined;
  isRedirectGuardTechnique: boolean;
  guardAllyId: string;
  guardTechniqueId: string;
  guardDestination: string;
  guardSoulfrayAccepted: boolean;
  animaCurrent: number | null;
  guardPending: boolean;
  isLocked: boolean;
  isDeclaringPhase: boolean;
  setGuardAllyId: (value: string) => void;
  setGuardTechniqueId: (value: string) => void;
  setGuardDestination: (value: string) => void;
  setGuardSoulfrayAccepted: (value: boolean) => void;
  handleGuard: () => void;
}

/**
 * Guard an ally with your body or a protective technique (#2207).
 *
 * Hidden once a guard is already declared this round; the declared state shows
 * in the cluster's badge instead.
 */
function GuardControl({
  declaredManeuver,
  encounter,
  guardControlRef,
  coverableAllies,
  protectiveTechniques,
  selectedGuardTechnique,
  isRedirectGuardTechnique,
  guardAllyId,
  guardTechniqueId,
  guardDestination,
  guardSoulfrayAccepted,
  animaCurrent,
  guardPending,
  isLocked,
  isDeclaringPhase,
  setGuardAllyId,
  setGuardTechniqueId,
  setGuardDestination,
  setGuardSoulfrayAccepted,
  handleGuard,
}: GuardControlProps) {
  if (declaredManeuver === 'interpose') return null;
  return (
    <div className="space-y-1.5" data-testid="guard-control" ref={guardControlRef}>
      <Select
        value={guardAllyId}
        onValueChange={setGuardAllyId}
        disabled={isLocked || !isDeclaringPhase || guardPending}
      >
        <SelectTrigger data-testid="guard-ally-select" className="h-8 text-xs">
          <SelectValue placeholder="Guard anyone…" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={GUARD_ANYONE_VALUE}>Anyone</SelectItem>
          {coverableAllies.map((ally) => (
            <SelectItem key={ally.id} value={String(ally.id)}>
              {ally.character_name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      {protectiveTechniques.length > 0 && (
        <Select
          value={guardTechniqueId}
          onValueChange={(value) => {
            setGuardTechniqueId(value);
            // Switching back to mundane clears any prior Soulfray
            // consent - there's no protective ward left to hold (#3573).
            if (value === GUARD_NO_TECHNIQUE_VALUE) setGuardSoulfrayAccepted(false);
          }}
          disabled={isLocked || !isDeclaringPhase || guardPending}
        >
          <SelectTrigger data-testid="guard-technique-select" className="h-8 text-xs">
            <SelectValue placeholder="No protective technique" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={GUARD_NO_TECHNIQUE_VALUE}>
              No protective technique (mundane)
            </SelectItem>
            {protectiveTechniques.map((action) => (
              <SelectItem
                key={action.ref.technique_id ?? action.display_name}
                value={String(action.ref.technique_id)}
              >
                {action.display_name}
                {action.protective_flavor != null
                  ? ` (${PROTECTIVE_FLAVOR_LABELS[action.protective_flavor] ?? action.protective_flavor})`
                  : ''}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}

      {selectedGuardTechnique != null && (
        <label
          className="flex items-center gap-2 rounded-md border border-amber-500/60 bg-amber-950/40 px-2 py-1.5 text-xs"
          data-testid="guard-soulfray-gate"
        >
          <input
            type="checkbox"
            data-testid="guard-soulfray-toggle"
            checked={guardSoulfrayAccepted}
            onChange={(e) => setGuardSoulfrayAccepted(e.target.checked)}
            disabled={isLocked || !isDeclaringPhase || guardPending}
          />
          <span>
            Hold the line into Soulfray
            {animaCurrent != null && selectedGuardTechnique.reactive_anima_cost != null
              ? ` (anima ${animaCurrent} / fee ${selectedGuardTechnique.reactive_anima_cost})`
              : ''}
          </span>
        </label>
      )}

      <GuardUnaffordableHint
        technique={selectedGuardTechnique}
        animaCurrent={animaCurrent}
        soulfrayAccepted={guardSoulfrayAccepted}
      />

      {isRedirectGuardTechnique && (
        <Select
          value={guardDestination}
          onValueChange={setGuardDestination}
          disabled={isLocked || !isDeclaringPhase || guardPending}
        >
          <SelectTrigger data-testid="guard-redirect-destination-select" className="h-8 text-xs">
            <SelectValue placeholder="Redirect destination" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={GUARD_DESTINATION_AWAY}>Away (default)</SelectItem>
            {targetsFor(encounter?.opponents ?? []).map((opponent) => (
              <SelectItem
                key={`opp-${opponent.id}`}
                value={`${GUARD_DESTINATION_OPPONENT_PREFIX}${opponent.id}`}
              >
                {opponent.name}
              </SelectItem>
            ))}
            {(encounter?.volatile_objects ?? []).map((volatileObject) => (
              <SelectItem
                key={`obj-${volatileKey(volatileObject.id, volatileObject.persona_id)}`}
                value={`${GUARD_DESTINATION_OBJECT_PREFIX}${volatileKey(
                  volatileObject.id,
                  volatileObject.persona_id
                )}`}
              >
                {volatileObject.name}
                {volatileObject.position_name != null ? ` (${volatileObject.position_name})` : ''}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}

      <button
        type="button"
        disabled={isLocked || !isDeclaringPhase || guardPending}
        onClick={handleGuard}
        data-testid="guard-confirm-btn"
        className={cn(
          'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
          'disabled:cursor-not-allowed disabled:opacity-50',
          isLocked || !isDeclaringPhase
            ? 'border-border bg-muted text-muted-foreground'
            : 'border-violet-500/60 bg-violet-500/10 text-violet-300 hover:bg-violet-500/20'
        )}
      >
        {guardPending ? 'Declaring guard…' : 'Guard'}
      </button>
    </div>
  );
}

interface SubmitDeclarationsProps {
  isLocked: boolean;
  dispatchPending: boolean;
  soulfrayWarning: SoulfrayWarningData | null;
  soulfrayAccepted: boolean;
  furyOverCap: boolean;
  positionRequirementMet: boolean;
  submitError: string | null;
  handleSubmit: () => Promise<void>;
  renderDispatch: () => string;
}

function SubmitDeclarations({
  isLocked,
  dispatchPending,
  soulfrayWarning,
  soulfrayAccepted,
  furyOverCap,
  positionRequirementMet,
  submitError,
  handleSubmit,
  renderDispatch,
}: SubmitDeclarationsProps) {
  return (
    <>
      <button
        type="button"
        disabled={
          isLocked ||
          dispatchPending ||
          (soulfrayWarning !== null && !soulfrayAccepted) ||
          furyOverCap ||
          !positionRequirementMet
        }
        onClick={() => {
          handleSubmit().catch(() => {});
        }}
        data-testid="submit-declarations-btn"
        className={cn(
          'w-full rounded-md border px-4 py-2 text-sm font-semibold transition-colors',
          'disabled:cursor-not-allowed disabled:opacity-50',
          isLocked
            ? 'border-border bg-muted text-muted-foreground'
            : 'border-primary bg-primary text-primary-foreground hover:bg-primary/90'
        )}
      >
        {renderDispatch()}
      </button>
      {/* Inline submit error — shown when a dispatch rejects */}
      {submitError !== null && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {submitError}
        </p>
      )}{' '}
    </>
  );
}

interface ThreadPullSectionProps {
  characterSheetId: number;
  /** The fight and the techniques the pull rides, so its threads can be offered (#5066). */
  combat: ThreadPullDialogProps['combat'];
  pullDialogOpen: boolean;
  selectedPull: PullSelection | null;
  isLocked: boolean;
  setPullDialogOpen: (value: boolean) => void;
  setSelectedPull: (value: PullSelection | null) => void;
}

function ThreadPullSection({
  characterSheetId,
  combat,
  pullDialogOpen,
  selectedPull,
  isLocked,
  setPullDialogOpen,
  setSelectedPull,
}: ThreadPullSectionProps) {
  return (
    <>
      <div
        className="space-y-1 rounded border border-primary/20 bg-primary/5 px-3 py-2"
        data-testid="thread-pull-row"
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-primary/80">Thread Pull</span>
          <div className="flex gap-2">
            {selectedPull !== null && (
              <button
                type="button"
                onClick={() => setSelectedPull(null)}
                disabled={isLocked}
                data-testid="clear-pull-btn"
                className="rounded border border-destructive/40 bg-destructive/10 px-2 py-1 text-xs font-medium text-destructive transition-colors hover:bg-destructive/20 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Clear
              </button>
            )}
            <button
              type="button"
              onClick={() => setPullDialogOpen(true)}
              disabled={isLocked}
              data-testid="open-pull-dialog-btn"
              className="rounded border border-primary/40 bg-primary/10 px-3 py-1 text-xs font-medium text-primary transition-colors hover:bg-primary/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {selectedPull === null ? 'Pull Threads' : 'Change Pull'}
            </button>
          </div>
        </div>
        {selectedPull !== null && (
          <p className="text-[10px] text-primary/70" data-testid="selected-pull-summary">
            Tier {selectedPull.tier} pull: {selectedPull.thread_ids.length} thread
            {selectedPull.thread_ids.length === 1 ? '' : 's'} selected
          </p>
        )}
      </div>

      <ThreadPullDialog
        characterSheetId={characterSheetId}
        combat={combat}
        open={pullDialogOpen}
        onClose={() => setPullDialogOpen(false)}
        onSelect={(selection) => {
          setSelectedPull(selection);
          setPullDialogOpen(false);
        }}
      />
    </>
  );
}

interface ManeuverDeclarationSectionProps {
  encounter: EncounterDetail;
  declaredManeuver: string | null;
  coveredAllyName: string | null | undefined;
  guardedAllyName: string | null | undefined;
  tauntedName: string | null | undefined;
  selectedGuardTechnique: PlayerAction | undefined;
  coverableAllies: Participant[];
  protectiveTechniques: PlayerAction[];
  isRedirectGuardTechnique: boolean;
  guardControlRef: React.RefObject<HTMLDivElement | null>;
  guardAllyId: string;
  guardTechniqueId: string;
  guardDestination: string;
  guardSoulfrayAccepted: boolean;
  animaCurrent: number | null;
  coverAllyId: string;
  succorAllyId: string;
  guardPending: boolean;
  coverPending: boolean;
  fleePending: boolean;
  maneuverDispatchPending: boolean;
  isLocked: boolean;
  isDeclaringPhase: boolean;
  maneuverError: string | null;
  compulsion: Compulsion | null;
  setCoverAllyId: (value: string) => void;
  setGuardAllyId: (value: string) => void;
  setGuardTechniqueId: (value: string) => void;
  setGuardDestination: (value: string) => void;
  setGuardSoulfrayAccepted: (value: boolean) => void;
  setSuccorAllyId: (value: string) => void;
  handleFlee: () => void;
  handleCover: () => void;
  handleGuard: () => void;
  handleSuccor: () => Promise<void>;
}

function ManeuverDeclarationSection({
  encounter,
  declaredManeuver,
  coveredAllyName,
  guardedAllyName,
  tauntedName,
  selectedGuardTechnique,
  coverableAllies,
  protectiveTechniques,
  isRedirectGuardTechnique,
  guardControlRef,
  guardAllyId,
  guardTechniqueId,
  guardDestination,
  guardSoulfrayAccepted,
  animaCurrent,
  coverAllyId,
  succorAllyId,
  guardPending,
  coverPending,
  fleePending,
  maneuverDispatchPending,
  isLocked,
  isDeclaringPhase,
  maneuverError,
  compulsion,
  setCoverAllyId,
  setGuardAllyId,
  setGuardTechniqueId,
  setGuardDestination,
  setGuardSoulfrayAccepted,
  setSuccorAllyId,
  handleFlee,
  handleCover,
  handleGuard,
  handleSuccor,
}: ManeuverDeclarationSectionProps) {
  return (
    <div className="space-y-2" data-testid="maneuver-declaration-section">
      <p className="section-label">Maneuvers</p>

      <DeclaredManeuverBadge
        declaredManeuver={declaredManeuver}
        coveredAllyName={coveredAllyName}
        guardedAllyName={guardedAllyName}
        tauntedName={tauntedName}
        guardTechnique={selectedGuardTechnique}
        animaCurrent={animaCurrent}
        guardSoulfrayAccepted={guardSoulfrayAccepted}
      />
      {compulsion && declaredManeuver && (
        <CompulsionChosenLine compulsion={compulsion} actionKey={declaredManeuver} />
      )}

      {/* Flee button — only when not already declared a flee maneuver */}
      {declaredManeuver !== 'flee' && (
        <CompulsionMark compulsion={compulsion} actionKey="flee">
          <button
            type="button"
            disabled={isLocked || !isDeclaringPhase || fleePending}
            onClick={handleFlee}
            data-testid="flee-btn"
            className={cn(
              'w-full rounded-md border px-4 py-2 text-sm font-semibold transition-colors',
              'disabled:cursor-not-allowed disabled:opacity-50',
              isLocked || !isDeclaringPhase
                ? 'border-border bg-muted text-muted-foreground'
                : 'border-destructive bg-destructive/10 text-destructive hover:bg-destructive/20'
            )}
          >
            {fleePending ? 'Declaring flee…' : 'Flee'}
          </button>
        </CompulsionMark>
      )}

      <CompulsionMark compulsion={compulsion} actionKey="cover">
        <CoverControl
          declaredManeuver={declaredManeuver}
          coverableAllies={coverableAllies}
          coverAllyId={coverAllyId}
          coverPending={coverPending}
          isLocked={isLocked}
          isDeclaringPhase={isDeclaringPhase}
          setCoverAllyId={setCoverAllyId}
          handleCover={handleCover}
        />
      </CompulsionMark>

      {/* Guard control — ward picker + optional protective-technique select + confirm (#2207) */}
      <CompulsionMark compulsion={compulsion} actionKey="interpose">
        <GuardControl
          declaredManeuver={declaredManeuver}
          encounter={encounter}
          guardControlRef={guardControlRef}
          coverableAllies={coverableAllies}
          protectiveTechniques={protectiveTechniques}
          selectedGuardTechnique={selectedGuardTechnique}
          isRedirectGuardTechnique={isRedirectGuardTechnique}
          guardAllyId={guardAllyId}
          guardTechniqueId={guardTechniqueId}
          guardDestination={guardDestination}
          guardSoulfrayAccepted={guardSoulfrayAccepted}
          animaCurrent={animaCurrent}
          guardPending={guardPending}
          isLocked={isLocked}
          isDeclaringPhase={isDeclaringPhase}
          setGuardAllyId={setGuardAllyId}
          setGuardTechniqueId={setGuardTechniqueId}
          setGuardDestination={setGuardDestination}
          setGuardSoulfrayAccepted={setGuardSoulfrayAccepted}
          handleGuard={handleGuard}
        />
      </CompulsionMark>

      {/* Succor control — shelter an ally from an environmental hazard (#3381, #1744) */}
      <CompulsionMark compulsion={compulsion} actionKey="succor">
        <div className="space-y-1.5" data-testid="succor-control">
          <Select
            value={succorAllyId}
            onValueChange={setSuccorAllyId}
            disabled={isLocked || !isDeclaringPhase || maneuverDispatchPending}
          >
            <SelectTrigger data-testid="succor-ally-select" className="h-8 text-xs">
              <SelectValue placeholder="Shelter an ally…" />
            </SelectTrigger>
            <SelectContent>
              {coverableAllies.map((ally) => (
                <SelectItem key={ally.id} value={String(ally.id)}>
                  {ally.character_name}
                </SelectItem>
              ))}
              {coverableAllies.length === 0 && (
                <SelectItem value="__none__" disabled>
                  No allies available
                </SelectItem>
              )}
            </SelectContent>
          </Select>
          <button
            type="button"
            disabled={
              isLocked || !isDeclaringPhase || maneuverDispatchPending || succorAllyId === ''
            }
            onClick={() => {
              handleSuccor().catch(() => {});
            }}
            data-testid="succor-confirm-btn"
            className={cn(
              'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
              'disabled:cursor-not-allowed disabled:opacity-50',
              isLocked || !isDeclaringPhase || succorAllyId === ''
                ? 'border-border bg-muted text-muted-foreground'
                : 'border-sky-500/60 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20'
            )}
          >
            {maneuverDispatchPending ? 'Declaring succor…' : 'Succor'}
          </button>
        </div>
      </CompulsionMark>

      {/* Maneuver error display */}
      {maneuverError !== null && (
        <p role="alert" className="text-sm text-destructive" data-testid="maneuver-error">
          {maneuverError}
        </p>
      )}
    </div>
  );
}

function turnIsLocked(readOnly: boolean, submitted: boolean, serverReady: boolean): boolean {
  return readOnly || submitted || serverReady;
}

function ReadyBadge({ submitted, serverReady }: { submitted: boolean; serverReady: boolean }) {
  if (!submitted && !serverReady) return null;
  return (
    <div
      className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-center text-sm font-medium text-emerald-300"
      data-testid="ready-badge"
    >
      Ready: waiting for round to advance
    </div>
  );
}

function isPositionRequirementMet(shape: PositionTargetShape, castPosition: CastPosition): boolean {
  if (shape === 'none') return true;
  if (shape === 'single') return castPosition.destinationId !== undefined;
  return castPosition.pairA !== undefined && castPosition.pairB !== undefined;
}

function furySelectionOverCap(
  tiers: NonNullable<PlayerAction['available_fury_tiers']>,
  resonances: NonNullable<PlayerAction['eligible_fury_resonances']>,
  tierId: number | null,
  resonanceId: number | null
): boolean {
  if (tierId === null || resonanceId === null) return false;
  const tierDepth = tiers.find((tier) => tier.id === tierId)?.depth ?? 0;
  const resonanceCap =
    resonances.find((resonance) => resonance.id === resonanceId)?.provocation_cap ?? 0;
  return tierDepth > resonanceCap;
}

function participantForId(
  participants: Participant[],
  participantId: number | null
): Participant | null {
  if (participantId === null) return null;
  return participants.find((participant) => participant.id === participantId) ?? null;
}

/** The ally whose wounds a heal names (#5436): the focused ally of a mending cast, else none. */
function woundPatientFor(
  context: ActionContext,
  descriptor: PlayerAction | null,
  participants: Participant[]
): Participant | null {
  if (context.targetKind !== 'ally' || descriptor?.mends !== true) return null;
  return participants.find((p) => p.id === context.targetId) ?? null;
}

/** The wound the saved declaration already names for this patient, if any (#5436). */
function declaredWoundFor(
  roundAction: RoundActionTyped | null,
  patient: Participant | null
): number | null {
  if (patient === null || roundAction?.focused_ally_target !== patient.id) return null;
  return roundAction.focused_wound ?? null;
}

/** The wound id a declaration sends: the shown pick for a heal at an ally, else none. */
function woundToSend(patient: Participant | null, selectedId: number | null): number | undefined {
  if (patient === null) return undefined;
  return selectedId ?? undefined;
}

function focusedActionFor(
  context: ActionContext,
  availableActions: PlayerAction[]
): PlayerAction | null {
  if (context.techniqueId === undefined) return null;
  return availableActions.find((action) => action.ref.technique_id === context.techniqueId) ?? null;
}

// ---------------------------------------------------------------------------
// The Strike pick (#4858)
// ---------------------------------------------------------------------------

/**
 * A Strike already declared this round comes back on reload: the Strike pick and its
 * target are read from the declaration, once per declaration. Returns the declared
 * Strike (null when none), which also seeds the weapon and the declared badge.
 */
function useRestoreDeclaredStrike(
  ownRoundAction: RoundActionTyped | null,
  setStrikePicked: (value: boolean) => void,
  setFocusedContext: React.Dispatch<React.SetStateAction<ActionContext>>
): RoundActionTyped | null {
  const restoredRef = useRef<number | null>(null);
  const declaredStrike = ownRoundAction?.maneuver === 'strike' ? ownRoundAction : null;
  useEffect(() => {
    if (declaredStrike === null) return;
    const declarationId = Number(declaredStrike.id);
    if (restoredRef.current === declarationId) return;
    restoredRef.current = declarationId;
    setStrikePicked(true);
    const opponentId = declaredStrike.focused_opponent_target ?? null;
    setFocusedContext((prev) => ({
      ...prev,
      techniqueId: undefined,
      ...(opponentId !== null ? { targetKind: 'opponent' as const, targetId: opponentId } : {}),
    }));
  }, [declaredStrike, setStrikePicked, setFocusedContext]);
  return declaredStrike;
}

interface StrikePickArgs {
  weapons: StrikeWeaponOption[];
  enchantments: PlayerAction[];
  /** The picked target and its distance from the striker ("Bandit · 2 positions away"). */
  targetSummary: string | null;
  picked: boolean;
  declaredStrike: RoundActionTyped | null;
  focusedContext: ActionContext;
  activeOpponents: { id: number; name: string }[];
  disabled: boolean;
  onPick: () => void;
  onDraftChange: (draft: StrikeDraft) => void;
}

/** The weapon a declared Strike used (null: bare hands); undefined when none is declared. */
function declaredStrikeWeapon(declaredStrike: RoundActionTyped | null): number | null | undefined {
  if (declaredStrike === null) return undefined;
  return declaredStrike.item_instance ?? null;
}

/** The opponent picked in the focused target selection, or null. */
function focusedOpponentId(context: ActionContext): number | null {
  if (context.targetKind !== 'opponent') return null;
  return context.targetId ?? null;
}

/** The name of the opponent a declared Strike is aimed at, or null. */
function declaredStrikeTargetName(
  declaredStrike: RoundActionTyped | null,
  opponents: { id: number; name: string }[]
): string | null {
  if (declaredStrike === null) return null;
  const foe = opponents.find((o) => o.id === declaredStrike.focused_opponent_target);
  return foe?.name ?? null;
}

/** "Bandit archer · 2 positions away" for the picked opponent; the name alone when either
 * side is unplaced; null with no opponent picked. */
function strikeTargetSummary(
  context: ActionContext,
  opponents: { id: number; name: string; current_position?: { id: number } | null }[],
  adjacency: PositionAdjacencyItem[],
  actorPositionId: number | null
): string | null {
  const opponentId = focusedOpponentId(context);
  const foe = opponents.find((o) => o.id === opponentId);
  if (foe === undefined) return null;
  const hops = hopDistance(adjacency, actorPositionId, foe.current_position?.id ?? null);
  if (hops === null) return foe.name;
  if (hops === 0) return `${foe.name} (same position)`;
  return `${foe.name} (${hops === 1 ? '1 position' : `${hops} positions`} away)`;
}

/** Strike as the focused card's first pick, or undefined when there is nothing to strike with. */
function buildStrikePick(args: StrikePickArgs): LeadingPick | undefined {
  if (args.weapons.length === 0) return undefined;
  return {
    label: 'Strike',
    selected: args.picked,
    onSelect: args.onPick,
    panel: (
      <StrikeControl
        weapons={args.weapons}
        enchantments={args.enchantments}
        declaredItemInstanceId={declaredStrikeWeapon(args.declaredStrike)}
        declaredThrown={args.declaredStrike?.strike_thrown ?? false}
        declaredTechniqueId={args.declaredStrike?.focused_action ?? null}
        targetSummary={args.targetSummary}
        declaredTargetName={declaredStrikeTargetName(args.declaredStrike, args.activeOpponents)}
        disabled={args.disabled}
        onDraftChange={args.onDraftChange}
      />
    ),
  };
}

/** The volatile objects the focused technique can be aimed at, each a "Set off" target row (#4154). */
function volatileTargetOptions(
  options: VolatileObjectOption[] | undefined,
  encounter: EncounterDetail | null
): TargetOption[] {
  return (options ?? [])
    .map((option) => ({ ...option, key: volatileKey(option.object_id, option.persona_id)! }))
    .sort((a, b) =>
      compareVolatileNames({ name: a.object_name, id: a.key }, { name: b.object_name, id: b.key })
    )
    .map((option) => ({
      id: option.key,
      kind: 'volatile' as const,
      name: option.object_name,
      positionId: option.position_id,
      detail: setOffDetail(
        option.position_name,
        volatileObjectByKey(encounter, option.key)?.caught_names ?? []
      ),
    }));
}

/** The picked cast context, with an object no longer offered for this technique dropped (#4154). */
function castContextWithOfferedObject(
  focusedContext: ActionContext,
  focusedTargets: TargetOption[]
): ActionContext {
  const objectStillOffered =
    focusedContext.targetKind !== 'volatile' ||
    focusedTargets.some((t) => t.kind === 'volatile' && t.id === focusedContext.targetId);
  return objectStillOffered
    ? focusedContext
    : { ...focusedContext, targetKind: undefined, targetId: undefined };
}

/** The pull a submit sends, or null when none is chosen or it has already been committed. */
function pullToSend(
  selectedPull: PullSelection | null,
  pullCommitted: boolean,
  burn: PullDispatch['burn']
): PullDispatch | null {
  return selectedPull !== null && !pullCommitted ? { selection: selectedPull, burn } : null;
}

/** Runs the declared jobs, then marks ready when the pace needs it; the first error, or null. */
async function runSubmitJobs(
  jobs: DispatchJob[],
  pullJob: DispatchJob | null,
  onPullCommitted: () => void,
  paceMode: string | undefined,
  dispatchAction: DispatchFn
): Promise<string | null> {
  const jobError = await runDispatchJobs(jobs, pullJob, onPullCommitted);
  if (jobError !== null) return jobError;
  return markReadyIfNeeded(paceMode, dispatchAction);
}

/** The object this round's declaration sets off, named where the declaration is shown (#4154):
 * a cast aimed at it (the round action) or an attempt against it (the challenge declaration). */
function declaredSetOffNameFor(
  encounter: EncounterDetail | null,
  ownRoundAction: RoundActionTyped | null
): string | null {
  const fromPayload = encounter?.declared_set_off?.object_name;
  if (fromPayload !== undefined && fromPayload !== null) return fromPayload;
  const key = volatileKey(
    ownRoundAction?.volatile_object_target,
    ownRoundAction?.volatile_object_target_persona_id
  );
  if (key === null) return null;
  return volatileObjectByKey(encounter, key)?.name ?? null;
}

interface SetOffRowArgs {
  rows: SetOffAction[];
  encounter: EncounterDetail | null;
  blocked: boolean;
  onSetOff: (action: PlayerAction, objectName: string) => void;
}

/** The highlighted "Set off" rows in the Your action list, one per action that sets off a
 * volatile object. Choosing one declares it as the round's action (#4154). */
function buildSetOffRowPicks({ rows, encounter, blocked, onSetOff }: SetOffRowArgs): RowPick[] {
  return rows.map(({ action, object }) => {
    // One row per application and object: the object's key keeps two objects' rows apart.
    const objectKey = volatileKey(object.id, object.persona_id);
    const declared = encounter?.declared_set_off;
    const key = [
      action.ref.backend,
      action.ref.challenge_instance_id ?? action.ref.application_id ?? 0,
      action.ref.approach_id ?? 0,
      objectKey,
    ].join('-');
    return {
      key,
      label: setOffLabel(object.name),
      detail: setOffDetail(object.position_name, object.caught_names),
      meta: SET_OFF_META,
      // Read from the server's payload, so it holds through a refetch and a reload.
      selected:
        declared != null && volatileKey(declared.object_id, declared.persona_id) === objectKey,
      disabled: blocked || !action.prerequisite_met,
      title: action.prerequisite_reasons.length > 0 ? action.prerequisite_reasons.join('; ') : '',
      onSelect: () => onSetOff(action, object.name),
    };
  });
}

// ---------------------------------------------------------------------------
// YourTurn
// ---------------------------------------------------------------------------

export function YourTurn({
  encounterId,
  characterId,
  characterSheetId,
  roundNumber,
  availableActions: listedActions,
  readOnly = false,
  encounter = null,
  castPosition: castPositionProp,
  onCastPositionChange: onCastPositionChangeProp,
  onPositionShapeChange,
}: YourTurnProps) {
  const queryClient = useQueryClient();
  // The challenge and world-interaction actions are the "Set off" rows (#4154); everything
  // below reads only the combat techniques and moves (a gated move is a challenge, #4667).
  const availableActions = listedActions.filter((a) => !isSetOffBackend(a) || isMoveAction(a));
  const setOffRows = setOffActions(listedActions, encounter);
  // ---------------------------------------------------------------------------
  // Round-scoped state (#2423 finding 4) — consolidated into one object,
  // reset WHOLESALE on round advance (see initialRoundState above).
  // ---------------------------------------------------------------------------

  const [roundState, setRoundState] = useState<RoundScopedState>(initialRoundState);
  const {
    focusedContext,
    passiveContexts,
    selectedClashRef,
    submitted,
    submitError,
    pullDialogOpen,
    selectedPull,
    pullBurn,
    pullCommitted,
    soulfrayAccepted,
    furyTierId,
    furyResonanceId,
    castResonanceId,
    coverAllyId,
    maneuverError,
    guardAllyId,
    guardTechniqueId,
    guardDestination,
    guardSoulfrayAccepted,
    rallyAllyId,
    rallyResonanceId,
    rallyError,
    succorAllyId,
    useItemInstanceId,
    useItemTargetValue,
    useItemError,
    chargeOpponentId,
    chargeTechniqueId,
    chargeError,
    joustTechniqueId,
    joustError,
    strikePicked,
  } = roundState;

  // Per-field setter preserving React.SetStateAction semantics so every
  // existing call site (~60 across this file and child-component props)
  // compiles unchanged. Defined inside the component (not module level) so it
  // closes over `setRoundState`; `setRoundState` from `useState` is stable, so
  // the `useMemo([])` deps below are correct. `makeFieldSetter` itself is a
  // fresh function object every render, but that's harmless: it's a pure
  // factory (no closure over per-render values besides the stable
  // `setRoundState`) and nothing holds a reference to it by identity across
  // renders — only the memoized setters it returns are read, and those never
  // need to change.
  function makeFieldSetter<K extends keyof RoundScopedState>(key: K) {
    return (value: SetStateAction<RoundScopedState[K]>) => {
      setRoundState((prev) => ({
        ...prev,
        [key]:
          typeof value === 'function'
            ? (value as (p: RoundScopedState[K]) => RoundScopedState[K])(prev[key])
            : value,
      }));
    };
  }
  const setFocusedContext = useMemo(() => makeFieldSetter('focusedContext'), []);
  const setPassiveContexts = useMemo(() => makeFieldSetter('passiveContexts'), []);
  const setSelectedClashRef = useMemo(() => makeFieldSetter('selectedClashRef'), []);
  const setSubmitted = useMemo(() => makeFieldSetter('submitted'), []);
  const setSubmitError = useMemo(() => makeFieldSetter('submitError'), []);
  const setPullDialogOpen = useMemo(() => makeFieldSetter('pullDialogOpen'), []);
  const setPullBurn = useMemo(() => makeFieldSetter('pullBurn'), []);
  const setPullCommitted = useMemo(() => makeFieldSetter('pullCommitted'), []);
  // The round's one pull, written by the pull dialog and by the focused card's thread list.
  // A new or cleared pull starts with no burn and has not been committed yet.
  const updateSelectedPull = useMemo(
    () => (update: (current: PullSelection | null) => PullSelection | null) => {
      setRoundState((prev) => {
        const selectedPull = update(prev.selectedPull);
        if (selectedPull === prev.selectedPull) return prev;
        return {
          ...prev,
          selectedPull,
          pullBurn: {},
          pullCommitted: false,
        };
      });
    },
    []
  );
  const setSelectedPull = useMemo(
    () => (value: PullSelection | null) => updateSelectedPull(() => value),
    [updateSelectedPull]
  );
  const setSoulfrayAccepted = useMemo(() => makeFieldSetter('soulfrayAccepted'), []);
  const setFuryTierId = useMemo(() => makeFieldSetter('furyTierId'), []);
  const setFuryResonanceId = useMemo(() => makeFieldSetter('furyResonanceId'), []);
  const setCastResonanceId = useMemo(() => makeFieldSetter('castResonanceId'), []);
  const setCoverAllyId = useMemo(() => makeFieldSetter('coverAllyId'), []);
  const setManeuverError = useMemo(() => makeFieldSetter('maneuverError'), []);
  const setGuardAllyId = useMemo(() => makeFieldSetter('guardAllyId'), []);
  const setGuardTechniqueId = useMemo(() => makeFieldSetter('guardTechniqueId'), []);
  const setGuardDestination = useMemo(() => makeFieldSetter('guardDestination'), []);
  const setGuardSoulfrayAccepted = useMemo(() => makeFieldSetter('guardSoulfrayAccepted'), []);
  const setRallyAllyId = useMemo(() => makeFieldSetter('rallyAllyId'), []);
  const setRallyResonanceId = useMemo(() => makeFieldSetter('rallyResonanceId'), []);
  const setRallyError = useMemo(() => makeFieldSetter('rallyError'), []);
  const setSuccorAllyId = useMemo(() => makeFieldSetter('succorAllyId'), []);
  const setUseItemInstanceId = useMemo(() => makeFieldSetter('useItemInstanceId'), []);
  const setUseItemTargetValue = useMemo(() => makeFieldSetter('useItemTargetValue'), []);
  const setUseItemError = useMemo(() => makeFieldSetter('useItemError'), []);
  const setChargeOpponentId = useMemo(() => makeFieldSetter('chargeOpponentId'), []);
  const setChargeTechniqueId = useMemo(() => makeFieldSetter('chargeTechniqueId'), []);
  const setChargeError = useMemo(() => makeFieldSetter('chargeError'), []);
  const setJoustTechniqueId = useMemo(() => makeFieldSetter('joustTechniqueId'), []);
  const setJoustError = useMemo(() => makeFieldSetter('joustError'), []);
  const setStrikePicked = useMemo(() => makeFieldSetter('strikePicked'), []);

  // Cast-time position selection for the focused technique (#2206). Controlled
  // by the caller when castPositionProp/onCastPositionChangeProp are supplied
  // (CombatRail lifts this above the rail tabs so the tactical-map tab
  // shares it); falls back to local state otherwise (e.g. standalone tests).
  // NOT part of RoundScopedState — stays lifted/controlled exactly as before.
  const [localCastPosition, setLocalCastPosition] = useState<CastPosition>({});
  const [awaitError, setAwaitError] = useState<string | null>(null);
  // What the Strike rows have picked, for the Submit button to declare.
  const strikeDraftRef = useRef<StrikeDraft | null>(null);
  const setStrikeDraft = useCallback((draft: StrikeDraft) => {
    strikeDraftRef.current = draft;
  }, []);
  const [setOffError, setSetOffError] = useState<string | null>(null);
  const castPosition = castPositionProp ?? localCastPosition;
  const setCastPosition = onCastPositionChangeProp ?? setLocalCastPosition;

  // Did-mount guards for the two reset effects below (#2206 review finding).
  // Both effects' dependencies take on their "changed" value on first mount
  // too (standard React) — without a guard, mounting/remounting this panel
  // (e.g. switching from the Map tab back to Your Turn, which unmounts and
  // remounts inactive TabsContent) would fire `setCastPosition({})` and wipe
  // out a position the caller already lifted into `castPosition`/
  // `onCastPositionChange`. Skip the reset on the mount that establishes each
  // ref; only fire on genuine post-mount transitions.
  const roundResetMounted = useRef(false);
  const techniqueResetMounted = useRef(false);

  // Reset every round-scoped atom WHOLESALE when round advances (#2423) — a
  // single `setRoundState(initialRoundState())` makes "forgot to reset one
  // field" bugs structurally impossible.
  useEffect(() => {
    if (!roundResetMounted.current) {
      roundResetMounted.current = true;
      return;
    }
    setRoundState(initialRoundState());
    setCastPosition({});
  }, [roundNumber, setCastPosition]);

  // Reset cast-time position selection when the focused technique changes —
  // a position picked for a prior technique (e.g. a pair-shape technique's A/B)
  // must not silently leak into a differently-shaped technique's
  // `position_params` (#2206 review finding).
  useEffect(() => {
    if (!techniqueResetMounted.current) {
      techniqueResetMounted.current = true;
      return;
    }
    setCastPosition({});
    // Two techniques on one Gift share resonance ids, so a pick made for the last technique
    // must not ride the next one (#5231).
    setCastResonanceId(null);
  }, [focusedContext.techniqueId, setCastPosition, setCastResonanceId]);

  // ---------------------------------------------------------------------------
  // Slot composition
  // ---------------------------------------------------------------------------

  const focusedCategory = resolveFocusedCategory(focusedContext, availableActions);
  // A Strike is the round's one action: a passive declared after it would replace it.
  const visiblePassiveSlots = strikePicked ? [] : passiveSlotsToRender(focusedCategory);

  // ---------------------------------------------------------------------------
  // Clash actions from availableActions (COMBAT backend + clash_id set)
  // ---------------------------------------------------------------------------

  const clashActions = availableActions.filter(
    (a) => a.ref.backend === 'combat' && a.ref.clash_id != null
  );

  // ---------------------------------------------------------------------------
  // Movement actions from availableActions (registry backend, #532; flight and pass, #4663)
  // ---------------------------------------------------------------------------

  const moveActions = availableActions.filter(isMoveAction);

  // ---------------------------------------------------------------------------
  // Combos
  // ---------------------------------------------------------------------------

  const { data: availableCombos, isLoading: combosLoading } = useAvailableCombos(encounterId);
  const { mutate: upgradeCombo, isPending: upgradePending } = useUpgradeCombo(encounterId);
  // The picked Rally ally's resonances, read only once she is picked (#5124).
  const { data: rallyResonances = [] } = useRallyResonances(
    encounterId,
    rallyAllyId === '' ? null : Number(rallyAllyId)
  );

  // ---------------------------------------------------------------------------
  // Flee / Cover mutations
  // ---------------------------------------------------------------------------

  const { mutate: declareFlee, isPending: fleePending } = useFleeMutation(encounterId);
  const { mutate: declareCover, isPending: coverPending } = useCoverMutation(encounterId);
  const { mutate: declareGuard, isPending: guardPending } = useGuardMutation(
    encounterId,
    characterId
  );

  // ---------------------------------------------------------------------------
  // Flee / Cover — derived state
  // ---------------------------------------------------------------------------

  // Gates flee/cover on the declaring phase.
  const isDeclaringPhase = encounter?.status === 'declaring';

  // Derive the viewer's participant PK from the participants list — stable
  // regardless of whether current_round_actions is ordered or GM-visible (all
  // actions). characterSheetId matches character_sheet_id on the Participant row.
  const myParticipantId: number | null = (() => {
    const ps = encounter?.participants ?? [];
    const self = ps.find((p) => p.character_sheet_id === characterSheetId);
    return self?.id ?? null;
  })();

  // Own round action — find by participant PK, not positional [0].
  const ownRoundAction: RoundActionTyped | null = (() => {
    if (myParticipantId === null) return null;
    const actions = encounter?.current_round_actions ?? [];
    const match = actions.find(
      (a) =>
        typeof (a as RoundActionTyped).participant === 'number' &&
        (a as RoundActionTyped).participant === myParticipantId
    );
    return (match as RoundActionTyped) ?? null;
  })();

  // Server-derived ready lock (#2423): CombatRail's Radix tabs unmount inactive
  // TabsContent, so switching to the Map tab and back remounts this component
  // and resets local `submitted` to false — even though the server already has
  // this participant's round action marked ready. Deriving the lock from
  // ownRoundAction.is_ready (not just local state) survives that remount.
  const serverReady = ownRoundAction?.is_ready === true;

  const declaredStrike = useRestoreDeclaredStrike(
    ownRoundAction,
    setStrikePicked,
    setFocusedContext
  );

  const participants: Participant[] = encounter?.participants ?? [];

  // All other active participants count as allies until covenant sides land (mirrors backend
  // serializers.py note), except the two of a duel.
  const coverableAllies = ownSide(participants, encounter?.opponents ?? [], myParticipantId).filter(
    (p) => p.status === 'active' && p.id !== myParticipantId
  );

  // The resonances she holds, for Dig deep to name one (the panel above it reads the same query).
  const heldResonances = useKindledResonances(characterSheetId).data?.results ?? NO_RESONANCES;

  // The viewer's own participant row — shared by actorPositionId below and the
  // Mounted-condition gate for the Charge/Joust mini-panel (#3381).
  const myParticipantSelf = participantForId(participants, myParticipantId);

  // Actor's position — the viewer's own participant's current_position.
  const actorPositionId: number | null = myParticipantSelf?.current_position?.id ?? null;
  const compulsion = myParticipantSelf?.compulsion ?? null;

  // Mounted Maneuvers gate (#3381 Decision 4): visibility keyed off the cheap,
  // already-serialized `active_conditions` signal — no client-side
  // re-implementation of Mounted+Lance+reach validation, which the backend
  // already owns (ChargeAction/JoustAction's own prerequisite checks).
  const isMounted = ((myParticipantSelf?.active_conditions ?? []) as ConditionInstance[]).some(
    (c) => c.name === MOUNTED_CONDITION_NAME
  );
  const isDuelEncounter = encounter?.encounter_type === 'duel';
  const ownConditions = (myParticipantSelf?.active_conditions ?? []) as ConditionInstance[];

  // Active opponents — reused by the opponent-targeted Use Item picker and
  // Charge's opponent select (same source CombatantsList/focusedTargets read).
  const activeOpponents = targetsFor(encounter?.opponents ?? []).filter(
    (o) => o.status === 'active'
  );

  // The name on screen for a fighter whose id is about to be sent. The server quotes it back
  // when they have left the fight by the time the request arrives.
  function allyName(id: number): string | undefined {
    return participantForId(participants, id)?.character_name;
  }
  function opponentName(id: number): string | undefined {
    return encounter?.opponents?.find((o) => o.id === id)?.name;
  }

  // The selected focused technique's action descriptor — one lookup shared by the volatile
  // objects it can be aimed at (#4154), the reach constraint (#532), the position-targeting
  // shape (#2206), and the soulfray/fury descriptor (#1543) below.
  const focusedCastDescriptor = focusedActionFor(focusedContext, availableActions);

  // A heal aimed at an ally names one of the ally's wounds (#5436). The wound shown as picked
  // is the healer's pick, else the one the declaration already holds, else the one a bare
  // heal mends; the same one is sent on submit.
  const woundPatient = woundPatientFor(focusedContext, focusedCastDescriptor, participants);
  const declaredWoundId = declaredWoundFor(ownRoundAction, woundPatient);
  const woundChoice = useWoundChoice({
    patientParticipantId: woundPatient?.id ?? null,
    viewerCharacterId: characterId,
    round: encounter?.round_number ?? null,
    picked: focusedContext.woundId ?? null,
    declared: declaredWoundId,
  });

  // Focused-target options (#1001a): active opponents + allies. Opponents carry
  // their ObjectDB id for the applicable-pulls API; the dispatch uses the
  // CombatOpponent / CombatParticipant PK (`id`). Each option also carries
  // positionId for the reach pre-filter (#532).
  const focusedTargets: TargetOption[] = [
    ...activeOpponents.map((o) => ({
      id: o.id,
      kind: 'opponent' as const,
      name: o.name,
      objectId: o.objectdb_id,
      personaId: o.persona_id,
      positionId: o.current_position?.id ?? null,
      ...(sideOfOpponent(o, encounter?.opponents ?? []) === 'ally' && {
        allied: true,
      }),
    })),
    ...coverableAllies.map((p) => ({
      id: p.id,
      kind: 'ally' as const,
      name: p.character_name,
      positionId: p.current_position?.id ?? null,
    })),
    // #4154: the volatile objects the focused technique can be aimed at, each a "Set off" row.
    ...volatileTargetOptions(focusedCastDescriptor?.volatile_object_options, encounter),
  ];

  const focusedNoTargetKey = noTargetTechniqueKey(focusedContext, focusedCastDescriptor);

  // Reach constraint for the currently selected focused technique (#532).
  const focusedTechniqueReach: string | null = focusedCastDescriptor?.reach ?? null;

  // Cast-time position-targeting shape for the currently selected focused
  // technique (#2206). Positions/edges data is the same source
  // CombatTacticalMap uses — EncounterDetail.position_nodes.
  const focusedTechniquePositionShape: PositionTargetShape =
    focusedCastDescriptor?.position_target_shape ?? 'none';
  const focusedPositions: PositionNode[] = encounter?.position_nodes ?? [];

  // Report the current shape to the caller (#2206) — lets the tactical-map tab
  // know whether map-click position-picking should be active, and keeps
  // knowing even after this panel unmounts on tab switch (CombatRail's
  // state persists across its children's mount/unmount).
  useEffect(() => {
    onPositionShapeChange?.(focusedTechniquePositionShape);
  }, [focusedTechniquePositionShape, onPositionShapeChange]);

  // Blocks Ready/submit while a required position slot is empty (#2206,
  // mirrors the fury/soulfray required-declaration gating below).
  const positionRequirementMet = isPositionRequirementMet(
    focusedTechniquePositionShape,
    castPosition
  );

  // Soulfray + fury descriptor for the currently selected focused cast (#1543).
  const soulfrayWarning = focusedCastDescriptor?.soulfray_warning ?? null;
  // Whether the selected focused technique carries a protective ward (#3573) -
  // consent must ALWAYS be offered for a ward-bearing cast, not just when an
  // active Soulfray warning is already in effect. When a warning IS present,
  // the SoulfrayAcceptGate below is the only control; its acceptance already
  // covers the ward (see the soulfrayKwarg logic in buildFocusedJob).
  const isWardBearingCast = focusedCastDescriptor?.reactive_anima_cost != null;
  const furyTiers = focusedCastDescriptor?.available_fury_tiers ?? [];
  const furyResonances = focusedCastDescriptor?.eligible_fury_resonances ?? [];
  // The resonances this cast may be worked in (#5231). A pick that the selected technique does
  // not offer (she changed technique after picking) counts as no pick and is never sent.
  const castResonanceOptions = focusedCastDescriptor?.cast_resonance_options ?? [];
  const chosenCastResonanceId = castResonanceOptions.some(
    (option) => option.resonance_id === castResonanceId
  )
    ? castResonanceId
    : null;
  const furyOverCap = furySelectionOverCap(furyTiers, furyResonances, furyTierId, furyResonanceId);

  // A resonance that stops being kindled while she declares (or a step its strength no longer
  // reaches) drops back to holding steady, so the form is never left blocked with its buttons
  // hidden.
  useEffect(() => {
    if (furyResonanceId === null) return;
    const chosen = focusedCastDescriptor?.eligible_fury_resonances?.find(
      (resonance) => resonance.id === furyResonanceId
    );
    if (chosen === undefined) {
      setFuryResonanceId(null);
      setFuryTierId(null);
      return;
    }
    const heldDepth =
      focusedCastDescriptor?.available_fury_tiers?.find((tier) => tier.id === furyTierId)?.depth ??
      0;
    if (furyTierId !== null && heldDepth > chosen.provocation_cap) setFuryTierId(null);
  }, [focusedCastDescriptor, furyResonanceId, furyTierId, setFuryResonanceId, setFuryTierId]);

  // Current declared maneuver (from own round action).
  const declaredManeuver = ownRoundAction?.maneuver ?? null;

  // Another declared maneuver is the round's action now, so Submit must not put a
  // Strike back over it.
  useEffect(() => {
    if (declaredManeuver !== null && declaredManeuver !== 'strike') setStrikePicked(false);
  }, [declaredManeuver, setStrikePicked]);
  const chosenCompulsionKey = chosenActionKey(compulsion, declaredManeuver, focusedNoTargetKey);

  // A declared Rally sits beside the round's action as its own ally target (#3771).
  const declaredRallyAlly = participantForId(participants, ownRoundAction?.rally_target ?? null);

  // Resolve covered ally's name from participants list.
  const coveredAllyName = maneuverAllyName('cover', declaredManeuver, ownRoundAction, participants);

  // Resolve guarded ally's name from participants list (#2207). null
  // focused_ally_target on an interpose maneuver means "guard whoever is hit."
  const guardedAllyName = maneuverAllyName(
    'interpose',
    declaredManeuver,
    ownRoundAction,
    participants
  );

  const tauntedName = tauntTargetName(
    declaredManeuver,
    ownRoundAction,
    participants,
    encounter?.opponents ?? []
  );

  // Techniques offered as a Guard's optional protective technique (#2207): any
  // available combat-cast technique whose protective_flavor classifier resolved.
  // 'redirect' techniques resolve since #2210 — the destination picker below
  // surfaces when one is selected.
  const protectiveTechniques = availableActions.filter(
    (a) => a.ref.backend === 'combat' && a.protective_flavor != null && a.ref.technique_id != null
  );

  // The currently-selected guard technique's protective flavor (#2210) — gates
  // the redirect destination picker.
  const selectedGuardTechnique = protectiveTechniques.find(
    (a) => String(a.ref.technique_id) === guardTechniqueId
  );
  const isRedirectGuardTechnique = selectedGuardTechnique?.protective_flavor === 'redirect';

  // Current anima, shown next to the Guard Soulfray toggle's fee readout
  // (#3573) and the ward-cast toggle below, so the guardian/caster can see
  // what they're spending before consenting.
  const { data: characterAnima } = useCharacterAnima(characterId);
  const animaCurrent = characterAnima?.current ?? null;

  // Usable held items for the Use Item control (#3381) — filters the same
  // inventory query the wardrobe/inventory panel uses, no new endpoint.
  const { data: inventoryItems = [] } = useInventory(characterId > 0 ? characterId : undefined);
  const usableItems = inventoryItems.filter((item) => item.is_usable);

  // Physical-category combat techniques, offered by Charge/Joust's technique
  // picker (#3381) — a minimal `<select>`, not the full ActionDeclarationCard
  // (Decision 4: no client-side reach/prerequisite duplication).
  // Melee techniques a waiting strike can hold (#4608), and the one held this round.
  const meleeTechniques = waitingStrikeTechniques(availableActions);
  // Weapon techniques, cast into a Strike from its "Enchant with" row (#5026).
  const strikeEnchantments = availableActions.filter(
    (a) => a.ref.backend === 'combat' && a.ref.technique_id != null && a.enchants_strike
  );
  const heldTechniqueId =
    declaredManeuver === 'await_opening' ? (ownRoundAction?.focused_action ?? null) : null;
  const heldTechniqueName =
    heldTechniqueId === null
      ? null
      : (meleeTechniques.find((a) => a.ref.technique_id === heldTechniqueId)?.display_name ??
        'strike');

  // The techniques a cast pull rides: the focused cast and any chosen clash contribution, so
  // the dialog offers the threads woven on them (#5066).
  const castPullTechniqueIds = [focusedContext.techniqueId, selectedClashRef?.technique_id].filter(
    (id): id is number => typeof id === 'number'
  );
  // Every technique she can use this round: a round pull may draw on any of them (#5066).
  const knownTechniqueIds = [
    ...new Set(
      availableActions
        .map((a) => a.ref.technique_id)
        .filter((id): id is number => id !== null && id !== undefined)
    ),
  ];
  const physicalTechniques = availableActions.filter(
    (a) =>
      a.ref.backend === 'combat' && a.ref.technique_id != null && a.action_category === 'physical'
  );

  // ---------------------------------------------------------------------------
  // Dispatch
  // ---------------------------------------------------------------------------

  const { mutateAsync: dispatchAction, isPending: dispatchPending } =
    useDispatchPlayerAction(characterId);
  const refreshEncounter = () => {
    queryClient.invalidateQueries({ queryKey: combatKeys.encounter(encounterId) }).catch(() => {});
  };

  // #3381 — shared registry-dispatch mutation for the new maneuvers below
  // (rally/succor/use-item/revert/charge/joust). One mutation instance is
  // fine to share across all of them: none of these controls can be
  // in-flight simultaneously (a single participant declares one round action).
  const { mutateAsync: dispatchManeuver, isPending: maneuverDispatchPending } = useRegistryDispatch(
    encounterId,
    characterId
  );
  // Submit sends a Strike through the maneuver mutation and everything else through the other.
  const submitPending = dispatchPending || maneuverDispatchPending;

  // ---------------------------------------------------------------------------
  // Pull burn (#4736): the preview of the chosen pull against the focused technique
  // gives the burn ceiling and labels the Strain area shows.
  // ---------------------------------------------------------------------------

  const { data: characterResonances } = useCharacterResonances(characterSheetId);
  const burnHeld = useMemo(
    () => burnableResonances(characterResonances ?? []),
    [characterResonances]
  );
  const focusedTarget = focusedTargets.find(
    (t) => t.kind === focusedContext.targetKind && t.id === focusedContext.targetId
  );
  const burnPreviewRequest = useMemo<PullPreviewRequest | null>(() => {
    if (selectedPull === null || focusedContext.techniqueId === undefined) return null;
    return {
      character_sheet_id: characterSheetId,
      tier: selectedPull.tier,
      thread_ids: selectedPull.thread_ids,
      ...(Object.keys(selectedPull.payers).length > 0 ? { payers: selectedPull.payers } : {}),
      technique_id: focusedContext.techniqueId,
      burn_parts: burnPartRequests(burnHeld, pullBurn),
      ...previewTarget(focusedTarget),
    };
  }, [
    characterSheetId,
    selectedPull,
    focusedContext.techniqueId,
    burnHeld,
    pullBurn,
    focusedTarget,
  ]);
  const { data: burnPreviewData } = usePullBurnPreview(burnPreviewRequest);
  const { burnPreview, safeAmount, castPower } = readBurnPreview();

  function readBurnPreview() {
    const preview = burnPreviewRequest === null ? undefined : burnPreviewData;
    return {
      burnPreview: preview?.burn ?? null,
      safeAmount: preview?.safe ?? null,
      castPower: preview?.power ?? null,
    };
  }
  const burnToSend = effectiveBurn(burnPreview, pullBurn);
  const setPullBurnPoint = useCallback(
    (resonanceId: number, points: number) =>
      setPullBurn((prev) => ({ ...prev, [resonanceId]: points })),
    [setPullBurn]
  );

  // ---------------------------------------------------------------------------
  // Submit handler
  // ---------------------------------------------------------------------------

  function buildSelectedStrikeJob() {
    // A declared Strike at a thing has no opponent to name, so it stands as it is.
    const thingStrikeStands =
      declaredStrike !== null &&
      declaredStrike.focused_opponent_target == null &&
      focusedOpponentId(focusedContext) === null;
    const maySubmitStrike =
      strikePicked &&
      !thingStrikeStands &&
      focusedContext.techniqueId === undefined &&
      (myParticipantSelf?.strike_weapons?.length ?? 0) > 0;
    return maySubmitStrike
      ? buildStrikeJob(strikeDraftRef.current, focusedContext, opponentName, dispatchManeuver)
      : null;
  }

  async function handleSubmit() {
    if (submitted || serverReady || submitPending) return;

    setSubmitError(null);

    const blockReason = submitBlockReason({
      soulfrayWarning,
      soulfrayAccepted,
      furyOverCap,
      positionRequirementMet,
    });
    if (blockReason !== null) {
      setSubmitError(blockReason);
      return;
    }

    // The round effort comes from the focused slot and applies to every
    // declaration (focused + passives). The COMBAT dispatch requires
    // effort_level in kwargs on every ref or it rejects (UNKNOWN_ACTION_REF).
    const effortLevel = EFFORT_TO_BACKEND[focusedContext.effort];

    // Submission order per plan: focused first, then passives, then clashes
    // (focused first guarantees the server sees focused before passives).
    // The pull (and its burn) rides exactly ONE job (#4736): the clash when a clash
    // is selected, the focused cast otherwise. A pull is one per round, so sending it
    // on both made the second commit refuse. Once that job has succeeded this round,
    // a retried submit leaves the pull off.
    const pull = pullToSend(selectedPull, pullCommitted, burnToSend);
    const pullRidesClash = selectedClashRef !== null && selectedClashRef.clash_id != null;
    // An object picked for one technique is dropped when another technique cannot set it off.
    const castContext: ActionContext = {
      ...castContextWithOfferedObject(focusedContext, focusedTargets),
      woundId: woundToSend(woundPatient, woundChoice.selectedId),
    };
    const focusedJob = buildFocusedJob(
      castContext,
      effortLevel,
      dispatchAction,
      pullRidesClash ? null : pull,
      soulfrayAccepted,
      soulfrayWarning,
      furyTierId,
      furyResonanceId,
      chosenCastResonanceId,
      castPosition,
      focusedTechniquePositionShape,
      isWardBearingCast
    );
    const strikeJob = buildSelectedStrikeJob();
    if (typeof strikeJob === 'string') {
      setSubmitError(strikeJob);
      return;
    }
    const passiveJobs = buildPassiveJobs(
      visiblePassiveSlots,
      passiveContexts,
      effortLevel,
      dispatchAction
    );
    const clashJob = buildClashJob(
      selectedClashRef,
      focusedContext,
      dispatchAction,
      pullRidesClash ? pull : null
    );
    let pullJob: DispatchJob | null = null;
    if (pull !== null) pullJob = pullRidesClash ? clashJob : focusedJob;

    const dispatchJobs = [focusedJob, strikeJob, ...passiveJobs, clashJob].filter(
      (job): job is DispatchJob => job !== null
    );

    try {
      const jobError = await runSubmitJobs(
        dispatchJobs,
        pullJob,
        () => setPullCommitted(true),
        encounter?.pace_mode,
        dispatchAction
      );
      if (jobError !== null) {
        setSubmitError(jobError);
        return;
      }
      setSubmitted(true);
      // Refresh the encounter (carries the server's is_ready) and the "Last
      // Outcome" panel now that every declared job succeeded (#2423).
      queryClient
        .invalidateQueries({ queryKey: combatKeys.encounter(encounterId) })
        .catch(() => {});
      invalidateConsequenceOutcomes(queryClient);
      refreshPlaceState(queryClient);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Submit failed. Try again.';
      setSubmitError(message);
    }
  }

  // ---------------------------------------------------------------------------
  // Flee / Cover handlers
  // ---------------------------------------------------------------------------

  function handleFlee() {
    setManeuverError(null);
    declareFlee(undefined, {
      onError: (err) => {
        setManeuverError(err instanceof Error ? err.message : 'Failed to declare flee');
      },
    });
  }

  function handleCover() {
    const allyId = parseInt(coverAllyId, 10);
    if (!allyId) {
      setManeuverError('Select an ally to cover');
      return;
    }
    setManeuverError(null);
    declareCover(
      { allyParticipantId: allyId, allyName: allyName(allyId) },
      {
        onError: (err) => {
          setManeuverError(err instanceof Error ? err.message : 'Failed to declare cover');
        },
      }
    );
  }

  // Pending-attacks strip prefills (#3572) - Guard the wind-up's target, or
  // steer the focused declaration at the opponent still winding it up.
  const guardControlRef = useRef<HTMLDivElement | null>(null);
  function handlePrefillGuard(targetParticipantId: number) {
    setGuardAllyId(String(targetParticipantId));
    guardControlRef.current?.scrollIntoView({ block: 'nearest' });
  }
  function handlePrefillStrike(opponentId: number) {
    setSubmitError(null);
    setFocusedContext((prev) => ({ ...prev, targetKind: 'opponent', targetId: opponentId }));
  }

  function handleGuard() {
    setManeuverError(null);
    const allyParticipantId =
      guardAllyId === GUARD_ANYONE_VALUE ? null : parseInt(guardAllyId, 10) || null;
    const techniqueId =
      guardTechniqueId === GUARD_NO_TECHNIQUE_VALUE ? null : parseInt(guardTechniqueId, 10) || null;
    // Redirect destination (#2210) — "away" (the sentinel default) sends
    // neither kwarg, matching the backend's own null-means-away default.
    let redirectOpponentTargetId: number | null = null;
    let redirectObjectTargetId: number | null = null;
    if (guardDestination.startsWith(GUARD_DESTINATION_OPPONENT_PREFIX)) {
      redirectOpponentTargetId =
        parseInt(guardDestination.slice(GUARD_DESTINATION_OPPONENT_PREFIX.length), 10) || null;
    } else if (guardDestination.startsWith(GUARD_DESTINATION_OBJECT_PREFIX)) {
      redirectObjectTargetId =
        parseInt(guardDestination.slice(GUARD_DESTINATION_OBJECT_PREFIX.length), 10) || null;
    }
    declareGuard(
      {
        allyParticipantId,
        allyName: allyParticipantId != null ? allyName(allyParticipantId) : undefined,
        techniqueId,
        redirectOpponentTargetId,
        redirectObjectTargetId,
        confirmSoulfrayRisk: techniqueId != null && guardSoulfrayAccepted,
      },
      {
        onSuccess: (result) => {
          // The generic dispatch endpoint always resolves 200 — a business-rule
          // rejection (e.g. "not in active round") surfaces as success:false,
          // not a thrown error, so it must be checked explicitly here.
          if (result?.success === false) {
            setManeuverError(result.message ?? 'Failed to declare guard');
          }
        },
        onError: (err) => {
          setManeuverError(err instanceof Error ? err.message : 'Failed to declare guard');
        },
      }
    );
  }

  // ---------------------------------------------------------------------------
  // #3381 handlers — rally/succor/use-item/revert-combo/charge/joust. All ride
  // the shared dispatchManeuver mutation (useRegistryDispatch) declared above.
  // ---------------------------------------------------------------------------

  async function handleRally() {
    const allyId = parseInt(rallyAllyId, 10);
    if (!allyId) {
      setRallyError('Select an ally to rally.');
      return;
    }
    setRallyError(null);
    try {
      const result = await dispatchManeuver({
        registryKey: 'rally',
        kwargs: {
          ally_participant_id: allyId,
          ...shownLabel('ally_participant_id', allyName(allyId)),
          ...(rallyResonanceId !== '' ? { resonance_id: parseInt(rallyResonanceId, 10) } : {}),
        },
      });
      if (isDispatchFailure(result)) {
        setRallyError(result.message ?? 'Failed to declare rally.');
      } else {
        // A Rally takes the place of a Strike, so Submit must not put the Strike back.
        setStrikePicked(false);
      }
      refreshPlaceState(queryClient);
    } catch (err) {
      setRallyError(err instanceof Error ? err.message : 'Failed to declare rally.');
    }
  }

  async function handleSuccor() {
    const allyId = parseInt(succorAllyId, 10);
    if (!allyId) {
      setManeuverError('Select an ally to shelter.');
      return;
    }
    setManeuverError(null);
    try {
      const result = await dispatchManeuver({
        registryKey: 'combat_succor',
        kwargs: {
          ally_participant_id: allyId,
          ...shownLabel('ally_participant_id', allyName(allyId)),
        },
      });
      if (isDispatchFailure(result)) {
        setManeuverError(result.message ?? 'Failed to declare succor.');
      }
    } catch (err) {
      setManeuverError(err instanceof Error ? err.message : 'Failed to declare succor.');
    }
  }

  async function handleUseItem() {
    const itemInstanceId = parseInt(useItemInstanceId, 10);
    if (!itemInstanceId) {
      setUseItemError('Select an item to use.');
      return;
    }
    setUseItemError(null);
    // At most one of ally_participant_id / opponent_id (mirrors UseItemSerializer's
    // mutual-exclusivity, #2120) — "self" (the default) sends neither.
    const kwargs: Record<string, number> = { item_instance_id: itemInstanceId };
    if (useItemTargetValue.startsWith(USE_ITEM_TARGET_ALLY_PREFIX)) {
      const allyId = parseInt(useItemTargetValue.slice(USE_ITEM_TARGET_ALLY_PREFIX.length), 10);
      if (allyId) kwargs.ally_participant_id = allyId;
    } else if (useItemTargetValue.startsWith(USE_ITEM_TARGET_OPPONENT_PREFIX)) {
      const opponentId = parseInt(
        useItemTargetValue.slice(USE_ITEM_TARGET_OPPONENT_PREFIX.length),
        10
      );
      if (opponentId) kwargs.opponent_id = opponentId;
    }
    try {
      const result = await dispatchManeuver({ registryKey: 'combat_use', kwargs });
      if (isDispatchFailure(result)) {
        setUseItemError(result.message ?? 'Failed to use item.');
      }
    } catch (err) {
      setUseItemError(err instanceof Error ? err.message : 'Failed to use item.');
    }
  }

  async function handleRevertCombo() {
    setManeuverError(null);
    try {
      const result = await dispatchManeuver({ registryKey: 'combat_revert' });
      if (isDispatchFailure(result)) {
        setManeuverError(result.message ?? 'Failed to revert combo.');
      }
    } catch (err) {
      setManeuverError(err instanceof Error ? err.message : 'Failed to revert combo.');
    }
  }

  async function handleCharge() {
    const opponentId = parseInt(chargeOpponentId, 10);
    const techniqueId = parseInt(chargeTechniqueId, 10);
    if (!opponentId || !techniqueId) {
      setChargeError('Select an opponent and a technique to charge with.');
      return;
    }
    setChargeError(null);
    try {
      const result = await dispatchManeuver({
        registryKey: 'combat_charge',
        kwargs: {
          opponent_id: opponentId,
          technique_id: techniqueId,
          ...shownLabel('opponent_id', opponentName(opponentId)),
        },
      });
      if (isDispatchFailure(result)) {
        setChargeError(result.message ?? 'Failed to charge.');
      } else {
        setStrikePicked(false);
      }
      refreshPlaceState(queryClient);
    } catch (err) {
      setChargeError(err instanceof Error ? err.message : 'Failed to charge.');
    }
  }

  async function handleSetOff(action: PlayerAction, objectName: string) {
    setSetOffError(null);
    try {
      // The action's own ref goes back unchanged; the server knows what it is.
      const result = await dispatchAction({ ref: action.ref, kwargs: {} });
      if (isDispatchFailure(result)) {
        setSetOffError(result.message ?? setOffFailureLine(objectName));
        return;
      }
      setStrikePicked(false);
      queryClient
        .invalidateQueries({ queryKey: availableActionsKeys.forCharacter(characterId) })
        .catch(() => {});
      queryClient
        .invalidateQueries({ queryKey: combatKeys.encounter(encounterId) })
        .catch(() => {});
    } catch (err) {
      setSetOffError(err instanceof Error ? err.message : setOffFailureLine(objectName));
    }
  }

  async function handleAwaitOpening(techniqueId: number, confirmSoulfrayRisk: boolean) {
    setAwaitError(null);
    try {
      const result = await dispatchManeuver({
        registryKey: 'combat_await_opening',
        kwargs: { technique_id: techniqueId, confirm_soulfray_risk: confirmSoulfrayRisk },
      });
      if (isDispatchFailure(result)) {
        setAwaitError(result.message ?? 'Failed to wait for an opening.');
      } else {
        setStrikePicked(false);
      }
    } catch (err) {
      setAwaitError(err instanceof Error ? err.message : 'Failed to wait for an opening.');
    }
  }

  async function handleJoust() {
    const techniqueId = parseInt(joustTechniqueId, 10);
    if (!techniqueId) {
      setJoustError('Select a technique to joust with.');
      return;
    }
    setJoustError(null);
    try {
      const result = await dispatchManeuver({
        registryKey: 'combat_joust',
        kwargs: { technique_id: techniqueId },
      });
      if (isDispatchFailure(result)) {
        setJoustError(result.message ?? 'Failed to joust.');
      } else {
        setStrikePicked(false);
      }
      refreshPlaceState(queryClient);
    } catch (err) {
      setJoustError(err instanceof Error ? err.message : 'Failed to joust.');
    }
  }

  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------

  const isLocked = turnIsLocked(readOnly, submitted, serverReady);

  // #4154: the highlighted "Set off" rows in the Your action list, one per action that sets off
  // a volatile object. Choosing one declares it as the round's action.
  const setOffRowPicks = buildSetOffRowPicks({
    rows: setOffRows,
    encounter,
    blocked: isLocked || !isDeclaringPhase || dispatchPending,
    onSetOff: (action, objectName) => {
      handleSetOff(action, objectName).catch(() => {});
    },
  });
  const declaredSetOffName = declaredSetOffNameFor(encounter, ownRoundAction);

  const renderDispatch = () => {
    if (submitPending) {
      return 'Submitting…';
    }
    if (submitted || serverReady) {
      return 'Waiting for round to advance';
    }
    if (encounter?.pace_mode === 'ready') {
      return 'Submit and mark ready';
    }
    return 'Submit declarations';
  };

  return (
    <div className="space-y-4" data-testid="your-turn-section">
      <PendingAttacks
        attacks={encounter?.pending_attacks ?? []}
        viewerParticipantId={myParticipantId}
        onGuard={readOnly ? undefined : handlePrefillGuard}
        onStrike={readOnly ? undefined : handlePrefillStrike}
      />

      {/* The card names the check; its one Break Free button is the condition's own row
          below (#5347), so a compelled fighter sees one button per condition. */}
      {compulsion && <CompulsionBanner compulsion={compulsion} />}
      {compulsion?.wants === ATTACK_OPPONENT_WANT && <CompulsionDeclareNote />}

      {/* #3771 Each condition by name, with Break Free where it allows one; it costs no turn. */}
      {ownConditions.length > 0 && (
        <div className="space-y-1.5">
          {ownConditions.map((condition) => (
            <ConditionRow
              key={condition.id}
              characterId={characterId}
              condition={condition}
              disabled={readOnly}
              onAttempted={refreshEncounter}
            />
          ))}
        </div>
      )}

      {/* Submitted / ready badge */}
      <ReadyBadge submitted={submitted} serverReady={serverReady} />

      {/* Focused slot */}
      <div>
        <p className="section-label mb-1.5">Focused Action</p>
        <CompulsionMark compulsion={compulsion} actionKey={focusedNoTargetKey}>
          <ActionDeclarationCard
            characterId={characterId}
            characterSheetId={characterSheetId}
            actionContext={focusedContext}
            onContextChange={(next) => {
              setSubmitError(null);
              // A burn is sized against the technique's ceiling; a new technique starts over.
              if (next.techniqueId !== focusedContext.techniqueId) setPullBurn({});
              // Picking a technique un-picks Strike: one focused action a round.
              if (next.techniqueId !== undefined) setStrikePicked(false);
              setFocusedContext(next);
            }}
            leadingPick={buildStrikePick({
              weapons: myParticipantSelf?.strike_weapons ?? [],
              enchantments: strikeEnchantments,
              targetSummary: strikeTargetSummary(
                focusedContext,
                activeOpponents,
                encounter?.position_adjacency ?? [],
                actorPositionId
              ),
              picked: strikePicked,
              declaredStrike,
              focusedContext,
              activeOpponents,
              disabled: isLocked || !isDeclaringPhase || maneuverDispatchPending,
              onPick: () => {
                setSubmitError(null);
                setStrikePicked(true);
                setFocusedContext({ ...focusedContext, techniqueId: undefined });
              },
              onDraftChange: setStrikeDraft,
            })}
            rowPicks={setOffRowPicks}
            targetExtra={
              woundPatient !== null && (
                <WoundPicker
                  wounds={woundChoice.wounds}
                  selectedId={woundChoice.selectedId}
                  onSelect={(woundId) => setFocusedContext({ ...focusedContext, woundId })}
                  disabled={isLocked}
                />
              )
            }
            readOnly={isLocked}
            targets={focusedTargets}
            reach={focusedTechniqueReach}
            actorPositionId={actorPositionId}
            positionAdjacency={encounter?.position_adjacency ?? []}
            positionTargetShape={focusedTechniquePositionShape}
            positions={focusedPositions}
            castPosition={castPosition}
            onCastPositionChange={setCastPosition}
            castResonanceId={chosenCastResonanceId}
            threadPull={{ selection: selectedPull, onChange: updateSelectedPull }}
            strainBurn={
              selectedPull !== null
                ? {
                    preview: burnPreview,
                    safe: safeAmount,
                    power: castPower,
                    held: burnHeld,
                    points: pullBurn,
                    onChange: setPullBurnPoint,
                    tier: selectedPull.tier,
                  }
                : undefined
            }
          />
        </CompulsionMark>
        {/* The amber box sits under the chosen action (#4802); a declared maneuver's
            sits under its badge instead. */}
        {compulsion && chosenCompulsionKey === focusedNoTargetKey && (
          <CompulsionChosenLine compulsion={compulsion} actionKey={focusedNoTargetKey} />
        )}
        {declaredSetOffName !== null && (
          <p className="mt-1.5 text-xs text-emerald-300" data-testid="declared-set-off">
            {setOffLabel(declaredSetOffName)}
          </p>
        )}
        {setOffError !== null && (
          <p className="mt-1.5 text-xs text-destructive" role="alert" data-testid="set-off-error">
            {setOffError}
          </p>
        )}
        {soulfrayWarning !== null && (
          <SoulfrayAcceptGate
            warning={soulfrayWarning}
            techniqueName={focusedCastDescriptor?.display_name ?? 'Cast'}
            animaCost={
              focusedCastDescriptor?.cast_preview
                ? focusedCastDescriptor.cast_preview.effective_anima_cost
                : null
            }
            accepted={soulfrayAccepted}
            onAcceptChange={setSoulfrayAccepted}
            disabled={isLocked}
          />
        )}
        {soulfrayWarning === null && isWardBearingCast && (
          <label
            className="mt-1.5 flex items-center gap-2 rounded-md border border-amber-500/60 bg-amber-950/40 px-2 py-1.5 text-xs"
            data-testid="cast-ward-soulfray-gate"
          >
            <input
              type="checkbox"
              data-testid="cast-ward-soulfray-toggle"
              checked={soulfrayAccepted}
              onChange={(e) => setSoulfrayAccepted(e.target.checked)}
              disabled={isLocked}
            />
            <span>
              Hold this ward into Soulfray (fee {focusedCastDescriptor?.reactive_anima_cost} anima
              per fire)
            </span>
          </label>
        )}
        <CastResonancePicker
          options={castResonanceOptions}
          selectedId={chosenCastResonanceId}
          onSelect={(resonanceId) =>
            // Her usual resonance sends nothing: it may be a worn self's resonance that is
            // not on the Gift's thread, which the server refuses when sent back.
            setCastResonanceId(
              castResonanceOptions.find((option) => option.resonance_id === resonanceId)?.is_default
                ? null
                : resonanceId
            )
          }
          disabled={isLocked}
        />
        {furyTiers.length > 0 && furyResonances.length > 0 && (
          <FuryDeclaration
            tiers={furyTiers}
            resonances={furyResonances}
            tierId={furyTierId}
            resonanceId={furyResonanceId}
            onTierChange={setFuryTierId}
            onResonanceChange={setFuryResonanceId}
            disabled={isLocked}
          />
        )}
      </div>

      {/* #3771 The Rally takes only the social action, so it sits beside the main action. */}
      {encounter != null && (
        <RallyDeclaration
          allies={coverableAllies}
          allyId={rallyAllyId}
          resonances={rallyResonances}
          resonanceId={rallyResonanceId}
          declaredAlly={declaredRallyAlly ?? null}
          error={rallyError}
          disabled={isLocked || !isDeclaringPhase || maneuverDispatchPending}
          inactive={isLocked || !isDeclaringPhase}
          pending={maneuverDispatchPending}
          compulsion={compulsion}
          onAllyChange={(value) => {
            setRallyAllyId(value);
            setRallyResonanceId('');
          }}
          onResonanceChange={setRallyResonanceId}
          onDeclare={() => {
            handleRally().catch(() => {});
          }}
        />
      )}

      {/* Clash contribution subsection — shown when clash actions are available */}
      {clashActions.length > 0 && (
        <div className="space-y-2" data-testid="clash-contributions-section">
          <p className="section-label">Clash Contributions</p>
          {clashActions.map((action) => {
            const clashId = action.ref.clash_id;
            if (clashId == null) return null;
            return (
              <ClashContributionRow
                key={clashId}
                action={action}
                onSelectClash={(ref) => {
                  setSelectedClashRef(selectedClashRef?.clash_id === ref.clash_id ? null : ref);
                }}
                isSelected={selectedClashRef?.clash_id === clashId}
              />
            );
          })}
        </div>
      )}

      {/* Move-to-position actions (#532) — shown when adjacent open positions exist */}
      <MovementActions
        actions={moveActions}
        isLocked={isLocked}
        dispatchAction={dispatchAction}
        onDispatched={() => {
          queryClient
            .invalidateQueries({ queryKey: combatKeys.encounter(encounterId) })
            .catch(() => {});
          queryClient
            .invalidateQueries({ queryKey: availableActionsKeys.forCharacter(characterId) })
            .catch(() => {});
        }}
      />

      {/* A wound-up attack covering her place, and her dodge plan (#4676) */}
      <AreaAttackWarning
        attacks={encounter?.pending_attacks ?? []}
        currentPositionId={actorPositionId}
        plan={myParticipantSelf?.dodge_plan ?? null}
        isLocked={isLocked}
        dispatchAction={dispatchAction}
        onDispatched={refreshEncounter}
      />
      {myParticipantSelf?.dodge_plan && (
        <DodgePlanPanel
          plan={myParticipantSelf.dodge_plan}
          currentPositionId={actorPositionId}
          isLocked={isLocked}
          lethal={encounter?.is_lethal ?? false}
          dispatchAction={dispatchAction}
          onDispatched={refreshEncounter}
        />
      )}

      {/* A thread pull on its own for the round, no action slot (#5066) */}
      {isDeclaringPhase && myParticipantId !== null && (
        <RoundThreadPull
          characterSheetId={characterSheetId}
          encounterId={encounterId}
          participantId={myParticipantId}
          techniqueIds={knownTechniqueIds}
          roundNumber={encounter?.round_number ?? null}
          isLocked={isLocked}
          dispatchAction={dispatchAction}
          onDispatched={refreshEncounter}
        />
      )}

      {/* #5124 Your resonances, beside Dig deep: what is kindled and why. */}
      {characterSheetId > 0 && (
        <KindledResonancesPanel
          characterSheetId={characterSheetId}
          refreshKey={encounter?.round_number ?? null}
        />
      )}

      {myParticipantSelf?.dig_deep && (
        <DigDeep
          offer={myParticipantSelf.dig_deep}
          resonances={heldResonances}
          isLocked={readOnly || !isDeclaringPhase}
          dispatchAction={dispatchAction}
          onDispatched={refreshEncounter}
        />
      )}

      {myParticipantSelf?.conjure && (
        <ConjureInFight
          offer={myParticipantSelf.conjure}
          isLocked={readOnly || !isDeclaringPhase}
          dispatchAction={dispatchAction}
          onDispatched={refreshEncounter}
        />
      )}

      {/* Passive slots — only non-focused-category slots */}
      {visiblePassiveSlots.length > 0 && (
        <div className="space-y-3">
          <p className="section-label">Passive Actions</p>
          {visiblePassiveSlots.map((slot) => (
            <ActionDeclarationCard
              key={slot}
              characterId={characterId}
              characterSheetId={characterSheetId}
              actionContext={passiveContexts[slot] ?? initialContext(slot)}
              onContextChange={(next) => {
                setSubmitError(null);
                setPassiveContexts((prev) => ({ ...prev, [slot]: next }));
              }}
              readOnly={isLocked}
            />
          ))}
        </div>
      )}

      {/* Combos taking shape this round — complete fills carry the upgrade
          button, partial fills of a known combo say what they still need (#3553). */}
      {availableCombos !== undefined && availableCombos.length > 0 && (
        <div className="space-y-2" data-testid="combo-upgrade-section">
          <p className="section-label">Combo Upgrades</p>
          {availableCombos.map((combo) => (
            <ComboRow
              key={combo.combo_id}
              combo={combo}
              participants={participants}
              myParticipantId={myParticipantId}
              onUpgrade={(id) => upgradeCombo(id)}
              isLoading={combosLoading || upgradePending}
            />
          ))}
        </div>
      )}

      {/* Revert Combo — symmetric with the upgrade row above; visible only while
          this round's action has an active combo upgrade (#3381). */}
      {ownRoundAction?.combo_upgrade != null && (
        <button
          type="button"
          disabled={isLocked || maneuverDispatchPending}
          onClick={() => {
            handleRevertCombo().catch(() => {});
          }}
          data-testid="revert-combo-btn"
          className={cn(
            'w-full rounded-md border px-3 py-1.5 text-left text-xs font-medium transition-colors',
            'disabled:cursor-not-allowed disabled:opacity-50',
            isLocked
              ? 'border-border bg-muted text-muted-foreground'
              : 'border-amber-500/40 bg-amber-500/5 text-amber-300 hover:bg-amber-500/10'
          )}
        >
          {maneuverDispatchPending ? 'Reverting combo…' : 'Revert combo upgrade'}
        </button>
      )}

      <UseItemSection
        usableItems={usableItems}
        coverableAllies={coverableAllies}
        activeOpponents={activeOpponents}
        instanceId={useItemInstanceId}
        targetValue={useItemTargetValue}
        error={useItemError}
        disabled={isLocked || !isDeclaringPhase || maneuverDispatchPending}
        inactive={isLocked || !isDeclaringPhase}
        pending={maneuverDispatchPending}
        onInstanceChange={setUseItemInstanceId}
        onTargetChange={setUseItemTargetValue}
        onConfirm={() => {
          handleUseItem().catch(() => {});
        }}
        compulsion={compulsion}
      />

      {isMounted && (
        <MountedManeuvers
          activeOpponents={activeOpponents}
          physicalTechniques={physicalTechniques}
          chargeOpponentId={chargeOpponentId}
          chargeTechniqueId={chargeTechniqueId}
          chargeError={chargeError}
          joustTechniqueId={joustTechniqueId}
          joustError={joustError}
          isDuelEncounter={isDuelEncounter}
          disabled={isLocked || !isDeclaringPhase || maneuverDispatchPending}
          inactive={isLocked || !isDeclaringPhase}
          pending={maneuverDispatchPending}
          onChargeOpponentChange={setChargeOpponentId}
          onChargeTechniqueChange={setChargeTechniqueId}
          onJoustTechniqueChange={setJoustTechniqueId}
          onCharge={() => {
            handleCharge().catch(() => {});
          }}
          onJoust={() => {
            handleJoust().catch(() => {});
          }}
        />
      )}

      <WaitingStrikeControl
        techniques={meleeTechniques}
        declaredTechniqueName={heldTechniqueName}
        error={awaitError}
        disabled={isLocked || !isDeclaringPhase || maneuverDispatchPending}
        inactive={isLocked || !isDeclaringPhase}
        pending={maneuverDispatchPending}
        onDeclare={(techniqueId, confirm) => {
          handleAwaitOpening(techniqueId, confirm).catch(() => {});
        }}
      />

      {/* A cast pull rides the focused technique's declaration (or its clash), so with no
          technique chosen Submit would drop it (#3771). */}
      {focusedContext.techniqueId !== undefined && (
        <ThreadPullSection
          characterSheetId={characterSheetId}
          combat={
            myParticipantId !== null
              ? {
                  encounterId,
                  participantId: myParticipantId,
                  involvedTraitIds: [],
                  involvedTechniqueIds: castPullTechniqueIds,
                }
              : undefined
          }
          pullDialogOpen={pullDialogOpen}
          selectedPull={selectedPull}
          isLocked={isLocked}
          setPullDialogOpen={setPullDialogOpen}
          setSelectedPull={setSelectedPull}
        />
      )}

      {encounter != null && (
        <ManeuverDeclarationSection
          encounter={encounter}
          declaredManeuver={declaredManeuver}
          coveredAllyName={coveredAllyName}
          guardedAllyName={guardedAllyName}
          tauntedName={tauntedName}
          selectedGuardTechnique={selectedGuardTechnique}
          coverableAllies={coverableAllies}
          protectiveTechniques={protectiveTechniques}
          isRedirectGuardTechnique={isRedirectGuardTechnique}
          guardControlRef={guardControlRef}
          guardAllyId={guardAllyId}
          guardTechniqueId={guardTechniqueId}
          guardDestination={guardDestination}
          guardSoulfrayAccepted={guardSoulfrayAccepted}
          animaCurrent={animaCurrent}
          coverAllyId={coverAllyId}
          succorAllyId={succorAllyId}
          guardPending={guardPending}
          coverPending={coverPending}
          fleePending={fleePending}
          maneuverDispatchPending={maneuverDispatchPending}
          isLocked={isLocked}
          isDeclaringPhase={isDeclaringPhase}
          maneuverError={maneuverError}
          compulsion={compulsion}
          setCoverAllyId={setCoverAllyId}
          setGuardAllyId={setGuardAllyId}
          setGuardTechniqueId={setGuardTechniqueId}
          setGuardDestination={setGuardDestination}
          setGuardSoulfrayAccepted={setGuardSoulfrayAccepted}
          setSuccorAllyId={setSuccorAllyId}
          handleFlee={handleFlee}
          handleCover={handleCover}
          handleGuard={handleGuard}
          handleSuccor={handleSuccor}
        />
      )}

      <SubmitDeclarations
        isLocked={isLocked}
        dispatchPending={submitPending}
        soulfrayWarning={soulfrayWarning}
        soulfrayAccepted={soulfrayAccepted}
        furyOverCap={furyOverCap}
        positionRequirementMet={positionRequirementMet}
        submitError={submitError}
        handleSubmit={handleSubmit}
        renderDispatch={renderDispatch}
      />
    </div>
  );
}
