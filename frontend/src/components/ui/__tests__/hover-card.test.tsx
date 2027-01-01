import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '../hover-card';

/** Regression for #6225. A click left a second opening timer running after the page closed. */
it('leaves no opening timer behind after a click', async () => {
  const OPEN_DELAY = 200;
  const started = vi.spyOn(window, 'setTimeout');
  const stopped = vi.spyOn(globalThis, 'clearTimeout');
  const { unmount } = render(
    <HoverCard openDelay={OPEN_DELAY}>
      <HoverCardTrigger asChild>
        <button type="button">Select</button>
      </HoverCardTrigger>
    </HoverCard>
  );

  await userEvent.click(screen.getByRole('button'));
  unmount();

  const timers = started.mock.results
    .filter((_, call) => started.mock.calls[call][1] === OPEN_DELAY)
    .map((result) => result.value);
  expect(timers).not.toHaveLength(0);
  for (const timer of timers) expect(stopped).toHaveBeenCalledWith(timer);
  vi.restoreAllMocks();
});

it('stays open when focus moves to a control inside the trigger', async () => {
  render(
    <HoverCard openDelay={0} closeDelay={0}>
      <HoverCardTrigger asChild>
        <div data-testid="row" tabIndex={0}>
          <button type="button">Select</button>
        </div>
      </HoverCardTrigger>
      <HoverCardContent>Preview</HoverCardContent>
    </HoverCard>
  );
  await userEvent.click(screen.getByTestId('row'));
  expect(await screen.findByText('Preview')).toBeInTheDocument();

  await userEvent.click(screen.getByRole('button'));
  await act(() => new Promise((resolve) => setTimeout(resolve, 50)));
  expect(screen.getByText('Preview')).toBeInTheDocument();
});
