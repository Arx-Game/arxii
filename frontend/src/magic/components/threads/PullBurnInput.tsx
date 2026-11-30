/**
 * PullBurnInput - the resonance burn on a thread pull, shown in the Strain area (#4736, #5347).
 *
 * One row per resonance she holds, each with its own amount: Primal and the Abyss are set
 * together and add. The ceiling comes from the server (already capped by the balance left
 * after the pull) and is shared by every row; the inputs are clamped to what it leaves, and
 * the server checks again. The safe amount of the Abyss and the cast's power follow.
 */

import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { BurnPreview } from '../../types';
import {
  burnRows,
  effectiveBurn,
  burnTotal,
  rowMaximum,
  type BurnRow,
  type StrainBurn,
} from '../../burn';
import { CastPowerPreview } from './CastPowerPreview';
import { SafeAbyssNotice } from './SafeAbyssNotice';

export interface PullBurnInputProps extends StrainBurn {
  disabled?: boolean;
}

function clampBurn(raw: string, maximum: number): number {
  const parsed = Math.floor(Number(raw));
  if (!Number.isFinite(parsed) || parsed < 0) return 0;
  return Math.min(parsed, maximum);
}

function ceilingLabel(preview: BurnPreview, tier: number | undefined): string {
  if (preview.ceiling_tier_name) return `at the ${preview.ceiling_tier_name} ceiling`;
  if (tier !== undefined) return `at the Tier ${tier} ceiling`;
  return 'at the ceiling';
}

interface CellsProps {
  row: BurnRow;
  points: number;
  safe: number | null;
}

/**
 * The row's points as cells out to the ceiling. On a row that leaves corruption, a tick marks
 * the safe amount and the points past it are hatched.
 */
function Cells({ row, points, safe }: CellsProps) {
  const total = Math.max(row.part.ceiling, points);
  const pastSafe = safe === null ? 0 : Math.max(points - safe, 0);
  const cells = [];
  for (let i = 0; i < total; i++) {
    if (safe !== null && i === safe) {
      cells.push(
        <span
          key={`tick-${i}`}
          className="relative mx-px h-[18px] w-0.5 flex-none bg-foreground"
          aria-hidden
          data-testid={`pull-burn-safe-tick-${row.id}`}
        >
          <span className="absolute left-[-14px] top-[19px] whitespace-nowrap text-[9px]">
            safe {safe}
          </span>
        </span>
      );
    }
    const hatched = safe !== null && i >= safe && i < points;
    const filled = i < points && !hatched;
    cells.push(
      <span
        key={i}
        className={`h-2.5 w-3.5 flex-none rounded-sm border ${
          filled ? 'border-primary bg-primary' : 'border-border'
        } ${hatched ? 'border-amber-500 bg-[repeating-linear-gradient(45deg,#f59e0b_0_3px,#7c2d12_3px_6px)]' : ''}`}
      />
    );
  }
  const label =
    safe === null
      ? `${points} of ${row.part.ceiling} points burned`
      : `${row.name} burn: ${points - pastSafe} safe points, ${pastSafe} past safe`;
  return (
    <div
      className={`flex flex-wrap items-end gap-0.5 ${safe === null ? '' : 'pb-4'}`}
      role="img"
      aria-label={label}
      data-testid={`pull-burn-cells-${row.id}`}
    >
      {cells}
    </div>
  );
}

export function PullBurnInput({
  preview,
  safe,
  power,
  held,
  points,
  onChange,
  tier,
  forcedResonanceIds = [],
  disabled,
}: PullBurnInputProps) {
  const rows = burnRows(preview, held);
  if (!preview || rows.length === 0) return <CastPowerPreview power={power} />;
  const sent = effectiveBurn(preview, points);
  const total = burnTotal(sent);
  const pointsOf = (id: number) => sent.find((part) => part.resonance_id === id)?.points ?? 0;
  const corrupting = rows.filter((row) => row.part.corruption_affinity_name !== null);
  const showsSafe = safe !== null && corrupting.length > 0;
  const leaving = corrupting.find((row) => pointsOf(row.id) > 0);
  return (
    <div className="space-y-2" data-testid="pull-burn">
      <div className="space-y-1.5 rounded-md border border-border/50 p-2">
        <div className="flex items-baseline justify-between">
          <span className="text-xs font-semibold">Burn resonance</span>
          <span
            className="font-mono text-[10px] text-muted-foreground"
            data-testid="pull-burn-ceiling"
          >
            {total} of {preview.ceiling} {ceilingLabel(preview, tier)}
          </span>
        </div>
        {rows.map((row) => {
          const forced = forcedResonanceIds.includes(row.id);
          const chosen = pointsOf(row.id);
          const maximum = rowMaximum(preview, points, row.id);
          return (
            <div key={row.id} className="space-y-1" data-testid={`pull-burn-row-${row.id}`}>
              <div className="flex items-center justify-between gap-2">
                <Label
                  htmlFor={`pull-burn-input-${row.id}`}
                  className="text-xs"
                  data-testid={`pull-burn-label-${row.id}`}
                >
                  {row.name}{' '}
                  {row.affinityName && (
                    <span className="text-muted-foreground">({row.affinityName})</span>
                  )}
                  {forced && (
                    <span
                      className="ml-1 rounded-full bg-red-100 px-1.5 py-0.5 text-[10px] text-red-800 dark:bg-red-900/40 dark:text-red-300"
                      data-testid={`pull-burn-forced-${row.id}`}
                    >
                      Set by the Abyss
                    </span>
                  )}
                </Label>
                <span className="flex items-center gap-1.5">
                  <Input
                    id={`pull-burn-input-${row.id}`}
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={maximum}
                    step={1}
                    value={chosen}
                    disabled={disabled || forced || maximum === 0}
                    onChange={(e) => onChange(row.id, clampBurn(e.target.value, maximum))}
                    data-testid={`pull-burn-input-${row.id}`}
                    className={`h-7 w-16 ${forced ? 'border-dashed border-red-400/60 text-red-700 dark:text-red-300' : ''}`}
                  />
                  <span
                    className="text-[10px] text-muted-foreground"
                    data-testid={`pull-burn-balance-${row.id}`}
                  >
                    of {row.part.balance} in balance
                  </span>
                </span>
              </div>
              <Cells
                row={row}
                points={chosen}
                safe={
                  showsSafe && row === corrupting[0] && !(safe?.waived ?? false) ? safe!.safe : null
                }
              />
              {chosen > 0 && row.part.hasty_fall && row.part.corruption_affinity_name && (
                <p
                  className="text-xs text-amber-700 dark:text-amber-500"
                  role="alert"
                  data-testid="pull-burn-hasty"
                >
                  <b>Hasty fall.</b> No rite, so it leaves extra {row.part.corruption_affinity_name}{' '}
                  corruption.
                </p>
              )}
            </div>
          );
        })}
        {total > 0 && (
          <p className="text-[10px] text-muted-foreground" data-testid="pull-burn-check">
            A strain roll when you cast decides how much of the {total} you reach. Reached points
            are what is spent.
          </p>
        )}
        {showsSafe && <SafeAbyssNotice safe={safe} />}
        {leaving && (
          <p
            className="rounded-md border border-amber-500/50 bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-900 dark:text-amber-200"
            role="alert"
            data-testid="pull-burn-corruption"
          >
            <b className="text-amber-700 dark:text-amber-500">
              Burning {leaving.name} leaves {leaving.part.corruption_affinity_name} corruption.
            </b>
            {power && power.corruption_percent > 0
              ? ` About ${power.corruption_percent}% of a tick for this cast, which you will need a Sineater to cleanse.`
              : ' You will need a Sineater to cleanse it.'}
          </p>
        )}
      </div>
      <CastPowerPreview power={power} />
    </div>
  );
}
