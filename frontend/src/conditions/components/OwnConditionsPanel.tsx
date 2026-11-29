/**
 * "Your conditions" (#3771): the acting character's own conditions, each with Break Free
 * where it allows one. Renders nothing while she carries none.
 *
 * Wire contract: GET /api/conditions/character/ (CharacterConditionsViewSet.list).
 */
import { useEffect, useRef } from 'react';
import { useOwnConditions } from '../queries';
import { ConditionRow } from './ConditionRow';

interface Props {
  /** The acting character's ObjectDB pk. */
  characterId: number;
  /** A value that changes when the situation moves (the room id); re-reads on change. */
  refreshKey?: number | null;
}

export function OwnConditionsPanel({ characterId, refreshKey = null }: Props) {
  const { data, refetch } = useOwnConditions(characterId);
  const lastKey = useRef(refreshKey);
  useEffect(() => {
    if (lastKey.current === refreshKey) return;
    lastKey.current = refreshKey;
    refetch().catch(() => {});
  }, [refreshKey, refetch]);

  if (!data || data.length === 0) return null;

  return (
    <section className="space-y-1.5" data-testid="own-conditions-panel">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Your conditions
      </h3>
      {data.map((condition) => (
        <ConditionRow key={condition.id} characterId={characterId} condition={condition} />
      ))}
    </section>
  );
}
