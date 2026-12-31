import { mockUpbringingClaim } from '@/character-creation/__tests__/fixtures';
import type { ClaimableTitle } from '@/character-creation/api';

import { canClaim, grantsOf } from '../definer/steps';
import type { LadderRow } from '../types';

const row = (over: Partial<LadderRow>): LadderRow => ({
  title_id: 1,
  name: 'Solfatara',
  is_defined: true,
  tier: 'county',
  level: 53,
  parent_title_id: null,
  house_id: null,
  house_name: '',
  state: 'Unclaimed',
  is_seat_of: '',
  sworn_to: '',
  sworn_to_house_id: null,
  sworn_to_title_id: null,
  demesne: 0,
  vassals: 0,
  claimable: true,
  seat_domain_id: null,
  comes_with: '',
  chain_top_id: 1,
  population: 0,
  claimant_name: '',
  held: false,
  ...over,
});

// An upbringing with no ceiling and no kinds named offers every charter.
const upbringing = { ...mockUpbringingClaim, max_claim_tier: '', claimable_kind_ids: [] };
const titles = [{ id: 1, templates: [{ id: 99, kind: 1 }] } as ClaimableTitle];

describe('a land another application holds (#6162)', () => {
  test('is not claimable, and the same land unheld is', () => {
    expect(canClaim(row({}), upbringing, titles)).toBe(true);
    expect(canClaim(row({ held: true }), upbringing, titles)).toBe(false);
  });

  test('a loose barony another application picked is not among the lands a county takes', () => {
    const county = row({});
    const free = row({ title_id: 2, tier: 'barony', parent_title_id: 1, chain_top_id: 2 });
    const picked = row({
      title_id: 3,
      tier: 'barony',
      parent_title_id: 1,
      chain_top_id: 3,
      held: true,
    });
    expect(grantsOf([county, free, picked], 1).map((r) => r.title_id)).toEqual([1, 2]);
  });
});
