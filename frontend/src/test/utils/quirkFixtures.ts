/** The shared `Quirk` builder: a like or a struggle, as its own player reads it. */

import type { Quirk } from '@/quirks/types';

/** An active like that only its own player can read. */
export function makeQuirk(
  overrides: Omit<Partial<Quirk>, 'public_reach'> & {
    // A private row sends an empty string; the schema types only the two words.
    public_reach?: Quirk['public_reach'] | '';
  } = {}
): Quirk {
  const quirk: Omit<Quirk, 'public_reach'> & { public_reach: Quirk['public_reach'] | '' } = {
    id: 1,
    kind: 'like',
    name: 'Risking herself',
    description: '',
    status: 'active',
    visibility: 'private',
    is_shareable: false,
    public_reach: '',
    secret_level: null,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...overrides,
  };
  return quirk as Quirk;
}
