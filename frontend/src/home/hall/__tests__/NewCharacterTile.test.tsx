/**
 * NewCharacterTile tests (#3996) — the Hall's start-a-character tile and its
 * full-slots state.
 */
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { NewCharacterTile } from '../NewCharacterTile';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { CharacterSlots } from '@/evennia_replacements/types';
import { makeRosterEntry } from '@/test/utils/accountFixtures';

const mockFreeze = vi.fn();
const mockThaw = vi.fn();
const mockGiveUp = vi.fn();
vi.mock('@/roster/queries', () => ({
  useFreezeEntryMutation: () => ({ mutate: mockFreeze, isPending: false }),
  useThawEntryMutation: () => ({ mutate: mockThaw, isPending: false }),
  useGiveUpEntryMutation: () => ({ mutate: mockGiveUp, isPending: false }),
}));

const aria = makeRosterEntry({ character_id: 41 });
const bram = makeRosterEntry({
  id: 2,
  name: 'Bram',
  activity_requirement: 'HIGH',
  creation_provenance: 'staff',
});

const roomy: CharacterSlots = {
  total: 4,
  used: 1,
  activity_total: 1,
  activity_used: 0,
  holders: [{ kind: 'character', name: 'Aria', roster_entry_id: 1, counts: true, activity: false }],
};

const full: CharacterSlots = {
  total: 2,
  used: 2,
  activity_total: 1,
  activity_used: 1,
  holders: [
    { kind: 'character', name: 'Aria', roster_entry_id: 1, counts: true, activity: false },
    { kind: 'character', name: 'Bram', roster_entry_id: 2, counts: true, activity: true },
  ],
};

describe('NewCharacterTile', () => {
  afterEach(() => vi.clearAllMocks());

  it('shows the count and both start actions with a free slot', () => {
    renderWithProviders(<NewCharacterTile slots={roomy} characters={[aria]} />);
    expect(screen.getByText('1 of 4')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Browse the roster' })).toHaveAttribute(
      'href',
      '/roster'
    );
    expect(screen.getByRole('link', { name: 'Create a character' })).toHaveAttribute(
      'href',
      '/characters/create'
    );
  });

  it('shows no count for an exempt account', () => {
    renderWithProviders(<NewCharacterTile slots={{ ...roomy, total: null }} characters={[aria]} />);
    expect(screen.queryByText(/ of /)).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Create a character' })).toBeInTheDocument();
  });

  it('disables the actions when full and names each holder with its free-up action', () => {
    renderWithProviders(<NewCharacterTile slots={full} characters={[aria, bram]} />);
    expect(screen.getByRole('button', { name: 'Browse the roster' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Create a character' })).toBeDisabled();
    const list = screen.getByRole('list', { name: 'Slots in use' });
    expect(list).toHaveTextContent('Aria');
    expect(list).toHaveTextContent('Bram');
    expect(screen.getByRole('button', { name: 'Freeze' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Give up' })).toBeInTheDocument();
  });

  it('lists a draft with a link back into character creation', () => {
    const withDraft: CharacterSlots = {
      ...full,
      holders: [
        ...full.holders.slice(0, 1),
        { kind: 'draft', name: 'draft', roster_entry_id: null, counts: true, activity: false },
      ],
    };
    renderWithProviders(<NewCharacterTile slots={withDraft} characters={[aria]} />);
    expect(screen.getByRole('link', { name: 'Finish or discard' })).toHaveAttribute(
      'href',
      '/characters/create'
    );
  });

  it('confirms a give-up and runs the mutation for that entry', async () => {
    const user = userEvent.setup();
    renderWithProviders(<NewCharacterTile slots={full} characters={[aria, bram]} />);
    await user.click(screen.getByRole('button', { name: 'Give up' }));
    expect(screen.getByText('Give up Bram?')).toBeInTheDocument();
    expect(screen.getByText(/returns to the roster for other players/)).toBeInTheDocument();
    await user.click(screen.getByTestId('slot-action-confirm'));
    expect(mockGiveUp).toHaveBeenCalledWith(2, expect.anything());
    expect(mockFreeze).not.toHaveBeenCalled();
  });

  // Regression for #5751. The row of a waiting application held a slot and led nowhere.
  it('links a waiting application to the page that withdraws it', () => {
    const waiting: CharacterSlots = {
      ...full,
      holders: [
        full.holders[0],
        { kind: 'application', name: 'Ysmay', roster_entry_id: 7, counts: true, activity: true },
      ],
    };
    renderWithProviders(<NewCharacterTile slots={waiting} characters={[aria]} />);
    expect(screen.getByRole('link', { name: 'Application pending' })).toHaveAttribute(
      'href',
      '/characters/7'
    );
  });
});
