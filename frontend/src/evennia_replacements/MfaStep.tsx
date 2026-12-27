import { useState } from 'react';
import { SITE_NAME } from '@/config';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { SubmitButton } from '@/components/SubmitButton';
import { useCompleteMfaLogin } from './queries';
import type { AccountData } from './types';

/** The form for the code, the second step of a sign-in by password or through a provider. */
export function MfaStep({ onSignedIn }: { onSignedIn?: (account: AccountData) => void }) {
  const [code, setCode] = useState('');
  const mfa = useCompleteMfaLogin(onSignedIn);

  return (
    <div className="mx-auto max-w-sm">
      <h1 className="mb-6 text-2xl font-bold">Log in to {SITE_NAME}</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mfa.mutate(code);
        }}
        className="space-y-4"
      >
        <p className="text-sm text-muted-foreground">
          Enter the 6-digit code from your authenticator app, or one of your recovery codes.
        </p>
        <Label htmlFor="mfa-code">Authenticator code or recovery code</Label>
        <Input
          id="mfa-code"
          inputMode="numeric"
          autoComplete="one-time-code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        <SubmitButton className="w-full" isLoading={mfa.isPending} disabled={!code}>
          Continue
        </SubmitButton>
        {mfa.isError && <p className="text-red-600">{mfa.error.message}</p>}
      </form>
    </div>
  );
}
