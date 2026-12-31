/**
 * Pick a Family (#6163): the realm's lands drawn under the lands they are sworn to, the
 * two counts on a card, "Available" against "No house yet", Join and Customize, and a name
 * with no words to read left plain.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import type { LadderRow } from '@/almanach/types';
import { HousesOverview } from '../../../components/lineage/HousesOverview';
import { mockNobleFamily } from '../../fixtures';
import type { Family } from '../../../types';

function land(over: Partial<LadderRow> & Pick<LadderRow, 'title_id' | 'name' | 'tier'>) {
  return {
    is_defined: true,
    level: 0,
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
    population: 0,
    claimable: false,
    seat_domain_id: null,
    comes_with: '',
    chain_top_id: over.title_id,
    claimant_name: '',
    family_id: null,
    land_line: '',
    land_text: '',
    ...over,
  } satisfies LadderRow;
}

const house = (id: number, name: string, over: Partial<Family> = {}): Family => ({
  ...mockNobleFamily,
  id,
  name,
  description: '',
  house_description: '',
  available_characters: 0,
  ...over,
});

const ASHBY = house(11, 'Ashby', {
  description: 'Lords of the high moor.',
  house_description: 'The Ashby have held the moor since the first frost.',
  available_characters: 2,
});
const OLLANDER = house(12, 'Ollander', { available_characters: 1 });
const VELL = house(13, 'Vell', { description: 'PLACEHOLDER: words to come' });
const WANDERING = house(14, 'Thistlecombe', { available_characters: 3 });

const EMPIRE = land({
  title_id: 1,
  name: 'Empire of Quill',
  tier: 'empire',
  house_id: 1,
  house_name: 'Ashby',
  family_id: ASHBY.id,
});
const FENMARK = land({
  title_id: 2,
  name: 'Fenmark',
  tier: 'kingdom',
  parent_title_id: 1,
  house_id: 2,
  house_name: 'Ollander',
  family_id: OLLANDER.id,
});
const BRIGHTWATER = land({ title_id: 3, name: 'Brightwater', tier: 'duchy', parent_title_id: 2 });
const CORROW = land({
  title_id: 4,
  name: 'Corrow',
  tier: 'county',
  parent_title_id: 3,
  claimable: true,
  land_line: 'Reed beds and herons.',
  land_text: 'A wet county of reed beds, herons and long memories.',
});
const DUNMERE = land({
  title_id: 5,
  name: 'Dunmere',
  tier: 'county',
  parent_title_id: 3,
  house_id: 3,
  house_name: 'Vell',
  family_id: VELL.id,
  // Long text and no short line: still a name with words to read.
  land_text: 'Dunmere keeps its dykes in repair.',
});
const BARONY_A = land({
  title_id: 6,
  name: '',
  is_defined: false,
  tier: 'barony',
  parent_title_id: 4,
  claimable: true,
});
const BARONY_B = { ...BARONY_A, title_id: 7, chain_top_id: 7 };

let mockRows: LadderRow[] = [];
vi.mock('@/almanach/queries', () => ({
  useRealms: () => ({
    data: { results: [{ id: 1, name: 'Quill', formal_name: '', unclaimed_by_tier: {} }] },
  }),
  useLadder: () => ({ data: { rows: mockRows, unclaimed_by_tier: {} } }),
}));
vi.mock('@/character-creation/queries', () => ({
  useCGExplanations: () => ({ data: { family_overview_intro: 'Words staff wrote.' } }),
}));

const onJoin = vi.fn();
const onCustomize = vi.fn();
beforeEach(() => {
  mockRows = [EMPIRE, FENMARK, BRIGHTWATER, CORROW, DUNMERE, BARONY_A, BARONY_B];
  onJoin.mockReset();
  onCustomize.mockReset();
});

function show(houses: Family[] = [ASHBY, OLLANDER, VELL], refusal: string | null = null) {
  return render(
    <HousesOverview
      realmId={1}
      houses={houses}
      isOpen={(row) => row.claimable}
      onJoin={onJoin}
      onCustomize={onCustomize}
      refusal={refusal}
    />
  );
}

/** The card a land's name button picks. */
const cardOf = (name: string) =>
  screen.getByRole('button', { name }).closest('.stance') as HTMLElement;

test('draws each land under the land it is sworn to, and opens a land on a click', async () => {
  const { container } = show();
  expect(screen.getByText('Words staff wrote.')).toBeInTheDocument();
  expect(container.querySelector('.ho-top')).toContainElement(cardOf('Empire of Quill'));
  const fenmarkColumn = cardOf('Fenmark').closest('.ho-column') as HTMLElement;
  expect(fenmarkColumn).toContainElement(cardOf('Brightwater'));
  // A duchy's counties wait for a click on it.
  expect(screen.queryByRole('button', { name: 'Corrow' })).not.toBeInTheDocument();

  await userEvent.click(screen.getByRole('button', { name: 'Brightwater' }));
  const brightwater = cardOf('Brightwater').closest('.ho-node') as HTMLElement;
  expect(brightwater).toContainElement(cardOf('Corrow'));
  expect(brightwater).toContainElement(cardOf('Dunmere'));
});

test('a card counts its characters and the free lands under it', async () => {
  show();
  expect(within(cardOf('Empire of Quill')).getByText('Characters: 2 available')).toBeVisible();
  // Corrow and its two unnamed baronies.
  expect(within(cardOf('Empire of Quill')).getByText('Vassal Houses: 3 available')).toBeVisible();
  expect(within(cardOf('Brightwater')).getByText('No house yet')).toBeVisible();
  expect(within(cardOf('Brightwater')).getByText('Vassal Houses: 3 available')).toBeVisible();

  await userEvent.click(screen.getByRole('button', { name: 'Brightwater' }));
  expect(within(cardOf('Corrow')).getByText('Available')).toBeVisible();
  expect(within(cardOf('Corrow')).getByText('Vassal Houses: 2 available')).toBeVisible();
  // A house with no character to take says nothing about characters.
  expect(cardOf('Dunmere')).toHaveTextContent('House Vell');
  expect(cardOf('Dunmere')).not.toHaveTextContent('Characters');
});

test('Join saves the house a character is available in', async () => {
  show();
  await userEvent.click(screen.getByRole('button', { name: 'Fenmark' }));
  expect(screen.getByText('Empire of Quill', { selector: '.ho-chain' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Join House Ollander' }));
  expect(onJoin).toHaveBeenCalledWith(OLLANDER.id);
});

test('Customize takes the picked land, and one card stands for the unnamed baronies', async () => {
  show();
  await userEvent.click(screen.getByRole('button', { name: 'Brightwater' }));
  expect(screen.queryByRole('button', { name: 'Customize' })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Corrow' }));
  await userEvent.click(screen.getByRole('button', { name: 'Customize' }));
  expect(onCustomize).toHaveBeenCalledWith(CORROW);

  expect(screen.getAllByRole('button', { name: 'Barony' })).toHaveLength(1);
  await userEvent.click(screen.getByRole('button', { name: 'Barony' }));
  await userEvent.click(screen.getByRole('button', { name: 'Customize' }));
  expect(onCustomize).toHaveBeenLastCalledWith(BARONY_A);
});

test('a name with words is a link to them, and a name without is plain', async () => {
  show();
  await userEvent.click(screen.getByRole('button', { name: 'House Ashby' }));
  const reading = screen.getByRole('heading', { name: 'House Ashby' }).closest('.ho-box');
  expect(reading).toHaveTextContent('The Ashby have held the moor since the first frost.');
  expect(within(reading as HTMLElement).getByRole('link', { name: 'House page' })).toHaveAttribute(
    'href',
    `/families/${ASHBY.id}`
  );

  await userEvent.click(screen.getByRole('button', { name: 'Brightwater' }));
  // A placeholder line counts as no words: House Vell is plain text on its card.
  expect(screen.queryByRole('button', { name: 'House Vell' })).not.toBeInTheDocument();
  expect(within(cardOf('Dunmere')).getByText('House Vell')).toBeVisible();

  // A land is a link when it has either text, and plain with neither.
  expect(screen.getByRole('button', { name: 'Dunmere' })).toHaveClass('ho-link');
  expect(screen.getByRole('button', { name: 'Brightwater' })).not.toHaveClass('ho-link');

  // A land's own words show on its pick, with no page to link to.
  await userEvent.click(screen.getByRole('button', { name: 'Corrow' }));
  const landReading = screen.getByText(/long memories/).closest('.ho-box') as HTMLElement;
  expect(within(landReading).queryByRole('link')).not.toBeInTheDocument();
});

test('a refused land is said in the panel, beside the button that was pressed', () => {
  const { container } = show(undefined, 'That land is held by another application.');
  expect(container.querySelector('.ho-panel')).toContainElement(screen.getByRole('alert'));
});

test('a house with a character and no land on the ladder is listed under the cards', async () => {
  // A house of another realm is not this realm's to list.
  const elsewhere = house(15, 'Farhold', { available_characters: 1, origin_realm: 2 });
  show([ASHBY, OLLANDER, VELL, WANDERING, elsewhere]);
  expect(screen.queryByText('House Farhold')).not.toBeInTheDocument();
  const row = screen.getByText('House Thistlecombe').closest('li') as HTMLElement;
  expect(row).toHaveTextContent('Characters: 3 available');
  await userEvent.click(within(row).getByRole('button', { name: 'Join House Thistlecombe' }));
  expect(onJoin).toHaveBeenCalledWith(WANDERING.id);
});
