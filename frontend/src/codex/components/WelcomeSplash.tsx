import { BookOpen } from 'lucide-react';
import { useAccount } from '@/store/hooks';

export function WelcomeSplash() {
  const account = useAccount();
  const isLoggedIn = !!account;

  return (
    <div className="flex flex-col items-center justify-center py-12 text-center">
      <BookOpen className="mb-4 h-12 w-12 text-muted-foreground" />
      <h2 className="mb-2 text-xl font-semibold">Welcome to the Codex</h2>
      {!isLoggedIn && (
        <p className="max-w-md text-muted-foreground">
          The Codex holds public knowledge. When you are logged into a character, it also shows
          everything that character can read.
        </p>
      )}
    </div>
  );
}
