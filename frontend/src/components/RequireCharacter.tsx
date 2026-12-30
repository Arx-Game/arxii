import { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { useSelectCharacter } from '@/roster/useSelectCharacter';
import { useAccount } from '@/store/hooks';

interface RequireCharacterProps {
  children: ReactNode;
}

/**
 * A player who has characters and has not picked one (just approved, or after "Clear
 * Active Character") picks here. The pages behind this guard are about one character.
 */
function RequireChosenCharacter({ children }: RequireCharacterProps) {
  const { entryId } = useBrowsingIdentity();
  const { data: characters, isError } = useMyRosterEntriesQuery();
  const selectCharacter = useSelectCharacter();

  if (entryId !== null || isError) return <>{children}</>;
  if (!characters) return null;

  return (
    <div className="container mx-auto py-8">
      <Card>
        <CardHeader>
          <CardTitle>Choose a character</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          {characters.map((entry) => (
            <Button key={entry.id} variant="secondary" onClick={() => selectCharacter(entry)}>
              {entry.name}
            </Button>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * Route guard that ensures the user has a character and has picked one.
 *
 * Shows a friendly "create a character first" card instead of mounting the
 * page — which would crash on API 403s from character-scoped endpoints
 * (threads, magic progression, alterations).
 *
 * Use inside ProtectedRoute: RequireCharacter assumes the user is already
 * authenticated.
 */
export function RequireCharacter({ children }: RequireCharacterProps) {
  const account = useAccount();
  const hasCharacters = (account?.available_characters?.length ?? 0) > 0;

  if (hasCharacters) {
    return <RequireChosenCharacter>{children}</RequireChosenCharacter>;
  }

  return (
    <div className="container mx-auto py-8">
      <Card>
        <CardHeader>
          <CardTitle>You need a character first</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {/* #3412 hygiene fold-in: mirror WelcomePanel's zero-character card, which
              offers both remedies (browse vs. create) — this guard offered only one. */}
          <div className="flex gap-2">
            <Button asChild>
              <Link to="/roster">Browse the roster</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link to="/characters/create">Create a character</Link>
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
