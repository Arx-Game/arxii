/**
 * GMAdjudicationPanel — the web home for the GM adjudication toolkit (#3070).
 *
 * Before this panel, the only way to call a check, hand out an award, apply a
 * condition, or place a situation/challenge from the browser was to type
 * `gm ...` into the scene composer — which poses it to the room as IC text
 * instead of running the action. This panel dispatches the SAME
 * prerequisite-gated REGISTRY actions telnet's `gm`/`stage situation` commands
 * already use (`gm_invoke_check`, `gm_award_progression`, `gm_apply_condition`,
 * `set_situation`, `place_challenge`, `summon_player` — #3071,
 * `gm_trigger_dramatic_beat` — #3387) directly over the generic REST dispatch seam
 * (`useDispatchPlayerAction` -> `POST /api/actions/characters/{id}/dispatch/`),
 * mirroring `PersonaContextMenu.tsx`'s `challenge`/`identify` items — these
 * actions carry no `ActionTemplate`. `get_player_actions` lists one for each tab only
 * to say which tools the server would accept.
 *
 * The panel is for whoever `scene.viewer_can_gm` names (staff, the scene's own
 * GM, or its owner). Which tabs it shows is the server's answer
 * (`useGMToolTabs`): the character's available actions list each GM tool whose
 * own prerequisites accept them, so no GM level is written here. A tab with no
 * entry is left out, and with no tab there is no panel.
 *
 * Targets are the scene's own participants (`scene.personas`), keyed by
 * `character_sheet` — a `CharacterSheet`'s pk equals its owning `ObjectDB`'s
 * pk (shared-pk O2O), so that id is exactly what `gm_invoke_check`/
 * `gm_award_progression`/`gm_apply_condition`/`summon_player`'s `target` kwarg
 * expects (resolved server-side by `_resolve_gm_target`, `actions/definitions/
 * gm_adjudication.py`). `set_situation`/`place_challenge` act on the GM's own
 * room instead (`target_type=SELF`) and so have no target picker. Summon can
 * only reach a scene participant from this picker today (#3071) — an
 * arbitrary off-scene target needs a global character-search affordance this
 * panel doesn't have yet; telnet's `gm summon <character>` has no such limit.
 *
 * #3431 rounds out web/telnet parity with four more tabs, all thin dispatches
 * over pre-existing telnet-only actions plus one new backend pair:
 * Grant Item (`grant_item`, `GrantItemAction` — `actions/definitions/items.py`),
 * Stage (`stage_prop`/`stage_property`, `actions/definitions/gm_props.py`, #2503),
 * Traps (`list_room_traps`/`arm_trap`/`gm_disarm_trap`, `actions/definitions/
 * traps.py`, #3002), and the Condition tab's new Remove mode
 * (`gm_remove_condition`/`gm_list_conditions`, `actions/definitions/
 * gm_adjudication.py` — the referee off-switch `GMApplyConditionAction` never
 * got; `gm_list_conditions` feeds the Remove picker since no ViewSet read
 * exposes a target's hidden active conditions to their GM).
 *
 * #3425 adds a Run Beat tab: `gm_list_runnable_beats` lists ENCOUNTER/
 * SITUATION beats runnable at the acting GM's currently-active episode, and
 * `run_beat` instantiates the selected one's authored session prep
 * (opponent lines / staged situation-challenge templates) into this scene,
 * setting `Scene.running_beat` (`actions/definitions/gm_story.py`).
 *
 * #3557 adds a `tabs` prop: during an active encounter SceneDetailPage mounts
 * this panel twice, once in CombatRail's GM tab with COMBAT_GM_TOOL_TABS and
 * once in the folded header with NON_COMBAT_GM_TOOL_TABS, so every lever has
 * exactly one home while a fight is running. Tab bodies are single-sourced
 * here; only the visible set differs per mount.
 */

import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { toastAfterWheel } from '@/checks/toastAfterWheel';
import { useNavigate } from 'react-router-dom';
import { useActiveCharacterId } from '@/gm-adjudication/useActiveCharacterId';
import { useDispatchPlayerAction } from '@/combat/queries';
import { useAvailableActionsQuery } from '../actionQueries';
import { GM_TOOL_ACTION_KEYS } from '@/combat/roundActionHelpers';
import { isDispatchFailure } from '@/combat/types';
import type { DispatchResult } from '@/combat/types';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Label } from '@/components/ui/label';
import { plainName } from '@/lib/titleCase';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { SituationFinder } from '@/gm-adjudication/SituationFinder';
import type { SceneDetail, ScenePersona } from '../types';
import {
  useCheckTypeCatalog,
  useConditionTemplateCatalog,
  useSituationTemplateCatalog,
  useChallengeTemplateCatalog,
  useItemTemplateCatalog,
} from '@/gm-adjudication/queries';
import { CheckCallPicker } from '@/checks/CheckCallPicker';
import { useDifficultyWords } from '@/checks/queries';
import { AWARD_KINDS } from '@/gm-adjudication/types';
import type {
  ActiveConditionEntry,
  AwardKind,
  RoomTrapEntry,
  RunnableBeatEntry,
} from '@/gm-adjudication/types';

const SELECT_CLASS =
  'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50';

function reportResult(result: DispatchResult, fallbackSuccess: string): void {
  if (isDispatchFailure(result)) {
    toast.error(result.message ?? 'The action was refused.');
    return;
  }
  toastAfterWheel(() => toast.success(result.message ?? fallbackSuccess));
}

// ---------------------------------------------------------------------------
// Participant picker — shared by the target-taking tabs (Check/Award/Condition)
// ---------------------------------------------------------------------------

interface ParticipantPickerProps {
  personas: ScenePersona[];
  targetCharacterId: number | null;
  onChange: (characterId: number | null) => void;
}

function ParticipantPicker({ personas, targetCharacterId, onChange }: ParticipantPickerProps) {
  const withCharacter = personas.filter((p) => p.character_sheet != null);
  return (
    <div className="space-y-1">
      <Label htmlFor="gm-adjudication-target">Target</Label>
      <select
        id="gm-adjudication-target"
        className={SELECT_CLASS}
        value={targetCharacterId ?? ''}
        onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
        data-testid="gm-adjudication-target-select"
      >
        <option value="">Select a participant…</option>
        {withCharacter.map((p) => (
          <option key={p.id} value={p.character_sheet as number}>
            {p.name}
          </option>
        ))}
      </select>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Call Check tab
// ---------------------------------------------------------------------------

interface TabProps {
  characterId: number;
  targetCharacterId: number | null;
}

/**
 * Toggle button for the collapsible catalog browser (#3564) - each host
 * keeps its own open/closed state so the tab doesn't grow by default.
 */
function FinderToggle({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      data-testid="finder-toggle"
      aria-expanded={open}
      onClick={onToggle}
    >
      {open ? 'Hide the catalog' : 'Browse the catalog'}
    </Button>
  );
}

function CallCheckTab({
  characterId,
  targetCharacterId,
  runningRisk,
  sceneId,
}: TabProps & {
  runningRisk: string | null;
  sceneId: number;
}) {
  const [search, setSearch] = useState('');
  const [checkTypeId, setCheckTypeId] = useState<number | null>(null);
  const [difficulty, setDifficulty] = useState('normal');
  const { data: words = [] } = useDifficultyWords();
  const [shiftKind, setShiftKind] = useState<'' | 'edge' | 'setback'>('');
  const [shiftReason, setShiftReason] = useState('');
  const [finderOpen, setFinderOpen] = useState(false);
  const { data: checkTypes = [] } = useCheckTypeCatalog(search, true);
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit = targetCharacterId !== null && checkTypeId !== null && !dispatch.isPending;

  function handleSubmit() {
    if (!canSubmit) return;
    const kwargs: Record<string, unknown> = {
      target: targetCharacterId,
      check_type_ref: checkTypeId,
      difficulty,
    };
    if (shiftKind === 'edge') kwargs.edge_reason = shiftReason;
    if (shiftKind === 'setback') kwargs.setback_reason = shiftReason;
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'gm_invoke_check' }, kwargs })
      .then((result) => reportResult(result, 'Check invoked.'))
      .catch(() => toast.error('Could not invoke the check.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-check-tab">
      <FinderToggle open={finderOpen} onToggle={() => setFinderOpen((v) => !v)} />
      {finderOpen && (
        <SituationFinder
          risk={runningRisk}
          characterId={characterId}
          actions={{
            check: {
              label: 'Use this check',
              onSelect: (check, band) => {
                setCheckTypeId(check.id);
                setSearch(check.name);
                if (band && words.some((entry) => entry.key === band)) {
                  setDifficulty(band);
                }
              },
            },
          }}
        />
      )}
      <div className="space-y-1">
        <Label htmlFor="gm-check-search">Check</Label>
        <Input
          id="gm-check-search"
          placeholder="Search the check catalog…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          className={SELECT_CLASS}
          value={checkTypeId ?? ''}
          onChange={(e) => setCheckTypeId(e.target.value ? Number(e.target.value) : null)}
          data-testid="gm-check-type-select"
        >
          <option value="">Select a check…</option>
          {checkTypes.map((ct) => (
            <option key={ct.id} value={ct.id}>
              {plainName(ct.name)}
              {ct.trait_summary ? ` (${ct.trait_summary})` : ''}
            </option>
          ))}
        </select>
      </div>
      <CheckCallPicker
        sceneId={sceneId}
        checkTypeId={checkTypeId}
        targetIds={targetCharacterId !== null ? [targetCharacterId] : []}
        value={difficulty}
        onChange={setDifficulty}
      />
      <div className="space-y-1">
        <Label htmlFor="gm-check-shift">Shift</Label>
        <select
          id="gm-check-shift"
          className={SELECT_CLASS}
          value={shiftKind}
          onChange={(e) => setShiftKind(e.target.value as '' | 'edge' | 'setback')}
        >
          <option value="">No shift</option>
          <option value="edge">Edge (one band easier)</option>
          <option value="setback">Setback (one band harder)</option>
        </select>
        {shiftKind !== '' && (
          <Input
            placeholder="Reason"
            value={shiftReason}
            onChange={(e) => setShiftReason(e.target.value)}
            data-testid="gm-check-shift-reason"
          />
        )}
      </div>
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-check-submit">
        {dispatch.isPending ? 'Invoking…' : 'Invoke Check'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Call For Check tab (#3295) — JUNIOR+ GM, room-visible prompt, targets answer
// themselves. Distinct from Call Check above (SENIOR-only ad-hoc invocation,
// #2118): this never rolls anything itself.
// ---------------------------------------------------------------------------

function CallForCheckTab({
  characterId,
  personas,
  sceneId,
}: {
  characterId: number;
  personas: ScenePersona[];
  sceneId: number;
}) {
  const [search, setSearch] = useState('');
  const [checkTypeId, setCheckTypeId] = useState<number | null>(null);
  const [difficulty, setDifficulty] = useState('normal');
  const [targetIds, setTargetIds] = useState<number[]>([]);
  const { data: checkTypes = [] } = useCheckTypeCatalog(search, true);
  const dispatch = useDispatchPlayerAction(characterId);

  const withCharacter = personas.filter((p) => p.character_sheet != null);
  const canSubmit = checkTypeId !== null && targetIds.length > 0 && !dispatch.isPending;

  function toggleTarget(id: number) {
    setTargetIds((prev) => (prev.includes(id) ? prev.filter((t) => t !== id) : [...prev, id]));
  }

  function handleSubmit() {
    if (!canSubmit) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'call_for_check' },
        kwargs: { check_type_ref: checkTypeId, difficulty, targets: targetIds },
      })
      .then((result) => reportResult(result, 'Check called.'))
      .catch(() => toast.error('Could not call that check.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-callforcheck-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-callforcheck-search">Check</Label>
        <Input
          id="gm-callforcheck-search"
          placeholder="Search the check catalog…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          className={SELECT_CLASS}
          value={checkTypeId ?? ''}
          onChange={(e) => setCheckTypeId(e.target.value ? Number(e.target.value) : null)}
          data-testid="gm-callforcheck-type-select"
        >
          <option value="">Select a check…</option>
          {checkTypes.map((ct) => (
            <option key={ct.id} value={ct.id}>
              {plainName(ct.name)}
              {ct.trait_summary ? ` (${ct.trait_summary})` : ''}
            </option>
          ))}
        </select>
      </div>
      <div className="space-y-1">
        <Label>Who</Label>
        <div className="space-y-1 rounded-md border p-2" data-testid="gm-callforcheck-targets">
          {withCharacter.map((p) => (
            <label key={p.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={targetIds.includes(p.character_sheet as number)}
                onChange={() => toggleTarget(p.character_sheet as number)}
              />
              {p.name}
            </label>
          ))}
        </div>
      </div>
      <CheckCallPicker
        sceneId={sceneId}
        checkTypeId={checkTypeId}
        targetIds={targetIds}
        value={difficulty}
        onChange={setDifficulty}
      />
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-callforcheck-submit">
        {dispatch.isPending ? 'Calling…' : 'Call'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Award tab
// ---------------------------------------------------------------------------

function AwardTab({ characterId, targetCharacterId }: TabProps) {
  const [kind, setKind] = useState<AwardKind>('xp');
  const [amount, setAmount] = useState('');
  const [description, setDescription] = useState('');
  const [traitRef, setTraitRef] = useState('');
  const [orgRef, setOrgRef] = useState('');
  const [techniqueRef, setTechniqueRef] = useState('');
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit = targetCharacterId !== null && !dispatch.isPending;

  function handleSubmit() {
    if (!canSubmit) return;
    const kwargs: Record<string, unknown> = {
      target: targetCharacterId,
      award_type: kind,
      description: description || undefined,
    };
    if (kind === 'xp' || kind === 'development') kwargs.amount = Number(amount);
    if (kind === 'development' || kind === 'stat') kwargs.trait_ref = traitRef;
    if (kind === 'favor_token') kwargs.org_ref = orgRef;
    if (kind === 'technique') kwargs.technique_ref = techniqueRef;
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'gm_award_progression' }, kwargs })
      .then((result) => reportResult(result, 'Award granted.'))
      .catch(() => toast.error('Could not grant the award.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-award-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-award-kind">Award kind</Label>
        <select
          id="gm-award-kind"
          className={SELECT_CLASS}
          value={kind}
          onChange={(e) => setKind(e.target.value as AwardKind)}
        >
          {AWARD_KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </div>
      {(kind === 'xp' || kind === 'development') && (
        <div className="space-y-1">
          <Label htmlFor="gm-award-amount">Amount</Label>
          <Input
            id="gm-award-amount"
            type="number"
            min={1}
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </div>
      )}
      {(kind === 'development' || kind === 'stat') && (
        <div className="space-y-1">
          <Label htmlFor="gm-award-trait">Trait</Label>
          <Input
            id="gm-award-trait"

            value={traitRef}
            onChange={(e) => setTraitRef(e.target.value)}
          />
        </div>
      )}
      {kind === 'favor_token' && (
        <div className="space-y-1">
          <Label htmlFor="gm-award-org">Organization</Label>
          <Input
            id="gm-award-org"

            value={orgRef}
            onChange={(e) => setOrgRef(e.target.value)}
          />
        </div>
      )}
      {kind === 'technique' && (
        <div className="space-y-1">
          <Label htmlFor="gm-award-technique">Technique</Label>
          <Input
            id="gm-award-technique"

            value={techniqueRef}
            onChange={(e) => setTechniqueRef(e.target.value)}
          />
        </div>
      )}
      <div className="space-y-1">
        <Label htmlFor="gm-award-description">Description</Label>
        <Input
          id="gm-award-description"

          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-award-submit">
        {dispatch.isPending ? 'Granting…' : 'Grant Award'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Condition tab
// ---------------------------------------------------------------------------

function ConditionTab({ characterId, targetCharacterId }: TabProps) {
  const [mode, setMode] = useState<'apply' | 'remove'>('apply');
  const [conditionName, setConditionName] = useState('');
  const [severity, setSeverity] = useState('');
  const [durationRounds, setDurationRounds] = useState('');
  const [note, setNote] = useState('');
  const [activeConditions, setActiveConditions] = useState<ActiveConditionEntry[]>([]);
  const [removeConditionName, setRemoveConditionName] = useState('');
  const [removeReason, setRemoveReason] = useState('');
  const { data: conditions = [] } = useConditionTemplateCatalog(mode === 'apply');
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit = targetCharacterId !== null && conditionName !== '' && !dispatch.isPending;
  const canQuickApply = targetCharacterId !== null && !dispatch.isPending;

  // Remove mode: fetch the target's active instances via gm_list_conditions (#3431)
  // whenever the picker opens on a target — there is no ViewSet read for this
  // (CharacterConditionsViewSet.observed hides fiat-applied hidden conditions from
  // the GM who applied them), so the picker is fed by a registry dispatch, not a query.
  useEffect(() => {
    if (mode !== 'remove' || targetCharacterId === null) {
      setActiveConditions([]);
      setRemoveConditionName('');
      return;
    }
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_list_conditions' },
        kwargs: { target: targetCharacterId },
      })
      .then((result) => {
        if (isDispatchFailure(result)) {
          toast.error(result.message ?? 'Could not list active conditions.');
          setActiveConditions([]);
          return;
        }
        const data = result.data as { conditions?: ActiveConditionEntry[] } | null | undefined;
        setActiveConditions(data?.conditions ?? []);
      })
      .catch(() => toast.error('Could not list active conditions.'));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, targetCharacterId]);

  const canRemove =
    targetCharacterId !== null &&
    removeConditionName !== '' &&
    removeReason.trim() !== '' &&
    !dispatch.isPending;

  function handleRemove() {
    if (!canRemove) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_remove_condition' },
        kwargs: {
          target: targetCharacterId,
          condition: removeConditionName,
          reason: removeReason.trim(),
        },
      })
      .then((result) => {
        reportResult(result, 'Condition removed.');
        if (!isDispatchFailure(result)) {
          setActiveConditions((prev) => prev.filter((c) => c.name !== removeConditionName));
          setRemoveConditionName('');
          setRemoveReason('');
        }
      })
      .catch(() => toast.error('Could not remove the condition.'));
  }

  function handleSubmit() {
    if (!canSubmit) return;
    const kwargs: Record<string, unknown> = {
      target: targetCharacterId,
      condition_ref: conditionName,
      note: note || undefined,
    };
    if (severity) kwargs.severity = Number(severity);
    if (durationRounds) kwargs.duration_rounds = Number(durationRounds);
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'gm_apply_condition' }, kwargs })
      .then((result) => reportResult(result, 'Condition applied.'))
      .catch(() => toast.error('Could not apply the condition.'));
  }

  // Quick Edge/Setback (#3387) — one-click round-scoped nudge. Dispatches the
  // same gm_apply_condition seam with only target/condition_ref set, letting
  // severity/duration fall back to the authored template defaults.
  function quickApply(name: 'Edge' | 'Setback') {
    if (!canQuickApply) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_apply_condition' },
        kwargs: { target: targetCharacterId, condition_ref: name },
      })
      .then((result) => reportResult(result, `${name} applied.`))
      .catch(() => toast.error(`Could not apply ${name}.`));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-condition-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-condition-mode">Mode</Label>
        <select
          id="gm-condition-mode"
          className={SELECT_CLASS}
          value={mode}
          onChange={(e) => setMode(e.target.value as 'apply' | 'remove')}
          data-testid="gm-condition-mode-select"
        >
          <option value="apply">Apply</option>
          <option value="remove">Remove</option>
        </select>
      </div>
      {mode === 'apply' ? (
        <>
          <div className="flex gap-2">
            <Button
              variant="outline"
              disabled={!canQuickApply}
              onClick={() => quickApply('Edge')}
              data-testid="gm-condition-quick-edge"
            >
              Quick Edge
            </Button>
            <Button
              variant="outline"
              disabled={!canQuickApply}
              onClick={() => quickApply('Setback')}
              data-testid="gm-condition-quick-setback"
            >
              Quick Setback
            </Button>
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-select">Condition</Label>
            <select
              id="gm-condition-select"
              className={SELECT_CLASS}
              value={conditionName}
              onChange={(e) => setConditionName(e.target.value)}
              data-testid="gm-condition-select"
            >
              <option value="">Select a condition…</option>
              {conditions.map((c) => (
                <option key={c.id} value={c.name}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-severity">Severity (optional)</Label>
            <Input
              id="gm-condition-severity"
              type="number"
              min={1}
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-duration">Duration in rounds (optional)</Label>
            <Input
              id="gm-condition-duration"
              type="number"
              min={1}
              value={durationRounds}
              onChange={(e) => setDurationRounds(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-note">Note (no mechanical effect)</Label>
            <Input
              id="gm-condition-note"

              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </div>
          <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-condition-submit">
            {dispatch.isPending ? 'Applying…' : 'Apply Condition'}
          </Button>
        </>
      ) : (
        <>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-remove-select">Active condition</Label>
            <select
              id="gm-condition-remove-select"
              className={SELECT_CLASS}
              value={removeConditionName}
              onChange={(e) => setRemoveConditionName(e.target.value)}
              data-testid="gm-condition-remove-select"
            >
              <option value="">Select an active condition…</option>
              {activeConditions.map((c) => (
                <option key={c.id} value={c.name}>
                  {c.name} (severity {c.severity})
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-condition-remove-reason">Reason</Label>
            <Input
              id="gm-condition-remove-reason"

              value={removeReason}
              onChange={(e) => setRemoveReason(e.target.value)}
              data-testid="gm-condition-remove-reason"
            />
          </div>
          <Button
            disabled={!canRemove}
            onClick={handleRemove}
            data-testid="gm-condition-remove-submit"
          >
            {dispatch.isPending ? 'Removing…' : 'Remove Condition'}
          </Button>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Situation / Challenge placement tab — acts on the GM's own room, no target
// ---------------------------------------------------------------------------

function SituationTab({
  characterId,
  runningRisk,
}: {
  characterId: number;
  runningRisk: string | null;
}) {
  const [placementKind, setPlacementKind] = useState<'situation' | 'challenge'>('situation');
  const [situationId, setSituationId] = useState<number | null>(null);
  const [challengeId, setChallengeId] = useState<number | null>(null);
  const [targetObjectName, setTargetObjectName] = useState('');
  const [shiftKind, setShiftKind] = useState<'' | 'edge' | 'setback'>('');
  const [shiftReason, setShiftReason] = useState('');
  const [finderOpen, setFinderOpen] = useState(false);
  const { data: situations = [] } = useSituationTemplateCatalog(placementKind === 'situation');
  const { data: challenges = [] } = useChallengeTemplateCatalog(placementKind === 'challenge');
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit =
    !dispatch.isPending &&
    (placementKind === 'situation'
      ? situationId !== null
      : challengeId !== null && targetObjectName.trim() !== '');

  function placeSituation(id: number | null) {
    if (id === null || dispatch.isPending) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'set_situation' },
        kwargs: { situation_template_id: id },
      })
      .then((result) => reportResult(result, 'Situation placed.'))
      .catch(() => toast.error('Could not place the situation.'));
  }

  function placeChallenge(id: number | null) {
    if (id === null || dispatch.isPending) return;
    const kwargs: Record<string, unknown> = {
      challenge_template_id: id,
      target_object_name: targetObjectName.trim(),
    };
    if (shiftKind === 'edge') kwargs.edge_reason = shiftReason;
    if (shiftKind === 'setback') kwargs.setback_reason = shiftReason;
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'place_challenge' }, kwargs })
      .then((result) => reportResult(result, 'Challenge placed.'))
      .catch(() => toast.error('Could not place the challenge.'));
  }

  function handleSubmit() {
    if (!canSubmit) return;
    if (placementKind === 'situation') {
      placeSituation(situationId);
      return;
    }
    placeChallenge(challengeId);
  }

  const renderDispatch = () => {
    if (dispatch.isPending) {
      return 'Placing…';
    }
    if (placementKind === 'situation') {
      return 'Place Situation';
    }
    return 'Place Challenge';
  };

  return (
    <div className="space-y-3" data-testid="gm-adjudication-situation-tab">
      <FinderToggle open={finderOpen} onToggle={() => setFinderOpen((v) => !v)} />
      {finderOpen && (
        <SituationFinder
          risk={runningRisk}
          characterId={characterId}
          actions={{
            template: {
              label: 'Place',
              onSelect: (t) => {
                setPlacementKind('situation');
                setSituationId(t.id);
                placeSituation(t.id);
              },
            },
            challenge: {
              label: 'Place',
              onSelect: (c) => {
                setPlacementKind('challenge');
                setChallengeId(c.id);
                placeChallenge(c.id);
              },
            },
          }}
        />
      )}
      <div className="space-y-1">
        <Label htmlFor="gm-placement-kind">Placement kind</Label>
        <select
          id="gm-placement-kind"
          className={SELECT_CLASS}
          value={placementKind}
          onChange={(e) => setPlacementKind(e.target.value as 'situation' | 'challenge')}
        >
          <option value="situation">Whole Situation</option>
          <option value="challenge">Single Challenge</option>
        </select>
      </div>
      {placementKind === 'situation' ? (
        <div className="space-y-1">
          <Label htmlFor="gm-situation-select">Situation</Label>
          <select
            id="gm-situation-select"
            className={SELECT_CLASS}
            value={situationId ?? ''}
            onChange={(e) => setSituationId(e.target.value ? Number(e.target.value) : null)}
            data-testid="gm-situation-select"
          >
            <option value="">Select a situation…</option>
            {situations.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      ) : (
        <>
          <div className="space-y-1">
            <Label htmlFor="gm-challenge-select">Challenge</Label>
            <select
              id="gm-challenge-select"
              className={SELECT_CLASS}
              value={challengeId ?? ''}
              onChange={(e) => setChallengeId(e.target.value ? Number(e.target.value) : null)}
              data-testid="gm-challenge-select"
            >
              <option value="">Select a challenge…</option>
              {challenges.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-challenge-target-name">What embodies it</Label>
            <Input
              id="gm-challenge-target-name"

              value={targetObjectName}
              onChange={(e) => setTargetObjectName(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-challenge-shift">Shift</Label>
            <select
              id="gm-challenge-shift"
              className={SELECT_CLASS}
              value={shiftKind}
              onChange={(e) => setShiftKind(e.target.value as '' | 'edge' | 'setback')}
            >
              <option value="">No shift</option>
              <option value="edge">Edge (one band easier)</option>
              <option value="setback">Setback (one band harder)</option>
            </select>
            {shiftKind !== '' && (
              <Input
                placeholder="Reason"
                value={shiftReason}
                onChange={(e) => setShiftReason(e.target.value)}
              />
            )}
          </div>
        </>
      )}
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-situation-submit">
        {renderDispatch()}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Dramatic Beat tab (#3387) — SENIOR-gated manual apply_dramatic_surge trigger.
// Server-side Prerequisite enforces the trust tier; the tab itself carries no
// client-side gate, mirroring every other tab in this panel.
// ---------------------------------------------------------------------------

function DramaticBeatTab({ characterId, targetCharacterId }: TabProps) {
  const [reason, setReason] = useState('');
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit = targetCharacterId !== null && reason.trim() !== '' && !dispatch.isPending;

  function handleSubmit() {
    if (!canSubmit) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_trigger_dramatic_beat' },
        kwargs: { target: targetCharacterId, reason: reason.trim() },
      })
      .then((result) => reportResult(result, 'Dramatic beat triggered.'))
      .catch(() => toast.error('Could not trigger the dramatic beat.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-dramaticbeat-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-dramaticbeat-reason">Reason</Label>
        <Input
          id="gm-dramaticbeat-reason"

          value={reason}
          onChange={(e) => setReason(e.target.value)}
          data-testid="gm-dramaticbeat-reason"
        />
      </div>
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-dramaticbeat-submit">
        {dispatch.isPending ? 'Triggering…' : 'Trigger Dramatic Beat'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Summon tab (#3071)
// ---------------------------------------------------------------------------

function SummonTab({ characterId, targetCharacterId }: TabProps) {
  const dispatch = useDispatchPlayerAction(characterId);
  const canSubmit = targetCharacterId !== null && !dispatch.isPending;

  function handleSubmit() {
    if (!canSubmit) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'summon_player' },
        kwargs: { target: targetCharacterId },
      })
      .then((result) => reportResult(result, 'Invitation sent. They must accept it first.'))
      .catch(() => toast.error('Could not summon that character.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-summon-tab">
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-summon-submit">
        {dispatch.isPending ? 'Sending…' : 'Summon'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Grant Item tab (#3431) — dispatches `grant_item` (`GrantItemAction`,
// `actions/definitions/items.py:538`). Unlike every other tab, that action
// resolves its target by NAME (`actor.search(target_name, ...)`, a telnet-era
// convention — #2117) rather than by pk, so this reuses the panel's shared
// participant picker but sends the selected participant's display name, not
// their character id. No reason field: `GrantItemAction` consumes only
// `target_name`/`template_name`, and a field the server silently drops would
// mislead GMs into thinking provenance was recorded.
// ---------------------------------------------------------------------------

function GrantItemTab({
  characterId,
  targetCharacterId,
  personas,
}: TabProps & { personas: ScenePersona[] }) {
  const [search, setSearch] = useState('');
  const [templateName, setTemplateName] = useState('');
  const { data: templates = [] } = useItemTemplateCatalog(search, true);
  const dispatch = useDispatchPlayerAction(characterId);

  const targetName = personas.find((p) => p.character_sheet === targetCharacterId)?.name ?? '';
  const canSubmit = targetName !== '' && templateName !== '' && !dispatch.isPending;

  function handleSubmit() {
    if (!canSubmit) return;
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'grant_item' },
        kwargs: {
          target_name: targetName,
          template_name: templateName,
        },
      })
      .then((result) => reportResult(result, 'Item granted.'))
      .catch(() => toast.error('Could not grant the item.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-grantitem-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-grantitem-search">Item template</Label>
        <Input
          id="gm-grantitem-search"
          placeholder="Search item templates…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          className={SELECT_CLASS}
          value={templateName}
          onChange={(e) => setTemplateName(e.target.value)}
          data-testid="gm-grantitem-template-select"
        >
          <option value="">Select an item template…</option>
          {templates.map((t) => (
            <option key={t.id} value={t.name}>
              {t.name}
            </option>
          ))}
        </select>
      </div>
      <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-grantitem-submit">
        {dispatch.isPending ? 'Granting…' : 'Grant Item'}
      </Button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Stage tab (#3431, #2503) — two modes over `actions/definitions/gm_props.py`:
// prop = `stage_prop` (materialize a curated ItemTemplate in the GM's room, no
// target — `target_type=SELF`); property = `stage_property` (tag an object with
// a curated `Property`, free-text name resolved server-side by the action's own
// pk-or-name lookup, Decision 4 — no Property enumeration endpoint exists and
// this doesn't add one). "Target object" for property mode reuses the panel's
// shared participant picker (`targetCharacterId` -> `target_id`); leaving no
// participant selected tags the room itself (`StagePropertyAction`'s own
// actor.location fallback when neither `target`/`target_id` is supplied).
// ---------------------------------------------------------------------------

type StageMode = 'prop' | 'property' | 'present' | 'kindle';

interface SubstanceEntry {
  substance_id: number;
  label: string;
}

// "Present here" (#5018): the GM answers "is there shadow here?" with yes, for the rest of
// the scene. The list comes from `gm_list_substances`, the shape `gm_list_conditions` uses.
function StagePresentHere({ characterId }: { characterId: number }) {
  const dispatch = useDispatchPlayerAction(characterId);
  const [substances, setSubstances] = useState<SubstanceEntry[]>([]);
  const [marked, setMarked] = useState<SubstanceEntry[]>([]);
  const [chosen, setChosen] = useState('');

  function load() {
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'gm_list_substances' }, kwargs: {} })
      .then((result) => {
        const data = (result.data ?? {}) as {
          substances?: SubstanceEntry[];
          marked?: SubstanceEntry[];
        };
        setSubstances(data.substances ?? []);
        setMarked(data.marked ?? []);
      })
      .catch(() => toast.error('Could not load substances.'));
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps -- load once when the mode opens
  useEffect(load, [characterId]);

  function mark(substanceId: number, present: boolean) {
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'stage_substance' },
        kwargs: { substance: substanceId, present },
      })
      .then((result) => {
        reportResult(result, present ? 'Marked present.' : 'Mark removed.');
        load();
      })
      .catch(() => toast.error('Could not mark it.'));
  }

  return (
    <div className="space-y-2" data-testid="gm-stage-present-here">
      <div className="space-y-1">
        <Label htmlFor="gm-stage-substance">Substance</Label>
        <select
          id="gm-stage-substance"
          className={SELECT_CLASS}
          value={chosen}
          onChange={(e) => setChosen(e.target.value)}
          data-testid="gm-stage-substance-select"
        >
          <option value="">Select a substance…</option>
          {substances.map((entry) => (
            <option key={entry.substance_id} value={entry.substance_id}>
              {entry.label}
            </option>
          ))}
        </select>
      </div>
      <Button
        disabled={dispatch.isPending || chosen === ''}
        onClick={() => mark(Number(chosen), true)}
        data-testid="gm-stage-mark-present"
      >
        Mark present
      </Button>
      {marked.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-semibold">Marked in this scene</p>
          {marked.map((entry) => (
            <div key={entry.substance_id} className="flex items-center justify-between text-sm">
              <span>{entry.label}</span>
              <Button
                size="sm"
                variant="outline"
                disabled={dispatch.isPending}
                onClick={() => mark(entry.substance_id, false)}
              >
                Remove
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

interface KindleOptions {
  strengths: { rank: number; name: string }[];
  resonances: { id: number; name: string }[];
  kindled: { resonance_id: number; strength: number; by_viewer: boolean }[];
}

/** "(kindled by you)" for the viewer's own GM kindling, "(kindled by a GM)" for another's. */
function kindledLabel(row: KindleOptions['kindled'][number] | undefined): string {
  if (row === undefined) return '';
  return row.by_viewer ? ' (kindled by you)' : ' (kindled by a GM)';
}

// "Kindle" (#5124): the GM answers "is her Fury kindled?" with yes, for the rest of the scene.
// The target is the panel's shared participant picker; the resonances it lists are the ones
// that character holds, and the strengths are the words staff gave them. With nobody picked
// the target is everyone here (#5618): no `target_id` is sent, as for Property mode.
function StageKindle({
  characterId,
  targetCharacterId,
}: {
  characterId: number;
  targetCharacterId: number | null;
}) {
  const dispatch = useDispatchPlayerAction(characterId);
  const [options, setOptions] = useState<KindleOptions>({
    strengths: [],
    resonances: [],
    kindled: [],
  });
  const [resonanceId, setResonanceId] = useState('');
  const [strength, setStrength] = useState('');

  const targetKwargs = targetCharacterId === null ? {} : { target_id: targetCharacterId };

  function load() {
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_list_kindling' },
        kwargs: targetKwargs,
      })
      .then((result) => {
        const data = (result.data ?? {}) as Partial<KindleOptions>;
        setOptions({
          strengths: data.strengths ?? [],
          resonances: data.resonances ?? [],
          kindled: data.kindled ?? [],
        });
        setStrength((current) => current || String(data.strengths?.[0]?.rank ?? ''));
        // A pick the new target does not hold would stay live behind an empty box.
        setResonanceId((current) =>
          data.resonances?.some((entry) => String(entry.id) === current) ? current : ''
        );
      })
      .catch(() => toast.error('Could not load their resonances.'));
  }

  // eslint-disable-next-line react-hooks/exhaustive-deps -- reload when the target changes
  useEffect(load, [characterId, targetCharacterId]);

  function kindle() {
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'stage_kindle' },
        kwargs: {
          ...targetKwargs,
          resonance: resonanceId,
          ...(strength !== '' ? { strength } : {}),
        },
      })
      .then((result) => {
        reportResult(result, 'Kindled.');
        load();
      })
      .catch(() => toast.error('Could not kindle it.'));
  }

  return (
    <div className="space-y-2" data-testid="gm-stage-kindle">
      <div className="space-y-1">
        <Label htmlFor="gm-stage-kindle-resonance">Resonance</Label>
        <select
          id="gm-stage-kindle-resonance"
          className={SELECT_CLASS}
          value={resonanceId}
          onChange={(e) => setResonanceId(e.target.value)}
          data-testid="gm-stage-kindle-resonance"
        >
          <option value="">Select a resonance…</option>
          {options.resonances.map((entry) => (
            <option key={entry.id} value={entry.id}>
              {entry.name}
              {kindledLabel(options.kindled.find((row) => row.resonance_id === entry.id))}
            </option>
          ))}
        </select>
      </div>
      <div className="space-y-1">
        <Label htmlFor="gm-stage-kindle-strength">Strength</Label>
        <select
          id="gm-stage-kindle-strength"
          className={SELECT_CLASS}
          value={strength}
          onChange={(e) => setStrength(e.target.value)}
          data-testid="gm-stage-kindle-strength"
        >
          {options.strengths.map((entry) => (
            <option key={entry.rank} value={entry.rank}>
              {entry.name}
            </option>
          ))}
        </select>
      </div>
      <Button
        disabled={dispatch.isPending || resonanceId === ''}
        onClick={kindle}
        data-testid="gm-stage-kindle-submit"
      >
        {targetCharacterId === null ? 'Kindle for everyone here' : 'Kindle'}
      </Button>
    </div>
  );
}

function StageTab({ characterId, targetCharacterId }: TabProps) {
  const [mode, setMode] = useState<StageMode>('prop');
  const [search, setSearch] = useState('');
  const [templateName, setTemplateName] = useState('');
  const [propertyName, setPropertyName] = useState('');
  const [value, setValue] = useState('');
  const { data: templates = [] } = useItemTemplateCatalog(search, mode === 'prop');
  const dispatch = useDispatchPlayerAction(characterId);

  const canSubmit =
    !dispatch.isPending && (mode === 'prop' ? templateName !== '' : propertyName.trim() !== '');

  function handleSubmit() {
    if (!canSubmit) return;
    if (mode === 'prop') {
      dispatch
        .mutateAsync({
          ref: { backend: 'registry', registry_key: 'stage_prop' },
          kwargs: { item_template: templateName },
        })
        .then((result) => reportResult(result, 'Prop staged.'))
        .catch(() => toast.error('Could not stage the prop.'));
      return;
    }
    const kwargs: Record<string, unknown> = { property: propertyName.trim() };
    if (targetCharacterId !== null) kwargs.target_id = targetCharacterId;
    if (value) kwargs.value = Number(value);
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'stage_property' }, kwargs })
      .then((result) => reportResult(result, 'Property staged.'))
      .catch(() => toast.error('Could not stage the property.'));
  }

  const renderDispatch2 = () => {
    if (dispatch.isPending) {
      return 'Staging…';
    }
    if (mode === 'prop') {
      return 'Stage Prop';
    }
    return 'Stage Property';
  };

  return (
    <div className="space-y-3" data-testid="gm-adjudication-stage-tab">
      <div className="space-y-1">
        <Label htmlFor="gm-stage-mode">Mode</Label>
        <select
          id="gm-stage-mode"
          className={SELECT_CLASS}
          value={mode}
          onChange={(e) => setMode(e.target.value as StageMode)}
          data-testid="gm-stage-mode-select"
        >
          <option value="prop">Prop</option>
          <option value="property">Property</option>
          <option value="present">Present here</option>
          <option value="kindle">Kindle</option>
        </select>
      </div>
      {mode === 'present' && <StagePresentHere characterId={characterId} />}
      {mode === 'kindle' && (
        <StageKindle characterId={characterId} targetCharacterId={targetCharacterId} />
      )}
      {mode === 'prop' && (
        <div className="space-y-1">
          <Label htmlFor="gm-stage-search">Item template</Label>
          <Input
            id="gm-stage-search"
            placeholder="Search item templates…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            className={SELECT_CLASS}
            value={templateName}
            onChange={(e) => setTemplateName(e.target.value)}
            data-testid="gm-stage-template-select"
          >
            <option value="">Select an item template…</option>
            {templates.map((t) => (
              <option key={t.id} value={t.name}>
                {t.name}
              </option>
            ))}
          </select>
        </div>
      )}
      {mode === 'property' && (
        <>
          <div className="space-y-1">
            <Label htmlFor="gm-stage-property-name">Property</Label>
            <Input
              id="gm-stage-property-name"

              value={propertyName}
              onChange={(e) => setPropertyName(e.target.value)}
              data-testid="gm-stage-property-name"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="gm-stage-value">Value (optional)</Label>
            <Input
              id="gm-stage-value"
              type="number"
              min={1}
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </div>
        </>
      )}
      {mode !== 'present' && mode !== 'kindle' && (
        <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="gm-stage-submit">
          {renderDispatch2()}
        </Button>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Traps tab (#3431, #3002) — the GM half of the trap loop (list/arm/disarm),
// the web player-facing `TrapsBlock` (#3011) never got. Radix `Tabs.Content`
// only mounts its children while selected (no `forceMount` here), so fetching
// on mount IS fetching on open — this component doesn't exist in the DOM until
// the GM clicks the Traps tab. Reads `list_room_traps`'s result data — the same
// non-ViewSet pattern `gm_list_conditions` uses; there's no trap-listing
// endpoint. Arm/Disarm re-fetch the list so the row reflects the new state
// immediately.
// ---------------------------------------------------------------------------

function TrapsTab({ characterId }: { characterId: number }) {
  const [traps, setTraps] = useState<RoomTrapEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const dispatch = useDispatchPlayerAction(characterId);

  function loadTraps() {
    setLoading(true);
    dispatch
      .mutateAsync({ ref: { backend: 'registry', registry_key: 'list_room_traps' }, kwargs: {} })
      .then((result) => {
        if (isDispatchFailure(result)) {
          toast.error(result.message ?? 'Could not list traps.');
          setTraps([]);
          return;
        }
        const data = result.data as { traps?: RoomTrapEntry[] } | null | undefined;
        setTraps(data?.traps ?? []);
      })
      .catch(() => toast.error('Could not list traps.'))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    loadTraps();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function actOnTrap(trapId: number, registryKey: 'arm_trap' | 'gm_disarm_trap') {
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: registryKey },
        kwargs: { trap_id: trapId },
      })
      .then((result) => {
        reportResult(result, registryKey === 'arm_trap' ? 'Trap armed.' : 'Trap disarmed.');
        if (!isDispatchFailure(result)) loadTraps();
      })
      .catch(() => toast.error('Could not update the trap.'));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-traps-tab">
      <Button
        variant="outline"
        disabled={dispatch.isPending}
        onClick={loadTraps}
        data-testid="gm-traps-refresh"
      >
        {loading ? 'Loading…' : 'Refresh'}
      </Button>
      <div className="space-y-1" data-testid="gm-traps-list">
        {traps.length === 0 && <p className="text-xs text-muted-foreground">No traps here.</p>}
        {traps.map((trap) => (
          <div
            key={trap.id}
            className="flex items-center justify-between gap-2 rounded-md border p-2"
            data-testid={`gm-trap-row-${trap.id}`}
          >
            <span className="text-sm">
              {trap.name} — {trap.is_armed ? 'armed' : 'disarmed'}
              {trap.position ? ` @ ${trap.position}` : ''}
            </span>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={trap.is_armed || dispatch.isPending}
                onClick={() => actOnTrap(trap.id, 'arm_trap')}
                data-testid={`gm-trap-arm-${trap.id}`}
              >
                Arm
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={!trap.is_armed || dispatch.isPending}
                onClick={() => actOnTrap(trap.id, 'gm_disarm_trap')}
                data-testid={`gm-trap-disarm-${trap.id}`}
              >
                Disarm
              </Button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Run Beat tab (#3425) — session prep on story beats. Lists ENCOUNTER/
// SITUATION beats runnable at the acting GM's currently-active episode
// (`gm_list_runnable_beats`) and instantiates the selected one into this
// scene (`run_beat`, `beat_id`). Mirrors TrapsTab's non-ViewSet list+action
// shape exactly (no `list_runnable_beats` ViewSet exists — this is
// `ActionResult.data` from a REGISTRY dispatch, same as `list_room_traps`).
// ---------------------------------------------------------------------------

function RunBeatTab({ characterId }: { characterId: number }) {
  const [beats, setBeats] = useState<RunnableBeatEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [runningId, setRunningId] = useState<number | null>(null);
  const dispatch = useDispatchPlayerAction(characterId);
  const navigate = useNavigate();

  function loadBeats() {
    setLoading(true);
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'gm_list_runnable_beats' },
        kwargs: {},
      })
      .then((result) => {
        if (isDispatchFailure(result)) {
          toast.error(result.message ?? 'Could not list runnable beats.');
          setBeats([]);
          return;
        }
        const data = result.data as { beats?: RunnableBeatEntry[] } | null | undefined;
        setBeats(data?.beats ?? []);
      })
      .catch(() => toast.error('Could not list runnable beats.'))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    loadBeats();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function runBeat(beatId: number) {
    setRunningId(beatId);
    dispatch
      .mutateAsync({
        ref: { backend: 'registry', registry_key: 'run_beat' },
        kwargs: { beat_id: beatId },
      })
      .then((result) => {
        reportResult(result, 'Beat is now running in this scene.');
        if (!isDispatchFailure(result) && typeof result.data?.battle_scene_id === 'number') {
          navigate(`/scenes/${result.data.battle_scene_id}/battle`);
        }
      })
      .catch(() => toast.error('Could not run that beat.'))
      .finally(() => setRunningId(null));
  }

  return (
    <div className="space-y-3" data-testid="gm-adjudication-runbeat-tab">
      <Button
        variant="outline"
        disabled={dispatch.isPending}
        onClick={loadBeats}
        data-testid="gm-runbeat-refresh"
      >
        {loading ? 'Loading…' : 'Refresh'}
      </Button>
      <div className="space-y-1" data-testid="gm-runbeat-list">
        {beats.length === 0 && (
          <p className="text-xs text-muted-foreground">No runnable beats at your tables.</p>
        )}
        {beats.map((beat) => {
          let descriptor: string;
          if (beat.staged_battle_name) {
            descriptor = ` (battle: ${beat.staged_battle_name})`;
          } else if (beat.kind === 'encounter') {
            descriptor = ` (opponent lines: ${beat.opponent_line_count})`;
          } else {
            descriptor = beat.scenario_name ? ` (scenario: ${beat.scenario_name})` : '';
            if (beat.staged_template_count > 0)
              descriptor += ` (staged templates: ${beat.staged_template_count})`;
          }
          if (beat.clock_size > 0) descriptor += ` (clock ${beat.clock_size})`;
          let runLabel: string;
          if (runningId === beat.id) {
            runLabel = 'Running…';
          } else if (beat.staged_battle_name) {
            runLabel = 'Start siege';
          } else {
            runLabel = 'Run';
          }
          return (
            <div
              key={beat.id}
              className="flex items-center justify-between gap-2 rounded-md border p-2"
              data-testid={`gm-runbeat-row-${beat.id}`}
            >
              <span className="text-sm">
                {beat.story_title} / {beat.episode_title} ({beat.kind}, {beat.risk} risk)
                {descriptor}
              </span>
              <Button
                size="sm"
                disabled={dispatch.isPending}
                onClick={() => runBeat(beat.id)}
                data-testid={`gm-runbeat-run-${beat.id}`}
              >
                {runLabel}
              </Button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Panel shell
// ---------------------------------------------------------------------------

/**
 * Every tool tab, in header order. A mount site narrows this with the `tabs`
 * prop (#3557): during an active encounter CombatRail's GM tab hosts
 * COMBAT_GM_TOOL_TABS and the header panel hosts the rest, so each lever has
 * exactly one home while a fight is running.
 */
export const GM_TOOL_TABS = [
  'check',
  'callforcheck',
  'award',
  'condition',
  'situation',
  'dramaticbeat',
  'summon',
  'grantitem',
  'stage',
  'traps',
  'runbeat',
] as const;

export type GMToolTab = (typeof GM_TOOL_TABS)[number];

/** The tools a GM reaches for mid-fight; CombatRail's GM tab mounts exactly these. */
export const COMBAT_GM_TOOL_TABS: readonly GMToolTab[] = ['condition', 'dramaticbeat', 'traps'];

/** What the header panel keeps while an encounter is active. */
export const NON_COMBAT_GM_TOOL_TABS: readonly GMToolTab[] = GM_TOOL_TABS.filter(
  (tab) => !COMBAT_GM_TOOL_TABS.includes(tab)
);

/** Which of `tabs` hold a tool the server would accept from this character (none while loading). */
export function useGMToolTabs(characterId: number | null, tabs: readonly GMToolTab[]) {
  // Read again every 10 seconds: a scene ends, a fight starts, or the character moves.
  const { data } = useAvailableActionsQuery(characterId, { refetchInterval: 10_000 });
  const accepted = new Set((data?.results ?? []).map((action) => action.ref.registry_key));
  return tabs.filter((tab) => accepted.has(GM_TOOL_ACTION_KEYS[tab]));
}

/** What a finished scene's page keeps: the tools that pay out for what was played. */
export const ENDED_SCENE_GM_TOOL_TABS: readonly GMToolTab[] = ['award', 'grantitem'];

const TAB_LABELS: Record<GMToolTab, string> = {
  check: 'Call Check',
  callforcheck: 'Call for a check',
  award: 'Award',
  condition: 'Condition',
  situation: 'Situation',
  dramaticbeat: 'Dramatic Beat',
  summon: 'Summon',
  grantitem: 'Grant Item',
  stage: 'Stage',
  traps: 'Traps',
  runbeat: 'Run Beat',
};

interface GMAdjudicationPanelProps {
  scene: SceneDetail | undefined;
  /** Which tools this mount site hosts, in order. Defaults to every tab. */
  tabs?: readonly GMToolTab[];
  /** Card title; the rail's GM tab overrides it so the two mounts read differently. */
  title?: string;
}

export function GMAdjudicationPanel({
  scene,
  tabs = GM_TOOL_TABS,
  title = 'GM Tools',
}: GMAdjudicationPanelProps) {
  const characterId = useActiveCharacterId();
  const [targetCharacterId, setTargetCharacterId] = useState<number | null>(null);
  const [pickedTab, setPickedTab] = useState<GMToolTab | null>(null);
  const shownTabs = useGMToolTabs(scene?.viewer_can_gm ? characterId : null, tabs);

  if (!scene?.viewer_can_gm || characterId === null || shownTabs.length === 0) {
    return null;
  }

  const personas = scene.personas ?? [];
  const runningRisk = scene.running_beat?.risk ?? null;

  const renderTabBody = (tab: GMToolTab) => {
    switch (tab) {
      case 'check':
        return (
          <CallCheckTab
            characterId={characterId}
            targetCharacterId={targetCharacterId}
            runningRisk={runningRisk}
            sceneId={scene.id}
          />
        );
      case 'callforcheck':
        return <CallForCheckTab characterId={characterId} personas={personas} sceneId={scene.id} />;
      case 'award':
        return <AwardTab characterId={characterId} targetCharacterId={targetCharacterId} />;
      case 'condition':
        return <ConditionTab characterId={characterId} targetCharacterId={targetCharacterId} />;
      case 'situation':
        return <SituationTab characterId={characterId} runningRisk={runningRisk} />;
      case 'dramaticbeat':
        return <DramaticBeatTab characterId={characterId} targetCharacterId={targetCharacterId} />;
      case 'summon':
        return <SummonTab characterId={characterId} targetCharacterId={targetCharacterId} />;
      case 'grantitem':
        return (
          <GrantItemTab
            characterId={characterId}
            targetCharacterId={targetCharacterId}
            personas={personas}
          />
        );
      case 'stage':
        return <StageTab characterId={characterId} targetCharacterId={targetCharacterId} />;
      case 'traps':
        return <TrapsTab characterId={characterId} />;
      case 'runbeat':
        return <RunBeatTab characterId={characterId} />;
    }
  };

  return (
    <Card data-testid="gm-adjudication-panel">
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <ParticipantPicker
          personas={personas}
          targetCharacterId={targetCharacterId}
          onChange={setTargetCharacterId}
        />
        <Tabs
          value={pickedTab && shownTabs.includes(pickedTab) ? pickedTab : shownTabs[0]}
          onValueChange={(value) => setPickedTab(value as GMToolTab)}
        >
          <TabsList>
            {shownTabs.map((tab) => (
              <TabsTrigger key={tab} value={tab} data-testid={`gm-tab-${tab}`}>
                {TAB_LABELS[tab]}
              </TabsTrigger>
            ))}
          </TabsList>
          {shownTabs.map((tab) => (
            <TabsContent key={tab} value={tab}>
              {renderTabBody(tab)}
            </TabsContent>
          ))}
        </Tabs>
      </CardContent>
    </Card>
  );
}
