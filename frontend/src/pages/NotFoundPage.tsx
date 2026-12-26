import { Link } from 'react-router-dom';

export function NotFoundPage() {
  return (
    <div className="text-center">
      <h1 className="mb-8 text-4xl font-bold">404 - Page Not Found</h1>
      <Link to="/" className="text-primary underline">
        Return home
      </Link>
    </div>
  );
}
