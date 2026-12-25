import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { useAttachedAction } from './attachedActionRequest';

const PERSUADE = { actionKey: 'persuade', name: 'Persuade', requiresTarget: true };

function renderFor(characterId: number | null) {
  const client = new QueryClient();
  return renderHook(({ id }) => useAttachedAction('5', id === null ? null : id * 10, id), {
    initialProps: { id: characterId },
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

describe('useAttachedAction', () => {
  // Regression for an action attached as one character that went out with the next
  // character's line, as theirs, once the tab had changed its character.
  it('lets go of the action when the tab changes its character', () => {
    const { result, rerender } = renderFor(42);
    act(() => result.current.handleActionAttach(PERSUADE));
    expect(result.current.actionAttachment).toEqual(PERSUADE);

    rerender({ id: 43 });

    expect(result.current.actionAttachment).toBeNull();
  });

  it('keeps it while the same character plays on', () => {
    const { result, rerender } = renderFor(42);
    act(() => result.current.handleActionAttach(PERSUADE));
    rerender({ id: 42 });
    expect(result.current.actionAttachment).toEqual(PERSUADE);
  });
});
