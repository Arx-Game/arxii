import { Link } from 'react-router-dom';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useDraft, useDraftApplication } from '@/character-creation/queries';
import { applicationStatusLine } from '@/character-creation/utils';
import { useAccount } from '@/store/hooks';

export function WelcomePanel() {
  const account = useAccount();
  const hasCharacters = (account?.available_characters?.length ?? 0) > 0;
  const pending = account?.pending_applications ?? [];

  const { data: draft } = useDraft(!!account && !hasCharacters);
  const hasDraft = !hasCharacters && !!draft;
  // The application line is for a draft that has been submitted (#5207). It was shown for
  // any draft, so a player who had only started a character was told to check the status
  // of an application they never made.
  const { data: application } = useDraftApplication(hasDraft ? draft?.id : undefined);
  const hasApplication = hasDraft && !!application;

  if (!account) return null;

  return (
    <section className="container mx-auto py-8">
      <Card>
        <CardHeader>
          <CardTitle>{account.display_name || account.username}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {hasCharacters && (
            <Button asChild>
              <Link to="/game">Enter the game</Link>
            </Button>
          )}
          {pending.length > 0 && (
            <div className="space-y-1">
              <p className="font-medium">Applications</p>
              {pending.map((app) => (
                <p key={app.id} className="text-muted-foreground">
                  {app.character_name}: pending since{' '}
                  {new Date(app.applied_date).toLocaleDateString()}
                </p>
              ))}
            </div>
          )}
          {hasApplication && (
            <div className="space-y-1">
              <p>
                {applicationStatusLine(
                  application.status,
                  application.draft_name,
                  application.reviewed_at
                )}
              </p>
              <p>
                <Link to="/characters/create/application" className="text-primary underline">
                  Character application
                </Link>
              </p>
            </div>
          )}
          {!hasCharacters && pending.length === 0 && !hasApplication && (
            <div className="space-y-3">
              <p>No character yet</p>
              <div className="flex flex-wrap gap-2">
                <Button asChild variant="secondary">
                  <Link to="/roster">Browse the roster</Link>
                </Button>
                <Button asChild variant="secondary">
                  <Link to="/characters/create">
                    {hasDraft ? 'Continue the draft' : 'Create a character'}
                  </Link>
                </Button>
              </div>
              <p className="text-muted-foreground">
                <Link className="text-primary underline" to="/how-to-start">
                  How to start
                </Link>
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
