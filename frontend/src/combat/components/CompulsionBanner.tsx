/**
 * CompulsionBanner and CompulsionMark (#4802, demo Screen 2).
 *
 * The server sends `compulsion` to the character's own player only. The banner says what
 * the compulsion wants; the mark outlines each declarable action that goes against it and
 * shows the difficulty word of the resist check it needs.
 */

import type { ReactNode } from 'react';
import { CheckCard } from '@/checks/CheckCard';
import { DifficultyWord } from '@/checks/DifficultyWord';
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

/** The cost on a marked action: "Forbidden" when it is, and the check's difficulty word. */
function CompulsionCostLabel({ cost }: { cost: ActionCost }) {
  const { difficulty_word: word, rank_gap: gap } = cost.check_card;
  return (
    <>
      {cost.forbidden ? <span>Forbidden</span> : null}
      {word !== null ? <DifficultyWord word={word} gap={gap} /> : null}
    </>
  );
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/** The `CompulsionWant` value of a rage that drives her to attack (#4802). */
export const ATTACK_OPPONENT_WANT = 'attack_opponent';

/** The `CompulsionWant` value of a nudge that works a resonance into her magic (#5347). */
const WORK_RESONANCE_WANT = 'work_resonance';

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
  const breakFreeCard = compulsion.break_free_card;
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
      </span>
      {breakFreeCard !== null && (
        <div
          className="space-y-1.5 text-red-900 dark:text-red-200"
          data-testid="compulsion-break-free"
        >
          <span className="block">
            Break Free: a {compulsion.break_free_check_name} check. Pass, and it stays off until
            this scene ends.
          </span>
          <CheckCard card={breakFreeCard}>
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
          </CheckCard>
        </div>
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
      <div
        className="flex flex-wrap items-center gap-1.5 px-2 pb-1 text-xs font-medium text-red-700 dark:text-red-300"
        data-testid={`compulsion-difficulty-${actionKey}`}
      >
        <CompulsionCostLabel cost={cost} />
      </div>
    </div>
  );
}

/** The ring and the cost for a menu item, which cannot hold a wrapping block. */
export const COMPULSION_ITEM_CLASS = 'ring-1 ring-red-500/70';

export function CompulsionCostTag({ cost }: { cost: ActionCost }) {
  return (
    <span
      className="ml-auto flex items-center gap-1.5 pl-3 text-xs font-medium text-red-700 dark:text-red-300"
      data-testid="compulsion-cost-tag"
    >
      <CompulsionCostLabel cost={cost} />
    </span>
  );
}

/** The amber box under the chosen action: the check card for its resist roll. */
export function CompulsionChosenLine({
  compulsion,
  actionKey,
}: {
  compulsion: Compulsion;
  actionKey: string;
}) {
  const cost = compulsionCost(compulsion, actionKey);
  if (cost === null) return null;
  const { condition_name: name } = compulsion;
  return (
    <div
      className="space-y-2 rounded-md border border-amber-500/60 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
      data-testid="compulsion-chosen-line"
    >
      <p>
        <span className="font-semibold">Against {name}.</span>{' '}
        {cost.forbidden ? `${name} forbids ${cost.label}. ` : ''}
        {compulsion.attack_target_name
          ? `If the check fails, you strike ${compulsion.attack_target_name} with your simplest attack, as things stand.`
          : 'If the check fails, you do not act, as things stand.'}
      </p>
      <CheckCard card={cost.check_card} />
    </div>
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
