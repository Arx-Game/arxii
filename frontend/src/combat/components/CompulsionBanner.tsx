/**
 * CompulsionBanner and CompulsionMark (#4802, demo Screen 2).
 *
 * The server sends `compulsion` to the character's own player only. The banner says what
 * the compulsion wants; the mark outlines each declarable action that goes against it and
 * shows the difficulty of the resist check it needs.
 */

import type { ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { components } from '@/generated/api';

export type Compulsion = components['schemas']['Compulsion'];
export type ActionCost = Compulsion['against'][number];

/** The panel key for a technique that names no opponent (a defend, a heal). */
export const NO_TARGET_TECHNIQUE_KEY = 'technique_no_target';

/** What declaring this action costs under the compulsion; null when it costs nothing. */
export function compulsionCost(
  compulsion: Compulsion | null | undefined,
  actionKey: string
): ActionCost | null {
  if (!compulsion) return null;
  return compulsion.against.find((cost) => cost.action_key === actionKey) ?? null;
}

/** "Forbidden, difficulty 36" or "Difficulty 31": the cost on a marked action. */
export function costLabel(cost: ActionCost): string {
  return `${cost.forbidden ? 'Forbidden, difficulty' : 'Difficulty'} ${cost.difficulty}`;
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/** The `CompulsionWant` value of a rage that drives her to attack (#4802). */
export const ATTACK_OPPONENT_WANT = 'attack_opponent';

/** The `CompulsionWant` value of a nudge that works a resonance into her magic (#5347). */
const WORK_RESONANCE_WANT = 'work_resonance';

/** "Failure burns 25%, Critical Failure burns 100%": what each missed resist forces in. */
function forcedBurnSentence(compulsion: Compulsion): string {
  return compulsion.forced_burn_bands
    .map((band) => `${band.outcome_name} burns ${band.forced_burn_percent}%`)
    .join(', ');
}

interface BreakFreeProps {
  /** Attempts Break Free; the banner shows the button only when a caller supplies this. */
  onBreakFree?: () => void;
  breakFreePending?: boolean;
}

function ResonanceCompulsionBanner({
  compulsion,
  onBreakFree,
  breakFreePending,
}: { compulsion: Compulsion } & BreakFreeProps) {
  const bands = forcedBurnSentence(compulsion);
  const canBreakFree =
    compulsion.break_free_check_name !== null && compulsion.break_free_difficulty !== null;
  return (
    <output
      data-testid="compulsion-banner"
      className="block space-y-0.5 rounded-md border border-red-500/60 bg-red-50 px-3 py-2 text-sm dark:bg-red-950/40"
    >
      <span className="block font-semibold text-red-800 dark:text-red-300">
        {compulsion.condition_name} compels: work {compulsion.resonance_name ?? 'a resonance'} into
        your magic.
      </span>
      <span className="block text-red-900 dark:text-red-200" data-testid="compulsion-forced-burn">
        Each cast with a pulled thread needs a {compulsion.check_name} check.
        {bands && ` A missed resist burns part of your reach into the cast: ${bands}.`}
      </span>
      {canBreakFree && (
        <span
          className="flex flex-wrap items-center justify-between gap-2 text-red-900 dark:text-red-200"
          data-testid="compulsion-break-free"
        >
          <span>
            Break Free: a {compulsion.break_free_check_name} check, difficulty{' '}
            {compulsion.break_free_difficulty}. Pass, and it stays off until this scene ends.
          </span>
          {onBreakFree && (
            <Button
              size="sm"
              variant="outline"
              disabled={breakFreePending}
              onClick={onBreakFree}
              data-testid="compulsion-break-free-button"
            >
              Break Free
            </Button>
          )}
        </span>
      )}
    </output>
  );
}

export function CompulsionBanner({
  compulsion,
  onBreakFree,
  breakFreePending,
}: { compulsion: Compulsion } & BreakFreeProps) {
  if (compulsion.wants === WORK_RESONANCE_WANT) {
    return (
      <ResonanceCompulsionBanner
        compulsion={compulsion}
        onBreakFree={onBreakFree}
        breakFreePending={breakFreePending}
      />
    );
  }
  return (
    <output
      data-testid="compulsion-banner"
      className="block space-y-0.5 rounded-md border border-red-500/60 bg-red-50 px-3 py-2 text-sm dark:bg-red-950/40"
    >
      <span className="block font-semibold text-red-800 dark:text-red-300">
        {compulsion.condition_name} compels: {lowerFirst(compulsion.wants_label)}.
      </span>
      <span className="block text-red-900 dark:text-red-200">
        Attacking is free. Any other action needs a {compulsion.check_name} check this round. If the
        check fails, you attack instead.
      </span>
    </output>
  );
}

export function CompulsionMark({
  compulsion,
  actionKey,
  children,
}: {
  compulsion: Compulsion | null | undefined;
  actionKey: string;
  children: ReactNode;
}) {
  const cost = compulsionCost(compulsion, actionKey);
  if (cost === null) return <>{children}</>;
  return (
    <div
      data-testid={`compulsion-mark-${actionKey}`}
      className={cn(
        'space-y-1 rounded-md ring-2 ring-red-500/70 ring-offset-1 ring-offset-background'
      )}
    >
      {children}
      <p
        className="px-2 pb-1 text-xs font-medium text-red-700 dark:text-red-300"
        data-testid={`compulsion-difficulty-${actionKey}`}
      >
        {costLabel(cost)}
      </p>
    </div>
  );
}

/** The ring and the cost for a menu item, which cannot hold a wrapping block. */
export const COMPULSION_ITEM_CLASS = 'ring-1 ring-red-500/70';

export function CompulsionCostTag({ cost }: { cost: ActionCost }) {
  return (
    <span
      className="ml-auto pl-3 text-xs font-medium text-red-700 dark:text-red-300"
      data-testid="compulsion-cost-tag"
    >
      {costLabel(cost)}
    </span>
  );
}

/** The amber box under the chosen action: what the check is and what makes it hard. */
export function CompulsionChosenLine({
  compulsion,
  actionKey,
}: {
  compulsion: Compulsion;
  actionKey: string;
}) {
  const cost = compulsionCost(compulsion, actionKey);
  if (cost === null) return null;
  const { condition_name: name, check_name: check } = compulsion;
  return (
    <p
      className="rounded-md border border-amber-500/60 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
      data-testid="compulsion-chosen-line"
    >
      <span className="font-semibold">Against {name}.</span>{' '}
      {cost.forbidden
        ? `${name} forbids ${cost.label}: ${check} check, difficulty ${cost.difficulty} ` +
          `(${cost.difficulty - cost.extra_difficulty} to resist, +${cost.extra_difficulty} ` +
          'because it is forbidden).'
        : `${check} check, difficulty ${cost.difficulty}.`}{' '}
      {compulsion.attack_target_name
        ? `If the check fails, you strike ${compulsion.attack_target_name} with your simplest attack, as things stand.`
        : 'If the check fails, you do not act, as things stand.'}
    </p>
  );
}

/** The note above Declare: what happens when a compelled player declares nothing. */
export function CompulsionDeclareNote() {
  return (
    <p className="text-xs text-muted-foreground" data-testid="compulsion-declare-note">
      If you declare nothing, you attack, as today.
    </p>
  );
}
