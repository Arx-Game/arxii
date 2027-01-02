/** The rites the active character can answer, perform or open from the room. */
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { RoomRituals } from '../components/RoomRituals';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
vi.mock('@/gm-adjudication/useActiveCharacterId', () => ({ useActiveCharacterId: () => 42 }));
vi.mock('@/store/hooks', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/store/hooks')>()),
  useAccount: () => ({ id: 1 }),
}));

import { apiFetch } from '@/evennia_replacements/api';

const RITE = 'Ritual of the Durance: Registration';
const session = (mine: 'INVITED' | 'ACCEPTED', initiator: number) => ({
  id: 7,
  ritual_name: RITE,
  participation_rule: 'INDUCTION',
  initiator_id: initiator,
  initiator_name: 'Ysmay',
  proposed_terms: '',
  session_kwargs: {},
  session_references: [],
  terms: [],
  participants: [
    { character_sheet_id: 9, character_name: 'Ysmay', state: 'ACCEPTED' },
    { character_sheet_id: 42, character_name: 'Corvin', state: mine },
  ],
  participant_fields: [
    { name: 'testament', type: 'textarea', label: 'Testament', applies_to: 'candidate_only' },
  ],
});

/** Answers each read, and keeps the writes as [path, body]. */
function serve(options: { session?: ReturnType<typeof session>; site?: boolean }) {
  const sent: [string, unknown][] = [];
  const reply = (body: unknown) => ({ ok: true, json: async () => body }) as Response;
  vi.mocked(apiFetch).mockImplementation(async (url, init) => {
    const path = String(url);
    if (init?.method === 'POST') {
      sent.push([path, init.body ? JSON.parse(String(init.body)) : undefined]);
      return reply({ session_id: 7 });
    }
    if (path.includes('/durance/status/')) return reply({ site_present: options.site ?? false });
    if (path.includes('/sessions/7/')) return reply(options.session);
    return reply(options.session ? [options.session] : []);
  });
  return sent;
}

describe('RoomRituals', () => {
  beforeEach(() => vi.clearAllMocks());

  it('answers an invitation with a testament over the room', async () => {
    const sent = serve({ session: session('INVITED', 9) });
    renderWithProviders(<RoomRituals characterId={42} roomId={3} />);

    await userEvent.click(await screen.findByRole('button', { name: RITE }));
    await userEvent.type(await screen.findByLabelText(/Testament/), 'I will not go back.');
    await userEvent.click(screen.getByTestId('accept-button'));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sent).toEqual([
      [
        '/api/magic/rituals/sessions/7/accept/',
        { participant_kwargs: { testament: 'I will not go back.' } },
      ],
    ]);
    expect(vi.mocked(apiFetch)).toHaveBeenCalledWith('/api/magic/rituals/sessions/?character=42');
  });

  it('performs the rite the character leads and closes', async () => {
    const sent = serve({ session: session('ACCEPTED', 42) });
    renderWithProviders(<RoomRituals characterId={42} roomId={3} />);

    await userEvent.click(await screen.findByRole('button', { name: RITE }));
    await userEvent.click(await screen.findByTestId('fire-button'));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(sent.map(([path]) => path)).toEqual(['/api/magic/rituals/sessions/7/fire/']);
  });

  it('opens the Durance only where a trainer teaches', async () => {
    const sent = serve({ site: true });
    renderWithProviders(<RoomRituals characterId={42} roomId={3} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Convene the Durance' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0][0]).toBe('/api/progression/durance/convene/');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
