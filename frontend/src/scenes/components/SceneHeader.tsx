import { useState, useEffect, useMemo } from 'react';
import { useForm } from 'react-hook-form';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useAppSelector } from '@/store/hooks';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import {
  SceneDetail,
  updateScene,
  finishScene,
  useSceneStakesSummaryQuery,
  type SceneChanges,
} from '../queries';
import { ApiError } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { useAvailableActionsQuery } from '../actionQueries';
import type { PlayerAction } from '../actionTypes';
import type { SceneRoundState } from '../types';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { SubmitButton } from '@/components/SubmitButton';
import { RoundSettingsDialog } from './RoundSettingsDialog';
import { SceneClockPips } from './SceneClockPips';
import { Badge } from '@/components/ui/badge';
import { useEncounterForScene } from '@/combat/queries';

interface Props {
  scene?: SceneDetail;
  onRefresh?: () => void;
}

/**
 * Grant GM control (#2113) — the web face of `scene gm <name>`.
 *
 * Dispatches the `grant_scene_gm` registry action through the same generic
 * available-actions seam `set_the_stage` uses (SceneTacticalMap). Rendered
 * only for scene owners on an active scene; the backend Action re-checks
 * `actor_can_administer_scene` and the target's GMProfile, so this control is
 * a convenience, never the gate.
 */
function GrantSceneGMControl() {
  const [targetName, setTargetName] = useState('');
  const [feedback, setFeedback] = useState<string | null>(null);

  const activeCharacterName = useAppSelector((state) => state.game.active);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  const characterId = useMemo(
    () => myRosterEntries.find((e) => e.name === activeCharacterName)?.character_id ?? null,
    [myRosterEntries, activeCharacterName]
  );

  const { data: actionsData } = useAvailableActionsQuery(characterId);
  const availableActions: PlayerAction[] = actionsData?.results ?? [];
  const grantAction =
    availableActions.find(
      (a) => a.ref.backend === 'registry' && a.ref.registry_key === 'grant_scene_gm'
    ) ?? null;

  const { mutateAsync: dispatchAction, isPending } = useDispatchPlayerAction(characterId ?? 0);

  if (!grantAction || characterId === null) return null;

  const submit = () => {
    const name = targetName.trim();
    if (!name) return;
    dispatchAction({ ref: grantAction.ref, kwargs: { target_name: name } })
      .then((result) => {
        // `DispatchActionView` resolves HTTP 200 even for a business-rule
        // rejection (e.g. target not found) — `isDispatchFailure` (not a
        // resolved promise alone) is the signal the grant was refused (#3155).
        if (isDispatchFailure(result)) {
          setFeedback(result.message ?? 'Could not grant GM status.');
          return;
        }
        setFeedback(result.message ?? `GM status granted to ${name}.`);
        setTargetName('');
      })
      .catch((err: unknown) =>
        setFeedback(err instanceof Error ? err.message : 'Could not grant GM status.')
      );
  };

  return (
    <div className="mb-2" data-testid="grant-scene-gm">
      <div className="flex items-center gap-2">
        <Input
          className="h-8 w-48"
          placeholder="Character name"
          value={targetName}
          onChange={(e) => setTargetName(e.target.value)}
          aria-label="Grant GM target character name"
        />
        <Button size="sm" variant="outline" onClick={submit} disabled={isPending}>
          Grant GM
        </Button>
      </div>
      {feedback && <p className="mt-1 text-xs text-muted-foreground">{feedback}</p>}
    </div>
  );
}

/**
 * Round-state badge (#2158) — read-only round number and status, visible to
 * every scene participant, not just the GM. Mirrors the round state
 * `RoundSettingsDialog` lets the GM edit, but is rendered unconditionally.
 */
function formatRoundStatus(status: string): string {
  return status
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');
}

function RoundStateBadge({ activeRound }: { activeRound: SceneRoundState | null }) {
  if (activeRound === null) {
    return null;
  }
  return (
    <span className="rounded bg-muted px-2 py-1 text-xs text-muted-foreground">
      Round {activeRound.round_number} · {formatRoundStatus(activeRound.status)}
    </span>
  );
}

/**
 * Declared-risk badge (#3433) - the scene header's player-visible read of the
 * beat's authored stakes (never the beat's id/name/internals; see
 * SceneDetail.declared_risk's doc comment). Reuses the existing Badge
 * variants (no new variant is introduced) rather than inventing per-tier
 * colors: severity climbs outline -> secondary -> default -> destructive.
 *
 * #3561: the badge is now a toggle button - clicking it opens "What is
 * wagered", a small panel listing each stake's player summary + severity
 * label plus the effective risk, read from the scene-scoped stakes-summary
 * endpoint (a player never receives the running beat id, so the badge
 * cannot call the beat-scoped read directly).
 */
const RISK_BADGE_VARIANT: Record<
  NonNullable<SceneDetail['declared_risk']>,
  'outline' | 'secondary' | 'default' | 'destructive'
> = {
  low: 'outline',
  moderate: 'secondary',
  high: 'default',
  extreme: 'destructive',
};

function DeclaredRiskBadge({
  risk,
  sceneId,
}: {
  risk: SceneDetail['declared_risk'];
  sceneId: number;
}) {
  const [open, setOpen] = useState(false);
  const { data: summary, isLoading } = useSceneStakesSummaryQuery(String(sceneId), open);

  if (risk == null) {
    return null;
  }

  return (
    <div className="relative mb-2 ml-2 inline-block">
      <Badge
        variant={RISK_BADGE_VARIANT[risk]}
        className="inline-block cursor-pointer text-xs"
        role="button"
        tabIndex={0}
        aria-expanded={open}
        data-testid="scene-header-risk-badge"
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setOpen((prev) => !prev);
          }
        }}
      >
        {risk.toUpperCase()} stakes
      </Badge>
      {open && (
        <div
          className="absolute z-10 mt-1 w-72 rounded-md border bg-popover p-3 text-xs shadow-md"
          data-testid="scene-header-stakes-panel"
        >
          <p className="mb-2 font-medium">What is wagered</p>
          {isLoading && <p className="text-muted-foreground">Loading…</p>}
          {!isLoading && summary == null && <p className="text-muted-foreground">Unavailable.</p>}
          {!isLoading && summary != null && summary.stakes.length === 0 && (
            <p className="text-muted-foreground">Locked while the scene runs.</p>
          )}
          {!isLoading && summary != null && summary.stakes.length > 0 && (
            <ul className="space-y-2" data-testid="scene-header-stakes-list">
              {summary.stakes.map((stake) => (
                <li key={stake.id}>
                  <p>{stake.player_summary}</p>
                  <p className="text-muted-foreground">{stake.severity_label}</p>
                  {stake.reward_kinds.length > 0 && (
                    <p className="text-muted-foreground" data-testid="stake-reward-kinds">
                      Rewards: {stake.reward_kinds.join(', ')}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
          {!isLoading && summary?.effective_risk != null && (
            <p className="mt-2 text-muted-foreground">Effective risk: {summary.effective_risk}</p>
          )}
        </div>
      )}
    </div>
  );
}

interface SceneFormValues {
  name: string;
  description: string;
  level: string;
}

function sceneFormValues(scene: SceneDetail | undefined): SceneFormValues {
  return {
    name: scene?.name ?? '',
    description: scene?.description ?? '',
    level: scene?.level == null ? '' : String(scene.level),
  };
}

/**
 * What a save sends (#5405). A GM who does not own the scene may change its level and nothing
 * else. The level goes only when it was changed, so an owner's rename is never refused over a
 * level somebody else set above their limit.
 */
function sceneChanges(scene: SceneDetail, values: SceneFormValues): SceneChanges {
  const changes: SceneChanges = scene.is_owner
    ? { name: values.name, description: values.description }
    : {};
  if (
    scene.viewer_can_set_level &&
    scene.beat_level == null &&
    values.level !== sceneFormValues(scene).level
  ) {
    changes.level = values.level === '' ? null : Number(values.level);
  }
  return changes;
}

export function SceneHeader({ scene, onRefresh }: Props) {
  const [editing, setEditing] = useState(false);
  const qc = useQueryClient();
  const { register, handleSubmit, reset } = useForm<SceneFormValues>({
    defaultValues: sceneFormValues(scene),
  });
  useEffect(() => {
    reset(sceneFormValues(scene));
  }, [scene, reset]);
  const { data: activeEncounter } = useEncounterForScene(scene?.id ?? 0);
  const save = useMutation({
    mutationFn: (changes: SceneChanges) => updateScene(String(scene?.id), changes),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['scene', String(scene?.id)] });
      setEditing(false);
    },
  });
  const end = useMutation({
    mutationFn: () => finishScene(String(scene?.id)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['scene', String(scene?.id)] });
      qc.invalidateQueries({ queryKey: ['scenes'] });
    },
  });

  if (!scene) return null;

  const canEdit = scene.is_owner || scene.viewer_can_set_level === true;
  const levelRefusal =
    save.error instanceof ApiError ? save.error.fieldErrors?.level?.join(' ') : undefined;

  const closeEditor = () => {
    save.reset();
    reset(sceneFormValues(scene));
    setEditing(false);
  };

  const submit = (values: SceneFormValues) => {
    const changes = sceneChanges(scene, values);
    if (Object.keys(changes).length === 0) {
      closeEditor();
      return;
    }
    save.mutate(changes);
  };

  if (editing) {
    return (
      <form onSubmit={handleSubmit(submit)} className="mb-4 space-y-2">
        {scene.is_owner && (
          <>
            <div className="space-y-1">
              <label htmlFor="name" className="text-sm font-medium">
                Name
              </label>
              <Input id="name" {...register('name')} />
            </div>
            <div className="space-y-1">
              <label htmlFor="description" className="text-sm font-medium">
                Description
              </label>
              <Textarea id="description" {...register('description')} />
            </div>
          </>
        )}
        {scene.viewer_can_set_level && (
          <div className="space-y-1">
            <label htmlFor="level" className="text-sm font-medium">
              Level
            </label>
            {scene.beat_level != null ? (
              <>
                <Input
                  key="beat-level"
                  id="level"
                  className="w-28 bg-muted"
                  value={scene.beat_level}
                  disabled
                  readOnly
                />
                <p className="text-sm text-muted-foreground">Set by the story beat.</p>
              </>
            ) : (
              <Input
                key="scene-level"
                id="level"
                type="number"
                className={cn('w-28', levelRefusal && 'border-destructive')}
                aria-invalid={levelRefusal ? true : undefined}
                {...register('level')}
              />
            )}
            {levelRefusal && (
              <p role="alert" className="text-sm text-destructive">
                {levelRefusal}
              </p>
            )}
          </div>
        )}
        <div className="flex gap-2">
          <SubmitButton size="sm" isLoading={save.isPending}>
            Save
          </SubmitButton>
          <Button type="button" size="sm" variant="secondary" onClick={closeEditor}>
            Cancel
          </Button>
        </div>
      </form>
    );
  }

  return (
    <div className="relative overflow-hidden rounded-md" data-testid="scene-header">
      {scene.art_url && (
        <div
          className="absolute inset-0 bg-cover bg-center"
          style={{ backgroundImage: `url(${scene.art_url})` }}
          data-testid="scene-header-backdrop"
        >
          {/* Scrim (#3556): keeps title/badge text legible over the room art
              without a hardcoded color, fading from the theme background at the
              bottom (where text sits) to more of the art showing at the top. */}
          <div className="absolute inset-0 bg-gradient-to-t from-background via-background/85 to-background/40" />
        </div>
      )}
      <div className={scene.art_url ? 'relative px-3 py-3' : undefined}>
        <h1 className="mb-2 text-xl font-bold">{scene.name}</h1>
        {activeEncounter != null && (
          // #2197: combat now renders in-scene (CombatRail on this same page),
          // so this is a plain status indicator, not a navigation link — a
          // link to this scene from this scene would be self-referential.
          <Badge
            variant="destructive"
            className="mb-2 inline-block text-xs"
            data-testid="scene-header-combat-badge"
          >
            In Combat
          </Badge>
        )}
        <DeclaredRiskBadge risk={scene.declared_risk} sceneId={scene.id} />
        {scene.clock != null && (
          <SceneClockPips
            size={scene.clock.size}
            filled={scene.clock.filled}
            className="mb-2 ml-2"
          />
        )}
        <p className="mb-4">{scene.description}</p>
        {(canEdit || scene.is_active) && (
          <div className="mb-2 flex gap-2">
            {canEdit && (
              <Button size="sm" onClick={() => setEditing(true)}>
                Edit
              </Button>
            )}
            {scene.is_owner && scene.is_active && (
              <SubmitButton
                size="sm"
                variant="destructive"
                onClick={() => end.mutate()}
                isLoading={end.isPending}
                type="button"
              >
                End Scene
              </SubmitButton>
            )}
            {scene.is_active && (
              <Button size="sm" variant="outline" onClick={() => onRefresh?.()}>
                Refresh
              </Button>
            )}
            <RoundStateBadge activeRound={scene.active_round} />
            <RoundSettingsDialog scene={scene} />
          </div>
        )}
        {scene.is_owner && scene.is_active && <GrantSceneGMControl />}
        {scene.is_active && (
          <p className="mb-4 text-xs text-muted-foreground">
            Auto-refreshes every minute while active
          </p>
        )}
      </div>
    </div>
  );
}
