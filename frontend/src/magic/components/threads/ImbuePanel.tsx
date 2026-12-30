/**
 * ImbuePanel — spend resonance to advance a Thread.
 *
 * Shows a number box with a stepper for `amount` (0..balance). Amount=0 is valid (probes blocked_by).
 * On success, displays the levels climbed, the thread's new level, and blocked_by.
 * On error, shows the typed user_message inline. When the new level opened a perk the old
 * level did not (`new_perks_open`, #4458), the result says so in its own line.
 *
 * A character holding several resonances picks which one pays (#5123), starting on the
 * thread's leading one; the amount goes into the thread as that resonance's. With one held
 * resonance there is no choice to show.
 */
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { extractErrorMessage } from '@/lib/errors';
import { pillClass } from '../pillClass';
import { useImbueThread } from '../../queries';
import type { ImbueResponse, ThreadDetail } from '../../types';

/** A resonance the character holds and can spend on the thread. */
export interface HeldResonance {
  resonance_id: number;
  resonance_name: string;
  balance: number;
}

interface ImbuePanelProps {
  thread: ThreadDetail;
  /** Spendable resonance balance for this thread's leading resonance. */
  balance: number;
  /** Every resonance the character holds; with more than one, the player picks the payer. */
  held?: HeldResonance[];
  characterSheetId: number;
  /** The thread is at its cap: only the last imbue's result is shown, with no controls. */
  atCap?: boolean;
  onResult?: (result: ImbueResponse) => void;
}

const NEW_PERKS_OPEN_LINE = 'New perks are open on this thread.';

/**
 * The rite's own lines. The message ends with the new-perks sentence when the level opened a
 * perk (telnet reads it there); the web draws it as its own line instead.
 */
function riteLines(result: ImbueResponse): string[] {
  const message = result.new_perks_open
    ? (result.message ?? '').replace(NEW_PERKS_OPEN_LINE, '').trim()
    : (result.message ?? '');
  return message.split('\n').filter(Boolean);
}

/** The thread's level after the imbue and how many levels it climbed. */
function climbOf(result: ImbueResponse): { level: number; gained: number } | null {
  if (result.new_level === undefined) return null;
  return { level: result.new_level, gained: result.levels_gained ?? 0 };
}

/** Why the thread did not climb further, by the server's `blocked_by` code. */
const BLOCKED_LINES: Record<string, string> = {
  XP_LOCK: 'The next level needs its XP lock paid first.',
  ANCHOR_CAP: 'The thread is at its anchor cap.',
  LEVEL_CAP: 'The thread is at your level cap.',
  INSUFFICIENT_BUCKET: 'Not enough developed points for the next level.',
  CROSSING_REQUIREMENT: 'A requirement for the next level is not met.',
};

export function ImbuePanel({
  thread,
  balance: leadingBalance,
  held = [],
  characterSheetId,
  atCap = false,
  onResult,
}: ImbuePanelProps) {
  const [amount, setAmount] = useState(1);
  // Any held resonance may feed any thread, a Gift's included.
  const options = held;
  // Start on the thread's leading resonance, or the first the character can spend when the
  // leader is not one of them (a Fall can leave a thread leading a resonance she holds no row for).
  const [payerId, setPayerId] = useState(
    options.some((h) => h.resonance_id === thread.resonance)
      ? thread.resonance
      : (options[0]?.resonance_id ?? thread.resonance)
  );
  const hasChoice = options.length > 1;
  const payer = options.find((h) => h.resonance_id === payerId);
  const balance = payer ? payer.balance : leadingBalance;
  const [lastResult, setLastResult] = useState<ImbueResponse | null>(null);

  const { mutate, isPending, error, isError } = useImbueThread();
  const climb = lastResult ? climbOf(lastResult) : null;

  const handleDecrement = () => setAmount((a) => Math.max(0, a - 1));
  const handleIncrement = () => setAmount((a) => Math.min(balance, a + 1));

  const handlePayer = (resonanceId: number) => {
    const next = options.find((h) => h.resonance_id === resonanceId);
    setPayerId(resonanceId);
    setAmount((a) => Math.min(a, next?.balance ?? a));
  };

  const handleImbue = () => {
    setLastResult(null);
    mutate(
      {
        characterSheetId,
        threadId: thread.id,
        amount,
        ...(hasChoice || payerId !== thread.resonance ? { resonanceId: payerId } : {}),
      },
      {
        onSuccess: (result) => {
          setLastResult(result);
          onResult?.(result);
        },
      }
    );
  };

  return (
    <div className="space-y-3 rounded-lg border p-4" data-testid="imbue-panel">
      <h3 className="text-sm font-semibold">Imbue Thread</h3>
      {!atCap && (
        <>
          <p className="text-sm text-muted-foreground">
            Balance: <span className="font-medium tabular-nums">{balance}</span>
          </p>
          <p className="text-sm text-muted-foreground" data-testid="imbue-next-level">
            Next level:{' '}
            <span className="font-medium tabular-nums">
              {thread.developed_points} / {thread.next_level_cost}
            </span>{' '}
            developed points
          </p>

          {!hasChoice && payer && payerId !== thread.resonance && (
            <p className="text-sm" data-testid="imbue-lone-payer">
              Spends {payer.resonance_name}
            </p>
          )}

          {hasChoice && (
            <div
              className="flex flex-wrap items-center gap-2"
              role="radiogroup"
              aria-label="Spend resonance"
              data-testid="imbue-payers"
            >
              <span className="text-sm">Spend:</span>
              {options.map((h) => (
                <button
                  key={h.resonance_id}
                  type="button"
                  role="radio"
                  aria-checked={h.resonance_id === payerId}
                  onClick={() => handlePayer(h.resonance_id)}
                  disabled={isPending}
                  data-testid={`imbue-payer-${h.resonance_id}`}
                  className={pillClass(h.resonance_id === payerId)}
                >
                  {h.resonance_name} <span className="tabular-nums">{h.balance}</span>
                </button>
              ))}
            </div>
          )}

          {/* Amount */}
          <div className="flex items-center gap-3">
            <span className="text-sm">Amount:</span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleDecrement}
                disabled={amount <= 0 || isPending}
                aria-label="Decrease amount"
                data-testid="imbue-decrement"
              >
                -
              </Button>
              <Input
                type="number"
                min={0}
                max={balance}
                value={amount}
                onChange={(e) =>
                  setAmount(Math.min(balance, Math.max(0, Math.trunc(Number(e.target.value)))))
                }
                disabled={isPending}
                aria-label="Amount"
                className="w-20 text-center tabular-nums"
                data-testid="imbue-amount"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleIncrement}
                disabled={amount >= balance || isPending}
                aria-label="Increase amount"
                data-testid="imbue-increment"
              >
                +
              </Button>
            </div>
          </div>

          {/* Action button */}
          <Button
            type="button"
            onClick={handleImbue}
            disabled={isPending}
            data-testid="imbue-button"
          >
            {isPending ? 'Imbuing…' : 'Imbue'}
          </Button>
        </>
      )}

      {/* Error state */}
      {isError && (
        <p className="text-sm text-destructive" data-testid="imbue-error" role="alert">
          {extractErrorMessage(error)}
        </p>
      )}

      {/* Success summary */}
      {lastResult && lastResult.success && (
        <div className="space-y-1 rounded-md bg-muted p-3 text-sm" data-testid="imbue-result">
          {riteLines(lastResult).length > 0 && (
            <p className="whitespace-pre-line text-muted-foreground">
              {riteLines(lastResult).join('\n')}
            </p>
          )}
          {lastResult.new_perks_open && (
            <p className="font-medium" data-testid="imbue-new-perks-open">
              {NEW_PERKS_OPEN_LINE}
            </p>
          )}
          {climb && (
            <p data-testid="imbue-levels-gained">
              {climb.gained > 0 ? (
                <>
                  <span className="font-medium">{climb.gained}</span>{' '}
                  {climb.gained === 1 ? 'level' : 'levels'} gained, now level{' '}
                </>
              ) : (
                'Now level '
              )}
              <span className="font-medium tabular-nums">{climb.level}</span>
            </p>
          )}
          {lastResult.blocked_by && lastResult.blocked_by !== 'NONE' && (
            <p className="text-yellow-700 dark:text-yellow-400" data-testid="imbue-blocked-by">
              {BLOCKED_LINES[lastResult.blocked_by]}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
