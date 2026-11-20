/**
 * The charge the viewer senses in this place (#3771): "You sense" with one row per resonance,
 * strongest first (the server's order), and a reminder when a row came from a sighting she
 * loses on leaving. The server writes the block for the viewer's own eyes, so a resonance she
 * has not sensed never reaches it, and it carries band words only. A viewer who senses nothing
 * gets no heading.
 */
import type { ChargeBlock } from '@/hooks/types';

interface ChargePanelProps {
  charge: ChargeBlock;
}

export function ChargePanel({ charge }: ChargePanelProps) {
  if (charge.sensed.length === 0) {
    return null;
  }
  return (
    <section className="space-y-1 border-b px-3 py-2" data-testid="charge-panel">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        You sense
      </h4>
      <ul className="space-y-0.5 text-xs">
        {charge.sensed.map((row) => (
          <li key={row.resonance_id}>
            {row.resonance_name}: {row.step_name}
          </li>
        ))}
      </ul>
      {charge.sensed.some((row) => row.from_sighting) && (
        <p className="text-xs text-muted-foreground">You see this until you leave the place.</p>
      )}
    </section>
  );
}
