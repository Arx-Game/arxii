import { screen } from '@testing-library/react';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { LevelBar } from '../ladder/LevelBar';
import type { LadderRow } from '../types';

const rows = [
  {
    title_id: 1,
    name: 'Fervor',
    is_defined: true,
    tier: 'duchy',
    level: 56,
    parent_title_id: null,
    house_id: null,
    house_name: '',
    state: 'Unclaimed',
    is_seat_of: '',
    sworn_to: 'Piropa (crown)',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 1,
    vassals: 2,
    claimable: true,
    seat_domain_id: null,
    comes_with: '',
    chain_top_id: 1,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
  {
    title_id: 2,
    name: '',
    is_defined: false,
    tier: 'county',
    level: 53,
    parent_title_id: 1,
    house_id: null,
    house_name: '',
    state: 'Unclaimed',
    is_seat_of: '',
    sworn_to: 'Fervor',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 1,
    vassals: 0,
    claimable: true,
    seat_domain_id: null,
    comes_with: 'Fervor',
    chain_top_id: 1,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
  {
    title_id: 3,
    name: 'Perdition',
    is_defined: true,
    tier: 'barony',
    level: 46,
    parent_title_id: null,
    house_id: 9,
    house_name: 'Piropa',
    state: 'Held',
    is_seat_of: 'Piropa',
    sworn_to: 'County of Inferna',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 1,
    vassals: 0,
    claimable: false,
    seat_domain_id: null,
    comes_with: '',
    chain_top_id: 3,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
] satisfies LadderRow[];

function buttonLabels() {
  return screen.getAllByRole('button').map((button) => button.textContent?.trim());
}

test('lists only the tiers present among the rows, with no phantom March and "Ducal" for duchy', () => {
  renderWithProviders(
    <LevelBar rows={rows} unclaimedByTier={{}} pressedTier="duchy" onPressTier={() => {}} />
  );
  // No Kingdom (no kingdom-tier row in this fixture) and no March (no march-tier row either).
  expect(buttonLabels()).toEqual(['Ducal', 'County', 'Barony']);
});

test('folds a march row into the County button instead of a separate March button', () => {
  const withMarch: LadderRow[] = [
    ...rows,
    {
      title_id: 4,
      name: 'Ashgate',
      is_defined: true,
      tier: 'march',
      level: 53,
      parent_title_id: 1,
      house_id: null,
      house_name: '',
      state: 'Unclaimed',
      is_seat_of: '',
      sworn_to: 'Fervor',
      sworn_to_house_id: null,
      sworn_to_title_id: null,
      demesne: 1,
      vassals: 0,
      claimable: true,
      seat_domain_id: null,
      comes_with: '',
      chain_top_id: 4,
      population: 0,
      claimant_name: '',
      family_id: null,
      land_line: '',
      land_text: '',
    },
  ];
  renderWithProviders(
    <LevelBar
      rows={withMarch}
      unclaimedByTier={{ county: 1, march: 1 }}
      pressedTier="duchy"
      onPressTier={() => {}}
    />
  );
  // Exactly one bar entry per displayed tier — no separate "March" button —
  // and the County button carries the folded county+march count (1 + 1 = 2).
  expect(buttonLabels()).toEqual(['Ducal', 'County2', 'Barony']);
  expect(screen.queryByText('March')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: /^county/i })).toHaveTextContent('2');
});
