/**
 * What one wound row shows (#5436): its name, round and size, what a heal can still mend,
 * and a bar of the part still healable. Used by the fight wound picker and the scene treat
 * panel.
 */

import { cn } from '@/lib/utils';
import {
  woundAmount,
  woundDetail,
  woundHealablePercent,
  woundName,
  type WoundSummary,
} from '../woundLabels';

interface Props {
  wound: WoundSummary;
}

export function WoundFigures({ wound }: Props) {
  const waiting = wound.heals_next_round;
  return (
    <span className="block w-full min-w-0 space-y-1">
      <span className="flex items-start justify-between gap-2">
        <span className="min-w-0">
          <span className="block text-xs font-medium">{woundName(wound)}</span>
          <span className="block text-[11px] text-muted-foreground">{woundDetail(wound)}</span>
        </span>
        <span
          className={cn(
            'whitespace-nowrap text-xs font-medium',
            waiting ? 'text-muted-foreground' : 'text-teal-700 dark:text-teal-300'
          )}
        >
          {woundAmount(wound)}
        </span>
      </span>
      <span className="block h-1.5 overflow-hidden rounded-full bg-muted">
        <span
          className="block h-full rounded-full bg-teal-600 dark:bg-teal-400"
          style={{ width: `${woundHealablePercent(wound)}%` }}
        />
      </span>
    </span>
  );
}
