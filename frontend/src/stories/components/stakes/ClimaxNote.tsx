/**
 * ClimaxNote (#6145) - tells a GM, before a fight, whether it decides anything in its
 * story, and what keeps it an ordinary fight when it does not. GM planning detail.
 */

import type { components } from '@/generated/api';

type ClimaxReport = components['schemas']['ClimaxReport'];

interface ClimaxNoteProps {
  report: ClimaxReport | null;
}

export function ClimaxNote({ report }: ClimaxNoteProps) {
  if (!report) return null;

  return (
    <div className="text-xs" data-testid="climax-note">
      <p className="font-medium">
        {report.scope ? `Decides the ${report.scope}` : 'Counts as an ordinary fight'}
      </p>
      {report.missing.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
          {report.missing.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
