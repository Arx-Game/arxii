import { Toaster as SonnerToaster } from 'sonner';

export function Toaster() {
  // The pop-ups with buttons tint themselves; without a solid base the page shows through.
  return <SonnerToaster toastOptions={{ className: 'rounded-md bg-card' }} />;
}
