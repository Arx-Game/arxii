/** The application form: its length rule and its refusal (#5751). */
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { CharacterApplicationForm } from '../CharacterApplicationForm';
import { postRosterApplication } from '@/roster/api';
import { setAccount } from '@/store/authSlice';
import { store } from '@/store/store';
import { mockAccount } from '@/test/mocks/account';
import { renderWithProviders } from '@/test/utils/renderWithProviders';

vi.mock('@/roster/api', () => ({ postRosterApplication: vi.fn() }));

const FIFTY = 'x'.repeat(50);

async function fill(text: string) {
  await userEvent.click(screen.getByRole('textbox'));
  await userEvent.paste(text);
}

describe('CharacterApplicationForm', () => {
  beforeEach(() => {
    vi.mocked(postRosterApplication).mockReset();
    store.dispatch(setAccount({ ...mockAccount, email_verified: true }));
    renderWithProviders(<CharacterApplicationForm entryId={7} />);
  });

  // Regression for #5751. The form never said how long the text must be.
  it('states the length and counts what the server counts', async () => {
    expect(screen.getByText(/50 to 2000 characters/)).toBeInTheDocument();
    // The server trims the text and counts an emoji as one character.
    await fill(`   ${'🙂'.repeat(12)}   `);
    expect(screen.getByText(/Written: 12$/)).toBeInTheDocument();
  });

  // Regression for #5751. The button was on for a text the server always refuses.
  it.each([
    ['49 characters', 'x'.repeat(49), false],
    ['50 characters', FIFTY, true],
    ['49 characters and spaces around them', `  ${'x'.repeat(49)}  `, false],
    ['2000 characters', 'x'.repeat(2000), true],
    ['2001 characters', 'x'.repeat(2001), false],
  ])('with %s', async (_name, text, enabled) => {
    await fill(text);
    const button = screen.getByRole('button', { name: 'Send Application' });
    if (enabled) expect(button).toBeEnabled();
    else expect(button).toBeDisabled();
  });

  // Regression for #5751. "Failed to send application." stood in place of the reason.
  it('shows the reason of a refusal and keeps the text', async () => {
    const reason = 'All your character slots are in use; withdraw a pending application.';
    vi.mocked(postRosterApplication).mockRejectedValue(new Error(reason));
    await fill(FIFTY);
    await userEvent.click(screen.getByRole('button', { name: 'Send Application' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(reason);
    expect(screen.queryByText(/Failed to send/)).not.toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveValue(FIFTY);
  });
});
