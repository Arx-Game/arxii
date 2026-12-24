import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Routes, Route } from 'react-router-dom';
import { EmailVerificationPendingPage } from './EmailVerificationPendingPage';
import { LoginPage } from './LoginPage';
import { vi } from 'vitest';
import * as api from './api';
import { mockAccount } from '@/test/mocks/account';
import { store } from '@/store/store';
import { renderWithProviders } from '@/test/utils/renderWithProviders';

vi.mock('./api');

describe('LoginPage', () => {
  it('logs in and stores account data', async () => {
    vi.mocked(api.postLogin).mockResolvedValue({ kind: 'ok', account: mockAccount });
    renderWithProviders(<LoginPage />);

    await userEvent.type(screen.getByPlaceholderText('Username or Email'), 'tester');
    await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));

    await waitFor(() => {
      expect(api.postLogin).toHaveBeenCalledWith({
        login: 'tester',
        password: 'secret',
      });
      expect(store.getState().auth.account).toEqual(mockAccount);
    });
  });

  // Regression for #5751. This test used an answer the server never gives.
  it.each([
    ['unverified@example.com', 'unverified@example.com'],
    ['unverified', ''],
  ])(
    'sends %s with an unverified address to the page that sends the mail',
    async (login, email) => {
      vi.mocked(api.postLogin).mockResolvedValue({ kind: 'verify_email' });
      renderWithProviders(
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register/verify-email" element={<EmailVerificationPendingPage />} />
        </Routes>,
        { initialEntries: ['/login'] }
      );

      await userEvent.type(screen.getByPlaceholderText('Username or Email'), login);
      await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
      await userEvent.click(screen.getByRole('button', { name: /log in/i }));

      expect(
        await screen.findByRole('button', { name: 'Resend Verification Email' })
      ).toBeInTheDocument();
      expect(screen.getByPlaceholderText('Enter your email address')).toHaveValue(email);
    }
  );

  it('has a link to register', () => {
    renderWithProviders(<LoginPage />);
    const link = screen.getByRole('link', { name: /register/i });
    expect(link).toHaveAttribute('href', '/register');
    expect(screen.getByRole('link', { name: /forgot password/i })).toHaveAttribute(
      'href',
      '/reset-password'
    );
  });

  it('asks for a code when login needs a second factor, then completes', async () => {
    vi.mocked(api.postLogin).mockResolvedValue({ kind: 'mfa_required' });
    vi.mocked(api.completeMfaLogin).mockResolvedValue(mockAccount);
    renderWithProviders(<LoginPage />);
    await userEvent.type(screen.getByPlaceholderText('Username or Email'), 'tester');
    await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    const code = await screen.findByLabelText(/authenticator code or recovery code/i);
    await userEvent.type(code, '123456');
    await userEvent.click(screen.getByRole('button', { name: /continue/i }));
    await waitFor(() => {
      expect(api.completeMfaLogin).toHaveBeenCalledWith('123456');
      expect(store.getState().auth.account).toEqual(mockAccount);
    });
  });

  it('returns to a same-origin next path after login', async () => {
    vi.mocked(api.postLogin).mockResolvedValue({ kind: 'ok', account: mockAccount });
    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/admin/" element={<div>admin home</div>} />
      </Routes>,
      { initialEntries: ['/login?next=/admin/'] }
    );
    await userEvent.type(screen.getByPlaceholderText('Username or Email'), 'tester');
    await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    expect(await screen.findByText('admin home')).toBeInTheDocument();
  });

  it('ignores an off-site next', async () => {
    vi.mocked(api.postLogin).mockResolvedValue({ kind: 'ok', account: mockAccount });
    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>home</div>} />
      </Routes>,
      { initialEntries: ['/login?next=https://evil.example'] }
    );
    await userEvent.type(screen.getByPlaceholderText('Username or Email'), 'tester');
    await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    expect(await screen.findByText('home')).toBeInTheDocument();
  });

  it('ignores a backslash-prefixed off-site next', async () => {
    vi.mocked(api.postLogin).mockResolvedValue({ kind: 'ok', account: mockAccount });
    renderWithProviders(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/" element={<div>home</div>} />
      </Routes>,
      { initialEntries: ['/login?next=/\\evil.example'] }
    );
    await userEvent.type(screen.getByPlaceholderText('Username or Email'), 'tester');
    await userEvent.type(screen.getByPlaceholderText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: /log in/i }));
    expect(await screen.findByText('home')).toBeInTheDocument();
  });
});
