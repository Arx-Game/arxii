import { act, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { emitActionResult } from '@/hooks/actionResultBus';
import { resetGame, startSession } from '@/store/gameSlice';
import { store } from '@/store/store';
import { StatusPanel } from './StatusPanel';
import type { CharacterVitalsData } from '@/vitals/vitalsQueries';

vi.mock('@/vitals/vitalsQueries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/vitals/vitalsQueries')>()),
  useCharacterVitalsQuery: vi.fn(),
}));
vi.mock('@/magic/queries', () => ({
  useCharacterAnima: vi.fn(),
  useCharacterResonances: vi.fn(),
}));
vi.mock('../queries', () => ({
  useCharacterPurse: vi.fn(),
  useActionPoints: vi.fn(),
}));

// Whether the action went out, as the socket answers.
const executeActionMock = vi.fn((..._args: unknown[]) => true);
vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    connect: vi.fn(),
    disconnectAll: vi.fn(),
    send: vi.fn(),
    executeAction: executeActionMock,
  }),
}));

import { useCharacterVitalsQuery } from '@/vitals/vitalsQueries';
import { useCharacterAnima, useCharacterResonances } from '@/magic/queries';
import { useActionPoints, useCharacterPurse } from '../queries';

const mockVitals = vi.mocked(useCharacterVitalsQuery);
const mockAnima = vi.mocked(useCharacterAnima);
const mockResonances = vi.mocked(useCharacterResonances);
const mockPurse = vi.mocked(useCharacterPurse);
const mockActionPoints = vi.mocked(useActionPoints);

const VITALS: CharacterVitalsData = {
  health: 40,
  max_health: 100,
  health_percentage: 0.4,
  wound_description: 'Badly wounded',
  status: 'alive',
  fatigue: {
    physical: { current: 2, capacity: 10, percentage: 20, zone: 'strained' },
    social: { current: 0, capacity: 8, percentage: 0, zone: 'fresh' },
    mental: { current: 0, capacity: 8, percentage: 0, zone: 'tired' },
  },
  rest_ap_cost: 25,
  held_breath: [],
};

function setQueries({
  vitals = VITALS,
  isLoading = false,
  anima = { id: 1, character: 7, current: 30, maximum: 50, last_recovery: null, band: 'steady' },
  resonances = [],
  purse = { balance: 347 },
  actionPoints = { current: 3, effective_maximum: 5, banked: 0 },
}: {
  vitals?: CharacterVitalsData | null;
  isLoading?: boolean;
  anima?: unknown;
  resonances?: unknown[];
  purse?: unknown;
  actionPoints?: unknown;
} = {}) {
  mockVitals.mockReturnValue({
    data: vitals,
    isLoading,
  } as unknown as ReturnType<typeof useCharacterVitalsQuery>);
  mockAnima.mockReturnValue({
    data: anima,
    isLoading: false,
  } as unknown as ReturnType<typeof useCharacterAnima>);
  mockResonances.mockReturnValue({
    data: resonances,
    isLoading: false,
  } as unknown as ReturnType<typeof useCharacterResonances>);
  mockPurse.mockReturnValue({
    data: purse,
    isLoading: false,
  } as unknown as ReturnType<typeof useCharacterPurse>);
  mockActionPoints.mockReturnValue({
    data: actionPoints,
    isLoading: false,
  } as unknown as ReturnType<typeof useActionPoints>);
}

describe('StatusPanel', () => {
  beforeEach(() => {
    mockVitals.mockReset();
    mockAnima.mockReset();
    mockResonances.mockReset();
    mockPurse.mockReset();
    mockActionPoints.mockReset();
    executeActionMock.mockReset();
  });

  it('renders wound description as words, never a numeric health fraction', () => {
    setQueries();
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText('Badly wounded')).toBeInTheDocument();
    expect(screen.queryByText(/\d+\s*\/\s*\d+/)).not.toBeInTheDocument();
  });

  it('renders fatigue zone words per pool', () => {
    setQueries();
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText(/Physical:\s*strained/i)).toBeInTheDocument();
    expect(screen.getByText(/Social:\s*fresh/i)).toBeInTheDocument();
    expect(screen.getByText(/Mental:\s*tired/i)).toBeInTheDocument();
  });

  it('renders the anima band word', () => {
    setQueries();
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText('steady')).toBeInTheDocument();
  });

  it('renders resonance names, muted, and an empty-state line when none', () => {
    setQueries({ resonances: [] });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText('No resonances yet.')).toBeInTheDocument();
  });

  it('renders resonance names when present', () => {
    setQueries({
      resonances: [
        { id: 1, character_sheet: 7, resonance: 1, resonance_name: 'Grief', claimed_at: '' },
      ],
    });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText('Grief')).toBeInTheDocument();
  });

  it('renders the coin line via formatCoppers', () => {
    setQueries({ purse: { balance: 347 } });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText('3g 4s 7c')).toBeInTheDocument();
  });

  it('renders the AP line as "N of M this week"', () => {
    setQueries({ actionPoints: { current: 3, effective_maximum: 5, banked: 0 } });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText(/3 of 5 this week/)).toBeInTheDocument();
  });

  it('shows banked AP when nonzero', () => {
    setQueries({ actionPoints: { current: 3, effective_maximum: 5, banked: 2 } });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByText(/\(\+2 banked\)/)).toBeInTheDocument();
  });

  it('renders nothing when the viewer lacks permission (null vitals)', () => {
    setQueries({ vitals: null });
    const { container } = renderWithProviders(<StatusPanel characterId={7} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders a loading skeleton while the vitals query is in flight', () => {
    setQueries({ vitals: null, isLoading: true });
    renderWithProviders(<StatusPanel characterId={7} />);
    expect(screen.getByTestId('status-panel-loading')).toBeInTheDocument();
    expect(screen.queryByTestId('status-panel')).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------
  // #1909: Withdraw control on the coin line
  // -------------------------------------------------------------------

  describe('withdraw control (#1909)', () => {
    it('hides the withdraw control without a characterName', () => {
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} />);
      expect(screen.queryByLabelText('Amount to withdraw')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /withdraw/i })).not.toBeInTheDocument();
    });

    it('disables Withdraw while the amount text does not parse as coppers', async () => {
      const user = userEvent.setup();
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      const withdrawButton = screen.getByRole('button', { name: /withdraw/i });
      // Empty input parses to null → disabled.
      expect(withdrawButton).toBeDisabled();

      await user.type(screen.getByLabelText('Amount to withdraw'), 'a sword');
      expect(withdrawButton).toBeDisabled();
    });

    it('enables Withdraw for a valid mixed amount and rejects a zero total', async () => {
      const user = userEvent.setup();
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      const input = screen.getByLabelText('Amount to withdraw');
      const withdrawButton = screen.getByRole('button', { name: /withdraw/i });

      await user.type(input, '1g 2s');
      expect(withdrawButton).toBeEnabled();

      await user.clear(input);
      await user.type(input, '0c');
      expect(withdrawButton).toBeDisabled();
    });

    it('dispatches withdraw_coins with the parsed int coppers and clears the input', async () => {
      const user = userEvent.setup();
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      const input = screen.getByLabelText('Amount to withdraw');
      await user.type(input, '1g 2s');
      await user.click(screen.getByRole('button', { name: /withdraw/i }));

      // parseCoppers('1g 2s') = 100 + 20 — the int, not the raw string.
      expect(executeActionMock).toHaveBeenCalledWith('Aria', 'withdraw_coins', { amount: 120 });
      // Implementation clears the text on dispatch (not on the result).
      expect(input).toHaveValue('');
    });
  });

  // Regression for #5995. The panel waited for an answer to an action that was never sent.
  describe('with no connection (#5995)', () => {
    it("shows no other action's answer as the answer to Rest", async () => {
      const user = userEvent.setup();
      executeActionMock.mockReturnValueOnce(false);
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      await user.click(screen.getByRole('button', { name: 'Rest 25 AP' }));
      act(() => emitActionResult({ success: true, message: 'You sit down.', data: null }));

      expect(screen.queryByText('You sit down.')).not.toBeInTheDocument();
    });

    it('keeps the amount to withdraw', async () => {
      const user = userEvent.setup();
      executeActionMock.mockReturnValueOnce(false);
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      await user.type(screen.getByLabelText('Amount to withdraw'), '1g 2s');
      await user.click(screen.getByRole('button', { name: /withdraw/i }));

      expect(screen.getByLabelText('Amount to withdraw')).toHaveValue('1g 2s');
    });
  });

  // #5381: Rest, Sleep and Wake under the fatigue line
  describe('rest, sleep and wake (#5381)', () => {
    it("prints the server's cost on Rest, never a number of the page's", () => {
      setQueries({ vitals: { ...VITALS, rest_ap_cost: 40 } });
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);
      expect(screen.getByRole('button', { name: 'Rest 40 AP' })).toBeInTheDocument();
    });

    it("dispatches each of the three for this tab's character", async () => {
      const user = userEvent.setup();
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      await user.click(screen.getByRole('button', { name: 'Rest 25 AP' }));
      await user.click(screen.getByRole('button', { name: 'Sleep' }));
      await user.click(screen.getByRole('button', { name: 'Wake' }));

      expect(executeActionMock.mock.calls).toEqual([
        ['Aria', 'rest', {}],
        ['Aria', 'sleep', {}],
        ['Aria', 'wake', {}],
      ]);
    });

    it("shows the server's line for the outcome, and its refusal as an alert", async () => {
      const user = userEvent.setup();
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      await user.click(screen.getByRole('button', { name: 'Rest 25 AP' }));
      act(() =>
        emitActionResult({ success: false, message: 'You can only rest at home.', data: null })
      );
      expect(screen.getByRole('alert')).toHaveTextContent('You can only rest at home.');

      await user.click(screen.getByRole('button', { name: 'Sleep' }));
      // A new press clears the last line until its own answer arrives.
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      act(() =>
        emitActionResult({ success: true, message: 'You drift into sleep...', data: null })
      );
      expect(screen.getByRole('status')).toHaveTextContent('You drift into sleep...');
    });

    // Regression for #6277: Wake worked and wrote nothing in the game window.
    it("writes Wake's line in the feed, and neither a refusal nor Sleep's", async () => {
      const user = userEvent.setup();
      store.dispatch(startSession('Aria'));
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      await user.click(screen.getByRole('button', { name: 'Rest 25 AP' }));
      act(() =>
        emitActionResult({ success: false, message: 'You can only rest at home.', data: null })
      );
      await user.click(screen.getByRole('button', { name: 'Sleep' }));
      act(() =>
        emitActionResult({ success: true, message: 'You drift into sleep...', data: null })
      );
      await user.click(screen.getByRole('button', { name: 'Wake' }));
      act(() =>
        emitActionResult({ success: true, message: 'You wake from your dream.', data: null })
      );

      expect(store.getState().game.sessions.Aria.notes.map((note) => note.content)).toEqual([
        'You wake from your dream.',
      ]);
      act(() => void store.dispatch(resetGame()));
    });

    it("takes no line from another action's result", () => {
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      act(() => emitActionResult({ success: true, message: 'You withdraw 3 silver.', data: null }));

      expect(screen.queryByText('You withdraw 3 silver.')).not.toBeInTheDocument();
    });

    it('offers none of the three without a character to act as', () => {
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} />);
      expect(screen.queryByRole('button', { name: /Rest/ })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Sleep' })).not.toBeInTheDocument();
    });
  });

  // #4741: a held breath shows with a Take a breath control
  describe('held breath (#4741)', () => {
    it('shows nothing about breath when nothing is held', () => {
      setQueries();
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);
      expect(screen.queryByRole('button', { name: /take a breath/i })).not.toBeInTheDocument();
    });

    it('lists the held-breath condition and dispatches take_breath', async () => {
      const user = userEvent.setup();
      setQueries({
        vitals: { ...VITALS, held_breath: [{ name: 'Smoke Form', rounds_remaining: 5 }] },
      });
      renderWithProviders(<StatusPanel characterId={7} characterName="Aria" />);

      expect(screen.getByText('Smoke Form')).toBeInTheDocument();
      expect(screen.getByText('5 rounds left')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: /take a breath/i }));

      expect(executeActionMock).toHaveBeenCalledWith('Aria', 'take_breath', {});
    });
  });
});
