/**
 * SchoolingStances Component Tests (#3675).
 *
 * The standard schooling set under a `living_masters` tradition: three
 * stances at rank 0, 1 and 2, syncing a Tradition Training entry at the
 * picked rank (rank 0 clears the pick).
 */

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { SchoolingStances } from '../../../components/offers/SchoolingStances';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import type { SchoolingLineRow, Tradition } from '../../../types';
import { createMockDraft, mockTradition } from '../../fixtures';
import { renderWithCharacterCreationProviders } from '../../testUtils';
import { unreachableClasses } from './classGuard';

const mutate = vi.fn();
let draftDistinctions: DraftDistinctionEntry[];
// Mutable so a test can flip isPending before rendering (F2, #3675 final fix).
let syncState = { isPending: false, isError: false };

vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: draftDistinctions }),
  useSyncDistinctions: () => ({ mutate, ...syncState }),
}));

const newlyTakenIn: SchoolingLineRow = {
  schooling_line_id: 1,
  rank: 0,
  name: 'Newly taken in',
  player_line: 'Taken in after the Glimpse.',
  price: 0,
  techniques: 1,
  training_points: 0,
  grants_distinction_id: null,
  grants_distinction_name: null,
  offer_id: null,
};

const trainedForYears: SchoolingLineRow = {
  schooling_line_id: 2,
  rank: 1,
  name: 'Trained for years',
  player_line: 'Trained since youth.',
  price: 1,
  techniques: 2,
  training_points: 20,
  grants_distinction_id: 77,
  grants_distinction_name: 'Tradition Training',
  offer_id: 201,
};

const raisedWithinIt: SchoolingLineRow = {
  schooling_line_id: 3,
  rank: 2,
  name: 'Raised within it',
  player_line: 'Born to it.',
  price: 2,
  techniques: 3,
  training_points: 40,
  grants_distinction_id: 77,
  grants_distinction_name: 'Tradition Training',
  offer_id: 202,
};

const tradition: Tradition = {
  ...mockTradition,
  state: 'living_masters',
  schooling: [newlyTakenIn, trainedForYears, raisedWithinIt],
};

beforeEach(() => {
  mutate.mockClear();
  syncState = { isPending: false, isError: false };
  draftDistinctions = [];
});

describe('SchoolingStances', () => {
  it('renders three stances with their prices and technique counts', () => {
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    expect(screen.getByText('Free')).toBeInTheDocument();
    expect(screen.getByText('1 technique')).toBeInTheDocument();
    expect(screen.getByText('2 techniques')).toBeInTheDocument();
    expect(screen.getByText('3 techniques')).toBeInTheDocument();
  });

  it('names the training distinction each stance grants, or no training on rank 0 (#4659)', () => {
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    expect(screen.getByText('no training')).toHaveClass('none');
    expect(screen.getByText('Tradition Training 1')).toHaveClass('grant');
    expect(screen.getByText('Tradition Training 2')).toBeInTheDocument();
    expect(screen.queryByText(/magic skills/i)).not.toBeInTheDocument();
  });

  it('a ranked stance with no granted distinction shows no training line (#4659)', () => {
    renderWithCharacterCreationProviders(
      <SchoolingStances
        draft={createMockDraft()}
        tradition={{
          ...tradition,
          schooling: [
            newlyTakenIn,
            { ...trainedForYears, grants_distinction_name: null },
            raisedWithinIt,
          ],
        }}
      />
    );
    const unnamed = screen.getByRole('button', { name: /Trained for years/ });
    expect(unnamed).not.toHaveTextContent(/Tradition Training/);
  });

  it('the rank-0 line routes through copy key offers_schooling_no_training (#4659)', () => {
    renderWithCharacterCreationProviders(
      <SchoolingStances
        draft={createMockDraft()}
        tradition={tradition}
        copy={{ offers_schooling_no_training: 'untaught' }}
      />
    );
    expect(screen.getByText('untaught')).toHaveClass('none');
  });

  it('picking rank 2 syncs Tradition Training at rank 2 with its offer id', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    await user.click(screen.getByRole('button', { name: /Raised within it/ }));
    expect(mutate).toHaveBeenCalledWith([{ id: 77, rank: 2, offer_id: 202 }]);
  });

  it('picking rank 0 removes the existing schooling pick', async () => {
    draftDistinctions = [
      {
        distinction_id: 77,
        distinction_name: 'Tradition Training',
        distinction_slug: 'tradition-training',
        category_slug: 'magic',
        rank: 1,
        max_rank: 1,
        cost: 1,
        notes: '',
        offer_ids: [201],
        sources: ['Trained for years'],
        arrivals: ['choice'],
      },
    ];
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    await user.click(screen.getByRole('button', { name: /Newly taken in/ }));
    expect(mutate).toHaveBeenCalledWith([]);
  });

  it('disables every stance while the sync mutation is pending (#3675 final fix F2)', () => {
    syncState = { isPending: true, isError: false };
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    expect(screen.getByRole('button', { name: /Newly taken in/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Raised within it/ })).toBeDisabled();
  });

  it('prints the sync error hint when the mutation fails', () => {
    syncState = { isPending: false, isError: true };
    renderWithCharacterCreationProviders(
      <SchoolingStances draft={createMockDraft()} tradition={tradition} />
    );
    expect(screen.getByText('That pick did not save. Try again.')).toBeInTheDocument();
  });

  it('the Free word routes through copy key offers_word_free (#3675 final fix F5)', () => {
    renderWithCharacterCreationProviders(
      <SchoolingStances
        draft={createMockDraft()}
        tradition={tradition}
        copy={{ offers_word_free: 'Gratuit' }}
      />
    );
    expect(screen.getByText('Gratuit')).toBeInTheDocument();
    expect(screen.queryByText('Free')).not.toBeInTheDocument();
  });

  it('emits no class hook that cg.css has no rule reaching it (#3667 shape)', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <div className="field">
          <label>How you came to it</label>
          <SchoolingStances draft={createMockDraft()} tradition={tradition} />
        </div>
      </div>
    );
    expect(unreachableClasses(container)).toEqual([]);
  });
});
