/**
 * The card editor (#5654): the Edit mark on a card and the editor it opens. The
 * expectations come from the owner's rulings in the issue (staff only, words only, ask
 * before replacing staff's text), not from what the components print.
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChapterOffers } from '@/character-creation/components/offers/ChapterOffers';
import { createMockDraft } from '@/character-creation/__tests__/fixtures';
import { renderWithCharacterCreationProviders } from '@/character-creation/__tests__/testUtils';
import type { OffersResponse, VisibleOffer } from '@/character-creation/types';
import type { AccountData } from '@/evennia_replacements/types';
import { mockAccount, mockStaffAccount } from '@/test/mocks/account';
import type { CardWords, TargetWords } from '../cardWordsApi';
import { HelpEditSwitch, HelpPanelSlot } from '../HelpPanel';
import { HelpProvider } from '../HelpProvider';

const account: { current: AccountData | null } = { current: mockAccount };
vi.mock('@/store/hooks', () => ({ useAccount: () => account.current }));

const pick = vi.fn();
vi.mock('@/character-creation/queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/character-creation/queries')>()),
  useDraftOffers: () => ({ data: offersResponse, isLoading: false }),
}));
vi.mock('@/hooks/useDistinctions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/useDistinctions')>()),
  useDraftDistinctions: () => ({ data: [] }),
  useSyncDistinctions: () => ({ mutate: pick, isPending: false, isError: false }),
}));

vi.mock('../api', () => ({ fetchHelpIndex: vi.fn().mockResolvedValue([]) }));

const api = vi.hoisted(() => ({
  fetchCardWords: vi.fn(),
  fetchCardWordVersions: vi.fn(),
  fetchTargetWordVersions: vi.fn(),
  saveCardWords: vi.fn(),
  saveTargetWords: vi.fn(),
  restoreCardWordVersion: vi.fn(),
  restoreTargetWordVersion: vi.fn(),
}));
vi.mock('../cardWordsApi', () => api);

const WORDS_IN_CODE = 'development from a successful check about a like';
const HOVER = 'Development points paid to the skill a successful check about a like used.';

const likeEffect: TargetWords = {
  id: 40,
  name: 'like',
  player_words: '',
  default_words: WORDS_IN_CODE,
  description: HOVER,
  hover_owner: 'target',
  hover_owner_name: '',
  hover_text: HOVER,
};

const card: CardWords = {
  id: 7,
  name: 'Positive Reinforcement',
  description: 'You learn fastest from what you enjoy.',
  effects: [likeEffect],
};

const offer: VisibleOffer = {
  offer_id: 301,
  distinction_id: 7,
  name: 'Positive Reinforcement',
  distinction_name: 'Positive Reinforcement',
  distinction_description: 'You learn fastest from what you enjoy.',
  player_line: '',
  chapter: 'personality',
  arrives_as: 'choice',
  opener_label: '',
  cost_per_rank: 5,
  max_rank: 1,
  is_locked: false,
  lock_reason: '',
  opener_key: '',
  first_look: false,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [{ target: 'like', label: WORDS_IN_CODE, value: 1, immune: false, reads_as: 'number' }],
};

const offersResponse: OffersResponse = {
  offers: [offer],
  terms: [{ name: 'like', label: WORDS_IN_CODE, definition: HOVER }],
} as OffersResponse;

function page() {
  return renderWithCharacterCreationProviders(
    <HelpProvider>
      <HelpEditSwitch />
      <aside>
        <HelpPanelSlot />
      </aside>
      <div className="interview">
        <ChapterOffers draft={createMockDraft()} chapter="personality" layout="grid" />
      </div>
    </HelpProvider>
  );
}

/** Staff turn the Edit switch on and open the card's editor. */
async function openEditor(user: ReturnType<typeof userEvent.setup>) {
  account.current = mockStaffAccount;
  page();
  await user.click(screen.getByRole('switch', { name: 'Edit' }));
  await user.click(screen.getByRole('button', { name: 'Edit Positive Reinforcement' }));
  return screen.findByRole('region', { name: 'Editing Positive Reinforcement' });
}

beforeEach(() => {
  account.current = mockAccount;
  window.sessionStorage.clear();
  pick.mockReset();
  Object.values(api).forEach((mock) => mock.mockReset());
  api.fetchCardWords.mockResolvedValue(card);
  api.fetchCardWordVersions.mockResolvedValue([]);
  api.fetchTargetWordVersions.mockResolvedValue([]);
  api.saveCardWords.mockResolvedValue(card);
  api.saveTargetWords.mockResolvedValue(likeEffect);
});

describe('the Edit mark on a card', () => {
  it('is not drawn for a player, and neither is the switch', () => {
    page();
    expect(screen.getByRole('button', { name: 'Positive Reinforcement' })).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: 'Edit' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument();
  });

  it('is not drawn for staff until the Edit switch is on', async () => {
    const user = userEvent.setup();
    account.current = mockStaffAccount;
    page();
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument();
    await user.click(screen.getByRole('switch', { name: 'Edit' }));
    expect(screen.getByRole('button', { name: 'Edit Positive Reinforcement' })).toBeInTheDocument();
  });

  it('opens the editor and does not pick the card', async () => {
    const user = userEvent.setup();
    const editor = await openEditor(user);

    expect(pick).not.toHaveBeenCalled();
    expect(api.fetchCardWords).toHaveBeenCalledWith(7);
    expect(within(editor).getByLabelText('Name')).toHaveValue('Positive Reinforcement');
    expect(within(editor).getByLabelText('Description')).toHaveValue(
      'You learn fastest from what you enjoy.'
    );
    expect(within(editor).getByLabelText('Words on the card')).toHaveValue(WORDS_IN_CODE);
    expect(within(editor).getByLabelText('Hover text')).toHaveValue(HOVER);
  });

  it('stands beside the button that picks the card, not inside it', async () => {
    const user = userEvent.setup();
    account.current = mockStaffAccount;
    page();
    await user.click(screen.getByRole('switch', { name: 'Edit' }));
    const mark = screen.getByRole('button', { name: 'Edit Positive Reinforcement' });
    expect(mark.closest('.pick-name')).toBeNull();
    expect(mark.closest('.stance')).not.toBeNull();
  });
});

describe('saving a card', () => {
  it('saves new words for an effect without asking, and leaves the card alone', async () => {
    const user = userEvent.setup();
    const editor = await openEditor(user);
    const words = within(editor).getByLabelText('Words on the card');

    await user.clear(words);
    await user.type(words, 'development when a check about a like succeeds');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));

    await waitFor(() =>
      expect(api.saveTargetWords).toHaveBeenCalledWith(40, {
        player_words: 'development when a check about a like succeeds',
        description: HOVER,
      })
    );
    expect(api.saveCardWords).not.toHaveBeenCalled();
    expect(await screen.findByText('Saved.')).toBeInTheDocument();
  });

  it('asks before replacing the name, showing the name that was there', async () => {
    const user = userEvent.setup();
    const editor = await openEditor(user);
    const name = within(editor).getByLabelText('Name');

    await user.clear(name);
    await user.type(name, 'Praise Junkie');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));

    const ask = within(editor).getByRole('alertdialog', { name: 'Replace existing text' });
    expect(within(ask).getByText('Positive Reinforcement')).toBeInTheDocument();
    expect(api.saveCardWords).not.toHaveBeenCalled();

    await user.click(within(ask).getByRole('button', { name: 'Replace and save' }));
    await waitFor(() =>
      expect(api.saveCardWords).toHaveBeenCalledWith(7, {
        name: 'Praise Junkie',
        description: 'You learn fastest from what you enjoy.',
      })
    );
    expect(api.saveTargetWords).not.toHaveBeenCalled();
  });

  it('asks before replacing words staff wrote, and an emptied box saves as blank', async () => {
    api.fetchCardWords.mockResolvedValue({
      ...card,
      effects: [{ ...likeEffect, player_words: 'development for winning at something you like' }],
    });
    const user = userEvent.setup();
    const editor = await openEditor(user);
    const words = within(editor).getByLabelText('Words on the card');
    expect(words).toHaveValue('development for winning at something you like');
    // The words an empty box reads as are shown in the box itself.
    expect(words).toHaveAttribute('placeholder', WORDS_IN_CODE);

    await user.clear(words);
    await user.click(within(editor).getByRole('button', { name: 'Save' }));
    const ask = within(editor).getByRole('alertdialog', { name: 'Replace existing text' });
    expect(
      within(ask).getByText('development for winning at something you like')
    ).toBeInTheDocument();
    await user.click(within(ask).getByRole('button', { name: 'Replace and save' }));

    await waitFor(() =>
      expect(api.saveTargetWords).toHaveBeenCalledWith(40, {
        player_words: '',
        description: HOVER,
      })
    );
  });

  it('shows a statistic effect its hover text but does not let it be edited here', async () => {
    api.fetchCardWords.mockResolvedValue({
      ...card,
      effects: [
        {
          id: 41,
          name: 'strength',
          player_words: '',
          default_words: 'strength',
          description: '',
          hover_owner: 'trait',
          hover_owner_name: 'Strength',
          hover_text: 'Raw physical power.',
        },
      ],
    });
    const user = userEvent.setup();
    const editor = await openEditor(user);

    const hover = within(editor).getByLabelText('Hover text (Strength)');
    expect(hover).toHaveValue('Raw physical power.');
    expect(hover).toBeDisabled();

    // New words for that effect are saved without a hover text, so the row's own
    // description is left as the server holds it.
    await user.type(within(editor).getByLabelText('Words on the card'), ' of arm');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(api.saveTargetWords).toHaveBeenCalledWith(41, { player_words: 'strength of arm' })
    );
  });

  it('reloads and says so when the card saved and an effect did not', async () => {
    api.saveTargetWords.mockRejectedValue(new Error('The effect was not saved'));
    const user = userEvent.setup();
    const editor = await openEditor(user);

    await user.clear(within(editor).getByLabelText('Description'));
    await user.type(within(editor).getByLabelText('Description'), 'A new description.');
    await user.type(within(editor).getByLabelText('Words on the card'), ', mostly');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));
    const ask = within(editor).getByRole('alertdialog', { name: 'Replace existing text' });
    api.fetchCardWords.mockResolvedValue({ ...card, description: 'A new description.' });
    await user.click(within(ask).getByRole('button', { name: 'Replace and save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Only part of this was saved: The effect was not saved'
    );
    expect(api.saveCardWords).toHaveBeenCalledTimes(1);
    // The form now shows what the server holds, and does not claim the save worked.
    expect(screen.getByLabelText('Description')).toHaveValue('A new description.');
    expect(screen.getByLabelText('Words on the card')).toHaveValue(WORDS_IN_CODE);
    expect(screen.queryByText('Saved.')).not.toBeInTheDocument();
  });

  it('puts an earlier version back', async () => {
    api.fetchCardWordVersions.mockResolvedValue([
      {
        id: 9,
        field: 'name',
        text: 'Teacher’s Pet',
        created_at: '2026-12-22T09:00:00Z',
        saved_by: 'warden',
      },
    ]);
    api.restoreCardWordVersion.mockResolvedValue(card);
    const user = userEvent.setup();
    const editor = await openEditor(user);

    expect(await within(editor).findByText('Teacher’s Pet')).toBeInTheDocument();
    await user.click(within(editor).getByRole('button', { name: 'Restore' }));

    await waitFor(() => expect(api.restoreCardWordVersion).toHaveBeenCalledWith(7, 9));
  });
});
