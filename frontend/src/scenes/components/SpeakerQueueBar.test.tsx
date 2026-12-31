import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { apiFetch } from '@/evennia_replacements/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { SpeakerQueueBar } from './SpeakerQueueBar';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
vi.mock('@/roster/queries', () => ({ useMyRosterEntriesQuery: () => ({ data: [] }) }));

function answer(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const LINE = {
  id: 1,
  room: 836,
  scene: 13,
  is_active: true,
  opened_by: 23,
  opened_by_name: '<Opener>',
  opened_at: '2026-01-01T00:00:00Z',
  closed_at: null,
  entries: [],
};

describe('SpeakerQueueBar: Regression for #6129', () => {
  beforeEach(() => vi.clearAllMocks());

  it('shows the line once it is open', async () => {
    let open = false;
    vi.mocked(apiFetch).mockImplementation(async (url) => {
      if (String(url).endsWith('/open/')) {
        open = true;
        return answer(LINE, 201);
      }
      // The list endpoint answers a bare array (`pagination_class = None`).
      return answer(open ? [LINE] : []);
    });
    renderWithProviders(<SpeakerQueueBar roomId="836" />);

    await userEvent.click(await screen.findByRole('button', { name: 'Open Speaker Line' }));

    expect(await screen.findByRole('button', { name: 'Join' })).toBeInTheDocument();
  });

  it('tells the player why the server refused', async () => {
    vi.mocked(apiFetch).mockImplementation(async (url) =>
      String(url).endsWith('/open/') ? answer({ detail: '<Refusal>' }, 400) : answer([])
    );
    renderWithProviders(<SpeakerQueueBar roomId="836" />);

    await userEvent.click(await screen.findByRole('button', { name: 'Open Speaker Line' }));

    await vi.waitFor(() => expect(toast.error).toHaveBeenCalledWith('<Refusal>'));
  });
});
