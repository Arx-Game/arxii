import type { PowerPartData, TechniqueResultData } from '../actionTypes';
import { getOutcomeTextColor } from '../lib/outcomeColor';

/** The technique's own row (the first) is a plain number; every part after it adds. */
function signedPart(part: PowerPartData, index: number): string {
  if (index === 0) return `${part.value}`;
  return part.value >= 0 ? `+${part.value}` : `${part.value}`;
}

/**
 * What a cast's Abyss past the safe amount did (#5347): the cast's power one row per part with
 * the total, the sentence naming how far past safe she pushed, the containment roll's outcome, and a numbered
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
  const powerParts = technique?.power_parts ?? [];
  const outcome = technique?.containment_outcome;
  return (
    <div
      className="mt-2 space-y-1 rounded-md border bg-background px-3 py-2 text-sm"
      data-testid="containment-panel"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Containment
      </p>
      {powerParts.length > 0 && (
        <div className="space-y-0.5" data-testid="containment-power">
          {powerParts.map((part, index) => (
            <div
              key={`${index}-${part.label}`}
              className="flex justify-between gap-2"
              data-testid="containment-power-part"
            >
              <span>{part.label}</span>
              <span className="font-mono">{signedPart(part, index)}</span>
            </div>
          ))}
          <div
            className="flex justify-between gap-2 border-t pt-0.5 font-bold"
            data-testid="containment-power-total"
          >
            <span>Power</span>
            <span className="font-mono">{technique?.power_total}</span>
          </div>
        </div>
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
