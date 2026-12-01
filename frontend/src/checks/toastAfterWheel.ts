import { store } from '@/store/store';
import { anyWheelPending } from './wheelHold';

/**
 * Runs `show` (a toast that names a roll's result) once every wheel has landed or been
 * dismissed, and at once when none is open. A toast shown while a wheel still spins
 * would name the result before the wheel lands on it.
 */
export function toastAfterWheel(show: () => void): void {
  if (!anyWheelPending()) {
    show();
    return;
  }
  const unsubscribe = store.subscribe(() => {
    if (anyWheelPending()) return;
    unsubscribe();
    show();
  });
}
