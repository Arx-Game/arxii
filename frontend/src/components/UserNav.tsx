import { Link } from 'react-router-dom';
import { useAccount } from '@/store/hooks';
import { useAuthStatus } from '@/evennia_replacements/queries';
import { ProfileDropdown } from './ProfileDropdown';

export function UserNav() {
  const account = useAccount();
  const { isLoading } = useAuthStatus();
  if (account) {
    return <ProfileDropdown account={account} />;
  }
  // Not known yet is not signed out.
  if (isLoading) return null;
  return (
    <nav className="flex items-center gap-3">
      <Link to="/register" className="text-primary hover:underline">
        Register
      </Link>
      <Link to="/login" className="text-primary hover:underline">
        Log in
      </Link>
    </nav>
  );
}
