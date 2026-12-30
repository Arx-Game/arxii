import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { ThreadDetail } from '../../../types';

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

vi.mock('@/magic/queries', () => ({
  useImbueThread: vi.fn(),
}));

import * as magicQueries from '@/magic/queries';
import { ImbuePanel } from '../ImbuePanel';
import { makeThread } from '@/test/utils/threadFixtures';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

const imbuableThread = (overrides: Partial<ThreadDetail> = {}): ThreadDetail =>
  makeThread({
    level_cap: 20,
    anchor_cap: 20,
    effective_cap: 20,
    ...overrides,
  });

type MutationState = {
  mutate: ReturnType<typeof vi.fn>;
  isPending: boolean;
  isError: boolean;
  error: Error | null;
  isSuccess: boolean;
};

function makeMutation(overrides: Partial<MutationState> = {}): MutationState {
  return {
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
    isSuccess: false,
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.mocked(magicQueries.useImbueThread).mockReturnValue(
    makeMutation() as unknown as ReturnType<typeof magicQueries.useImbueThread>
  );
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('ImbuePanel', () => {
  // Regression for #6123: the panel never said what the next level takes.
  it('shows the developed points against what the next level costs', () => {
    render(
      <ImbuePanel
        thread={imbuableThread({ developed_points: 25, next_level_cost: 40 })}
        balance={10}
        characterSheetId={100}
      />,
      { wrapper: createWrapper() }
    );
    expect(screen.getByTestId('imbue-next-level')).toHaveTextContent('25 / 40');
  });

  it('renders the panel with default amount of 1', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.getByTestId('imbue-panel')).toBeInTheDocument();
    expect(screen.getByTestId('imbue-amount')).toHaveValue(1);
  });

  it('renders balance in description', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={7} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    expect(screen.getByText(/Balance:/)).toBeInTheDocument();
    expect(screen.getByText('7')).toBeInTheDocument();
  });

  it('calls mutate with correct args when Imbue is clicked', () => {
    const mockMutate = vi.fn();
    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );

    render(<ImbuePanel thread={imbuableThread({ id: 5 })} balance={10} characterSheetId={200} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-button'));

    expect(mockMutate).toHaveBeenCalledOnce();
    expect(mockMutate).toHaveBeenCalledWith(
      { characterSheetId: 200, threadId: 5, amount: 1 },
      expect.any(Object)
    );
  });

  it('increments and decrements amount', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-increment'));
    expect(screen.getByTestId('imbue-amount')).toHaveValue(2);

    fireEvent.click(screen.getByTestId('imbue-decrement'));
    expect(screen.getByTestId('imbue-amount')).toHaveValue(1);
  });

  // Regression for #6115.
  it('takes a typed amount and holds it to the balance', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={197} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });
    const box = screen.getByTestId('imbue-amount');

    fireEvent.change(box, { target: { value: '150' } });
    expect(box).toHaveValue(150);

    fireEvent.change(box, { target: { value: '500' } });
    expect(box).toHaveValue(197);
  });

  it('does not allow amount below 0', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    // Decrement from 1 to 0
    fireEvent.click(screen.getByTestId('imbue-decrement'));
    expect(screen.getByTestId('imbue-amount')).toHaveValue(0);

    // Decrement button should now be disabled at 0
    expect(screen.getByTestId('imbue-decrement')).toBeDisabled();
  });

  it('does not allow amount above balance', () => {
    render(<ImbuePanel thread={imbuableThread()} balance={3} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    // Increment to 3 (balance)
    fireEvent.click(screen.getByTestId('imbue-increment'));
    fireEvent.click(screen.getByTestId('imbue-increment'));
    expect(screen.getByTestId('imbue-amount')).toHaveValue(3);

    // Increment button should be disabled at max
    expect(screen.getByTestId('imbue-increment')).toBeDisabled();
  });

  it('shows error message inline when mutation fails', () => {
    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({
        isError: true,
        error: new Error('Insufficient resonance'),
      }) as unknown as ReturnType<typeof magicQueries.useImbueThread>
    );

    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('imbue-error')).toBeInTheDocument();
    expect(screen.getByText('Insufficient resonance')).toBeInTheDocument();
  });

  it('calls onResult callback after successful mutation', async () => {
    const onResult = vi.fn();
    const mockMutate = vi
      .fn()
      .mockImplementation((_vars, opts: { onSuccess?: (r: unknown) => void }) => {
        opts?.onSuccess?.({ success: true, levels_gained: 1, new_level: 20 });
      });

    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );

    render(
      <ImbuePanel
        thread={imbuableThread()}
        balance={10}
        characterSheetId={100}
        onResult={onResult}
      />,
      { wrapper: createWrapper() }
    );

    fireEvent.click(screen.getByTestId('imbue-button'));

    await waitFor(() => {
      expect(onResult).toHaveBeenCalledOnce();
      expect(onResult).toHaveBeenCalledWith({ success: true, levels_gained: 1, new_level: 20 });
    });
  });

  it('shows result summary after successful mutation', async () => {
    const mockMutate = vi
      .fn()
      .mockImplementation((_vars, opts: { onSuccess?: (r: unknown) => void }) => {
        opts?.onSuccess?.({
          success: true,
          levels_gained: 2,
          new_level: 30,
          blocked_by: 'NONE',
        });
      });

    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );

    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-button'));

    await waitFor(() => {
      expect(screen.getByTestId('imbue-result')).toBeInTheDocument();
      expect(screen.getByTestId('imbue-levels-gained')).toBeInTheDocument();
    });
  });

  it('says so in its own line when the new level opened a perk', () => {
    const message =
      'You complete the rite, imbuing Quicksilver. New perks are open on this thread.';
    const mockMutate = vi.fn((_vars, options: { onSuccess: (result: unknown) => void }) =>
      options.onSuccess({ success: true, message, new_perks_open: true })
    );
    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-button'));

    expect(screen.getByTestId('imbue-new-perks-open')).toHaveTextContent(
      'New perks are open on this thread.'
    );
    // The message's own sentence is drawn once, in its line, not again above it.
    expect(screen.getAllByText(/New perks are open/)).toHaveLength(1);
    expect(screen.getByText('You complete the rite, imbuing Quicksilver.')).toBeInTheDocument();
  });

  it('shows no new-perks line when nothing opened', () => {
    const mockMutate = vi.fn((_vars, options: { onSuccess: (result: unknown) => void }) =>
      options.onSuccess({ success: true, message: 'Done.', new_perks_open: false })
    );
    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-button'));

    expect(screen.queryByTestId('imbue-new-perks-open')).not.toBeInTheDocument();
  });

  it.each([
    [
      'a climb from 10 to 20',
      { levels_gained: 10, new_level: 20 },
      '10 levels gained, now level 20',
    ],
    ['a single level', { levels_gained: 1, new_level: 21 }, '1 level gained, now level 21'],
    ['an imbue that climbs nothing', { levels_gained: 0, new_level: 15 }, 'Now level 15'],
  ])('reads stored levels for %s', (_case, stored, expected) => {
    const mockMutate = vi.fn((_vars, options: { onSuccess: (result: unknown) => void }) =>
      options.onSuccess({ success: true, blocked_by: 'NONE', ...stored })
    );
    vi.mocked(magicQueries.useImbueThread).mockReturnValue(
      makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
        typeof magicQueries.useImbueThread
      >
    );
    render(<ImbuePanel thread={imbuableThread()} balance={10} characterSheetId={100} />, {
      wrapper: createWrapper(),
    });

    fireEvent.click(screen.getByTestId('imbue-button'));

    expect(screen.getByTestId('imbue-levels-gained')).toHaveTextContent(expected);
  });
  describe('payer (#5123)', () => {
    const held = [
      { resonance_id: 1, resonance_name: 'Fury', balance: 10 },
      { resonance_id: 2, resonance_name: 'Domination', balance: 2 },
    ];

    it('shows no payer choice when the character holds one resonance', () => {
      render(
        <ImbuePanel
          thread={imbuableThread()}
          balance={10}
          held={[held[0]]}
          characterSheetId={100}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.queryByTestId('imbue-payers')).not.toBeInTheDocument();
    });

    it('starts on the thread leading resonance and sends the picked one', () => {
      const mockMutate = vi.fn();
      vi.mocked(magicQueries.useImbueThread).mockReturnValue(
        makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
          typeof magicQueries.useImbueThread
        >
      );
      render(
        <ImbuePanel
          thread={imbuableThread({ id: 5 })}
          balance={10}
          held={held}
          characterSheetId={200}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.getByTestId('imbue-payer-1')).toHaveAttribute('aria-checked', 'true');
      fireEvent.click(screen.getByTestId('imbue-payer-2'));
      expect(screen.getByTestId('imbue-payer-2')).toHaveAttribute('aria-checked', 'true');
      fireEvent.click(screen.getByTestId('imbue-button'));
      expect(mockMutate).toHaveBeenCalledWith(
        { characterSheetId: 200, threadId: 5, amount: 1, resonanceId: 2 },
        expect.any(Object)
      );
    });

    it('limits the amount to the picked resonance balance', () => {
      render(
        <ImbuePanel thread={imbuableThread()} balance={10} held={held} characterSheetId={100} />,
        {
          wrapper: createWrapper(),
        }
      );
      fireEvent.click(screen.getByTestId('imbue-payer-2'));
      fireEvent.click(screen.getByTestId('imbue-increment'));
      fireEvent.click(screen.getByTestId('imbue-increment'));
      expect(screen.getByTestId('imbue-amount')).toHaveValue(2);
      expect(screen.getByTestId('imbue-increment')).toBeDisabled();
    });

    it('offers every held resonance, whatever Gift the thread is on', () => {
      const three = [...held, { resonance_id: 3, resonance_name: 'Wonder', balance: 4 }];
      render(
        <ImbuePanel
          thread={imbuableThread({ target_kind: 'GIFT' })}
          balance={10}
          held={three}
          characterSheetId={100}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.getByTestId('imbue-payer-1')).toBeInTheDocument();
      expect(screen.getByTestId('imbue-payer-2')).toBeInTheDocument();
      expect(screen.getByTestId('imbue-payer-3')).toBeInTheDocument();
    });

    it('starts on the first held resonance when the leader is not held, and sends it', () => {
      const mockMutate = vi.fn();
      vi.mocked(magicQueries.useImbueThread).mockReturnValue(
        makeMutation({ mutate: mockMutate }) as unknown as ReturnType<
          typeof magicQueries.useImbueThread
        >
      );
      render(
        <ImbuePanel
          thread={imbuableThread({ id: 5, resonance: 9 })}
          balance={0}
          held={held}
          characterSheetId={200}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.getByTestId('imbue-payer-1')).toHaveAttribute('aria-checked', 'true');
      fireEvent.click(screen.getByTestId('imbue-button'));
      expect(mockMutate).toHaveBeenCalledWith(
        { characterSheetId: 200, threadId: 5, amount: 1, resonanceId: 1 },
        expect.any(Object)
      );
    });

    it('names the lone resonance that pays when it is not the leader', () => {
      render(
        <ImbuePanel
          thread={imbuableThread({ resonance: 2 })}
          balance={10}
          held={[held[0]]}
          characterSheetId={100}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.queryByTestId('imbue-payers')).not.toBeInTheDocument();
      expect(screen.getByTestId('imbue-lone-payer')).toHaveTextContent('Spends Fury');
    });

    it('names no payer when the lone resonance is the leader', () => {
      render(
        <ImbuePanel
          thread={imbuableThread()}
          balance={10}
          held={[held[0]]}
          characterSheetId={100}
        />,
        { wrapper: createWrapper() }
      );
      expect(screen.queryByTestId('imbue-lone-payer')).not.toBeInTheDocument();
    });
  });
});
