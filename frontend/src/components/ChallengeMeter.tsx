/** The server decides which meter (if any) this viewer may inspect. */
export interface MeterView {
  label: string;
  low: number;
  high: number;
  value: number;
  lower_label: string;
  upper_label: string;
  two_way: boolean;
  stage?: string;
}

export function ChallengeMeter({
  meter,
  testId,
  compact = false,
}: {
  meter: MeterView;
  testId?: string;
  compact?: boolean;
}) {
  const { label, low, high, value, lower_label: lower, upper_label: upper } = meter;
  if (![low, high, value].every(Number.isFinite) || high <= low) return null;
  const position = Math.min(high, Math.max(low, value));
  const description = [lower, String(value), upper].filter(Boolean).join(' · ');
  return (
    <div className="min-w-28 space-y-1 text-xs">
      <div className="flex justify-between gap-2">
        <span className="font-medium">{meter.stage || label} </span>
        <span className="font-mono tabular-nums">
          {value}
          {compact ? '/' : ' / '}
          {high}
        </span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={low}
        aria-valuemax={high}
        aria-valuenow={position}
        aria-valuetext={description}
        className="h-2 overflow-hidden rounded-full bg-muted"
      >
        <div
          className="h-full rounded-full bg-primary motion-safe:transition-all"
          data-testid={testId}
          style={{ width: `${(100 * (position - low)) / (high - low)}%` }}
        />
      </div>
      {(lower || upper) && (
        <div className="flex justify-between gap-2 text-muted-foreground">
          <span>{lower}</span>
          <span className="text-right">{upper}</span>
        </div>
      )}
    </div>
  );
}
