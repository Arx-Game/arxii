import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { useMyRosterEntriesQuery } from '@/roster/queries';

type SubmissionFn = (data: {
  reporter_persona: number;
  description: string;
}) => Promise<{ id: number }>;

interface SubmissionFormProps {
  title: string;
  intro: string;
  placeholder?: string;
  successMessage: string;
  submitFn: SubmissionFn;
  /** Sends for a player who has no character. Without it, such a player is refused. */
  submitWithoutCharacter?: (description: string) => Promise<unknown>;
}

interface DescriptionFormProps {
  label: string;
  text: string;
  onTextChange: (text: string) => void;
  placeholder?: string;
  submit: (description: string) => Promise<unknown>;
  onSent: () => void;
}

/** One text box and its Submit button. */
export function DescriptionForm({
  label,
  text,
  onTextChange,
  placeholder,
  submit,
  onSent,
}: DescriptionFormProps) {
  const mutation = useMutation({ mutationFn: submit, onSuccess: onSent });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (text.trim()) mutation.mutate(text.trim());
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <Textarea
        aria-label={label}
        value={text}
        onChange={(e) => onTextChange(e.target.value)}
        placeholder={placeholder}
        rows={8}
        disabled={mutation.isPending}
      />
      {mutation.isError ? (
        <p className="text-sm text-destructive">That did not send. Try again later.</p>
      ) : null}
      <div className="flex justify-end">
        <Button type="submit" disabled={mutation.isPending || !text.trim()}>
          {mutation.isPending ? 'Submitting...' : 'Submit'}
        </Button>
      </div>
    </form>
  );
}

/**
 * Generic player-submission form used by both Feedback and Bug Report pages.
 *
 * Auto-selects the user's first character's primary persona as the
 * reporter_persona. If the user has no character with a primary persona, it
 * sends through `submitWithoutCharacter`, or without one shows an error state
 * directing them to create a character first.
 */
export function SubmissionForm({
  title,
  intro,
  placeholder,
  successMessage,
  submitFn,
  submitWithoutCharacter,
}: SubmissionFormProps) {
  const navigate = useNavigate();
  const [submitted, setSubmitted] = useState(false);
  const [text, setText] = useState('');
  const { data: characters, isLoading } = useMyRosterEntriesQuery(true);

  const personaId =
    characters?.find((c) => c.primary_persona_id !== null)?.primary_persona_id ?? null;

  const submit =
    personaId === null
      ? submitWithoutCharacter
      : (description: string) => submitFn({ reporter_persona: personaId, description });

  if (isLoading) {
    return (
      <div className="container mx-auto max-w-2xl px-4 py-8">
        <p className="text-muted-foreground">Loading...</p>
      </div>
    );
  }

  if (!submit) {
    return (
      <div className="container mx-auto max-w-2xl px-4 py-8">
        <Card>
          <CardHeader>
            <CardTitle>{title}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-muted-foreground">
              You need at least one character before you can submit.
            </p>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (submitted) {
    return (
      <div className="container mx-auto max-w-2xl px-4 py-8">
        <Card>
          <CardHeader>
            <CardTitle>Thank you</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p>{successMessage}</p>
            <Button onClick={() => navigate('/')}>Return home</Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="container mx-auto max-w-2xl px-4 py-8">
      <Card>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-muted-foreground">{intro}</p>
          <DescriptionForm
            label={title}
            text={text}
            onTextChange={setText}
            placeholder={placeholder}
            submit={submit}
            onSent={() => setSubmitted(true)}
          />
        </CardContent>
      </Card>
    </div>
  );
}
