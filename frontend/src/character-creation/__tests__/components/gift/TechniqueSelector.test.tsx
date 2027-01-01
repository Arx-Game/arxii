/**
 * TechniqueSelector Component Tests (#2426 Task 10)
 *
 * Covers the technique-pick budget cap, the tradition-technique-row badge, the words the
 * list no longer shows (#5204), a list of one arriving open, and that selection writes
 * `selected_technique_ids` — porting the old CantripSelector.test.tsx
 * selection-writes-draft-keys pattern.
 */

import { codexKeys } from '@/codex/queries';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { TechniqueSelector } from '../../../components/gift/TechniqueSelector';
import { characterCreationKeys } from '../../../queries';
import type { CGTechniqueOption, CharacterDraft } from '../../../types';
import {
  createMockDraft,
  mockCGTechniqueOptionPool,
  mockCGTechniqueOptions,
  mockPath,
  mockTradition,
} from '../../fixtures';
import {
  createTestQueryClient,
  renderWithCharacterCreationProviders,
  seedQueryData,
} from '../../testUtils';
import { makeCodexEntry } from '@/test/utils/codexFixtures';
import { getCGTechniqueOptions } from '../../../api';

const updateDraftMock = vi.fn();

vi.mock('../../../api', () => ({
  getCGTechniqueOptions: vi.fn(),
  getCGExplanations: vi.fn(),
  getPersonalizationOptions: vi.fn(),
  updateDraft: (...args: unknown[]) => updateDraftMock(...args),
}));

const GIFT_ID = 1;

function renderSelector(
  draft: CharacterDraft,
  options: CGTechniqueOption[] = mockCGTechniqueOptions
) {
  const queryClient = createTestQueryClient();
  seedQueryData(queryClient, characterCreationKeys.cgTechniqueOptions(draft, GIFT_ID), options);
  // "Veil of Whispers" carries codex_entry_id 20 — CodexTerm/CodexModal mount
  // unconditionally and fetch on render, not just on open. Seed it so that
  // fetch never hits the (unmocked, real) codex API in tests.
  seedQueryData(queryClient, codexKeys.entry(20), makeCodexEntry({ id: 20 }));
  return renderWithCharacterCreationProviders(
    <TechniqueSelector draft={draft} giftId={GIFT_ID} />,
    { queryClient }
  );
}

describe('TechniqueSelector', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    updateDraftMock.mockResolvedValue({});
  });

  it('groups techniques by category using the archetype labels', () => {
    const draft = createMockDraft({ id: 1, selected_tradition: mockTradition });
    renderSelector(draft);

    expect(screen.getByText('Offense')).toBeInTheDocument();
    expect(screen.getByText('Defense')).toBeInTheDocument();
    expect(screen.getByText('Utility')).toBeInTheDocument();
  });

  it('badges tradition technique rows with the tradition name', () => {
    const draft = createMockDraft({ id: 1, selected_tradition: mockTradition });
    renderSelector(draft);

    expect(screen.getByText('The Whispering Path technique')).toBeInTheDocument();
  });

  // #5204: no counter and no "Pool" tag. Only a character with a bonus pick is told a number.
  it('says how many may be chosen only when it is more than one', () => {
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 2,
      draft_data: { selected_technique_ids: [10] },
    });
    const { container } = renderSelector(draft);

    expect(screen.getByText('Choose up to 2 techniques')).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/of 2 chosen|Pool/);
  });

  it('shows no count and no "Pool" tag to a character with one pick', () => {
    const draft = createMockDraft({ id: 1, selected_tradition: mockTradition });
    const { container } = renderSelector(draft);

    expect(container).not.toHaveTextContent(/Choose up to|chosen|Pool/);
  });

  // #5204 (owner ruling 2026-11-18): a list of one arrives open and nothing is chosen.
  it('opens a list of one and selects nothing', () => {
    const draft = createMockDraft({ id: 1, selected_tradition: mockTradition });
    const { container } = renderSelector(draft, [mockCGTechniqueOptionPool]);

    expect(container.querySelector('details.entry')).toHaveAttribute('open');
    expect(container.querySelector('li.chosen')).toBeNull();
    expect(updateDraftMock).not.toHaveBeenCalled();
  });

  it('leaves a list of several closed', () => {
    const draft = createMockDraft({ id: 1, selected_tradition: mockTradition });
    const { container } = renderSelector(draft);

    expect(container.querySelector('details.entry[open]')).toBeNull();
  });

  it('selecting a technique writes selected_technique_ids', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 2,
      draft_data: { selected_technique_ids: [] },
    });
    renderSelector(draft);

    // The name sits in <summary> (toggles the entry open/closed); the foot
    // door is the selection control this test exercises.
    await user.click(screen.getAllByRole('button', { name: 'Select Shadow Strike' }).at(-1)!);

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({ selected_technique_ids: [10] }),
        })
      );
    });
  });

  it('deselecting an already-picked technique is always allowed, even at budget', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 1,
      draft_data: { selected_technique_ids: [10] },
    });
    renderSelector(draft);

    // The Selected mark in the name row toggles: pressing it on an
    // already-chosen technique deselects it (same handler as the foot's Clear).
    await user.click(screen.getByRole('button', { name: 'Selected Shadow Strike' }));

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({ selected_technique_ids: [] }),
        })
      );
    });
  });

  it('deselecting a technique prunes its personalization picks in the same write', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 1,
      draft_data: {
        selected_technique_ids: [10],
        technique_personalizations: {
          '10': { custom_name: 'Winterbite' },
          '99': { custom_name: 'Untouched' },
        },
      },
    });
    renderSelector(draft);

    await user.click(screen.getByRole('button', { name: 'Selected Shadow Strike' }));

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({
            selected_technique_ids: [],
            technique_personalizations: { '99': { custom_name: 'Untouched' } },
          }),
        })
      );
    });
  });

  it('deselecting one technique preserves another pick that landed in the cache after this render (#4099 final fix)', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 2,
      draft_data: {
        selected_technique_ids: [10, 11],
        technique_personalizations: {},
      },
    });

    const queryClient = createTestQueryClient();
    // TechniqueSelector never subscribes to the draft query via `useQuery` —
    // only reads it with `getQueryData` at mutation time — so with the
    // default test `gcTime: 0` it would otherwise be garbage-collected
    // instantly.
    queryClient.setQueryDefaults(characterCreationKeys.draft(), {
      gcTime: Infinity,
      staleTime: Infinity,
    });
    queryClient.setQueryData(characterCreationKeys.draft(), draft);
    seedQueryData(
      queryClient,
      characterCreationKeys.cgTechniqueOptions(draft, GIFT_ID),
      mockCGTechniqueOptions
    );
    seedQueryData(queryClient, codexKeys.entry(20), makeCodexEntry({ id: 20 }));

    renderWithCharacterCreationProviders(<TechniqueSelector draft={draft} giftId={GIFT_ID} />, {
      queryClient,
    });

    // Simulate a sibling write (e.g. PersonalizationPanel for technique 11)
    // landing in the cache after this component's own render, without
    // TechniqueSelector ever re-rendering with an updated `draft` prop — the
    // only way the deselect write below can see it is by reading the query
    // cache fresh at mutation time, not this render's stale `draft` prop.
    queryClient.setQueryData<CharacterDraft>(characterCreationKeys.draft(), (current) => ({
      ...(current ?? draft),
      draft_data: {
        ...(current ?? draft).draft_data,
        technique_personalizations: { '11': { custom_name: 'Other Pick' } },
      },
    }));

    await user.click(screen.getByRole('button', { name: 'Selected Shadow Strike' }));

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({
            selected_technique_ids: [11],
            technique_personalizations: { '11': { custom_name: 'Other Pick' } },
          }),
        })
      );
    });
  });

  // Regression for #6195. A Path changed after the Gift was picked left the first Path's techniques
  // in the list, and the server refused every one of them.
  it('lists the new techniques and drops the old pick when the Path changes', async () => {
    const [first, second] = mockCGTechniqueOptions;
    const pathed = (id: number, selected: number[]) =>
      createMockDraft({
        id: 1,
        selected_tradition: mockTradition,
        selected_path: { ...mockPath, id },
        draft_data: { selected_technique_ids: selected },
      });
    vi.mocked(getCGTechniqueOptions).mockResolvedValueOnce([first]).mockResolvedValueOnce([second]);
    const queryClient = createTestQueryClient();
    seedQueryData(queryClient, codexKeys.entry(20), makeCodexEntry({ id: 20 }));

    const { rerender } = renderWithCharacterCreationProviders(
      <TechniqueSelector draft={pathed(1, [first.id])} giftId={GIFT_ID} />,
      { queryClient }
    );
    await screen.findByText(first.name);

    rerender(<TechniqueSelector draft={pathed(2, [first.id])} giftId={GIFT_ID} />);

    expect(await screen.findByText(second.name)).toBeInTheDocument();
    expect(screen.queryByText(first.name)).not.toBeInTheDocument();
    await waitFor(() =>
      expect(updateDraftMock).toHaveBeenCalledWith(1, {
        draft_data: { selected_technique_ids: [] },
      })
    );
  });

  it('caps additional picks at the budget: an over-budget technique offers no doors', () => {
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      starting_technique_picks: 1,
      draft_data: { selected_technique_ids: [10] },
    });
    renderSelector(draft);

    // Already at budget (1 of 1). The unchosen technique stays readable and
    // tagged, but carries no Select mark or door at all (matching Heritage)
    // rather than a control that silently refuses.
    expect(screen.queryByRole('button', { name: 'Select Umbral Wall' })).not.toBeInTheDocument();
    expect(screen.getAllByText('Budget reached').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Selected Shadow Strike' })).toBeInTheDocument();
  });
});
