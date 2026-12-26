import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { AuthCallbackPage } from './AuthCallbackPage';

describe('AuthCallbackPage', () => {
  // Regression for #5679: a refused sign-in through another site never reached this page.
  it('shows the plain line for a refused sign-in', async () => {
    renderWithProviders(<AuthCallbackPage />, {
      initialEntries: ['/auth/callback?error=sign_in_refused&error_process=login'],
    });

    expect(await screen.findByText('This account is not allowed to sign in.')).toBeInTheDocument();
    expect(screen.queryByText(/sign_in_refused/)).not.toBeInTheDocument();
  });
});
