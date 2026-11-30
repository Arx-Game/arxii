import type { TechniqueResultData } from '../actionTypes';
import { getOutcomeTextColor } from '../lib/outcomeColor';

/**
 * What a cast's Abyss past the safe amount did (#5347): the cast's power in one line, the
 * sentence naming how far past safe she pushed, the containment roll's outcome, and a numbered
 * line for each place the surplus landed. The server writes every sentence. A cast with no
 * containment lines shows nothing. Both places a player reads a cast's result draw this one
 * component: the scene cast panel and a structured action result.
 */
export function ContainmentPanel({
  technique,
}: {
  technique: TechniqueResultData | null | undefined;
}) {
  const lines = technique?.containment_lines ?? [];
  if (lines.length === 0) {
    return null;
  }
  const [pushed, ...landed] = lines;
  const powerLine = technique?.power_line;
  const outcome = technique?.containment_outcome;
  return (
    <div
      className="mt-2 space-y-1 rounded-md border bg-background px-3 py-2 text-sm"
      data-testid="containment-panel"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Containment
      </p>
      {powerLine && <p data-testid="containment-power-line">{powerLine}</p>}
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
