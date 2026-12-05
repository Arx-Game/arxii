import { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Swords, Zap, AlertTriangle, ChevronDown, ChevronUp, Wand2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useAppSelector } from '@/store/hooks';
import { actingPersonaId } from '@/roster/persona';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import {
  createActionRequest,
  castTechnique,
  useCastableTechniques,
  useAvailableActionsQuery,
  availableActionsKeys,
  toastDispositionMessage,
  TREAT_CONDITION_ACTION_KEY,
} from '../actionQueries';
import { fetchScene, sceneKeys } from '../queries';
import { SurroundingsLines } from '@/magic/components/SurroundingsLines';
import { surroundingsForPick } from '@/magic/surroundingsForPick';
import { CastResonancePicker } from '@/magic/components/CastResonancePicker';
import { GiftCallUpRow } from './GiftCallUpRow';
import { ActionResultNotes } from './ActionResultNotes';
import { CastPowerRows, ContainmentPanel } from './ContainmentPanel';
import { showActionResultNotes } from './showActionResultNotes';
import {
  CastFocusLines,
  CastKindledLine,
  CastPlaceLines,
  CastSpendLine,
  CastWorthLine,
} from './CastSpendLine';
import { TechniqueEffectSummaryDisplay } from '@/magic/components/TechniqueEffectSummary';
import { ThreadPullPicker } from '@/magic/components/threads/ThreadPullPicker';
import { PullBurnInput } from '@/magic/components/threads/PullBurnInput';
import { useCastPullSelection } from '../hooks/useCastPullSelection';
import { isMapOnlyAction } from '@/combat/roundActionHelpers';
import { extractErrorMessage } from '@/lib/errors';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import { CheckCard } from '@/checks/CheckCard';
import { DifficultyWord } from '@/checks/DifficultyWord';
import { CallOnFavor } from '@/worship/components/CallOnFavor';
import type { InvocationChoice } from '@/worship/types';
import { CheckContext, ContextField } from '@/quirks/components/CheckContext';
import { NO_CHECK_CONTEXT, checkContextFields } from '@/quirks/checkContext';
import type { CheckContextDraft, CheckContextFields } from '@/quirks/types';
import {
  BOON_ACTION_KEYS,
  type PlayerAction,
  type AvailableEnhancement,
  type BoonAskPayload,
  type CastableTechnique,
  type CastResponse,
  type CastPullRequestBody,
} from '../actionTypes';
import type { SceneDetail, SceneParticipant } from '../types';
import { SoulfrayWarning } from './SoulfrayWarning';
import { SoulfrayAcceptGate } from '@/combat/components/SoulfrayAcceptGate';
import { StrainSlider } from './StrainSlider';
import { TargetPicker, type TargetCandidate } from './TargetPicker';
import { BoonAskForm } from './BoonAskForm';
import { refreshActionOutcome } from '@/scenes/actionOutcome';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';

interface Props {
  sceneId: string;
}

/**
 * A targeted action whose target is chosen, waiting for its Context before it goes out
 * (#5381): the owner's order is the action on the target, then the Context, then the roll.
 */
interface ActionSetUp {
  action: PlayerAction;
  targetIds: number[];
  /** Structured-ask payload (#2540), for a boon whose ask form is already filled in. */
  boon?: BoonAskPayload;
}

/**
 * Whether the server charges a thread pull declared on this action (#1919): only an action
 * resolved through its template's check does. A treatment has its own resolver and an
 * action with no template rolls no template check, so neither is offered a pull.
 */
function takesThreadPull(action: PlayerAction): boolean {
  return action.action_template !== null && action.ref.registry_key !== TREAT_CONDITION_ACTION_KEY;
}

interface PendingWarning {
  enhancement: AvailableEnhancement;
  actionKey: string;
  techniqueId: number;
}

const EFFORT_OPTIONS = [
  { label: 'Very Low', value: 'very_low' },
  { label: 'Low', value: 'low' },
  { label: 'Medium', value: 'medium' },
  { label: 'High', value: 'high' },
  { label: 'Extreme', value: 'extreme' },
] as const;

const DEFAULT_EFFORT = 'medium';

/**
 * Bottom-right floating action panel.  Reads the unified availability endpoint
 * and renders each PlayerAction with optional enhancement list, strain slider,
 * and target picker — all sourced from inline fields on the action.
 */
/**
 * Which form the player picked, if any (#2901).
 *
 * `null` is "left the default alone", which is NOT the same as picking the base
 * form: when a variant is the default, choosing the base form is a real
 * instruction (`use_base_form`) and must not collapse back to "no pick". The
 * base form has no variant id of its own, hence the sentinel rather than null.
 */
type FormChoice = number | 'base' | null;

/**
 * The cast-request fields naming which form to work (#2901).
 *
 * Sends nothing when the player left the default alone — the server resolves
 * the same form a bare `cast` would. The base form maps to `use_base_form`; a
 * specialized form is named by its resonance, the same token telnet takes as
 * `variant=<resonance>`.
 */
function formSelection(
  technique: CastableTechnique,
  choice: FormChoice
): { use_base_form?: boolean; preferred_resonance_id?: number | null } {
  if (choice === null) return {};
  if (choice === 'base') return { use_base_form: true };
  const form = technique.forms.find((f) => f.variant_id === choice);
  if (!form) return {};
  return { preferred_resonance_id: form.resonance_id };
}

/**
 * The resonance the caster picked to work the cast in (#5231). Sends nothing until she picks,
 * so the server uses her usual one; a pick wins over the resonance a variant form names.
 */
function resonanceSelection(resonanceId: number | null): { preferred_resonance_id?: number } {
  return resonanceId === null ? {} : { preferred_resonance_id: resonanceId };
}

/**
 * Lets the caster pick among the forms of the selected technique (#2901).
 *
 * Renders nothing when only one form is reachable — a picker with a single
 * option is noise. Before this the `base` and `variant=<resonance>` options
 * existed only as undocumented telnet syntax, and the web could not reach the
 * second one at all.
 */
function TechniqueFormPicker({
  technique,
  choice,
  onSelect,
}: {
  technique: CastableTechnique;
  choice: FormChoice;
  onSelect: (choice: FormChoice) => void;
}) {
  if (technique.forms.length < 2) return null;

  const defaultForm = technique.forms.find((f) => f.is_default);
  const active: FormChoice = choice ?? (defaultForm ? (defaultForm.variant_id ?? 'base') : null);

  return (
    <div className="space-y-1" data-testid="technique-form-picker">
      <p className="text-xs font-medium">Form</p>
      <div className="flex flex-wrap gap-1">
        {technique.forms.map((form) => {
          const key: FormChoice = form.variant_id ?? 'base';
          const isActive = key === active;
          return (
            <button
              key={key}
              type="button"
              onClick={() => onSelect(key)}
              aria-pressed={isActive}
              className={`rounded border px-2 py-1 text-xs ${
                isActive ? 'border-primary bg-primary/10' : 'border-muted text-muted-foreground'
              }`}
            >
              {form.variant_id === null ? 'base form' : `${form.name} (${form.resonance_name})`}
              {form.is_default && ' \u2022 default'}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function ActionPanel({ sceneId }: Props) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [expandedAction, setExpandedAction] = useState<string | null>(null);
  const [pendingWarning, setPendingWarning] = useState<PendingWarning | null>(null);
  const [targetingAction, setTargetingAction] = useState<PlayerAction | null>(null);
  // The action whose check card is showing; it rolls on the click after the card (#5373).
  const [confirmingAction, setConfirmingAction] = useState<PlayerAction | null>(null);
  // #2540: a boon dispatch held open while the asker specifies the structured ask.
  const [boonAskState, setBoonAskState] = useState<{
    action: PlayerAction;
    targetId: number;
  } | null>(null);
  // Per-action strain commitment — keyed by the action's stable display key.
  const [strainByAction, setStrainByAction] = useState<Record<string, number>>({});
  // Initiator effort level for social actions (#1275).
  const [effortLevel, setEffortLevel] = useState<string>(DEFAULT_EFFORT);
  // #4333: a Call on favor choice for the next action's check; rolls when it resolves.
  const [invocation, setInvocation] = useState<InvocationChoice | null>(null);
  // The context of the next roll from this panel (#5381): a goal, a like or a struggle and a
  // reverie. An action and a cast share it, and a roll that goes out clears it.
  const [checkContext, setCheckContext] = useState<CheckContextDraft>(NO_CHECK_CONTEXT);
  // The targeted action being set up (#5381): its Context, with the thread pull, shows once
  // the target is known, and the action goes out from that card.
  const [actionSetUp, setActionSetUp] = useState<ActionSetUp | null>(null);

  // Cast section state
  const [castOpen, setCastOpen] = useState(false);
  const [pickedTechnique, setSelectedTechnique] = useState<CastableTechnique | null>(null);
  const [castTargetPersonaId, setCastTargetPersonaId] = useState<number | null>(null);
  /** Selected persona ids for FILTERED_GROUP multi-cast. */
  const [castTargetPersonaIds, setCastTargetPersonaIds] = useState<number[]>([]);
  const [castPickingTarget, setCastPickingTarget] = useState(false);
  // #2901: which form of the selected technique to work. null = the default
  // form, which is what a bare cast does; the base form is variant_id null.
  const [selectedForm, setSelectedForm] = useState<FormChoice>(null);
  // #5231: the resonance the cast is worked in. null = the usual one, which is what a bare
  // cast does. Picking a variant form moves it to that form's resonance, and a pick made here
  // afterwards wins over the form's.
  const [selectedResonanceId, setSelectedResonanceId] = useState<number | null>(null);
  const [castLedgerResult, setCastLedgerResult] = useState<CastResponse | null>(null);
  // The technique the shown cast worked, by name; the pick is cleared once it is cast.
  const [castTechniqueName, setCastTechniqueName] = useState('');
  // The kindled resonance the shown cast was worked in, by name; null when it was not kindled.
  const [castKindledResonance, setCastKindledResonance] = useState<string | null>(null);
  // The caster's consent (#3573) to hold the selected ward-bearing technique's
  // protective condition alive past zero anima via Soulfray. Only meaningful
  // when selectedTechnique.reactive_anima_cost != null; reset whenever the
  // selected technique changes (handleTechniqueSelect).
  const [castWardSoulfrayAccepted, setCastWardSoulfrayAccepted] = useState(false);
  // Her acceptance of the Soulfray stage a cast's anima shortfall would leave her in (#5397);
  // reset with the selected technique.
  const [castShortfallAccepted, setCastShortfallAccepted] = useState(false);

  const queryClient = useQueryClient();

  // Shared by performCast, performAction and resolveChallenge: every action outcome path
  // re-reads the same set of caches (#2158, #5363).
  function invalidateActionOutcomeQueries() {
    refreshActionOutcome(queryClient, sceneId, characterId);
  }

  // Resolve the active character name to its numeric ObjectDB pk and primary persona.
  const activeCharacterName = useAppSelector((state) => state.game.active);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  const activeEntry = useMemo(
    () => myRosterEntries.find((e) => e.name === activeCharacterName) ?? null,
    [myRosterEntries, activeCharacterName]
  );
  const characterId = activeEntry?.character_id ?? null;
  const initiatorPersonaId = actingPersonaId(activeEntry);

  const { data, isLoading } = useAvailableActionsQuery(characterId, { enabled: open });
  // Moves, stunts and GM placements live on the map and combat panels (#4675).
  const panelActions = (data?.results ?? []).filter((a) => !isMapOnlyAction(a));
  // A challenge approach (a wall's climb, a door's lock) resolves through the dispatch
  // seam, never a scene action request: it has no target to ask (#4606).
  const { mutateAsync: dispatchChallenge } = useDispatchPlayerAction(characterId ?? 0);

  // Scene participants — used as candidates when a targeted action is selected.
  const { data: scene } = useQuery<SceneDetail>({
    queryKey: sceneKeys.detail(sceneId),
    queryFn: () => fetchScene(sceneId),
    enabled: open,
  });

  // Castable techniques for the standalone cast flow.
  const { data: castableTechniques = [], isLoading: isCastLoading } = useCastableTechniques(
    open ? initiatorPersonaId : null
  );
  // The card shows the freshest reading of the picked technique, so a re-read of the list
  // updates its warnings.
  const selectedTechnique =
    pickedTechnique === null
      ? null
      : (castableTechniques.find((t) => t.id === pickedTechnique.id) ?? pickedTechnique);

  // Thread-pull selection hook — manages selectedPulls, pullNotice, pullsContext,
  // balanceByResonanceId, and payload assembly for the cast flow (#895).
  const pull = useCastPullSelection({
    selectedTechnique,
    characterId,
    castTargetPersonaId,
    sceneId,
    castOpen,
  });

  // The thread pull of the action being set up (#1919, #5381): the cast's own selection hook,
  // asked about the action's target. A scene action charges no Gift thread and burns nothing.
  const setUpTakesPull = actionSetUp !== null && takesThreadPull(actionSetUp.action);
  const actionPull = useCastPullSelection({
    selectedTechnique: null,
    characterId,
    castTargetPersonaId: actionSetUp?.targetIds[0] ?? null,
    sceneId,
    castOpen: open && setUpTakesPull,
    social: true,
  });

  const performCast = useMutation({
    mutationFn: (
      params: {
        technique_id: number;
        target_persona?: number | null;
        target_persona_ids?: number[];
        strain_commitment?: number;
        pull?: CastPullRequestBody;
      } & CheckContextFields
    ) =>
      castTechnique(sceneId, {
        initiator_persona: initiatorPersonaId!,
        ...params,
      }),
    onSuccess: (data) => {
      invalidateActionOutcomeQueries();
      setCheckContext(NO_CHECK_CONTEXT);
      // The option she cast in: her pick, else her usual one, read before the picks reset.
      const castIn =
        chosenResonanceId === null
          ? resonanceOptions.find((o) => o.is_default)
          : resonanceOptions.find((o) => o.resonance_id === chosenResonanceId);
      setCastKindledResonance(castIn?.kindled_strength ? castIn.name : null);
      setCastTechniqueName(selectedTechnique?.name ?? '');
      setSelectedTechnique(null);
      setSelectedForm(null);
      setSelectedResonanceId(null);
      setCastTargetPersonaId(null);
      setCastTargetPersonaIds([]);
      setCastPickingTarget(false);
      pull.reset();
      if (data.encounter) {
        toast.success('Combat has begun', {
          action: {
            label: 'Join Combat',
            // #2197: combat renders in-scene now, so this navigates to the
            // scene itself (a no-op when already there — this toast can also
            // fire from GamePage, where it's a real cross-page jump).
            onClick: () => navigate(`/scenes/${sceneId}`),
          },
        });
      }
      if (data.result?.power_ledger) {
        // Immediate cast: keep the panel open showing its result and power (#859).
        setCastLedgerResult(data);
      } else {
        setOpen(false);
        setCastOpen(false);
      }
    },
  });

  const performAction = useMutation({
    mutationFn: (
      params: {
        action_key: string;
        target_persona_id?: number;
        /** Multi-target dispatch (#572). */
        target_persona_ids?: number[];
        technique_id?: number;
        strain_commitment?: number;
        effort_level?: string;
        /** Structured-ask payload (#2540) — boon dispatches only. */
        boon?: BoonAskPayload;
        /** Call on favor (#4333): the being and the optional line. */
        invoke_being_id?: number;
        invoke_line?: string;
        /** The thread pull declared on the action (#1919), charged when the target accepts. */
        pull?: CastPullRequestBody;
      } & CheckContextFields
    ) =>
      createActionRequest(sceneId, {
        ...params,
        initiator_persona: initiatorPersonaId ?? undefined,
      }),
    onSuccess: (data) => {
      if (data.boon_refused) {
        // #2540 slice 3 honest unavailability: the ask was well-formed (a real
        // category, a real tier) but the target's bucket is empty — the server
        // returns 200 (not an error; nothing was mis-sent) with NO
        // SceneActionRequest row created. The refusal text is diegetic and MUST
        // reach the player, so it can't just fall through the ordinary
        // dispositionMessage path (which reads a different, always-absent field
        // here) and get silently swallowed. Close the panel exactly like an
        // ordinary dispatch — there is no pending request to leave the ask form
        // open against.
        toast(data.detail ?? 'They cannot grant that.');
        setOpen(false);
        setTargetingAction(null);
        setActionSetUp(null);
        actionPull.reset();
        setStrainByAction({});
        return;
      }
      invalidateActionOutcomeQueries();
      toastDispositionMessage(data);
      showActionResultNotes(data.result);
      setOpen(false);
      setTargetingAction(null);
      setActionSetUp(null);
      actionPull.reset();
      setStrainByAction({});
      setInvocation(null);
      setCheckContext(NO_CHECK_CONTEXT);
    },
  });

  // ------------------------------------------------------------------------
  // Stable key helpers
  // ------------------------------------------------------------------------

  function actionKeyFor(action: PlayerAction): string {
    return action.action_template?.name.toLowerCase() ?? action.display_name.toLowerCase();
  }

  function stableId(action: PlayerAction): string {
    return [
      action.ref.backend,
      action.ref.challenge_instance_id ?? '',
      action.ref.approach_id ?? '',
      action.ref.registry_key ?? '',
      action.ref.position_id ?? '',
      action.ref.feature_id ?? '',
    ].join('-');
  }

  // ------------------------------------------------------------------------
  // Action invocation flow
  // ------------------------------------------------------------------------

  function commitAction(
    action: PlayerAction,
    extras: {
      target_persona_id?: number;
      /** Multi-target dispatch (#572). */
      target_persona_ids?: number[];
      technique_id?: number;
      /** Structured-ask payload (#2540) — boon dispatches only. */
      boon?: BoonAskPayload;
      /** The thread pull picked in the action's Context (#5381). */
      pull?: CastPullRequestBody;
    } = {}
  ) {
    const key = stableId(action);
    const strain = strainByAction[key];
    performAction.mutate({
      action_key: action.ref.registry_key ?? action.display_name,
      technique_id: extras.technique_id ?? action.ref.technique_id ?? undefined,
      ...(extras.target_persona_id !== undefined
        ? { target_persona_id: extras.target_persona_id }
        : {}),
      ...(extras.target_persona_ids !== undefined
        ? { target_persona_ids: extras.target_persona_ids }
        : {}),
      ...(extras.boon !== undefined ? { boon: extras.boon } : {}),
      ...(extras.pull !== undefined ? { pull: extras.pull } : {}),
      strain_commitment: strain && strain > 0 ? strain : undefined,
      effort_level: effortLevel !== DEFAULT_EFFORT ? effortLevel : undefined,
      ...(invocation ? { invoke_being_id: invocation.beingId, invoke_line: invocation.line } : {}),
      ...checkContextFields(checkContext),
    });
  }

  function resolveChallenge(action: PlayerAction) {
    dispatchChallenge({ ref: action.ref, kwargs: {} })
      .then((result) => {
        if (isDispatchFailure(result)) {
          toast.error(result.message ?? 'That did not work.');
          return;
        }
        invalidateActionOutcomeQueries();
        queryClient.invalidateQueries({ queryKey: sceneKeys.detail(sceneId) }).catch(() => {});
        if (characterId !== null) {
          queryClient
            .invalidateQueries({ queryKey: availableActionsKeys.forCharacter(characterId) })
            .catch(() => {});
        }
        setOpen(false);
      })
      .catch((err: unknown) => {
        toast.error(extractErrorMessage(err));
      });
  }

  function handleActionClick(action: PlayerAction) {
    // An action that rolls shows its check card first and rolls on the next click (#5373).
    // A targeted one shows it in the target picker.
    if (action.check_card && action.target_spec === null) {
      setConfirmingAction(action);
      return;
    }
    rollAction(action);
  }

  function rollAction(action: PlayerAction) {
    setConfirmingAction(null);
    if (action.ref.backend === 'challenge') {
      resolveChallenge(action);
      return;
    }
    // Targeted actions: open the picker.  Non-targeted: commit immediately.
    if (action.target_spec !== null) {
      setTargetingAction(action);
    } else {
      commitAction(action);
    }
  }

  function handleEnhancementClick(action: PlayerAction, enhancement: AvailableEnhancement) {
    if (enhancement.soulfray_warning) {
      setPendingWarning({
        enhancement,
        actionKey: action.ref.registry_key ?? actionKeyFor(action),
        techniqueId: enhancement.technique_id,
      });
    } else {
      commitAction(action, { technique_id: enhancement.technique_id });
    }
  }

  function handleWarningConfirm() {
    if (!pendingWarning) return;
    performAction.mutate({
      action_key: pendingWarning.actionKey,
      technique_id: pendingWarning.techniqueId,
      effort_level: effortLevel !== DEFAULT_EFFORT ? effortLevel : undefined,
      ...checkContextFields(checkContext),
    });
    setPendingWarning(null);
  }

  function handleWarningCancel() {
    setPendingWarning(null);
  }

  function toggleEnhancements(actionKey: string) {
    setExpandedAction((prev) => (prev === actionKey ? null : actionKey));
  }

  function handleStrainChange(action: PlayerAction, value: number) {
    setStrainByAction((prev) => ({ ...prev, [stableId(action)]: value }));
  }

  function handleTargetConfirm(ids: number[]) {
    if (!targetingAction || ids.length === 0) return;
    // #2540: a boon needs its structured ask specified before dispatch — hold the
    // action and open the ask form instead of committing on target pick.
    if (BOON_ACTION_KEYS.includes(targetingAction.ref.registry_key ?? '')) {
      if (ids.length !== 1) {
        // A boon asks exactly one target for a specific thing — a multi-select
        // has no single ask form to open, so block instead of falling through
        // to a payload-less dispatch (the server-side guard would reject it
        // anyway, but this avoids a round trip for a request that can never
        // succeed).
        toast.error('A boon can only be asked of one target at a time.');
        return;
      }
      setBoonAskState({ action: targetingAction, targetId: ids[0] });
      setTargetingAction(null);
      return;
    }
    beginActionSetUp({ action: targetingAction, targetIds: ids });
    setTargetingAction(null);
  }

  // The target is known, so the action's Context can offer what depends on it (#5381).
  // The target picker is a popover of its own, and a press in it closes this one.
  function beginActionSetUp(setUp: ActionSetUp) {
    actionPull.reset();
    performAction.reset();
    setActionSetUp(setUp);
    setOpen(true);
  }

  function handleSetUpCommit() {
    if (!actionSetUp) return;
    const pullPayload = setUpTakesPull ? actionPull.buildPullPayload() : {};
    if ('error' in pullPayload) {
      actionPull.setPullNotice(pullPayload.error);
      return;
    }
    const { action, targetIds, boon } = actionSetUp;
    commitAction(action, {
      ...(targetIds.length === 1
        ? { target_persona_id: targetIds[0] }
        : { target_persona_ids: targetIds }),
      ...(boon !== undefined ? { boon } : {}),
      ...pullPayload,
    });
  }

  function handleSetUpCancel() {
    setActionSetUp(null);
    actionPull.reset();
    performAction.reset();
  }

  function handleTargetCancel() {
    setTargetingAction(null);
  }

  function handleBoonConfirm(payload: BoonAskPayload) {
    if (!boonAskState) return;
    beginActionSetUp({
      action: boonAskState.action,
      targetIds: [boonAskState.targetId],
      boon: payload,
    });
    setBoonAskState(null);
  }

  // ------------------------------------------------------------------------
  // Cast flow handlers
  // ------------------------------------------------------------------------

  function handleTechniqueSelect(technique: CastableTechnique) {
    setSelectedTechnique(technique);
    // Opening a card reads the list again: her standing against the place may have changed.
    queryClient.invalidateQueries({ queryKey: ['castable-techniques'] })?.catch(() => {});
    setSelectedResonanceId(null);
    setCastTargetPersonaId(null);
    setCastTargetPersonaIds([]);
    setCastLedgerResult(null);
    setCastWardSoulfrayAccepted(false);
    setCastShortfallAccepted(false);
    performCast.reset();
    pull.reset();
  }

  // The pick counts only while the selected technique offers it, so a pick can never be sent
  // for a technique that does not.
  const resonanceOptions = selectedTechnique?.resonance_options ?? [];
  const chosenResonanceId = resonanceOptions.some((o) => o.resonance_id === selectedResonanceId)
    ? selectedResonanceId
    : null;

  // Choosing her usual resonance clears the pick and sends nothing, because the usual one may
  // be a worn self's resonance that is not on the Gift's thread, which the server refuses when
  // sent back. It also releases a variant form she picked, so the form no longer names a
  // resonance for her.
  // A variant form of another resonance than the one she picks falls back to the base form, so
  // the form picker shows what is sent.
  function handleResonanceSelect(resonanceId: number) {
    if (resonanceOptions.find((o) => o.resonance_id === resonanceId)?.is_default) {
      setSelectedResonanceId(null);
      if (typeof selectedForm === 'number') setSelectedForm(null);
      return;
    }
    setSelectedResonanceId(resonanceId);
    const defaultForm = selectedTechnique?.forms.find((f) => f.is_default);
    const shownForm = selectedForm ?? defaultForm?.variant_id ?? 'base';
    const shown =
      typeof shownForm === 'number'
        ? selectedTechnique?.forms.find((f) => f.variant_id === shownForm)
        : undefined;
    if (shown !== undefined && shown.resonance_id !== resonanceId) setSelectedForm('base');
  }

  // Choosing a variant form works that form's resonance, so the resonance picker follows it;
  // the base form leaves the resonance alone.
  function handleFormSelect(choice: FormChoice) {
    setSelectedForm(choice);
    if (selectedTechnique === null || choice === null || choice === 'base') return;
    const form = selectedTechnique.forms.find((f) => f.variant_id === choice);
    if (form) setSelectedResonanceId(form.resonance_id);
  }

  function handleCastCommit() {
    if (!selectedTechnique || initiatorPersonaId === null) return;
    const payload = pull.buildPullPayload();
    if ('error' in payload) {
      pull.setPullNotice(payload.error);
      return;
    }
    // #3573: only meaningful (and only sent) for a ward-bearing technique - a
    // stale true from a prior selection can't leak since handleTechniqueSelect
    // resets it on every technique change.
    const soulfrayKwarg =
      selectedTechnique.reactive_anima_cost != null && castWardSoulfrayAccepted
        ? { soulfray_consented: true }
        : {};
    const cardinality = selectedTechnique.target_spec?.cardinality ?? selectedTechnique.target_type;
    if (cardinality === 'filtered_group') {
      performCast.mutate({
        technique_id: selectedTechnique.id,
        target_persona_ids: castTargetPersonaIds,
        ...formSelection(selectedTechnique, selectedForm),
        ...resonanceSelection(chosenResonanceId),
        ...payload,
        ...soulfrayKwarg,
        ...checkContextFields(checkContext),
      });
    } else {
      // SELF, SINGLE, AREA — pass the single target persona (or null for self/area/no-target).
      performCast.mutate({
        technique_id: selectedTechnique.id,
        target_persona: castTargetPersonaId ?? null,
        ...formSelection(selectedTechnique, selectedForm),
        ...resonanceSelection(chosenResonanceId),
        ...payload,
        ...soulfrayKwarg,
        ...checkContextFields(checkContext),
      });
    }
  }

  function handleCastTargetConfirm(ids: number[]) {
    const cardinality =
      selectedTechnique?.target_spec?.cardinality ?? selectedTechnique?.target_type;
    if (cardinality === 'filtered_group') {
      setCastTargetPersonaIds(ids);
    } else {
      setCastTargetPersonaId(ids[0] ?? null);
    }
    setCastPickingTarget(false);
  }

  function handleCastTargetCancel() {
    setCastPickingTarget(false);
  }

  // ------------------------------------------------------------------------
  // Target candidates from scene participants
  // ------------------------------------------------------------------------

  const candidates: TargetCandidate[] = useMemo(() => {
    const participants: SceneParticipant[] = scene?.participants ?? [];
    return participants.map((p) => ({ id: p.id, name: p.name }));
  }, [scene]);

  // ------------------------------------------------------------------------
  // Render
  // ------------------------------------------------------------------------

  // How hard the initiator pushes (#1275): one control, in whichever Context is showing.
  const effortField = (
    <ContextField label="Effort">
      <Select value={effortLevel} onValueChange={setEffortLevel}>
        <SelectTrigger className="h-7 text-xs" aria-label="Effort level">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {EFFORT_OPTIONS.map((opt) => (
            <SelectItem key={opt.value} value={opt.value} className="text-xs">
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </ContextField>
  );

  // Call on favor (#4333): applies to the next action's own check.
  const favorRow = (
    <div className="flex flex-wrap items-center gap-2" data-testid="action-panel-favor">
      <CallOnFavor
        value={invocation}
        onChange={setInvocation}
        entryId={activeEntry?.id ?? null}
        disabled={performAction.isPending}
        inline
      />
    </div>
  );

  return (
    <div className="play-action-fab z-50">
      <Popover
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          // A dismissed ledger is stale on the next open — drop it.
          if (!next) setCastLedgerResult(null);
        }}
      >
        <PopoverTrigger asChild>
          <Button size="icon" className="h-12 w-12 rounded-full shadow-lg">
            <Swords className="h-5 w-5" />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          side="top"
          align="end"
          collisionPadding={8}
          className="max-h-[var(--radix-popover-content-available-height)] w-80 max-w-[calc(100vw-1rem)] overflow-y-auto"
        >
          <div className="space-y-4">
            <h3 className="text-sm font-semibold">Actions</h3>

            {/* A targeted action being set up (#5381): the action and its target are chosen,
                and its Context holds the thread pull (which needs the target) with the
                effort, the goal, the like or struggle and the reverie. It rolls from here. */}
            {actionSetUp && (
              <div
                className="space-y-2 rounded border border-muted p-2"
                data-testid="action-set-up"
              >
                <p className="text-xs font-medium">{actionSetUp.action.display_name}</p>
                <p className="text-xs text-muted-foreground" data-testid="action-set-up-target">
                  {actionSetUp.targetIds.length === 1 ? 'Target:' : 'Targets:'}{' '}
                  {actionSetUp.targetIds
                    .map((id) => candidates.find((c) => c.id === id)?.name ?? 'Persona')
                    .join(', ')}
                </p>
                <CheckContext
                  characterId={characterId}
                  value={checkContext}
                  onChange={setCheckContext}
                  disabled={performAction.isPending}
                  defaultOpen
                >
                  {effortField}
                  {actionPull.pullsContext && characterId !== null && (
                    <ContextField label="Thread">
                      <ThreadPullPicker
                        characterSheetId={characterId}
                        actionContext={actionPull.pullsContext}
                        selectedPulls={actionPull.selectedPulls}
                        onPullsChange={actionPull.handlePullsChange}
                        showInapplicable={actionPull.showInapplicable}
                        onToggleInapplicable={actionPull.setShowInapplicable}
                        onAutoRevertNotice={actionPull.setPullNotice}
                        balanceByResonanceId={actionPull.balanceByResonanceId}
                        payers={actionPull.payerPicks}
                        onPayerChange={actionPull.setPayer}
                        onPayerResolve={actionPull.resolvePayer}
                      />
                      {actionPull.pullNotice && (
                        <p className="mt-1 text-xs text-amber-400">{actionPull.pullNotice}</p>
                      )}
                    </ContextField>
                  )}
                </CheckContext>
                {favorRow}
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    className="flex-1"
                    disabled={performAction.isPending}
                    onClick={handleSetUpCommit}
                  >
                    {actionSetUp.action.display_name}
                  </Button>
                  <Button size="sm" variant="outline" onClick={handleSetUpCancel}>
                    Cancel
                  </Button>
                </div>
                {performAction.isError && (
                  <p className="text-xs text-destructive" role="alert">
                    {extractErrorMessage(performAction.error)}
                  </p>
                )}
              </div>
            )}

            {/* The Context of the next action's roll (#5381): how hard the initiator pushes
                (#1275), a goal, a like or a struggle, and a reverie. A targeted action shows
                it again in its own card once the target is chosen, with the thread pull. */}
            {!actionSetUp && (
              <CheckContext
                characterId={characterId}
                value={checkContext}
                onChange={setCheckContext}
                disabled={performAction.isPending}
              >
                {effortField}
              </CheckContext>
            )}

            {!actionSetUp && favorRow}

            {!actionSetUp && isLoading && (
              <p className="text-sm text-muted-foreground">Loading...</p>
            )}

            {!actionSetUp && data && panelActions.length > 0 && (
              <div className="space-y-1.5">
                {panelActions.map((action) => {
                  const actionKey = actionKeyFor(action);
                  const hasEnhancements = action.enhancements.length > 0;
                  const isExpanded = expandedAction === actionKey;
                  const hasStrain = action.strain !== null && action.strain.cap > 0;
                  const stable = stableId(action);
                  const strainValue = strainByAction[stable] ?? 0;
                  return (
                    <div key={stable}>
                      <div className="flex items-center gap-1">
                        <Button
                          size="sm"
                          variant={action.prerequisite_met ? 'outline' : 'ghost'}
                          onClick={() => handleActionClick(action)}
                          disabled={performAction.isPending || !action.prerequisite_met}
                          className="h-auto min-h-8 min-w-0 flex-1 flex-wrap justify-start whitespace-normal py-1 text-left"
                          title={action.prerequisite_reasons.join('; ') || undefined}
                        >
                          <Zap className="mr-1 h-3.5 w-3.5" />
                          {action.display_name}
                          {action.check_card?.difficulty_word ? (
                            <span className="ml-1.5">
                              <DifficultyWord
                                word={action.check_card.difficulty_word}
                                gap={action.check_card.rank_gap}
                              />
                            </span>
                          ) : null}
                        </Button>
                        {hasEnhancements && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => toggleEnhancements(actionKey)}
                            disabled={performAction.isPending}
                            className="px-1.5"
                            title="Show enhancements"
                          >
                            {isExpanded ? (
                              <ChevronUp className="h-3.5 w-3.5" />
                            ) : (
                              <ChevronDown className="h-3.5 w-3.5" />
                            )}
                          </Button>
                        )}
                      </div>
                      {confirmingAction !== null &&
                        stableId(confirmingAction) === stable &&
                        confirmingAction.check_card && (
                          <div className="mt-1.5" data-testid="action-confirm-card">
                            <CheckCard
                              card={confirmingAction.check_card}
                              title={confirmingAction.display_name}
                            >
                              <div className="flex gap-2">
                                <Button
                                  size="sm"
                                  disabled={performAction.isPending}
                                  onClick={() => rollAction(confirmingAction)}
                                >
                                  {confirmingAction.display_name}
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => setConfirmingAction(null)}
                                >
                                  Cancel
                                </Button>
                              </div>
                            </CheckCard>
                          </div>
                        )}
                      {isExpanded && hasEnhancements && (
                        <div className="ml-2 mt-1 space-y-1 border-l border-muted pl-2">
                          {action.enhancements.map((enh) => {
                            const costLabel =
                              enh.effective_cost === 0 ? 'Free' : `${enh.effective_cost} anima`;
                            return (
                              <button
                                key={enh.technique_id}
                                onClick={() => handleEnhancementClick(action, enh)}
                                disabled={performAction.isPending}
                                className="flex w-full items-center justify-between rounded px-2 py-1 text-left text-xs hover:bg-muted/50 disabled:opacity-50"
                              >
                                <span className="font-medium">{enh.technique_name}</span>
                                <span className="ml-2 flex items-center gap-1 text-muted-foreground">
                                  {enh.soulfray_warning && (
                                    <AlertTriangle className="h-3 w-3 text-amber-400" />
                                  )}
                                  {costLabel}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                      {hasStrain && action.strain && (
                        <div className="ml-2 mt-2 border-l border-muted pl-2">
                          <StrainSlider
                            value={strainValue}
                            cap={action.strain.cap}
                            baseEffectiveCost={0}
                            onChange={(v) => handleStrainChange(action, v)}
                          />
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {!actionSetUp && data && panelActions.length === 0 && (
              <p className="text-sm text-muted-foreground">No actions available.</p>
            )}

            {pendingWarning && (
              <SoulfrayWarning
                warning={pendingWarning.enhancement.soulfray_warning!}
                techniqueName={pendingWarning.enhancement.technique_name}
                animaCost={pendingWarning.enhancement.effective_cost}
                onConfirm={handleWarningConfirm}
                onCancel={handleWarningCancel}
              />
            )}

            {/* ----------------------------------------------------------------
                Standalone Cast section
            ---------------------------------------------------------------- */}
            <div className="border-t border-muted pt-3">
              <button
                type="button"
                className="flex w-full items-center justify-between text-sm font-semibold"
                onClick={() => {
                  setCastOpen((prev) => !prev);
                  if (castOpen) {
                    setSelectedTechnique(null);
                    setCastTargetPersonaId(null);
                    setCastTargetPersonaIds([]);
                    setCastPickingTarget(false);
                    setCastLedgerResult(null);
                    performCast.reset();
                    pull.reset();
                  } else {
                    setCastLedgerResult(null);
                  }
                }}
                aria-expanded={castOpen}
                aria-controls="cast-section"
              >
                <span className="flex items-center gap-1">
                  <Wand2 className="h-3.5 w-3.5" />
                  Cast
                </span>
                {castOpen ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>

              {castOpen && (
                <div id="cast-section" className="mt-2 space-y-2">
                  {castLedgerResult?.result?.power_ledger && (
                    <div className="space-y-2" data-testid="cast-ledger-result">
                      <CastSpendLine result={castLedgerResult.result} />
                      <CastFocusLines result={castLedgerResult.result} />
                      <CastPlaceLines
                        result={castLedgerResult.result}
                        techniqueName={castTechniqueName}
                      />
                      <CastWorthLine result={castLedgerResult.result} />
                      <CastKindledLine
                        resonanceName={castKindledResonance}
                        ledger={castLedgerResult.result.power_ledger}
                      />
                      <CastPowerRows
                        parts={castLedgerResult.result.technique_result?.power_parts}
                        total={castLedgerResult.result.technique_result?.power_total}
                        testId="cast-power"
                      />
                      <ActionResultNotes technique={castLedgerResult.result.technique_result} />
                      <ContainmentPanel
                        technique={castLedgerResult.result.technique_result}
                        showPower={false}
                      />
                      <Button
                        size="sm"
                        className="w-full"
                        onClick={() => {
                          setCastLedgerResult(null);
                          setOpen(false);
                          setCastOpen(false);
                        }}
                      >
                        Done
                      </Button>
                    </div>
                  )}

                  {!castLedgerResult && characterId != null && (
                    <GiftCallUpRow
                      characterId={characterId}
                      initiatorPersonaId={initiatorPersonaId}
                    />
                  )}

                  {!castLedgerResult && isCastLoading && (
                    <p className="text-xs text-muted-foreground">Loading techniques...</p>
                  )}

                  {!castLedgerResult && !isCastLoading && castableTechniques.length === 0 && (
                    <p className="text-xs text-muted-foreground">No castable techniques.</p>
                  )}

                  {!castLedgerResult && !isCastLoading && castableTechniques.length > 0 && (
                    <div className="space-y-1">
                      {castableTechniques.map((tech) => {
                        const isSelected = selectedTechnique?.id === tech.id;
                        return (
                          <button
                            key={tech.id}
                            type="button"
                            onClick={() => handleTechniqueSelect(tech)}
                            className={`flex w-full flex-col gap-0.5 rounded px-2 py-1 text-left text-xs hover:bg-muted/50 ${
                              isSelected ? 'bg-muted font-semibold ring-1 ring-primary/40' : ''
                            }`}
                          >
                            <span className="flex w-full items-center justify-between">
                              <span className="flex items-center gap-1">
                                {tech.hostile && (
                                  <AlertTriangle
                                    aria-label="Hostile: may trigger combat"
                                    className="h-3 w-3 shrink-0 text-amber-400"
                                  />
                                )}
                                {tech.name}
                              </span>
                              <span className="ml-2 shrink-0 text-muted-foreground">
                                {tech.cast_preview?.effective_anima_cost ?? tech.anima_cost} anima
                              </span>
                            </span>
                            <TechniqueEffectSummaryDisplay
                              summary={tech.effect_summary}
                              variant="compact"
                            />
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {!castLedgerResult && selectedTechnique && (
                    <div className="space-y-2 rounded border border-muted p-2">
                      <p className="text-xs font-medium">{selectedTechnique.name}</p>

                      {selectedTechnique.description && (
                        <p className="text-xs text-muted-foreground">
                          {selectedTechnique.description}
                        </p>
                      )}

                      <TechniqueEffectSummaryDisplay
                        summary={selectedTechnique.effect_summary}
                        variant="full"
                      />

                      {selectedTechnique.cast_preview && (
                        <div className="space-y-0.5">
                          <p className="text-xs text-muted-foreground">
                            Cost: {selectedTechnique.cast_preview.effective_anima_cost} anima
                          </p>
                          <SurroundingsLines
                            lines={surroundingsForPick(
                              selectedTechnique.cast_preview.surroundings ?? [],
                              resonanceOptions,
                              chosenResonanceId
                            )}
                          />
                        </div>
                      )}

                      <TechniqueFormPicker
                        technique={selectedTechnique}
                        choice={selectedForm}
                        onSelect={handleFormSelect}
                      />

                      <CastResonancePicker
                        options={resonanceOptions}
                        selectedId={chosenResonanceId}
                        onSelect={handleResonanceSelect}
                        disabled={performCast.isPending}
                      />

                      {selectedTechnique.hostile && (
                        <p className="flex items-center gap-1 text-xs text-amber-500">
                          <AlertTriangle className="h-3 w-3 shrink-0" />
                          Hostile: casting at another character may start combat.
                        </p>
                      )}

                      {selectedTechnique.reactive_anima_cost != null && (
                        <label className="flex items-center gap-2 rounded-md border border-amber-500/60 bg-amber-950/40 px-2 py-1.5 text-xs">
                          <input
                            type="checkbox"
                            data-testid="cast-ward-soulfray-toggle"
                            checked={castWardSoulfrayAccepted}
                            onChange={(e) => setCastWardSoulfrayAccepted(e.target.checked)}
                            disabled={performCast.isPending}
                          />
                          <span>
                            Hold this ward into Soulfray (fee{' '}
                            {selectedTechnique.reactive_anima_cost} anima per fire)
                          </span>
                        </label>
                      )}

                      {/* Target selector — driven by target_spec.cardinality (#1321) */}
                      {(() => {
                        const cardinality =
                          selectedTechnique.target_spec?.cardinality ??
                          selectedTechnique.target_type;
                        if (cardinality === 'self') {
                          // SELF: no picker — cast resolves on the caster.
                          return (
                            <p className="text-xs text-muted-foreground">Targets: self (auto)</p>
                          );
                        }
                        if (cardinality === 'area') {
                          // AREA: backend auto-expands; no picker needed.
                          return (
                            <p className="text-xs text-muted-foreground">
                              Targets: all eligible in scene (area cast)
                            </p>
                          );
                        }
                        if (cardinality === 'filtered_group') {
                          // FILTERED_GROUP: multi-select via TargetPicker.
                          const chosenNames = castTargetPersonaIds
                            .map((id) => candidates.find((c) => c.id === id)?.name)
                            .filter(Boolean)
                            .join(', ');
                          return (
                            <div className="flex items-center gap-1">
                              <span className="text-xs text-muted-foreground">Targets:</span>
                              <button
                                type="button"
                                onClick={() => setCastPickingTarget(true)}
                                className={`rounded px-2 py-0.5 text-xs ${
                                  castTargetPersonaIds.length > 0 || castPickingTarget
                                    ? 'bg-primary text-primary-foreground'
                                    : 'hover:bg-muted/50'
                                }`}
                              >
                                {castTargetPersonaIds.length > 0 ? chosenNames : 'Choose targets…'}
                              </button>
                            </div>
                          );
                        }
                        // Default: SINGLE — original Self/Room + single persona picker.
                        return (
                          <div className="flex items-center gap-1">
                            <span className="text-xs text-muted-foreground">Target:</span>
                            <button
                              type="button"
                              onClick={() => {
                                setCastTargetPersonaId(null);
                              }}
                              className={`rounded px-2 py-0.5 text-xs ${
                                castTargetPersonaId === null && !castPickingTarget
                                  ? 'bg-primary text-primary-foreground'
                                  : 'hover:bg-muted/50'
                              }`}
                            >
                              Self / Room
                            </button>
                            <button
                              type="button"
                              onClick={() => setCastPickingTarget(true)}
                              className={`rounded px-2 py-0.5 text-xs ${
                                castTargetPersonaId !== null || castPickingTarget
                                  ? 'bg-primary text-primary-foreground'
                                  : 'hover:bg-muted/50'
                              }`}
                            >
                              {castTargetPersonaId !== null
                                ? (candidates.find((c) => c.id === castTargetPersonaId)?.name ??
                                  'Persona')
                                : 'Choose persona…'}
                            </button>
                          </div>
                        );
                      })()}

                      {/* The Context of the cast's roll (#5381). The thread pull, an optional
                          resonance surge on this cast, sits in it with the goal, the like or
                          struggle and the reverie. */}
                      <CheckContext
                        characterId={characterId}
                        value={checkContext}
                        onChange={setCheckContext}
                        disabled={performCast.isPending}
                        defaultOpen
                      >
                        {pull.pullsContext && characterId !== null && (
                          <ContextField label="Thread">
                            <ThreadPullPicker
                              characterSheetId={characterId}
                              actionContext={pull.pullsContext}
                              selectedPulls={pull.selectedPulls}
                              onPullsChange={pull.handlePullsChange}
                              showInapplicable={pull.showInapplicable}
                              onToggleInapplicable={pull.setShowInapplicable}
                              onAutoRevertNotice={pull.setPullNotice}
                              balanceByResonanceId={pull.balanceByResonanceId}
                              payers={pull.payerPicks}
                              onPayerChange={pull.setPayer}
                              onPayerResolve={pull.resolvePayer}
                            />
                            {pull.pullNotice && (
                              <p className="mt-1 text-xs text-amber-400">{pull.pullNotice}</p>
                            )}
                          </ContextField>
                        )}

                        {/* Strain (#4736): the scene cast has no anima strain control, so
                            the pull's resonance burn is its whole Strain area. */}
                        {pull.pullTier !== null &&
                          (pull.burnPreview?.available || pull.castPower) && (
                            <div
                              className="space-y-1 border-t border-border/50 pt-2"
                              data-testid="cast-strain"
                            >
                              <span className="text-xs font-medium">Strain</span>
                              <PullBurnInput
                                preview={pull.burnPreview}
                                safe={pull.safeAmount}
                                power={pull.castPower}
                                held={pull.heldResonances}
                                points={pull.burnPoints}
                                onChange={pull.setBurnPoint}
                                tier={pull.pullTier}
                              />
                            </div>
                          )}
                      </CheckContext>

                      {selectedTechnique.cast_preview?.soulfray_warning && (
                        <SoulfrayAcceptGate
                          warning={selectedTechnique.cast_preview.soulfray_warning}
                          techniqueName={selectedTechnique.name}
                          animaCost={selectedTechnique.cast_preview.effective_anima_cost}
                          accepted={castShortfallAccepted}
                          onAcceptChange={setCastShortfallAccepted}
                          disabled={performCast.isPending}
                          testId="cast-shortfall-gate"
                          checkboxTestId="cast-shortfall-checkbox"
                        />
                      )}

                      <Button
                        size="sm"
                        className="w-full"
                        disabled={
                          performCast.isPending ||
                          initiatorPersonaId === null ||
                          (!!selectedTechnique.cast_preview?.soulfray_warning &&
                            !castShortfallAccepted) ||
                          ((selectedTechnique.target_spec?.cardinality ??
                            selectedTechnique.target_type) === 'filtered_group' &&
                            castTargetPersonaIds.length === 0)
                        }
                        onClick={handleCastCommit}
                      >
                        {performCast.isPending ? 'Casting…' : `Cast ${selectedTechnique.name}`}
                      </Button>
                      {performCast.isError && (
                        <p className="mt-1 text-xs text-destructive" role="alert">
                          {extractErrorMessage(performCast.error)}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </PopoverContent>
      </Popover>

      {targetingAction && targetingAction.target_spec && (
        <TargetPicker
          spec={targetingAction.target_spec}
          card={targetingAction.check_card}
          actionName={targetingAction.display_name}
          candidates={candidates}
          onConfirm={handleTargetConfirm}
          onCancel={handleTargetCancel}
        />
      )}

      {boonAskState && initiatorPersonaId !== null && (
        <BoonAskForm
          targetPersonaId={boonAskState.targetId}
          targetName={candidates.find((c) => c.id === boonAskState.targetId)?.name}
          initiatorPersonaId={initiatorPersonaId}
          onConfirm={handleBoonConfirm}
          onCancel={() => setBoonAskState(null)}
        />
      )}

      {castPickingTarget && selectedTechnique && (
        <TargetPicker
          spec={
            selectedTechnique.target_spec ?? {
              kind: 'persona',
              cardinality: 'single',
              filters: {
                in_same_scene: true,
                exclude_self: false,
                must_be_conscious: false,
              },
            }
          }
          candidates={candidates}
          onConfirm={handleCastTargetConfirm}
          onCancel={handleCastTargetCancel}
        />
      )}
    </div>
  );
}
