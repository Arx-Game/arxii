interface RefusalProps {
  /** The reason from `useRefusal`, or null when nothing was refused. */
  text: string | null;
  testId?: string;
}

/** Why the server refused the last request of a covenant panel. */
export function Refusal({ text, testId = 'refusal' }: RefusalProps) {
  if (!text) return null;
  return (
    <p role="alert" className="text-sm text-destructive" data-testid={testId}>
      {text}
    </p>
  );
}
