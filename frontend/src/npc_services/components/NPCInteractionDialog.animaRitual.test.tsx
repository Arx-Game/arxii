/**
 * #5603: an NPC's anima ritual offer ends the conversation and opens the ritual form for the
 * character who is talking. The form's save makes the ritual; the server rolls.
 */
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

const startInteraction = vi.fn();
const resolveOffer = vi.fn();
const endInteraction = vi.fn();
vi.mock('../interaction', () => ({
  startInteraction: (...args: unknown[]) => startInteraction(...args),
  resolveOffer: (...args: unknown[]) => resolveOffer(...args),
  endInteraction: (...args: unknown[]) => endInteraction(...args),
}));

const useBrowsingIdentity = vi.fn();
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => useBrowsingIdentity(),
}));

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock('sonner', () => ({ toast }));

const define = vi.fn();
const idle = { reset: vi.fn(), isPending: false, isError: false, error: null };
vi.mock('@/rituals/queries', () => ({
  useAnimaRitualChoices: () => ({ data: { primal: [], outward: [], locked: false } }),
  useDefineAnimaRitual: (sheetId: number) => ({
    ...idle,
    mutate: (...args: unknown[]) => define(sheetId, ...args),
  }),
  usePatchRitual: () => ({ ...idle, mutate: vi.fn() }),
  useSetUpAnimaRitual: () => ({ ...idle, mutate: vi.fn() }),
}));
vi.mock('@/character-creation/queries', () => ({
  useStatDefinitions: () => ({ data: [{ id: 1, name: 'willpower' }] }),
  useSkills: () => ({ data: [{ id: 10, name: 'Ritualism', category: 'general' }] }),
}));

import { NPCInteractionDialog } from './NPCInteractionDialog';

const LESSON = { id: 44, label: 'Learn your anima ritual', kind: 'anima_ritual' };
const READY = 'Magister Orrin is ready to teach you. Talk to them on the web to write your ritual.';

function open(onOpenChange = vi.fn()) {
  render(<NPCInteractionDialog roleId={12} title="Magister Orrin" open {...{ onOpenChange }} />);
  return onOpenChange;
}

beforeEach(() => {
  vi.clearAllMocks();
  useBrowsingIdentity.mockReturnValue({ entryId: 5, name: 'Wren', entry: { character_id: 77 } });
  startInteraction.mockResolvedValue({ closed: false, available_offers: [LESSON] });
  resolveOffer.mockResolvedValue({
    closed: true,
    available_offers: [],
    last_result_message: READY,
  });
});

describe('NPCInteractionDialog anima ritual offer (#5603)', () => {
  it('opens the ritual form for the talking character, and Create sends the ritual', async () => {
    const user = userEvent.setup();
    const onOpenChange = open();

    await user.click(await screen.findByRole('button', { name: /learn your anima ritual/i }));

    expect(await screen.findByText('Create Anima Ritual')).toBeInTheDocument();
    // The message is for a player with no form, so the web never shows it.
    expect(screen.queryByText(READY)).not.toBeInTheDocument();
    expect(toast.success).not.toHaveBeenCalled();

    await user.type(screen.getByTestId('field-name'), 'Vigil');
    await user.type(screen.getByTestId('field-description'), 'A candle.');
    await user.selectOptions(screen.getByTestId('field-stat'), '1');
    await user.selectOptions(screen.getByTestId('field-skill'), '10');
    await user.click(screen.getByTestId('anima-ritual-save-button'));

    const [sheetId, body, handlers] = define.mock.calls[0];
    expect(sheetId).toBe(77);
    expect(body).toMatchObject({ name: 'Vigil' });

    act(() => handlers.onSuccess({ id: 1, name: 'Vigil', message: 'Wren: Failure.' }));
    expect(toast).toHaveBeenCalledWith('Wren: Failure.');
    expect(onOpenChange).toHaveBeenCalledWith(false);
    // The conversation ended when the offer was taken; it is not ended twice.
    expect(endInteraction).not.toHaveBeenCalled();
  });

  it('waits for the talking character to load before the offer can be taken', async () => {
    useBrowsingIdentity.mockReturnValue({ entryId: 5, name: null, entry: null });
    open();

    expect(await screen.findByRole('button', { name: /learn your anima ritual/i })).toBeDisabled();
  });
});
