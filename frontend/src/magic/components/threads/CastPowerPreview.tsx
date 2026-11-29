/**
 * CastPowerPreview - what a cast would be worth, line by line (#5347).
 *
 * The lines come from the server in order and add up to the total. An edge line carries
 * the formula behind it. When some burned point is of another affinity, the same points
 * burned as the cast's own resonance are shown for comparison.
 */

import type { CastPowerPreview as CastPowerPreviewData, PowerPreviewLine } from '../../types';

export interface CastPowerPreviewProps {
  power: CastPowerPreviewData | null;
}

function signed(line: PowerPreviewLine): string {
  if (line.kind === 'technique') return `${line.value}`;
  return line.value >= 0 ? `+${line.value}` : `${line.value}`;
}

export function CastPowerPreview({ power }: CastPowerPreviewProps) {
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
          <span className="font-mono">{signed(line)}</span>
        </div>
      ))}
      <div
        className="flex items-baseline justify-between border-t border-border/50 pt-1.5 text-sm font-bold"
        data-testid="cast-power-total"
      >
        <span>Power</span>
        <span className="font-mono">{power.total}</span>
      </div>
      {power.primal_alone_total !== null && power.primal_alone_affinity_name && (
        <p className="text-[10px] text-muted-foreground" data-testid="cast-power-alone">
          {power.primal_alone_affinity_name} alone, burning the same {power.primal_alone_points}{' '}
          points: {power.primal_alone_total}.
        </p>
      )}
    </div>
  );
}
