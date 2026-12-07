/**
 * What one wound row shows (#5436), laid out as the approved demo draws it: a radio dot, the
 * name over "Round N · Size N", a bold amount at the right over a small "can still heal"
 * label, and a bar of the part still healable. Used by the fight wound picker and the scene
 * treat panel.
 */

import { cn } from '@/lib/utils';
import {
  WOUND_AMOUNT_CAPTION,
  woundAmount,
  woundDetail,
  woundHealablePercent,
  woundName,
  type WoundSummary,
} from '../woundLabels';

interface Props {
  wound: WoundSummary;
  /** Whether the row is the picked one: fills the radio dot. */
  picked: boolean;
}

export function WoundFigures({ wound, picked }: Props) {
  const waiting = wound.heals_next_round;
  return (
    <span className="grid w-full min-w-0 grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1">
      <span
        aria-hidden="true"
        className={cn(
          'h-3.5 w-3.5 rounded-full border-2',
          picked
            ? 'border-teal-600 bg-[radial-gradient(currentColor_45%,transparent_50%)] text-teal-600 dark:border-teal-400 dark:text-teal-400'
            : 'border-muted-foreground'
        )}
      />
      <span className="min-w-0">
        <span className="block text-xs font-medium">{woundName(wound)}</span>
        <span className="block whitespace-nowrap text-[11px] text-muted-foreground">
          {woundDetail(wound)}
        </span>
      </span>
      <span className="block text-right">
        {waiting ? (
          <span className="block max-w-20 text-xs font-medium text-muted-foreground">
            {woundAmount(wound)}
          </span>
        ) : (
          <>
            <span className="block whitespace-nowrap text-sm font-semibold text-teal-700 dark:text-teal-300">
              {woundAmount(wound)}
            </span>
            <span className="ml-auto block max-w-14 text-[10px] leading-tight text-muted-foreground">
              {WOUND_AMOUNT_CAPTION}
            </span>
          </>
        )}
      </span>
      <span className="col-span-2 col-start-2 block h-1.5 overflow-hidden rounded-full bg-muted">
        <span
          className="block h-full rounded-full bg-teal-600 dark:bg-teal-400"
          style={{ width: `${woundHealablePercent(wound)}%` }}
        />
      </span>
    </span>
  );
}
