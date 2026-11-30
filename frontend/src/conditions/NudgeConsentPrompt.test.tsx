import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { useDispatchPlayerAction } from '@/combat/queries';
import { NudgeConsentPrompt } from './NudgeConsentPrompt';
import { fetchAwaitingConsentConditions } from './api';
import type { ConditionInstance } from './api';

vi.mock('@/combat/queries', () => ({ useDispatchPlayerAction: vi.fn() }));
vi.mock('./api', () => ({ fetchAwaitingConsentConditions: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const NUDGE = {
  id: 41,
  name: 'Reaching for the Light',
  description: 'Mercy comes a little easier while this is on you.',
  source_character_name: 'Healer A',
  source_technique_name: 'Mending Light',
  source_technique_is_mend: true,
  source_vow_name: 'Hands That Lift',
  awaiting_consent: true,
} as unknown as ConditionInstance;

describe('NudgeConsentPrompt', () => {
  it('offers the held nudge and answers it through the registry action', async () => {
    const mutate = vi.fn();
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutate,
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(fetchAwaitingConsentConditions).mockResolvedValue([NUDGE]);

    renderWithProviders(<NudgeConsentPrompt characterId={7} />);

    const card = await screen.findByTestId('nudge-consent-41');
    expect(card).toHaveTextContent(
      "Healer A's Mending Light mended you. Their vow perk Hands That Lift also offers " +
        'Reaching for the Light.'
    );
    expect(card).toHaveTextContent('Decline, and you keep the heal.');

    await userEvent.click(screen.getByRole('button', { name: 'Decline the nudge' }));
    await waitFor(() => expect(mutate).toHaveBeenCalledTimes(1));
    expect(mutate.mock.calls[0][0]).toEqual({
      ref: { backend: 'registry', registry_key: 'answer_condition_consent' },
      kwargs: { condition_instance_id: 41, accept: false },
    });

    await userEvent.click(screen.getByRole('button', { name: 'Accept the nudge' }));
    expect(mutate.mock.calls[1][0].kwargs).toEqual({ condition_instance_id: 41, accept: true });
  });

  it('tells a patient whose nudge came from a non-heal technique that the rest of the cast stays', async () => {
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(fetchAwaitingConsentConditions).mockResolvedValue([
      { ...NUDGE, source_technique_is_mend: false } as unknown as ConditionInstance,
    ]);

    renderWithProviders(<NudgeConsentPrompt characterId={7} />);

    const card = await screen.findByTestId('nudge-consent-41');
    expect(card).toHaveTextContent('Decline, and the rest of the cast stays.');
    expect(card).not.toHaveTextContent('keep the heal');
  });

  it('renders nothing when no nudge is waiting', async () => {
    vi.mocked(useDispatchPlayerAction).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useDispatchPlayerAction>);
    vi.mocked(fetchAwaitingConsentConditions).mockResolvedValue([]);

    renderWithProviders(<NudgeConsentPrompt characterId={7} />);

    await waitFor(() => expect(fetchAwaitingConsentConditions).toHaveBeenCalled());
    expect(screen.queryByTestId('nudge-consent-prompt')).not.toBeInTheDocument();
  });
});
