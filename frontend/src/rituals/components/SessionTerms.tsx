/** What the inviter proposed and the role each person who joined took, read before answering. */
import type { RitualSessionDetail } from '../api';

export function SessionTerms({ terms }: { terms: RitualSessionDetail['terms'] }) {
  if (!terms?.length) return null;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm" data-testid="session-terms">
      {terms.map((term) => (
        <div key={`${term.label}-${term.value}`} className="contents">
          <dt className="text-muted-foreground">{term.label}</dt>
          <dd>{term.value}</dd>
        </div>
      ))}
    </dl>
  );
}
