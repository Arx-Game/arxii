import { useQuery } from '@tanstack/react-query';

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';

import { Heading, Stack } from './primitives';

type Home = components['schemas']['CharacterHome'];

async function fetchHomes(sheetId: number): Promise<Home[]> {
  const res = await apiFetch(`/api/character-sheets/${sheetId}/homes/`);
  if (!res.ok) throw new Error('Failed to load homes');
  return (await res.json()) as Home[];
}

/** The houses a character owns and the bedrooms they hold (#5819). Nothing with none. */
export function HomesCard({ sheetId, name }: { sheetId: number; name: string }) {
  const { data: homes } = useQuery({
    queryKey: ['character-sheets', sheetId, 'homes'],
    queryFn: () => fetchHomes(sheetId),
  });

  if (!Array.isArray(homes) || homes.length === 0) return null;
  return (
    <Stack>
      <Heading>{name}&apos;s Homes</Heading>
      <ul className="space-y-1">
        {homes.map((home) => (
          <li key={`${home.is_house} ${home.id}`}>
            {home.name}
            {home.where && <span className="refsheet-note"> {home.where}</span>}
          </li>
        ))}
      </ul>
    </Stack>
  );
}
