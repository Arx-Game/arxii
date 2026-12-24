import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useSendRosterApplication } from '@/roster/queries';
import { useAccount } from '@/store/hooks';
import { Textarea } from '../ui/textarea';
import { SubmitButton } from '../SubmitButton';
import type { RosterEntryData } from '@/roster/types';

/** What the server takes: `RosterApplicationCreateSerializer.application_text`. */
const MIN_LENGTH = 50;
const MAX_LENGTH = 2000;

interface CharacterApplicationFormProps {
  entryId: RosterEntryData['id'];
}

export function CharacterApplicationForm({ entryId }: CharacterApplicationFormProps) {
  const [message, setMessage] = useState('');
  const mutation = useSendRosterApplication(entryId);
  const account = useAccount();
  // Counted as the server counts: trimmed, and an emoji is one character.
  const length = [...message.trim()].length;

  const isEmailVerified = account?.email_verified ?? false;

  // Show warning if email not verified
  if (!isEmailVerified) {
    return (
      <section>
        <h3 className="text-xl font-semibold">Apply to Play</h3>
        <div className="rounded-md border border-yellow-200 bg-yellow-50 p-4">
          <p className="text-sm text-yellow-800">
            Email verification required to apply for characters.{' '}
            <Link to="/account/unverified" className="font-medium underline">
              Verify your email →
            </Link>
          </p>
        </div>
      </section>
    );
  }

  return (
    <section>
      <h3 className="text-xl font-semibold">Apply to Play</h3>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (mutation.isPending) return;
          mutation.mutate(message, { onSuccess: () => setMessage('') });
        }}
        className="space-y-2"
      >
        <Textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Why do you want to play this character?"
          aria-describedby="application-length"
        />
        <p id="application-length" className="text-sm text-muted-foreground">
          {MIN_LENGTH} to {MAX_LENGTH} characters. Written: {length}
        </p>
        <SubmitButton
          isLoading={mutation.isPending}
          disabled={length < MIN_LENGTH || length > MAX_LENGTH}
        >
          Send Application
        </SubmitButton>
      </form>
      {mutation.isError && (
        <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
          {mutation.error.message}
        </p>
      )}
    </section>
  );
}
