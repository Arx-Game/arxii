import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { PlayerReportPage } from '../pages/PlayerReportPage';

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: () => ({ data: [{ primary_persona_id: 3 }], isLoading: false }),
}));

afterEach(() => vi.unstubAllGlobals());

// Regression for #6110.
it('gives the reason a report is refused as a sentence', async () => {
  const body = { reported_persona_name: ["No persona or character named 'Bea' found."] };
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(body), { status: 400 }))
  );
  renderWithProviders(<PlayerReportPage />);
  await userEvent.type(screen.getByLabelText('Reported character'), 'Bea');
  await userEvent.type(screen.getByLabelText('What happened?'), 'Lorem ipsum.');
  await userEvent.click(screen.getByRole('button', { name: 'Submit Report' }));
  expect(await screen.findByText("No persona or character named 'Bea' found.")).toBeInTheDocument();
});
