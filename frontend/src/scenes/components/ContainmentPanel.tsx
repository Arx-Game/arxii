import type { PowerPartData, TechniqueResultData } from '../actionTypes';
import { getOutcomeTextColor } from '../lib/outcomeColor';

/** The technique's own row (the first) is a plain number; every part after it adds. */
function signedPart(part: PowerPartData, index: number): string {
  if (index === 0) return `${part.value}`;
  return part.value >= 0 ? `+${part.value}` : `${part.value}`;
}

/**
 * A cast's power, one row per part (#5347), then the total. The cast panel shows it for every
 * cast; the containment panel shows it inside its box. `testId` names the block, and its rows
 * and total take it as a prefix. Shows nothing when there are no parts.
 */
export function CastPowerRows({
  parts,
  total,
  testId,
}: {
  parts: PowerPartData[] | undefined;
  total: number | undefined;
  testId: string;
}) {
  if (!parts || parts.length === 0) return null;
  return (
    <div className="space-y-0.5" data-testid={testId}>
      {parts.map((part, index) => (
        <div
          key={`${index}-${part.label}`}
          className="flex justify-between gap-2"
          data-testid={`${testId}-part`}
        >
          <span>{part.label}</span>
          <span className="tabular-nums">{signedPart(part, index)}</span>
        </div>
      ))}
      <div
        className="flex justify-between gap-2 border-t pt-0.5 font-bold"
        data-testid={`${testId}-total`}
      >
        <span>Power</span>
        <span className="tabular-nums">{total}</span>
      </div>
    </div>
  );
}

/**
 * What a cast's Abyss past the safe amount did (#5347): the cast's power one row per part with
 * the total, the sentence naming how far past safe she pushed, the containment roll's outcome, and a numbered
 * line for each place the surplus landed. The server writes every sentence. A cast with no
 * containment lines shows nothing. Both places a player reads a cast's result draw this one
 * component: the scene cast panel (which shows the power rows above it for every cast) and a
 * structured action result.
 */
export function ContainmentPanel({
  technique,
  showPower = true,
}: {
  technique: TechniqueResultData | null | undefined;
  /** False where the cast's power rows are already shown above the panel (the cast panel). */
  showPower?: boolean;
}) {
  const lines = technique?.containment_lines ?? [];
  if (lines.length === 0) {
    return null;
  }
  const [pushed, ...landed] = lines;
  const outcome = technique?.containment_outcome;
  return (
    <div
      className="mt-2 space-y-1 rounded-md border bg-background px-3 py-2 text-sm"
      data-testid="containment-panel"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Containment
      </p>
      {showPower && (
        <CastPowerRows
          parts={technique?.power_parts}
          total={technique?.power_total}
          testId="containment-power"
        />
      )}
      <p data-testid="containment-pushed">{pushed}</p>
      {outcome && (
        <p data-testid="containment-outcome">
          <span className="text-xs text-muted-foreground">Containment roll: </span>
          <span className={`font-medium ${getOutcomeTextColor(outcome)}`}>{outcome}</span>
        </p>
      )}
      <p className="pt-1 text-xs font-semibold text-muted-foreground">
        What landed from the surplus
      </p>
      {landed.length > 0 ? (
        <ol className="list-decimal space-y-0.5 pl-5" data-testid="containment-landed">
          {landed.map((line, index) => (
            <li key={`${index}-${line}`}>{line}</li>
          ))}
        </ol>
      ) : (
        <p data-testid="containment-nothing-landed">Nothing landed from the surplus.</p>
      )}
    </div>
  );
}
