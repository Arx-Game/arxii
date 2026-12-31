import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import {
  createMockDraft,
  mockUpbringingClaim,
  mockStartingArea,
} from '@/character-creation/__tests__/fixtures';
import { ApiError } from '@/lib/errors';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { DefinerAlmanach } from '../definer/DefinerAlmanach';
import type { LadderRow } from '../types';

// Fervor (a duchy, already held by Candela) › Solfatara (its own unclaimed
// county). Before a land is held the page is the houses overview (#6163), whose
// "Customize" on a picked card takes the land.
const rows = [
  {
    title_id: 1,
    name: 'Fervor',
    is_defined: true,
    tier: 'duchy',
    level: 56,
    parent_title_id: null,
    house_id: 9,
    house_name: 'Candela',
    state: 'Held',
    is_seat_of: '',
    sworn_to: 'Piropa (crown)',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 1,
    vassals: 1,
    claimable: false,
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
    name: 'Solfatara',
    is_defined: true,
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
    comes_with: '',
    chain_top_id: 2,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
  // Fervor's own internal chain (its seat county Arsura, its seat barony
  // Ascua) plus a loose unclaimed barony under Arsura — the contents
  // rail's nested "The Land" sub-list test below claims Fervor and expects
  // exactly these four rows, in this order (#3983 Plan B Task 6 fix round 1).
  {
    title_id: 3,
    name: 'Arsura',
    is_defined: true,
    tier: 'county',
    level: 53,
    parent_title_id: 1,
    house_id: 9,
    house_name: 'Candela',
    state: 'Held',
    is_seat_of: '',
    sworn_to: 'Fervor',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 0,
    vassals: 0,
    claimable: false,
    seat_domain_id: 10,
    comes_with: 'Fervor',
    chain_top_id: 1,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
  {
    title_id: 4,
    name: 'Ascua',
    is_defined: true,
    tier: 'barony',
    level: 56,
    parent_title_id: 3,
    house_id: 9,
    house_name: 'Candela',
    state: 'Held',
    is_seat_of: 'Fervor',
    sworn_to: 'Fervor',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 0,
    vassals: 0,
    claimable: false,
    seat_domain_id: 10,
    comes_with: 'Fervor',
    chain_top_id: 1,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
  {
    title_id: 5,
    name: '',
    is_defined: false,
    tier: 'barony',
    level: 56,
    parent_title_id: 3,
    house_id: null,
    house_name: '',
    state: 'Unclaimed',
    is_seat_of: '',
    sworn_to: 'Arsura',
    sworn_to_house_id: null,
    sworn_to_title_id: null,
    demesne: 0,
    vassals: 0,
    claimable: true,
    seat_domain_id: 11,
    comes_with: '',
    chain_top_id: 5,
    population: 0,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
  },
] satisfies LadderRow[];

// Mutable indirection (mirrors `SeatPicker.test.tsx`'s own pattern) so the
// M8 fallback test can hand `useClaimableTitles` a title with templates
// without a second mock factory; every other test keeps the empty default.
let mockTitles: unknown[] = [];
afterEach(() => {
  mockTitles = [];
});

const fervorTitle = {
  id: 1,
  name: 'Fervor',
  tier: 'duchy',
  realm_name: 'Inferna',
  seat_domain_name: '',
  templates: [
    {
      id: 99,
      name: 'Ducal Charter',
      kind: 1,
      charter_questions: [],
      features: [],
      holdings: [],
      default_succession_law: null,
      starting_kin_slots: 3,
    },
  ],
};

// Fervor before Candela took it, for the drafts below that hold it as their seat.
const fervorOpen = rows.map((row) =>
  row.title_id === 1
    ? { ...row, state: 'Unclaimed', claimable: true, house_id: null, house_name: '' }
    : row
);
let ladderRows: LadderRow[] = rows;
const infernaRealm = {
  id: 1,
  name: 'Inferna',
  formal_name: 'Grand Principality of Inferna',
  default_tithe_pct: 10,
  unclaimed_by_tier: {},
};
let mockRealms = [infernaRealm];
afterEach(() => {
  ladderRows = rows;
  mockRealms = [infernaRealm];
});

// The draft save a claim makes first: by default the server accepts it.
const mockUpdateDraft = vi.fn();
const serverAccepts = (_vars: unknown, options?: { onSuccess?: () => void }) =>
  options?.onSuccess?.();
beforeEach(() => {
  mockUpdateDraft.mockReset();
  mockUpdateDraft.mockImplementation(serverAccepts);
});

vi.mock('@/character-creation/queries', () => ({
  useCGExplanations: () => ({ data: {} }),
  useClaimableTitles: () => ({ data: mockTitles }),
  useHouseClaim: () => ({ data: null }),
  useUpdateDraft: () => ({ mutate: mockUpdateDraft }),
}));

vi.mock('../queries', async (importOriginal) => ({
  // The keys are the real ones, so a refused claim refreshes the same lists the page reads.
  ...(await importOriginal<typeof import('../queries')>()),
  useRealms: () => ({ data: { results: mockRealms } }),
  // Every row here stands in realm 1.
  useLadder: (realmId: number) => ({
    data: { rows: realmId === 1 ? ladderRows : [], unclaimed_by_tier: { duchy: 0, county: 1 } },
  }),
  useCharter: () => ({ data: undefined }),
  useLandShapes: () => ({ data: { results: [] } }),
}));

/** The builder as character creation mounts it, with no house to join. */
const definer = (draft: ReturnType<typeof createMockDraft>) => (
  <DefinerAlmanach draft={draft} houses={[]} onJoin={vi.fn()} />
);

/** Picks a land's card on the overview and presses Customize. */
async function customize(name: string) {
  await userEvent.click(screen.getByRole('button', { name }));
  await userEvent.click(screen.getByRole('button', { name: 'Customize' }));
}

test('the contents rail renders three .mv groups in plate order, not merged by label', () => {
  ladderRows = fervorOpen;
  mockTitles = [fervorTitle];
  const draft = createMockDraft({ id: 501, claimed_title: 1 });
  window.localStorage.setItem(
    'almanach-founder-501',
    JSON.stringify({ title_id: 1, realm_id: 1, template_id: null })
  );
  const { container } = renderWithProviders(definer(draft));

  const groups = container.querySelectorAll('.contents .mv');
  expect(groups).toHaveLength(3);

  const labels = Array.from(groups).map((group) => group.querySelector('.label')?.textContent);
  expect(labels).toEqual(['Lineage', 'House', 'Holdings']);

  // Each entry's own words: the land held nests its lands under "The Land".
  const thirdGroupItems = Array.from(groups[2].querySelectorAll(':scope > ol > li')).map(
    (li) => li.firstChild?.textContent
  );
  expect(thirdGroupItems).toEqual(['The Land', 'The Estate']);
});

test('the Land rail entry nests the granted rungs in chain-then-extras order, .cur on the currently open one', async () => {
  ladderRows = fervorOpen;
  mockTitles = [fervorTitle];
  const draft = createMockDraft({ id: 503, claimed_title: 1 });
  // A claim on Fervor already on record — `useDefinerDraft` reads this
  // straight out of localStorage, so the rail's nested list (gated on
  // `fd.title_id != null`) is live from first render, no click-through-
  // the-Seat-step setup needed.
  window.localStorage.setItem(
    'almanach-founder-503',
    JSON.stringify({ title_id: 1, realm_id: 1, template_id: null })
  );

  const { container } = renderWithProviders(definer(draft));

  const landGroup = container.querySelectorAll('.contents .mv')[2] as HTMLElement;
  const nestedItems = Array.from(landGroup.querySelectorAll('li ol li')).map(
    (li) => li.textContent
  );
  // grantsOf(rows, Fervor) = chain [Fervor, Arsura, Ascua] then the loose
  // extra (the undefined barony under Arsura) — four entries, matching the
  // brief's own Fervor worked example.
  expect(nestedItems).toEqual(['Fervor', 'Arsura', 'Ascua', 'Undefined']);

  // Nothing is "open" yet (the definer hasn't reached the Land step or
  // clicked a rung), so no nested entry carries `.cur`.
  expect(landGroup.querySelectorAll('li ol li.cur')).toHaveLength(0);

  await userEvent.click(within(landGroup).getByRole('button', { name: 'Ascua' }));

  const ascuaLi = Array.from(landGroup.querySelectorAll('li ol li')).find(
    (li) => li.textContent === 'Ascua'
  );
  expect(ascuaLi).toHaveClass('cur');

  const landTopLi = Array.from(landGroup.querySelectorAll(':scope > ol > li')).find((li) =>
    li.textContent?.startsWith('The Land')
  );
  expect(landTopLi).toHaveClass('cur');
});

test(`a stored template_id: null falls back to the title's first template instead of "Loading…" forever (M8)`, () => {
  mockTitles = [fervorTitle];
  ladderRows = fervorOpen;
  const draft = createMockDraft({ id: 504, claimed_title: 1 });
  window.localStorage.setItem(
    'almanach-founder-504',
    JSON.stringify({ title_id: 1, realm_id: 1, template_id: null })
  );

  renderWithProviders(definer(draft));

  expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
  expect(screen.getByLabelText('name')).toBeInTheDocument();
});

test('claiming a rung persists the title, the realm and the template together', async () => {
  mockTitles = [
    {
      id: 2,
      name: 'Solfatara',
      tier: 'county',
      realm_name: 'Inferna',
      seat_domain_name: '',
      templates: [
        {
          id: 950,
          name: 'Ducal Charter',
          kind: 1,
          charter_questions: [],
          features: [],
          holdings: [],
          default_succession_law: null,
          starting_kin_slots: 3,
        },
      ],
    },
  ];
  const draft = createMockDraft({ id: 505 });
  window.localStorage.removeItem('almanach-founder-505');
  renderWithProviders(definer(draft));
  await customize('Solfatara');
  const stored = JSON.parse(window.localStorage.getItem('almanach-founder-505') ?? '{}') as {
    title_id: number | null;
    realm_id: number | null;
    template_id: number | null;
  };
  expect(stored.title_id).toBe(2);
  expect(stored.realm_id).not.toBeNull();
  expect(stored.template_id).toBe(950);
  // The land goes to the server too, so the application holds it (#6162).
  // The server holds a land only while no family is joined, so the save leaves it.
  expect(mockUpdateDraft).toHaveBeenCalledWith(
    { draftId: 505, data: { family_id: null, claimed_title_id: 2 } },
    expect.anything()
  );
});

test('a land the server refuses stays on the overview and shows the server line', async () => {
  const line = 'Another application is defining that house.';
  mockUpdateDraft.mockImplementation(
    (_vars: unknown, options?: { onError?: (error: Error) => void }) =>
      options?.onError?.(
        new ApiError(line, { status: 400, fieldErrors: { claimed_title_id: [line] } })
      )
  );
  mockTitles = [
    {
      id: 2,
      name: 'Solfatara',
      tier: 'county',
      realm_name: 'Inferna',
      seat_domain_name: '',
      templates: [
        {
          id: 950,
          name: 'Ducal Charter',
          kind: 1,
          charter_questions: [],
          features: [],
          holdings: [],
          default_succession_law: null,
          starting_kin_slots: 3,
        },
      ],
    },
  ];
  window.localStorage.removeItem('almanach-founder-506');
  renderWithProviders(definer(createMockDraft({ id: 506 })));
  await customize('Solfatara');

  expect(await screen.findByText(line)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Customize' })).toBeInTheDocument();
  expect(screen.queryByLabelText('name')).not.toBeInTheDocument();
  const stored = JSON.parse(window.localStorage.getItem('almanach-founder-506') ?? '{}');
  expect(stored.title_id ?? null).toBeNull();
});

describe('a seat the character may take (#5773)', () => {
  const template = (id: number, kind: number) => ({
    id,
    name: `Charter ${id}`,
    kind,
    charter_questions: [],
    features: [],
    holdings: [],
    default_succession_law: null,
    starting_kin_slots: 3,
  });
  const NOBLE = 1;
  const MERCHANT = 2;
  const inferna = { ...mockStartingArea, realm_id: 1 };
  const upbringing = (kinds: number[], ceiling = '') => ({
    ...mockUpbringingClaim,
    claimable_kind_ids: kinds,
    max_claim_tier: ceiling,
  });
  const written = {
    title_id: 2,
    realm_id: 1,
    template_id: 950,
    house_name: 'Thornwood',
    lands: { 2: { title_id: 2, land_name: '', description: 'Ash and vines.' } },
  };

  // The server holds the land the browser's draft names, unless ``held`` says otherwise.
  function show(
    id: number,
    stored: Record<string, unknown> | null,
    kinds: number[] = [],
    ceiling = '',
    area: { realm_id: number | null } = inferna,
    held = (stored?.title_id ?? null) as number | null
  ) {
    window.localStorage.clear();
    if (stored) window.localStorage.setItem(`almanach-founder-${id}`, JSON.stringify(stored));
    renderWithProviders(
      definer(
        createMockDraft({
          id,
          claimed_title: held,
          selected_area: { ...mockStartingArea, ...area },
          selected_origin_template: upbringing(kinds, ceiling),
        })
      )
    );
  }
  /** Picks Solfatara's card, and answers its Customize button, or null when it has none. */
  const customizeSolfatara = async () => {
    await userEvent.click(screen.getByRole('button', { name: 'Solfatara' }));
    return screen.queryByRole('button', { name: 'Customize' });
  };

  beforeEach(() => {
    mockTitles = [
      {
        id: 2,
        name: 'Solfatara',
        tier: 'county',
        templates: [template(949, MERCHANT), template(950, NOBLE)],
      },
    ];
  });
  test('the page lists the realm of the starting area and no other', async () => {
    show(601, { ...written, title_id: null, realm_id: 9 });
    expect(await customizeSolfatara()).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Change realm' })).not.toBeInTheDocument();
  });

  test('a starting area with no realm lets the player choose the realm', async () => {
    mockRealms = [{ ...infernaRealm, id: 2, name: 'Umbros' }, infernaRealm];
    show(606, null, [], '', { realm_id: null });
    expect(screen.queryByRole('button', { name: 'Solfatara' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Change realm' }));
    await userEvent.click(screen.getByRole('button', { name: 'Inferna' }));
    await customize('Solfatara');
    const stored = JSON.parse(window.localStorage.getItem('almanach-founder-606') ?? '{}');
    expect(stored).toMatchObject({ title_id: 2, realm_id: 1 });
  });

  test('a kind of family the upbringing does not offer has no Customize button', async () => {
    show(602, null, [3]);
    expect(await customizeSolfatara()).not.toBeInTheDocument();
  });

  test('a title with no charter to found a house on has no Customize button', async () => {
    // Regression for a claim that left the page on "Loading…" for good.
    mockTitles = [{ id: 2, name: 'Solfatara', tier: 'county', templates: [] }];
    show(607, { ...written, template_id: null });
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
    expect(await customizeSolfatara()).not.toBeInTheDocument();
  });

  test('a claim takes the charter whose kind the upbringing offers', async () => {
    show(603, null, [NOBLE]);
    await customize('Solfatara');
    const stored = JSON.parse(window.localStorage.getItem('almanach-founder-603') ?? '{}');
    expect(stored.template_id).toBe(950);
  });

  test('Pick a Family in the contents goes back there and keeps what was written', async () => {
    show(604, written);
    expect(screen.getByLabelText('name')).toHaveValue('Thornwood');
    await userEvent.click(screen.getByRole('button', { name: 'Pick a Family' }));
    await customize('Solfatara');
    expect(screen.getByLabelText('name')).toHaveValue('Thornwood');
    const stored = JSON.parse(window.localStorage.getItem('almanach-founder-604') ?? '{}');
    expect(stored.lands[2].description).toBe('Ash and vines.');
  });

  test('the page opens at the overview when the server holds no land for the application', async () => {
    // #6162: joining a family lets the land go while the browser keeps it.
    show(608, written, [], '', inferna, null);
    expect(await customizeSolfatara()).toBeInTheDocument();
    expect(screen.queryByLabelText('name')).not.toBeInTheDocument();
    const kept = JSON.parse(window.localStorage.getItem('almanach-founder-608') ?? '{}');
    expect(kept.house_name).toBe('Thornwood');
  });

  test.each([
    ['stands in another realm', { ...written, title_id: 77, realm_id: 9 }, [], ''],
    ['is held by a house', { ...written, title_id: 1 }, [], ''],
    ['ranks above the upbringing', written, [], 'barony'],
    ['is of a kind that the upbringing does not offer', written, [3], ''],
  ])(
    'the page opens at the overview when the stored one %s',
    async (_why, stored, kinds, ceiling) => {
      show(605, stored, kinds, ceiling);
      expect(screen.getByRole('button', { name: 'Solfatara' })).toBeInTheDocument();
      expect(screen.queryByLabelText('name')).not.toBeInTheDocument();
      // Nothing the player wrote is lost.
      const kept = JSON.parse(window.localStorage.getItem('almanach-founder-605') ?? '{}');
      expect(kept.house_name).toBe('Thornwood');
    }
  );
});
