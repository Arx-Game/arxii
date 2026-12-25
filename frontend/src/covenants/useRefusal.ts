/**
 * The one way a covenant panel shows why the server refused a request (#5794).
 *
 * `send` runs a mutation and keeps the reason if it is refused, until the panel sends
 * something else. Show `refusal` with the `Refusal` component.
 */

import { useState } from 'react';
import type { UseMutationResult } from '@tanstack/react-query';
import { extractErrorMessage } from '@/lib/errors';

export function useRefusal() {
  const [refusal, setRefusal] = useState<string | null>(null);

  function send<TVariables>(
    request: Pick<UseMutationResult<unknown, Error, TVariables>, 'mutate'>,
    variables: TVariables,
    onSuccess?: () => void
  ) {
    setRefusal(null);
    request.mutate(variables, {
      onSuccess: () => onSuccess?.(),
      onError: (error) => setRefusal(extractErrorMessage(error)),
    });
  }

  return { refusal, send, clear: () => setRefusal(null) };
}
