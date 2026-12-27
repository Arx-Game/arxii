/**
 * DefinerRecord (#3983 Plan B Task 6, plate F-VI) — "the family" line quotes
 * every named kin styled with the charter particle (`taken_in` for a
 * spouse, `born` for everyone else) plus a trailing descriptor, the
 * definer's own placement inserted at her `founder_relation`'s slot, and a
 * nameless kin reading "a <relation>, to be defined". Submit posts the
 * nested `toClaimPayload` shape through `submitHouseClaim`.
 */
import { QueryClient } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import type { HouseClaimStatus, HouseTemplateOption } from '@/character-creation/api';
import { characterCreationKeys } from '@/character-creation/queries';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { DefinerRecord } from '../definer/DefinerRecord';
import { RecordSoFar } from '../definer/RecordSoFar';
import type { DefinerDraft } from '../definer/definerDraft';

vi.mock('@/character-creation/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/character-creation/api')>();
  return { ...actual, submitHouseClaim: vi.fn() };
});

vi.mock('../queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../queries')>();
  return {
    ...actual,
    useCharter: () => ({
      data: {
        succession_law: null,
        particle: { born: 'za', taken_in: 'zas' },
        quiddity_prompt: '',
        capital_name: 'Perdition',
      },
    }),
  };
});

import { submitHouseClaim } from '@/character-creation/api';

function draft(): DefinerDraft {
  return {
    realm_id: 1,
    title_id: 1,
    template_id: 3,
    house_name: 'Candela',
    words: 'The Debt Is Kept',
    colors: 'oxblood and slate',
    sigil_description: 'A raven, wings spread.',
    backstory: 'An old house of the southern isle.',
    facet_picks: {},
    principles: {},
    founder_relation: 'child',
    founder_is_heir: true,
    kin: [
      {
        key: 'head',
        name: 'Estuosa',
        relation: 'head',
        gender_id: null,
        age: null,
        is_deceased: false,
        born_into_id: null,
        born_into_name: '',
        is_household: false,
      },
      {
        key: 'spouse',
        name: 'Dario',
        relation: 'spouse',
        gender_id: null,
        age: null,
        is_deceased: false,
        born_into_id: 5,
        born_into_name: 'Solano',
        is_household: false,
      },
      {
        key: 'nameless-child',
        name: '',
        relation: 'child',
        gender_id: null,
        age: null,
        is_deceased: false,
        born_into_id: null,
        born_into_name: '',
        is_household: false,
      },
    ],
    lands: {
      1: {
        title_id: 1,
        land_name: '',
        description: '',
        hall_name: 'the Torre Accesa',
        land_shape_names: ['coast', 'volcanic'],
      },
    },
    estate_name: 'Casa Candela',
    estate_description: 'A townhouse on the merchant terrace.',
    observances: [],
  };
}

function template(): HouseTemplateOption {
  return {
    id: 3,
    name: 'Ducal Charter',
    kind: 1,
    charter_questions: [],
    features: [],
    holdings: [],
    default_succession_law: null,
    starting_kin_slots: 3,
  };
}

function claimStatus(): HouseClaimStatus {
  return {
    id: 900,
    house_name: 'Candela',
    title_name: 'Fervor',
    status: 'pending',
    facets: [],
    kin: [],
    lands: [],
    observances: [],
    estate_district_id: null,
    patron_being_id: null,
    patron_name: '',
  };
}

test('the family line quotes every kin, styled and descriptored, a nameless kin reading "to be defined"', () => {
  renderWithProviders(
    <DefinerRecord
      draft={draft()}
      characterDraftId={42}
      template={template()}
      quiddityName="The Veiled"
      quiddityLabel="house quiddity"
      seatName="Fervor"
      seatTier="duchy"
      swornTo="Piropa"
      landLine={[
        'Fervor',
        '2 baronies',
        'seat Ascua, the Torre Accesa',
        'coast, volcanic',
        'farmland',
      ]}
      estateLine={['Casa Candela', 'Perdition']}
      realmId={1}
      youName="Given name"
      reset={vi.fn()}
      onBack={vi.fn()}
      onSubmitted={vi.fn()}
    />
  );

  const family = screen.getByText('the family').closest('.field')!.querySelector('.val')!;
  expect(Array.from(family.children, (entry) => entry.textContent)).toEqual([
    'Estuosa za Candela',
    'Dario zas Candela, consort',
    'Given name za Candela, heir',
    'a child, to be defined',
  ]);
});

test('Submit for review posts the nested claim payload and reports success up', async () => {
  const onSubmitted = vi.fn();
  const reset = vi.fn();
  vi.mocked(submitHouseClaim).mockResolvedValue(claimStatus());
  const invalidate = vi.spyOn(QueryClient.prototype, 'invalidateQueries');

  renderWithProviders(
    <DefinerRecord
      draft={draft()}
      characterDraftId={42}
      template={template()}
      quiddityName="The Veiled"
      quiddityLabel="house quiddity"
      seatName="Fervor"
      seatTier="duchy"
      swornTo="Piropa"
      landLine={[
        'Fervor',
        '2 baronies',
        'seat Ascua, the Torre Accesa',
        'coast, volcanic',
        'farmland',
      ]}
      estateLine={['Casa Candela', 'Perdition']}
      realmId={1}
      youName="Given name"
      reset={reset}
      onBack={vi.fn()}
      onSubmitted={onSubmitted}
    />
  );

  await userEvent.click(screen.getByRole('button', { name: 'Submit for review' }));

  expect(submitHouseClaim).toHaveBeenCalledTimes(1);
  const [calledDraftId, payload] = vi.mocked(submitHouseClaim).mock.calls[0];
  expect(calledDraftId).toBe(42);
  expect(payload.kin).toHaveLength(3);
  expect(payload.lands.map((land) => land.title)).toEqual([1]);
  expect(payload.estate.name).toBe('Casa Candela');

  await waitFor(() => {
    expect(reset).toHaveBeenCalled();
    expect(onSubmitted).toHaveBeenCalledWith(claimStatus());
  });
  // The house finishes the Lineage stage, which the draft's own answer says (#5773).
  expect(invalidate).toHaveBeenCalledWith({ queryKey: characterCreationKeys.draft() });
  invalidate.mockRestore();
});

// Regression for the linked houses list being keyed by name: two unnamed kin born into one
// house got the same key, and the shared test setup fails a test on that warning.
test('two unnamed kin born into one house each get a line under it', () => {
  const unnamed = draft().kin[2];
  const born = { ...unnamed, born_into_id: 5, born_into_name: 'Solano' };
  renderWithProviders(
    <RecordSoFar
      draft={{
        ...draft(),
        kin: [
          { ...born, key: 'first' },
          { ...born, key: 'second' },
        ],
      }}
      swornTo=""
      seatName=""
    />
  );

  const house = screen.getByText('Solano');
  expect(house.nextElementSibling!.children).toHaveLength(2);
});
