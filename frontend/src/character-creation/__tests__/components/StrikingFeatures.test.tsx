/**
 * StrikingFeatures (#5283): the rows of the Appearance stage's Striking features block.
 *
 * The Appearance stage's own tests cover what the block offers and how a description is
 * shared. These cover the two things the block does by itself: the price (one free, then
 * one CG point each) and the draft's rows and points following a save at once.
 */

import { QueryClient } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import {
  StrikingFeatures,
  strikingFeatureCost,
  strikingFeatureName,
  type StrikingFeatureChoice,
} from '../../components/appearance/StrikingFeatures';
import { createStrikingFeature, deleteStrikingFeature, updateStrikingFeature } from '../../api';
import { characterCreationKeys } from '../../queries';
import type { CharacterDraft, DraftStrikingFeature } from '../../types';
import { createMockDraft } from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';

vi.mock('../../api', () => ({
  createStrikingFeature: vi.fn(),
  updateStrikingFeature: vi.fn(),
  deleteStrikingFeature: vi.fn(),
}));

const eyes: StrikingFeatureChoice = {
  key: 't:1',
  label: 'Eye color',
  traitId: 1,
  traitName: 'eye_color',
  description: 'grey as a winter sea',
};
const scar: StrikingFeatureChoice = {
  key: 'm:9',
  label: 'Seam',
  markingId: 9,
  description: '',
};
const row = (id: number, quality: string, marking = false): DraftStrikingFeature => ({
  id,
  trait: marking ? null : 1,
  trait_name: marking ? '' : 'eye_color',
  marking: marking ? 9 : null,
  quality,
});

function setUp(rows: DraftStrikingFeature[]) {
  const draft = createMockDraft({
    id: 7,
    cg_points_spent: 12 + strikingFeatureCost(rows.length),
    cg_points_remaining: 88 - strikingFeatureCost(rows.length),
    striking_features: rows,
  });
  // The cached draft has no reader in this test, so it is kept by hand: the default test
  // client drops an unread entry at once.
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity, staleTime: Infinity } },
  });
  queryClient.setQueryData(characterCreationKeys.draft(), draft);
  const onTraitLeft = vi.fn();
  renderWithCharacterCreationProviders(
    <StrikingFeatures
      draft={draft}
      features={[eyes, scar]}
      onDescribe={vi.fn()}
      onTraitLeft={onTraitLeft}
    />,
    { queryClient }
  );
  const cached = () => queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft())!;
  return { cached, onTraitLeft };
}

describe('StrikingFeatures', () => {
  beforeEach(() => {
    vi.mocked(createStrikingFeature).mockReset();
    vi.mocked(updateStrikingFeature).mockReset();
    vi.mocked(deleteStrikingFeature).mockReset();
  });

  it('prices the first row at nothing and each row after it at one point', () => {
    expect([0, 1, 2, 3, 4].map(strikingFeatureCost)).toEqual([0, 0, 1, 2, 3]);
  });

  it('names a row by its quality and its feature', () => {
    expect(strikingFeatureName('Alluring', 'Eye color')).toBe('Alluring eye color');
  });

  it('the first row moves no point and the second moves one, as soon as each save answers', async () => {
    const user = userEvent.setup();
    vi.mocked(createStrikingFeature).mockResolvedValueOnce(row(1, 'allure'));
    const { cached } = setUp([]);

    await user.click(screen.getByRole('button', { name: 'Add a striking feature' }));

    expect(createStrikingFeature).toHaveBeenCalledWith({ trait: 1, quality: 'allure' });
    await waitFor(() => expect(cached().striking_features).toEqual([row(1, 'allure')]));
    expect([cached().cg_points_spent, cached().cg_points_remaining]).toEqual([12, 88]);
  });

  it('a new row prefers a feature no row names yet', async () => {
    const user = userEvent.setup();
    vi.mocked(createStrikingFeature).mockResolvedValueOnce(row(2, 'allure', true));
    const { cached } = setUp([row(1, 'allure')]);

    await user.click(screen.getByRole('button', { name: 'Add a striking feature' }));

    expect(createStrikingFeature).toHaveBeenCalledWith({ marking: 9, quality: 'allure' });
    await waitFor(() => expect(cached().striking_features).toHaveLength(2));
    // The second row costs a point.
    expect([cached().cg_points_spent, cached().cg_points_remaining]).toEqual([13, 87]);
  });

  it('removing a row gives its point back and tells the page the trait has no row left', async () => {
    const user = userEvent.setup();
    vi.mocked(deleteStrikingFeature).mockResolvedValueOnce(undefined);
    const { cached, onTraitLeft } = setUp([row(1, 'allure'), row(2, 'menace', true)]);

    await user.click(screen.getByRole('button', { name: 'Remove alluring eye color' }));

    await waitFor(() => expect(cached().striking_features).toEqual([row(2, 'menace', true)]));
    expect([cached().cg_points_spent, cached().cg_points_remaining]).toEqual([12, 88]);
    expect(onTraitLeft).toHaveBeenCalledWith('eye_color');
  });

  it('a change of quality is one request for that row', async () => {
    const user = userEvent.setup();
    vi.mocked(updateStrikingFeature).mockResolvedValueOnce(row(1, 'majesty'));
    const { cached, onTraitLeft } = setUp([row(1, 'allure')]);

    await user.selectOptions(screen.getByRole('combobox', { name: 'Quality' }), 'majesty');

    expect(updateStrikingFeature).toHaveBeenCalledWith(1, { quality: 'majesty' });
    await waitFor(() => expect(cached().striking_features).toEqual([row(1, 'majesty')]));
    expect(onTraitLeft).not.toHaveBeenCalled();
  });

  it('moving a row to another feature keeps its quality when that feature is free of it', async () => {
    const user = userEvent.setup();
    vi.mocked(updateStrikingFeature).mockResolvedValueOnce(row(1, 'allure', true));
    const { onTraitLeft } = setUp([row(1, 'allure')]);

    await user.selectOptions(screen.getByRole('combobox', { name: 'Feature' }), 'm:9');

    expect(updateStrikingFeature).toHaveBeenCalledWith(1, { marking: 9 });
    await waitFor(() => expect(onTraitLeft).toHaveBeenCalledWith('eye_color'));
  });

  it('a feature that holds all three qualities is not offered to a new row', () => {
    setUp([row(1, 'allure'), row(2, 'menace'), row(3, 'majesty')]);
    const features = screen.getAllByRole('combobox', { name: 'Feature' });
    // Each row keeps its own feature; the other feature is the only move on offer.
    expect(Array.from(features[0].querySelectorAll('option')).map((o) => o.textContent)).toEqual([
      'Eye color',
      'Seam',
    ]);
    expect(screen.getByRole('button', { name: 'Add a striking feature' })).toBeEnabled();
  });
});
