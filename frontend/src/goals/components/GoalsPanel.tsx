/**
 * GoalsPanel (#3045, #5381) — a character's goals after creation.
 *
 * Mounted on `XpKudosPage` alongside `RandomScenePanel`. It lists every goal the
 * character holds (title, description, points, short or long term, and the status
 * of one that is no longer active), with the points active goals use out of the
 * character's total. Three things are done from it:
 *
 * - "Edit Goals" sets the active goals at once (`POST /api/goals/my-goals/update/`):
 *   change a goal in place, add one, or leave one out. The total and the most one
 *   goal may hold are the server's (`points_total`, `point_limit`), and so is the
 *   refusal when the points do not fit.
 * - "Complete" marks one active goal completed
 *   (`POST /api/goals/my-goals/{id}/complete/`) and shows the server's line.
 * - "Log Progress" writes a journal entry against one of the character's goals
 *   (`POST /api/goals/journals/`).
 *
 * Character resolution mirrors `GMAdjudicationPanel`: the account's currently
 * active/puppeted character (not any specific viewed sheet), since this page
 * is account-level, and the backend resolves via the `X-Character-ID` header.
 */

import { useRef, useState } from 'react';
import { toast } from 'sonner';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  useCompleteGoalMutation,
  useCreateGoalJournalMutation,
  useMyGoalsQuery,
  useUpdateGoalsMutation,
} from '../queries';
import type { CharacterGoal, GoalHorizon, GoalInput, GoalStatus, MyGoalsResponse } from '../types';

const SELECT_CLASS =
  'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50';

const HORIZON_LABEL: Record<GoalHorizon, string> = {
  short_term: 'Short term',
  long_term: 'Long term',
};
const HORIZONS: GoalHorizon[] = ['short_term', 'long_term'];

/** The server's own labels (`GoalStatus`); an active goal carries no mark. */
const STATUS_LABEL: Record<Exclude<GoalStatus, 'active'>, string> = {
  inactive: 'Inactive',
  completed: 'Completed',
  failed: 'Failed',
  abandoned: 'Abandoned',
};

/** The least an active goal holds; mirrors `MIN_ACTIVE_GOAL_POINTS` on the server. */
const MIN_GOAL_POINTS = 1;
/** Mirrors `GOAL_TITLE_MAX_LENGTH` on the server. */
const GOAL_TITLE_MAX_LENGTH = 200;

function goalName(goal: CharacterGoal): string {
  return `${HORIZON_LABEL[goal.horizon]} ${goal.ordinal}: ${goal.title}`;
}

/** Short term before long term, each in the player's own numbering. */
function inListOrder(goals: CharacterGoal[]): CharacterGoal[] {
  return HORIZONS.flatMap((horizon) =>
    goals.filter((goal) => goal.horizon === horizon).sort((a, b) => a.ordinal - b.ordinal)
  );
}

function toInput(goal: CharacterGoal): GoalInput {
  return {
    id: goal.id,
    title: goal.title,
    description: goal.description,
    points: goal.points,
    horizon: goal.horizon,
  };
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

function LogProgressDialog({
  characterId,
  goals,
}: {
  characterId: number;
  goals: CharacterGoal[];
}) {
  const [open, setOpen] = useState(false);
  // The entry is written against one goal: the first active one until another is picked.
  const defaultGoalId = (goals.find((g) => g.status === 'active') ?? goals[0])?.id ?? null;
  const [pickedGoalId, setPickedGoalId] = useState<number | null>(null);
  const goalId = goals.some((g) => g.id === pickedGoalId) ? pickedGoalId : defaultGoalId;
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [isPublic, setIsPublic] = useState(false);
  const logProgress = useCreateGoalJournalMutation(characterId);

  const canSubmit = title.trim() !== '' && content.trim() !== '' && !logProgress.isPending;
  // Inline refusal rendering (#3412 T4) — a gate refusal (4xx `{detail}`, parsed into
  // `ApiError.message` by `readErrorDetail`/`createGoalJournalEntry`) needs to stay
  // readable after the toast dismisses; the reason text IS the message, never rewritten
  // here. Mirrors `PromoteRoleDialog`'s established inline-error convention.
  const errorMessage =
    logProgress.isError && logProgress.error instanceof Error ? logProgress.error.message : null;

  function reset() {
    setPickedGoalId(null);
    setTitle('');
    setContent('');
    setIsPublic(false);
  }

  function handleOpenChange(next: boolean) {
    setOpen(next);
    if (!next) reset();
  }

  function handleSubmit() {
    if (!canSubmit) return;
    logProgress.mutate(
      { goal: goalId, title: title.trim(), content: content.trim(), is_public: isPublic },
      {
        onSuccess: (entry) => {
          // The server pays a progress entry until the week's XP cap is reached
          // (`create_goal_journal`), and records one past it with no XP.
          toast.success(
            entry.xp_awarded > 0
              ? `Logged — earned ${entry.xp_awarded} XP.`
              : 'Logged — no XP awarded (weekly cap reached).'
          );
          handleOpenChange(false);
        },
        onError: (err: unknown) => toast.error(errorText(err, 'Could not log goal progress.')),
      }
    );
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button size="sm" data-testid="goals-log-progress-trigger">
          Log Progress
        </Button>
      </DialogTrigger>
      <DialogContent {...NO_DESCRIPTION}>
        <DialogHeader>
          <DialogTitle>Log Goal Progress</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 py-2">
          {goals.length > 0 && (
            <div className="space-y-1">
              <Label htmlFor="goal-log-goal">Goal</Label>
              <select
                id="goal-log-goal"
                className={SELECT_CLASS}
                value={goalId ?? ''}
                onChange={(e) => setPickedGoalId(Number(e.target.value))}
                data-testid="goals-log-goal-select"
              >
                {goals.map((g) => (
                  <option key={g.id} value={g.id}>
                    {goalName(g)}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="space-y-1">
            <Label htmlFor="goal-log-title">Title</Label>
            <Input
              id="goal-log-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              data-testid="goals-log-title-input"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="goal-log-content">What happened?</Label>
            <Textarea
              id="goal-log-content"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              data-testid="goals-log-content-input"
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={isPublic}
              onChange={(e) => setIsPublic(e.target.checked)}
              data-testid="goals-log-public-checkbox"
            />
            Make this entry public
          </label>
          {/* PLACEHOLDER styling */}
          {errorMessage && (
            <div
              className="rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive"
              data-testid="goals-log-progress-error"
            >
              <p>{errorMessage}</p>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => handleOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!canSubmit} onClick={handleSubmit} data-testid="goals-log-submit">
            {logProgress.isPending ? 'Logging…' : 'Log Progress'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** One row of the edit dialog: a goal the character holds (`id`) or a new one. */
interface GoalRow extends GoalInput {
  key: number;
}

/**
 * Set the active goals at once. Opens on the character's active goals; a goal left out
 * of the list when it is saved is removed (the server keeps one that has a record on it,
 * as inactive).
 */
function EditGoalsDialog({ characterId, data }: { characterId: number; data: MyGoalsResponse }) {
  const [open, setOpen] = useState(false);
  const keyCounter = useRef(0);
  const [rows, setRows] = useState<GoalRow[]>([]);
  const updateGoals = useUpdateGoalsMutation(characterId);

  const used = rows.reduce((sum, row) => sum + row.points, 0);
  const canSave =
    !updateGoals.isPending &&
    rows.every((row) => row.title.trim() !== '' && row.points >= MIN_GOAL_POINTS);
  // The server's refusal, as it wrote it, stays readable under the rows.
  const errorMessage =
    updateGoals.isError && updateGoals.error instanceof Error ? updateGoals.error.message : null;

  function handleOpenChange(next: boolean) {
    if (next) {
      setRows(
        inListOrder(data.goals)
          .filter((goal) => goal.status === 'active')
          .map((goal) => ({ key: keyCounter.current++, ...toInput(goal) }))
      );
      updateGoals.reset();
    }
    setOpen(next);
  }

  const patchRow = (key: number, patch: Partial<GoalInput>) =>
    setRows((prev) => prev.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  const addRow = () =>
    setRows((prev) => [
      ...prev,
      {
        key: keyCounter.current++,
        title: '',
        description: '',
        points: MIN_GOAL_POINTS,
        horizon: 'short_term',
      },
    ]);
  const removeRow = (key: number) => setRows((prev) => prev.filter((row) => row.key !== key));

  function handleSave() {
    if (!canSave) return;
    updateGoals.mutate(
      rows.map(({ id, title, description, points, horizon }) => ({
        ...(id != null ? { id } : {}),
        title: title.trim(),
        description: description.trim(),
        points,
        horizon,
      })),
      {
        onSuccess: () => setOpen(false),
        onError: (err: unknown) => toast.error(errorText(err, 'Could not save goals.')),
      }
    );
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" data-testid="goals-edit-trigger">
          Edit Goals
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85vh] overflow-y-auto" {...NO_DESCRIPTION}>
        <DialogHeader>
          <DialogTitle>Edit Goals</DialogTitle>
        </DialogHeader>
        <div className="space-y-4 py-2">
          <p
            className={
              used > data.points_total
                ? 'text-sm text-destructive'
                : 'text-sm text-muted-foreground'
            }
            data-testid="goals-edit-points"
          >
            {used} / {data.points_total} goal points
          </p>
          {rows.map((row) => (
            <div
              key={row.key}
              className="space-y-2 rounded-md border border-border p-3"
              data-testid="goals-edit-row"
            >
              <div className="space-y-1">
                <Label htmlFor={`goal-edit-${row.key}-title`}>Title</Label>
                <Input
                  id={`goal-edit-${row.key}-title`}
                  maxLength={GOAL_TITLE_MAX_LENGTH}
                  value={row.title}
                  onChange={(e) => patchRow(row.key, { title: e.target.value })}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`goal-edit-${row.key}-description`}>Description</Label>
                <Textarea
                  id={`goal-edit-${row.key}-description`}
                  rows={4}
                  value={row.description}
                  onChange={(e) => patchRow(row.key, { description: e.target.value })}
                />
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <div className="w-24 space-y-1">
                  <Label htmlFor={`goal-edit-${row.key}-points`}>Points</Label>
                  <Input
                    id={`goal-edit-${row.key}-points`}
                    type="number"
                    min={MIN_GOAL_POINTS}
                    max={data.point_limit}
                    required
                    // An emptied box holds 0 while a new number is typed into it.
                    value={row.points === 0 ? '' : row.points}
                    onChange={(e) =>
                      patchRow(row.key, {
                        points: Math.max(
                          0,
                          Math.min(data.point_limit, parseInt(e.target.value, 10) || 0)
                        ),
                      })
                    }
                  />
                </div>
                <select
                  aria-label="Term"
                  className={`${SELECT_CLASS} w-36`}
                  value={row.horizon}
                  onChange={(e) => patchRow(row.key, { horizon: e.target.value as GoalHorizon })}
                >
                  {HORIZONS.map((horizon) => (
                    <option key={horizon} value={horizon}>
                      {HORIZON_LABEL[horizon]}
                    </option>
                  ))}
                </select>
                <Button variant="ghost" size="sm" onClick={() => removeRow(row.key)}>
                  Remove
                </Button>
              </div>
            </div>
          ))}
          <Button variant="outline" size="sm" onClick={addRow} data-testid="goals-edit-add">
            Add a goal
          </Button>
          {errorMessage && (
            <div
              className="rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive"
              data-testid="goals-edit-error"
            >
              <p>{errorMessage}</p>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => handleOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!canSave} onClick={handleSave} data-testid="goals-edit-save">
            {updateGoals.isPending ? 'Saving…' : 'Save'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** The server's last line about a goal: a completion's message, or a refusal. */
interface ServerLine {
  text: string;
  refused: boolean;
}

function GoalsList({ characterId, data }: { characterId: number; data: MyGoalsResponse }) {
  const completeGoal = useCompleteGoalMutation(characterId);
  const updateGoals = useUpdateGoalsMutation(characterId);
  const [line, setLine] = useState<ServerLine | null>(null);
  const busy = completeGoal.isPending || updateGoals.isPending;

  const goals = inListOrder(data.goals);

  function refuse(err: unknown, fallback: string) {
    const text = errorText(err, fallback);
    setLine({ text, refused: true });
    toast.error(text);
  }

  function handleComplete(goal: CharacterGoal) {
    completeGoal.mutate(goal.id, {
      onSuccess: (result) => {
        setLine({ text: result.detail, refused: false });
        toast.success(result.detail);
      },
      onError: (err: unknown) => refuse(err, 'Could not complete the goal.'),
    });
  }

  /** An inactive goal joins the active ones again, on the points it held. */
  function handleReactivate(goal: CharacterGoal) {
    updateGoals.mutate(
      [...goals.filter((g) => g.status === 'active').map(toInput), toInput(goal)],
      {
        onSuccess: () => setLine(null),
        onError: (err: unknown) => refuse(err, 'Could not save goals.'),
      }
    );
  }

  return (
    <>
      {goals.length === 0 && (
        <p className="text-sm text-muted-foreground" data-testid="goals-empty">
          No goals set yet.
        </p>
      )}
      {goals.length > 0 && (
        <ul className="space-y-3">
          {goals.map((g) => (
            <li key={g.id} className="space-y-1 text-sm" data-testid="goals-row">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{goalName(g)}</span>
                <span className="flex items-center gap-2">
                  {g.status !== 'active' && (
                    <Badge variant="secondary">{STATUS_LABEL[g.status]}</Badge>
                  )}
                  <Badge variant="outline">{g.points} pts</Badge>
                  {g.status === 'active' && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => handleComplete(g)}
                      data-testid={`goals-complete-${g.id}`}
                    >
                      Complete
                    </Button>
                  )}
                  {g.status === 'inactive' && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => handleReactivate(g)}
                      data-testid={`goals-reactivate-${g.id}`}
                    >
                      Reactivate
                    </Button>
                  )}
                </span>
              </div>
              {g.description && (
                <p className="whitespace-pre-wrap text-muted-foreground">{g.description}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      {line && (
        <p
          role={line.refused ? 'alert' : 'status'}
          className={
            line.refused
              ? 'rounded-md bg-destructive/10 px-4 py-3 text-sm text-destructive'
              : 'text-sm text-muted-foreground'
          }
          data-testid="goals-server-message"
        >
          {line.text}
        </p>
      )}
    </>
  );
}

export function GoalsPanel() {
  const { entry } = useBrowsingIdentity();
  const characterId = entry?.character_id ?? null;

  const { data, isLoading, error } = useMyGoalsQuery(characterId ?? 0);

  if (characterId === null) return null;

  return (
    <Card data-testid="goals-panel">
      <CardHeader>
        <CardTitle className="text-base">Goals</CardTitle>
        {data && (
          <CardDescription>
            {data.points_used} / {data.points_total} goal points
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
        {error && <p className="text-sm text-destructive">Failed to load goals.</p>}
        {data && <GoalsList characterId={characterId} data={data} />}
        <div className="flex flex-wrap gap-2">
          {data && <EditGoalsDialog characterId={characterId} data={data} />}
          <LogProgressDialog characterId={characterId} goals={inListOrder(data?.goals ?? [])} />
        </div>
      </CardContent>
    </Card>
  );
}
