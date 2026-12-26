import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useAppDispatch } from '@/store/hooks';
import { setAccount } from '@/store/authSlice';
import { addressAfterSignIn, loginAddress, ownAddress, useGoTo } from '@/lib/siteAddress';
import { fetchAccount, fetchWaitingStep } from './api';
import { MfaStep } from './MfaStep';

/** A refused sign-in's code (`SIGN_IN_REFUSED` in `evennia_extensions/adapters.py`, #5679). */
const REFUSED_CODE = 'sign_in_refused';
const REFUSED_LINE = 'This account is not allowed to sign in.';

export function AuthCallbackPage() {
  const [searchParams] = useSearchParams();
  const goTo = useGoTo();
  const queryClient = useQueryClient();
  const dispatch = useAppDispatch();
  const [error, setError] = useState<string | null>(null);
  const [mfaStep, setMfaStep] = useState(false);

  useEffect(() => {
    async function handleCallback() {
      // Check for error in URL params
      const errorParam = searchParams.get('error');
      if (errorParam) {
        setError(
          errorParam === REFUSED_CODE ? REFUSED_LINE : `Authentication failed: ${errorParam}`
        );
        return;
      }

      try {
        // The OAuth callback has already been processed by Django
        // The session cookie should be set. Fetch the user data.
        const account = await fetchAccount();

        if (account) {
          // Update Redux store with the account data
          dispatch(setAccount(account));

          // Invalidate queries to refresh data
          queryClient.invalidateQueries({ queryKey: ['account'] });

          goTo(addressAfterSignIn(account, searchParams.get('next')));
          return;
        }

        // Nobody is signed in yet. The provider's answer may still wait for one more step.
        const waiting = await fetchWaitingStep();
        if (waiting?.kind === 'mfa_required') {
          setMfaStep(true);
        } else if (waiting?.kind === 'verify_email') {
          goTo('/register/verify-email');
        } else {
          setError('Authentication failed. Please try again.');
        }
      } catch (err) {
        console.error('Auth callback error:', err);
        setError('Failed to complete authentication. Please try again.');
      }
    }

    handleCallback();
  }, [searchParams, goTo, queryClient, dispatch]);

  if (mfaStep) {
    return (
      <MfaStep
        onSignedIn={(account) => goTo(addressAfterSignIn(account, searchParams.get('next')))}
      />
    );
  }

  if (error) {
    return (
      <div className="mx-auto max-w-sm text-center">
        <h1 className="mb-4 text-xl font-bold text-red-600">Login Failed</h1>
        <p className="mb-4">{error}</p>
        <a
          href={loginAddress(ownAddress(searchParams.get('next')))}
          className="text-blue-500 hover:underline"
        >
          Try again
        </a>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-sm text-center">
      <p>Completing login...</p>
    </div>
  );
}
