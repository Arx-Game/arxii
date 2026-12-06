/**
 * SoulfrayAcceptGate — inline accept gate for a combat cast that carries a
 * Soulfray warning (#1543). Renders the warning prose (reusing the same
 * SoulfrayWarningData shape + danger styling as <SoulfrayWarning>) plus an
 * "Accept the risk" toggle whose state lives in YourTurn until submit.
 *
 * The dodge plan reuses it as its Soulfray check-in (#5066), with its own body line and
 * toggle label in place of the cast line.
 *
 * Distinct from scenes' <SoulfrayWarning>, which is a momentary
 * Cancel/Proceed block; combat needs a persistent accept that holds with the
 * rest of the declaration state.
 */
import type { ReactNode } from 'react';
import type { SoulfrayWarningData } from '@/scenes/actionTypes';
import { soulfrayHeading } from '@/scenes/soulfrayHeading';
import { cn } from '@/lib/utils';

interface SoulfrayAcceptGateProps {
  warning: SoulfrayWarningData;
  techniqueName?: string;
  /** The cast's server-computed anima cost (`cast_preview`, #4799); null when unknown. */
  animaCost?: number | null;
  accepted: boolean;
  onAcceptChange: (v: boolean) => void;
  disabled?: boolean;
  /** Replaces the cast line under the stage description. */
  body?: ReactNode;
  acceptLabel?: string;
  testId?: string;
  checkboxTestId?: string;
}

export function SoulfrayAcceptGate({
  warning,
  techniqueName = 'Cast',
  animaCost = null,
  accepted,
  onAcceptChange,
  disabled = false,
  body,
  acceptLabel = 'Accept the risk',
  testId = 'soulfray-accept-gate',
  checkboxTestId = 'soulfray-accept-checkbox',
}: SoulfrayAcceptGateProps) {
  const isDangerous = warning.has_death_risk;

  return (
    <div
      data-testid={testId}
      className={cn(
        'rounded-lg border p-3',
        isDangerous
          ? 'border-red-500 bg-red-100 dark:bg-red-950/50'
          : 'border-amber-500 bg-amber-100 dark:bg-amber-950/50'
      )}
    >
      <h3
        className={cn(
          'mb-1 text-sm font-bold',
          isDangerous ? 'text-red-700 dark:text-red-400' : 'text-amber-800 dark:text-amber-400'
        )}
      >
        {isDangerous ? 'DANGER: ' : ''}
        {soulfrayHeading(warning, !body && !!warning.shortfall_line)}
      </h3>
      <p className="mb-1 text-xs text-gray-700 dark:text-gray-300">{warning.stage_description}</p>
      {warning.loss_chance_line ? (
        // TODO(5424-copy): the loss chance line comes from the server; maintainer approves it.
        <p
          className="mb-1 text-xs font-semibold text-red-700 dark:text-red-300"
          data-testid="soulfray-loss-chance"
        >
          {warning.loss_chance_line}
        </p>
      ) : null}
      <p className="mb-2 text-xs text-gray-700 dark:text-gray-400">
        {body ??
          (warning.shortfall_line ? (
            warning.shortfall_line
          ) : (
            <>
              Casting <strong>{techniqueName}</strong>{' '}
              {animaCost !== null && (
                <>
                  will cost <strong>{animaCost} anima</strong> and{' '}
                </>
              )}
              may worsen your condition.
            </>
          ))}
      </p>
      <label className="flex items-center gap-2 text-xs">
        <input
          type="checkbox"
          aria-label={acceptLabel}
          checked={accepted}
          disabled={disabled}
          onChange={(e) => onAcceptChange(e.target.checked)}
          data-testid={checkboxTestId}
          className="accent-amber-500"
        />
        {acceptLabel}
      </label>
    </div>
  );
}
