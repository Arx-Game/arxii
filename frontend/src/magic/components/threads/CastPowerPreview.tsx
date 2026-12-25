/**
 * CastPowerPreview - what a cast would be worth, line by line (#5347).
 *
 * The lines come from the server in order and add up to the total. An edge line carries
 * the formula behind it. A place that tests the cast adds its warnings, the cast card's own
 * words, under the total (#3771); where a failed resist would force the place's Abyss into
 * the cast, the preview warns that it is past the safe margin, as it does for a surplus
 * (#5347).
 */

import { cn } from '@/lib/utils';
import { placeHintTone } from '../../placeHintTone';
import type { CastPowerPreview as CastPowerPreviewData, PowerPreviewLine } from '../../types';
import { PastSafeWarning } from './SafeAbyssNotice';

export interface CastPowerPreviewProps {
  power: CastPowerPreviewData | null;
  /** True when the burn rows above already show the past-safe warning. */
  pastSafeShown?: boolean;
}

function signed(line: PowerPreviewLine): string {
  if (line.kind === 'technique') return `${line.value}`;
  return line.value >= 0 ? `+${line.value}` : `${line.value}`;
}

export function CastPowerPreview({ power, pastSafeShown = false }: CastPowerPreviewProps) {
  if (!power) return null;
  return (
    <div className="space-y-1 rounded-md border border-border/50 p-2" data-testid="cast-power">
      <div className="flex items-baseline justify-between">
        <span className="text-xs font-semibold">Power preview</span>
        <span className="text-[10px] text-muted-foreground">The rolls on cast can move it</span>
      </div>
      {power.lines.map((line, index) => (
        <div
          key={`${line.kind}-${index}`}
          className={`flex justify-between gap-2 rounded bg-muted/40 px-2 py-1 text-xs ${
            line.kind === 'kindled' ? 'border-l-2 border-orange-500' : ''
          }`}
          data-testid={`cast-power-line-${line.kind}`}
        >
          <span className="font-medium">
            {line.label}
            {line.detail && (
              <>
                <br />
                <span
                  className="text-[10px] font-normal text-muted-foreground"
                  data-testid="cast-power-detail"
                >
                  {line.detail}
                </span>
              </>
            )}
          </span>
          <span className="tabular-nums">{signed(line)}</span>
        </div>
      ))}
      <div
        className="flex items-baseline justify-between border-t border-border/50 pt-1.5 text-sm font-bold"
        data-testid="cast-power-total"
      >
        <span>Power</span>
        <span className="tabular-nums">{power.total}</span>
      </div>
      {power.place_lines.length > 0 && (
        <div className="space-y-0.5" data-testid="cast-power-place">
          {power.place_lines.map((line) => (
            <p key={line} className={cn('text-xs', placeHintTone(power.place_stage))}>
              {line}
            </p>
          ))}
        </div>
      )}
      {power.place_forces_abyss && !pastSafeShown && <PastSafeWarning />}
    </div>
  );
}
