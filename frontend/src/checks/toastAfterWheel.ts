import { store } from '@/store/store';

/** Whether no wheel is open or the open one has landed. */
function wheelSettled(): boolean {
  const { current, landed } = store.getState().roulette;
  return current === null || landed;
}

/**
 * Runs `show` (a toast that names a roll's result) once the open wheel has landed or been
 * dismissed, and at once when no wheel is open. A toast shown while the wheel still spins
 * would name the result before the wheel lands on it.
 */
export function toastAfterWheel(show: () => void): void {
  if (wheelSettled()) {
    show();
    return;
  }
  const unsubscribe = store.subscribe(() => {
    if (!wheelSettled()) return;
    unsubscribe();
    show();
  });
}
