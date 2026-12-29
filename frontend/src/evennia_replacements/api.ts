import {
  AccountData,
  ConnectedSocialAccount,
  LoginResult,
  RegistrationStatus,
  SignupResponse,
  SocialProvider,
  WaitingStep,
} from './types';
import { getCookie } from '@/lib/utils';
import { noteWheelsHeader } from '@/checks/wheelExpectation';
import { keepTabIdentityOf, readTabIdentity } from '@/store/browsingIdentity';

function getCSRFToken(): string {
  return getCookie('csrftoken') || '';
}

/**
 * The site's own address for a request URL: a relative path, or an absolute URL on this
 * origin (DRF's paginated `next` links are absolute). A URL on any other origin is refused,
 * because every request carries the session cookie and the CSRF token (CodeQL alert #96).
 */
function sameOriginUrl(url: string): string {
  const origin = window.location.origin;
  const target = new URL(url, origin);
  if (target.origin !== origin) {
    throw new Error(`Refusing to send a request off this site: ${target.origin}`);
  }
  // The host comes from the page itself, never from the caller's string.
  return `${origin}${target.pathname}${target.search}`;
}

const UNREACHABLE_MESSAGE = 'The game could not be reached. Please try again.';

export function apiFetch(url: string, options: RequestInit = {}): Promise<Response> {
  let requestUrl: string;
  try {
    requestUrl = sameOriginUrl(url);
  } catch (error) {
    // A refusal rejects, as fetch itself would, so `.catch` and `allSettled` callers see it.
    return Promise.reject(error);
  }
  const method = options.method?.toUpperCase() ?? 'GET';
  const headers = new Headers(options.headers);

  if (method !== 'GET') {
    // A FormData body must NOT be labeled application/json — fetch derives the
    // correct multipart Content-Type (with boundary) only when none is set.
    // Forcing JSON here made every multipart upload a guaranteed DRF 400.
    if (!(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
    }
    headers.set('X-CSRFToken', getCSRFToken());
  }
  // This tab's character (#5593, ADR-0302). The server reads it in one place,
  // `ActingPersonaMixin.acting_persona`, and checks the account plays it. No caller
  // sets this header: a page about another of the player's characters names that
  // character with `?character_sheet=`.
  const identity = readTabIdentity();
  if (identity !== null) {
    headers.set('X-Character-ID', String(identity.characterId));
  }

  return fetch(requestUrl, {
    credentials: 'include',
    ...options,
    headers,
  }).then(
    (response) => {
      // A response that lists wheels is on its way ahead of them (#5373).
      noteWheelsHeader(response);
      return response;
    },
    (error: unknown) => {
      // `fetch` rejects with a TypeError in the browser's own words ("Failed to fetch") when
      // the request never gets an answer. Pages print the message, so say it plainly here.
      throw error instanceof TypeError ? new TypeError(UNREACHABLE_MESSAGE) : error;
    }
  );
}

export async function fetchAccount(): Promise<AccountData | null> {
  const res = await apiFetch('/api/user/');
  if (!res.ok) {
    throw new Error('Failed to load account');
  }

  const text = await res.text();
  if (!text.trim()) {
    keepTabIdentityOf(null);
    return null;
  }

  try {
    const account: AccountData = JSON.parse(text);
    keepTabIdentityOf(account);
    return account;
  } catch {
    console.error('Failed to parse account response:', text);
    throw new Error('Invalid account response format');
  }
}

function getErrorMessages(errorData: { errors?: unknown }): string | null {
  if (!Array.isArray(errorData.errors)) {
    return null;
  }

  const errorMessages = errorData.errors
    .map((err: { message?: string }) => err.message)
    .filter(Boolean)
    .join(', ');
  return errorMessages || null;
}

async function handleLoginFailure(res: Response): Promise<LoginResult> {
  // A 500 returns Django's HTML error page — never feed that to res.json() (#3193)
  const errorData = (await res.json().catch(() => null)) ?? {};
  console.error('Login error response:', res.status, errorData);

  // A 401 with a pending flow means the password was correct and one more
  // step is needed, not that login failed.
  const waiting = res.status === 401 ? waitingStep(errorData) : null;
  if (waiting) return waiting;

  // Handle different error response formats
  if (errorData.detail) {
    throw new Error(errorData.detail);
  }

  const errorMessages = getErrorMessages(errorData);
  if (errorMessages) {
    throw new Error(errorMessages);
  }

  if (res.status >= 500) {
    throw new Error('The server hit an error during login. Please try again shortly.');
  }

  // Fallback to generic message
  throw new Error('Login failed');
}

export async function postLogin(data: { login: string; password: string }): Promise<LoginResult> {
  // The server looks a `username` up among the names and the email addresses alike, so one
  // request serves both. It counts failed sign-ins, so a second try with `email` would
  // count one mistyped password twice (#5788).
  const requestData = { username: data.login, password: data.password };

  const res = await apiFetch('/api/auth/browser/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify(requestData),
  });
  if (!res.ok) {
    return handleLoginFailure(res);
  }

  // Login successful, now fetch the user data in our expected format
  const userRes = await apiFetch('/api/user/');
  if (!userRes.ok) {
    throw new Error('Failed to load user data after login');
  }

  const account: AccountData = await userRes.json();
  keepTabIdentityOf(account);
  return { kind: 'ok', account };
}

/** Completes a login that stopped at the 2FA step (#3591): submits the
 * authenticator/recovery code to allauth's headless 2FA endpoint directly
 * (rather than importing `@/account/api`'s `mfaAuthenticate`, which itself
 * imports `apiFetch` from this module, so a static import here would be a
 * module cycle), then fetches the now-authenticated user. */
export async function completeMfaLogin(code: string): Promise<AccountData> {
  const res = await apiFetch('/api/auth/browser/v1/auth/2fa/authenticate', {
    method: 'POST',
    body: JSON.stringify({ code }),
  });
  if (!res.ok) {
    // A 500 returns Django's HTML error page, never feed that to res.json() (#3193)
    const errorData = (await res.json().catch(() => null)) ?? {};
    console.error('2FA authenticate error response:', res.status, errorData);

    if (errorData.errors && Array.isArray(errorData.errors)) {
      const errorMessages = errorData.errors
        .map((err: { message?: string }) => err.message)
        .filter(Boolean)
        .join(', ');
      if (errorMessages) {
        throw new Error(errorMessages);
      }
    }

    throw new Error('That code was not accepted.');
  }

  const userRes = await apiFetch('/api/user/');
  if (!userRes.ok) {
    throw new Error('Failed to load user data after login');
  }
  const account: AccountData = await userRes.json();
  keepTabIdentityOf(account);
  return account;
}

export async function postLogout(): Promise<void> {
  await apiFetch('/api/auth/browser/v1/auth/logout', { method: 'POST' });
}

/** True when a 401 response's payload says the request went through and this step
 * is still pending, rather than an actual auth failure. */
function hasPendingFlow(responseData: SignupResponse | null, id: string): boolean {
  return responseData?.data?.flows?.some((flow) => flow.id === id && flow.is_pending) ?? false;
}

/** The step a sign-in still waits for: the code, or a verified address. */
function waitingStep(responseData: SignupResponse | null): WaitingStep | null {
  if (hasPendingFlow(responseData, 'mfa_authenticate')) return { kind: 'mfa_required' };
  if (hasPendingFlow(responseData, 'verify_email')) return { kind: 'verify_email' };
  return null;
}

/** The step this browser's sign-in waits for, after a provider sent the player back (#5788). */
export async function fetchWaitingStep(): Promise<WaitingStep | null> {
  const res = await apiFetch('/api/auth/browser/v1/auth/session');
  return waitingStep(await res.json().catch(() => null));
}

/** Builds the Error to throw for a failed /auth/signup response. Tries, in
 * order: the allauth `detail` field, aggregated `errors` array messages
 * (allauth validation errors), a 409-specific duplicate-account message, a
 * refused invite, a 5xx-specific message, then a generic fallback. */
async function buildRegistrationError(res: Response, usedInvite: boolean): Promise<Error> {
  // A 500 returns Django's HTML error page — never feed that to res.json() (#3193)
  const errorData = (await res.json().catch(() => null)) ?? {};
  console.error('Registration error response:', res.status, errorData);

  // Handle different error response formats
  // allauth headless sometimes returns minimal {status: 409} responses
  if (errorData.detail) {
    return new Error(errorData.detail);
  }

  // Check for errors array (allauth validation errors)
  if (errorData.errors && Array.isArray(errorData.errors)) {
    const errorMessages = errorData.errors
      .map((err: { message?: string }) => err.message)
      .filter(Boolean)
      .join(', ');
    if (errorMessages) {
      return new Error(errorMessages);
    }
  }

  // Provide specific message for 409 Conflict (duplicate username/email)
  if (res.status === 409) {
    return new Error('Username or email already exists');
  }

  // The server never says why it refused an invite, so this names what to check.
  if (usedInvite && errorData.status === 403) {
    return new Error(
      'This invite was not accepted. An invite works once. If it came by email, use the address ' +
        'it was sent to. Otherwise, ask staff for a new one.'
    );
  }

  if (res.status >= 500) {
    return new Error(
      'The server hit an error during registration. Your account may still have been ' +
        'created - try logging in, and contact staff if you cannot.'
    );
  }

  // Fallback to generic message
  return new Error('Registration failed');
}

export async function postRegister(data: {
  username: string;
  password: string;
  email: string;
  /** Invite-only registration (#3054) — omitted from the request body when unset. */
  inviteToken?: string;
}): Promise<{ success: true; emailVerificationRequired: boolean }> {
  const body: { username: string; email: string; password: string; invite_token?: string } = {
    username: data.username,
    email: data.email,
    password: data.password,
  };
  if (data.inviteToken) {
    body.invite_token = data.inviteToken;
  }
  const res = await apiFetch('/api/auth/browser/v1/auth/signup', {
    method: 'POST',
    body: JSON.stringify(body),
  });

  if (res.status === 401) {
    // 401 with email verification flow means registration succeeded but email verification required
    const responseData: SignupResponse | null = await res.json().catch(() => null);
    if (hasPendingFlow(responseData, 'verify_email')) {
      return { success: true, emailVerificationRequired: true };
    }
  }

  if (!res.ok) {
    throw await buildRegistrationError(res, Boolean(data.inviteToken));
  }

  // Registration completed without email verification required
  return { success: true, emailVerificationRequired: false };
}

/** Public, unauthenticated (#3054) — used by RegisterPage to decide whether to show
 * the invite-only notice instead of the signup form. Never enumerates invites. */
export async function fetchRegistrationStatus(): Promise<RegistrationStatus> {
  const res = await apiFetch('/api/registration/status/');
  if (!res.ok) {
    throw new Error('Failed to load registration status');
  }
  return res.json();
}

export async function checkUsername(username: string): Promise<boolean> {
  const res = await apiFetch(
    `/api/register/availability/?username=${encodeURIComponent(username)}`
  );
  if (!res.ok) {
    throw new Error('Username check failed');
  }
  const data = await res.json();
  return data.username;
}

// Password reset functionality
async function passwordResetResponse(
  res: Response,
  fallback: string,
  allowLoggedOut = false
): Promise<void> {
  const data = (await res.json().catch(() => null)) ?? {};
  // allauth returns the logged-out authentication state after a successful
  // reset. That 401 is a success only when it offers login without errors.
  const resetCompleted =
    allowLoggedOut &&
    res.status === 401 &&
    !data.errors?.length &&
    data.data?.flows?.some((flow: { id: string }) => flow.id === 'login');
  if (!res.ok && !resetCompleted) {
    throw new Error(
      getErrorMessages(data) ||
        data.detail ||
        (res.status === 429 ? 'Too many attempts. Please wait before trying again.' : fallback)
    );
  }
}

export async function requestPasswordReset(email: string): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/auth/password/request', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
  if (!res.ok) {
    // Requesting a link must not be mistaken for the post-reset auth response.
    const data = (await res.json().catch(() => null)) ?? {};
    throw new Error(
      getErrorMessages(data) ||
        (res.status === 429
          ? 'Too many attempts. Please wait before requesting another link.'
          : 'Could not request a reset link. Please try again.')
    );
  }
}

export async function validatePasswordResetKey(key: string): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/auth/password/reset', {
    headers: { 'X-Password-Reset-Key': key },
  });
  await passwordResetResponse(
    res,
    'This reset link is invalid or has expired. Request a new link.'
  );
}

export async function confirmPasswordReset(data: { key: string; password: string }): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/auth/password/reset', {
    method: 'POST',
    body: JSON.stringify(data),
  });
  await passwordResetResponse(res, 'Could not reset your password. Please try again.', true);
}

// Email verification functionality
export async function verifyEmail(key: string): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/auth/email/verify', {
    method: 'POST',
    body: JSON.stringify({ key }),
  });
  if (!res.ok) {
    const errorData = await res.json();
    throw new Error(errorData.detail || 'Email verification failed');
  }
}

export async function resendEmailVerification(email?: string): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/auth/email/request', {
    method: 'POST',
    body: JSON.stringify(email ? { email } : {}),
  });
  if (!res.ok) {
    const errorData = await res.json();
    throw new Error(errorData.detail || 'Failed to resend verification email');
  }
}

// Social authentication functionality
export async function fetchSocialProviders(): Promise<SocialProvider[]> {
  const res = await apiFetch('/api/social-providers/');
  if (!res.ok) {
    throw new Error('Failed to load social providers');
  }
  const data = await res.json();
  return data.providers;
}

/**
 * Goes to the provider's own page. The server answers this POST with a redirect to it, which
 * only a form that the browser itself posts can follow. The provider sends the reader back to
 * `/auth/callback`, which goes on to `next`.
 */
export function initiateSocialLogin(
  providerId: string,
  process: 'login' | 'connect' = 'login',
  next = '/'
): void {
  const callbackUrl = new URL('/auth/callback', window.location.origin);
  if (next !== '/') callbackUrl.searchParams.set('next', next);

  const form = document.createElement('form');
  form.method = 'POST';
  form.action = '/api/auth/browser/v1/auth/provider/redirect';
  const fields = {
    provider: providerId,
    callback_url: callbackUrl.href,
    process,
    csrfmiddlewaretoken: getCSRFToken(),
  };
  for (const [name, value] of Object.entries(fields)) {
    const input = document.createElement('input');
    input.type = 'hidden';
    input.name = name;
    input.value = value;
    form.append(input);
  }
  document.body.append(form);
  form.submit();
}

// Account linking - fetch connected social accounts
export async function fetchConnectedAccounts(): Promise<ConnectedSocialAccount[]> {
  const res = await apiFetch('/api/auth/browser/v1/account/providers');
  if (!res.ok) {
    throw new Error('Failed to load connected accounts');
  }
  const data = await res.json();
  return data.data || [];
}

// Account linking - disconnect a social account
export async function disconnectSocialAccount(accountId: number): Promise<void> {
  const res = await apiFetch('/api/auth/browser/v1/account/providers', {
    method: 'DELETE',
    body: JSON.stringify({ account: accountId }),
  });
  if (!res.ok) {
    const errorData = await res.json();
    throw new Error(errorData.detail || 'Failed to disconnect account');
  }
}

/**
 * Append a querystring to a URL, or nothing when there is none.
 *
 * Every list endpoint spelled this out as a nested template literal, which is
 * the nesting the flatness ruling rejects, repeated across a dozen files (#3548).
 */
export function withQuery(base: string, search: URLSearchParams | string): string {
  const qs = typeof search === 'string' ? search : search.toString();
  return qs ? `${base}?${qs}` : base;
}
