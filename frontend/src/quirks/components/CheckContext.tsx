/**
 * CheckContext (#5381): the one Context menu every roll set-up shows.
 *
 * It holds what a player may add to a check, in one place (ruling 29): one of the active
 * character's goals, one of their likes or struggles, and one "Reverie" checkbox with how many
 * are held out of the most the character may hold. A set-up puts its own controls for the
 * same roll in front of them as children: the thread pull, the effort, the resonance mark.
 * A pose with no roll shows it with `rolls={false}`, which leaves the reverie out.
 *
 * It reads the active character's own entries and nobody else's, and shows nothing it has no
 * data for: no select for a character with no goals or no quirks, and no menu at all for a
 * character with neither, no reverie held and no control from the set-up.
 *
 * Wire contract: `GET /api/goals/my-goals/`, `GET /api/quirks/my-quirks/` and
 * `GET /api/quirks/reveries/`; what a set-up sends comes from `checkContextFields` (a roll) or
 * `entryTagFields` (a pose) in `checkContext.ts`.
 */

import { Children, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/utils';
import { goalName, inListOrder } from '@/goals/goalName';
import { useMyGoalsQuery } from '@/goals/queries';
import type { CharacterGoal } from '@/goals/types';
import { hasCheckContext } from '../checkContext';
import { ENTRY_LABELS } from '../labels';
import { useMyQuirksQuery, useReveriesQuery } from '../queries';
import type { CheckContextDraft, Quirk } from '../types';

const NO_GOALS: readonly CharacterGoal[] = [];
const NO_QUIRKS: readonly Quirk[] = [];

const SELECT_CLASS =
  'min-h-8 min-w-0 flex-1 rounded border border-border bg-background px-2 text-xs ' +
  'disabled:cursor-not-allowed disabled:opacity-50';

interface CheckContextProps {
  /** The active character (the `?character_sheet=` the endpoints read); null shows no entries. */
  characterId: number | null;
  value: CheckContextDraft;
  onChange: (value: CheckContextDraft) => void;
  /** False where nothing is rolled (a pose): the reverie is left out. */
  rolls?: boolean;
  /** Open on first show; a draft that already names something opens it too. */
  defaultOpen?: boolean;
  disabled?: boolean;
  className?: string;
  /** The set-up's own controls for the same roll: the thread pull, the effort, the mark. */
  children?: ReactNode;
}

/** A labelled control a set-up places in the Context ("Thread", "Effort"). */
export function ContextField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-1" data-testid="check-context-field">
      <p className="text-xs text-muted-foreground">{label}</p>
      {children}
    </div>
  );
}

export function CheckContext({
  characterId,
  value,
  onChange,
  rolls = true,
  defaultOpen = false,
  disabled = false,
  className,
  children,
}: CheckContextProps) {
  const bodyId = useId();
  const { data: goalsData } = useMyGoalsQuery(characterId ?? 0);
  const { data: quirksData } = useMyQuirksQuery(characterId);
  const { data: reveries } = useReveriesQuery(characterId, rolls);
  const [open, setOpen] = useState(defaultOpen || hasCheckContext(value));

  const goals = useMemo(
    () => inListOrder((goalsData?.goals ?? NO_GOALS).filter((goal) => goal.status === 'active')),
    [goalsData]
  );
  const quirks = useMemo(
    () => (quirksData?.quirks ?? NO_QUIRKS).filter((quirk) => quirk.status === 'active'),
    [quirksData]
  );
  const likes = quirks.filter((quirk) => quirk.kind === 'like');
  const struggles = quirks.filter((quirk) => quirk.kind === 'struggle');
  const held = reveries?.held ?? 0;
  const showReverie = rolls && reveries !== undefined;

  // A pick the character no longer has is dropped, so it is never sent: a goal completed
  // or a quirk set aside since it was picked, a reverie spent elsewhere, or a roll taken
  // off a pose.
  useEffect(() => {
    const goalGone =
      value.goalId !== null &&
      goalsData !== undefined &&
      !goals.some((goal) => goal.id === value.goalId);
    const quirkGone =
      value.quirkId !== null &&
      quirksData !== undefined &&
      !quirks.some((quirk) => quirk.id === value.quirkId);
    const reverieGone = value.spendReverie && (!rolls || (reveries !== undefined && held === 0));
    if (!goalGone && !quirkGone && !reverieGone) return;
    onChange({
      goalId: goalGone ? null : value.goalId,
      quirkId: quirkGone ? null : value.quirkId,
      spendReverie: reverieGone ? false : value.spendReverie,
    });
  }, [value, onChange, goalsData, quirksData, reveries, goals, quirks, held, rolls]);

  const hasEntries = goals.length > 0 || quirks.length > 0;
  const hasOwnControls = hasEntries || (showReverie && held > 0);
  const hasSetUpControls = Children.toArray(children).length > 0;
  if (!hasOwnControls && !hasSetUpControls) return null;

  return (
    <div className={cn('rounded border border-border', className)} data-testid="check-context">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((shown) => !shown)}
        className={cn(
          // `check-context-toggle`: the play layout keeps this header's chevron clear of
          // the floating actions button on a phone (`index.css`).
          'check-context-toggle',
          'flex w-full items-center justify-between gap-2 rounded px-3 py-1.5 text-left',
          'text-xs font-semibold uppercase tracking-wide text-muted-foreground',
          'hover:text-foreground focus-visible:outline-none focus-visible:ring-2',
          'focus-visible:ring-ring'
        )}
      >
        Context
        <ChevronDown
          aria-hidden="true"
          className={cn('h-3.5 w-3.5 shrink-0 transition-transform', open && 'rotate-180')}
        />
      </button>
      {open && (
        <div id={bodyId} className="check-context-body space-y-2 border-t border-border px-3 py-2">
          {children}
          {(hasEntries || showReverie) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
              {goals.length > 0 && (
                <span className="flex min-w-[11rem] flex-1 items-center gap-2">
                  <label htmlFor={`${bodyId}-goal`} className="shrink-0 text-muted-foreground">
                    {ENTRY_LABELS.goal.one}
                  </label>
                  <select
                    id={`${bodyId}-goal`}
                    value={value.goalId ?? ''}
                    disabled={disabled}
                    onChange={(event) =>
                      onChange({
                        ...value,
                        goalId: event.target.value ? Number(event.target.value) : null,
                      })
                    }
                    data-testid="check-context-goal"
                    className={SELECT_CLASS}
                  >
                    <option value="">None</option>
                    {goals.map((goal) => (
                      <option key={goal.id} value={goal.id}>
                        {goalName(goal)}
                      </option>
                    ))}
                  </select>
                </span>
              )}
              {quirks.length > 0 && (
                <span className="flex min-w-[11rem] flex-1 items-center gap-2">
                  <label htmlFor={`${bodyId}-quirk`} className="shrink-0 text-muted-foreground">
                    Quirk
                  </label>
                  <select
                    id={`${bodyId}-quirk`}
                    value={value.quirkId ?? ''}
                    disabled={disabled}
                    onChange={(event) =>
                      onChange({
                        ...value,
                        quirkId: event.target.value ? Number(event.target.value) : null,
                      })
                    }
                    data-testid="check-context-quirk"
                    className={SELECT_CLASS}
                  >
                    <option value="">None</option>
                    {likes.length > 0 && (
                      <optgroup label={ENTRY_LABELS.like.many}>
                        {likes.map((quirk) => (
                          <option key={quirk.id} value={quirk.id}>
                            {quirk.name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                    {struggles.length > 0 && (
                      <optgroup label={ENTRY_LABELS.struggle.many}>
                        {struggles.map((quirk) => (
                          <option key={quirk.id} value={quirk.id}>
                            {quirk.name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                  </select>
                </span>
              )}
              {showReverie && (
                <span className="flex min-h-8 items-center gap-2">
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={value.spendReverie}
                      disabled={disabled || held === 0}
                      onChange={(event) =>
                        onChange({ ...value, spendReverie: event.target.checked })
                      }
                      data-testid="check-context-reverie"
                    />
                    Reverie
                  </label>
                  <span
                    className="tabular-nums text-muted-foreground"
                    data-testid="check-context-reveries"
                  >
                    {held}/{reveries.limit}
                  </span>
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
