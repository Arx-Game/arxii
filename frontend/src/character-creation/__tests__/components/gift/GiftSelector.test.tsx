/**
 * GiftSelector Component Tests (#2426 Task 10)
 *
 * Ports the selection-writes-draft-keys pattern from the old
 * CantripSelector.test.tsx (now removed with the cantrip UI).
 */

import { codexKeys } from '@/codex/queries';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { GiftSelector } from '../../../components/gift/GiftSelector';
import { characterCreationKeys } from '../../../queries';
import type { CharacterDraft } from '../../../types';
import { createMockDraft, mockCGGiftOptions, mockPath, mockTradition } from '../../fixtures';
import {
  createTestQueryClient,
  renderWithCharacterCreationProviders,
  seedQueryData,
} from '../../testUtils';
import { makeCodexEntry } from '@/test/utils/codexFixtures';

const updateDraftMock = vi.fn();

// Mock the API module — updateDraft is the only call the mutation actually fires;
// getCGGifts is never invoked because the query cache is pre-seeded below.
vi.mock('../../../api', () => ({
  getCGGifts: vi.fn(),
  getCGExplanations: vi.fn(),
  updateDraft: (...args: unknown[]) => updateDraftMock(...args),
}));

function renderSelector(draft: CharacterDraft, gifts = mockCGGiftOptions) {
  const queryClient = createTestQueryClient();
  seedQueryData(
    queryClient,
    characterCreationKeys.cgGiftsFor(
      draft.id,
      draft.selected_path?.id ?? null,
      draft.selected_tradition?.id ?? null
    ),
    gifts
  );
  seedQueryData(queryClient, characterCreationKeys.explanations(), {});
  // The gift options include a codex_entry_id (12) — CodexTerm/CodexModal mount
  // unconditionally and fetch on render, not just on open. Seed it so that
  // fetch never hits the (unmocked, real) codex API in tests.
  seedQueryData(queryClient, codexKeys.entry(12), makeCodexEntry({ id: 12 }));
  return renderWithCharacterCreationProviders(<GiftSelector draft={draft} />, { queryClient });
}

describe('GiftSelector', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    updateDraftMock.mockResolvedValue({});
  });

  it('renders gift cards from the gift-options query', () => {
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      selected_path: mockPath,
    });
    renderSelector(draft);

    expect(screen.getByText('Whispers of Shadow')).toBeInTheDocument();
    expect(screen.getByText('Flame Ascendant')).toBeInTheDocument();
  });

  // #5204 (owner ruling 2026-11-18): a list of one arrives open and nothing is chosen.
  it('opens a list of one and selects nothing; a list of several stays closed', () => {
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      selected_path: mockPath,
    });
    const several = renderSelector(draft);
    expect(several.container.querySelector('details.entry[open]')).toBeNull();
    several.unmount();

    const { container } = renderSelector(draft, mockCGGiftOptions.slice(0, 1));
    expect(container.querySelector('details.entry')).toHaveAttribute('open');
    expect(container.querySelector('li.chosen')).toBeNull();
    expect(updateDraftMock).not.toHaveBeenCalled();
  });

  it("tags a Gift the draft's Tradition favors with the training it adds (#4659)", () => {
    const base = createMockDraft({ id: 1 });
    const draft = createMockDraft({
      id: 1,
      magic_training: {
        ...base.magic_training!,
        base_sources: [{ name: 'Tradition Training', rank: 1, points: 20, show_rank: true }],
        gift_match_points: 15,
      },
      selected_tradition: mockTradition,
      selected_path: mockPath,
    });
    renderSelector(draft);

    // A tag of its own beside the kind, never folded into it.
    const tag = screen.getByText('+15 training');
    expect(tag).toHaveClass('tag');
    expect(screen.getAllByText('+15 training')).toHaveLength(1);
    expect(screen.getAllByText('major')).toHaveLength(2);
  });

  it('shows no training tag to a draft with no training, which gets no bonus', () => {
    renderSelector(
      createMockDraft({ id: 1, selected_tradition: mockTradition, selected_path: mockPath })
    );
    expect(screen.queryByText(/training$/)).not.toBeInTheDocument();
  });

  it('shows a prompt instead of gift cards when no tradition is selected', () => {
    const draft = createMockDraft({ id: 1, selected_path: mockPath });
    renderSelector(draft);

    expect(screen.getByText('No tradition chosen.')).toBeInTheDocument();
    expect(screen.queryByText('Whispers of Shadow')).not.toBeInTheDocument();
  });

  it('selecting a gift writes selected_gift_id and clears selected_technique_ids', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      selected_path: mockPath,
      draft_data: { selected_gift_id: 2, selected_technique_ids: [99] },
    });
    renderSelector(draft);

    // Click the foot door: the entry name is plain text, and the gift's
    // codex link is a separate "Codex: ..." line in the entry body.
    await user.click(screen.getAllByRole('button', { name: 'Select Whispers of Shadow' }).at(-1)!);

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({
            selected_gift_id: 1,
            selected_technique_ids: [],
          }),
        })
      );
    });
  });

  it('clears a stale gift pick once the fetched gift list no longer contains it', async () => {
    // Simulates a tradition switch: the draft still has a gift pick from the
    // old tradition's catalog, but the newly fetched gift list (mockCGGiftOptions,
    // ids 1 and 2) doesn't include it.
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      selected_path: mockPath,
      draft_data: { selected_gift_id: 999, selected_technique_ids: [42] },
    });
    renderSelector(draft);

    await waitFor(() => {
      expect(updateDraftMock).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          draft_data: expect.objectContaining({
            selected_gift_id: null,
            selected_technique_ids: [],
          }),
        })
      );
    });
  });

  it('does not mutate when the selected gift is still present in the fetched list', async () => {
    const draft = createMockDraft({
      id: 1,
      selected_tradition: mockTradition,
      selected_path: mockPath,
      draft_data: { selected_gift_id: 1, selected_technique_ids: [] },
    });
    renderSelector(draft);

    // Let any effects settle, then confirm no defensive-reset mutate fired.
    await waitFor(() => {
      expect(screen.getByText('Whispers of Shadow')).toBeInTheDocument();
    });
    expect(updateDraftMock).not.toHaveBeenCalled();
  });
});
