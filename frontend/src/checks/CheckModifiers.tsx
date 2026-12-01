import { RollBreakdownCard } from '@/combat/components/RollBreakdownCard';
import { cn } from '@/lib/utils';
import { useCheckOutcome } from './queries';

/** The roller's own list under a feed line: the roll's rows, then one row per modifier. */
export function CheckModifiers({ outcomeId }: { outcomeId: number }) {
  const { data, isError } = useCheckOutcome(outcomeId);

  if (isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        Failed to load modifiers.
      </p>
    );
  }
  if (!data) return null;

  const { modifiers, roll_breakdown: breakdown } = data;
  if (modifiers.length === 0 && !breakdown) return null;

  return (
    <div
      data-testid="check-modifiers"
      className="flex basis-full flex-col gap-2 border-t border-zinc-800 pt-2 text-[13px]"
    >
      {breakdown ? <RollBreakdownCard breakdown={breakdown} /> : null}
      {modifiers.length > 0 ? (
        <div className="flex flex-col gap-1">
          {modifiers.map((modifier, index) => (
            <div
              key={`${modifier.label}-${index}`}
              data-testid="check-modifier"
              className="flex justify-between gap-3"
            >
              <span>{modifier.label}</span>
              {modifier.direction === 'note' ? null : (
                <span
                  className={cn(
                    'font-semibold',
                    modifier.direction === 'bonus' ? 'text-emerald-300' : 'text-rose-300'
                  )}
                >
                  {modifier.size} {modifier.direction === 'bonus' ? 'bonus' : 'penalty'}
                </span>
              )}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
