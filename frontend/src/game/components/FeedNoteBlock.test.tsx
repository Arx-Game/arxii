import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FeedBlockControlsContext, type FeedBlockControls } from '../feedBlockControls';
import type { FeedNote } from '@/hooks/types';
import { FeedNoteBlock } from './FeedNoteBlock';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import type { CheckWheelPayload } from '@/checks/types';

const note = (kind: FeedNote['kind'], content: string, subject?: string): FeedNote => ({
  id: 'n1',
  kind,
  content,
  ...(subject ? { subject } : {}),
  timestamp: '2026-09-14T22:00:00.000Z',
});

describe('FeedNoteBlock (#3856)', () => {
  it('renders a look with its subject as the title and the appearance as prose', () => {
    render(<FeedNoteBlock note={note('look', 'A tall woman in grey.', 'Aurelia')} />);

    const block = screen.getByTestId('feed-note');
    expect(block).toHaveAttribute('data-kind', 'look');
    expect(screen.getByText('Aurelia')).toBeInTheDocument();
    expect(screen.getByText('A tall woman in grey.')).toBeInTheDocument();
    expect(screen.getByText('A tall woman in grey.')).not.toHaveClass('font-mono');
  });

  it('renders a look without a subject as the body alone', () => {
    render(<FeedNoteBlock note={note('look', 'Rain rests on the stones.')} />);

    expect(screen.getByText('Rain rests on the stones.')).toBeInTheDocument();
    expect(screen.queryByText('undefined')).not.toBeInTheDocument();
  });

  it('marks an error as an alert in the destructive tokens', () => {
    render(<FeedNoteBlock note={note('error', "Command 'lok' is not available.")} />);

    const block = screen.getByRole('alert');
    expect(block).toHaveAttribute('data-kind', 'error');
    expect(block.className).toContain('destructive');
    expect(screen.getByText("Command 'lok' is not available.")).toBeInTheDocument();
  });

  it.each(['item', 'system'] as const)('renders a %s line as a plain boxed note', (kind) => {
    render(<FeedNoteBlock note={note(kind, 'You take the lantern.')} />);

    const block = screen.getByTestId('feed-note');
    expect(block).toHaveAttribute('data-kind', kind);
    expect(block).not.toHaveAttribute('role');
    expect(block.className).not.toContain('destructive');
  });

  it('offers the rite of settling on a reflection confirmation, and asks the composer for it (#5124)', () => {
    const asked = vi.fn();
    window.addEventListener('arx:settle-aura', asked);
    render(
      <FeedNoteBlock
        note={{ ...note('system', 'Your reflection on the door is recorded.'), settle: true }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Settle your aura' }));

    expect(asked).toHaveBeenCalledTimes(1);
    window.removeEventListener('arx:settle-aura', asked);
  });

  it('shows no settle button on an ordinary system line', () => {
    render(<FeedNoteBlock note={note('system', 'You take the lantern.')} />);

    expect(screen.queryByTestId('feed-note-settle')).not.toBeInTheDocument();
  });

  it('renders an ooc line in full ink with its own rule, never as a muted note (#4337)', () => {
    // Evennia's text2html escapes the brackets on the way out, so this is the wire form.
    render(<FeedNoteBlock note={note('ooc', '&lt;OOC&gt; Apostate says: We need a GM.')} />);

    const block = screen.getByTestId('feed-note');
    expect(block).toHaveAttribute('data-kind', 'ooc');
    expect(block.className).toContain('text-foreground');
    expect(block.className).toContain('border-sky-500/70');
    expect(block.className).not.toContain('italic');
    expect(block.className).not.toContain('bg-muted');
    expect(screen.getByText('<OOC> Apostate says: We need a GM.')).toBeInTheDocument();
  });

  it.each([
    [undefined, 'text-amber-700'],
    ['good', 'text-emerald-600'],
    ['bad', 'text-red-600'],
  ] as const)('colours a warning with tone %s (#3771)', (tone, colour) => {
    render(<FeedNoteBlock note={{ ...note('warning', 'This place watches you.'), tone }} />);

    const block = screen.getByTestId('feed-note');
    expect(block).toHaveAttribute('data-kind', 'warning');
    expect(block).toHaveClass(colour);
  });

  it.each(['arrive', 'move', 'ambience'] as const)('renders %s as a bare italic line', (kind) => {
    render(<FeedNoteBlock note={note(kind, 'Corvin arrives from the east.')} />);

    const block = screen.getByTestId('feed-note');
    expect(block).toHaveAttribute('data-kind', kind);
    expect(block.className).toContain('italic');
    expect(block.className).not.toContain('bg-muted');
  });

  it.each([
    'look',
    'item',
    'system',
    'error',
    'page',
    'arrive',
    'move',
    'ambience',
    'vision',
    'ooc',
  ] as const)(
    'a %s note sets no size, face or width of its own, so Display settings reach it (#4330)',
    (kind) => {
      render(<FeedNoteBlock note={note(kind, 'Rain rests on the stones.', 'Courtyard')} />);

      // jsdom has no Tailwind, so this pins the classes; the e2e spec pins the
      // computed size, face and width in a real browser.
      const block = screen.getByTestId('feed-note');
      const classes = [block, ...Array.from(block.querySelectorAll('*'))]
        .map((element) => element.getAttribute('class') ?? '')
        .join(' ');
      expect(classes).not.toMatch(
        /\btext-(xs|sm|base|lg)\b|text-\[\d|\bfont-(sans|serif|mono)\b|max-w-/
      );
    }
  );

  it('keeps Evennia colour markup in the body and drops anything unsafe', () => {
    render(
      <FeedNoteBlock
        note={note('item', '<span class="color-010">Lantern</span><img src=x onerror="alert(1)">')}
      />
    );

    const lantern = screen.getByText('Lantern');
    expect(lantern).toHaveClass('text-green-400');
    expect(document.querySelector('img')).not.toHaveAttribute('onerror');
  });

  it("a note's Minimize all folds every loaded line, not just the note (#4128)", async () => {
    const minimizeMany = vi.fn();
    const controls: FeedBlockControls = {
      minimized: new Set(),
      minimize: vi.fn(),
      restore: vi.fn(),
      dismiss: vi.fn(),
      minimizeMany,
      dismissMany: vi.fn(),
      restoreAll: vi.fn(),
      restoreDismissed: vi.fn(),
    };
    render(
      <FeedBlockControlsContext.Provider value={controls}>
        <FeedNoteBlock
          note={note('look', 'Rain rests on the stones.')}
          allKeys={() => ['i:1', 'i:2', 'n:n1']}
        />
      </FeedBlockControlsContext.Provider>
    );

    // The keyboard route: a contextmenu with no press behind it.
    fireEvent.contextMenu(screen.getByText('Rain rests on the stones.'));
    const menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Minimize all' }));

    expect(minimizeMany).toHaveBeenCalledWith(['i:1', 'i:2', 'n:n1']);
  });
});

describe('FeedNoteBlock line that names a roll result (#5373)', () => {
  const WHEEL: CheckWheelPayload = {
    title: '<Wheel>',
    roller_name: '<Roller>',
    roller_persona_id: 1,
    check_name: '<Check>',
    difficulty_word: null,
    rank_gap: null,
    levels: [
      {
        success_level: 1,
        name: 'Success',
        weight: 1000,
        percent: 100,
        can_kill: false,
        outcomes: [],
      },
    ],
    landed_level: 1,
    landed_outcome_index: null,
    revealed_label: null,
    discovery: null,
  };
  const fresh = (rollResult: boolean): FeedNote => ({
    ...note('ambience', 'The outcome: Success.'),
    timestamp: new Date().toISOString(),
    ...(rollResult ? { rollResult: true } : {}),
  });

  afterEach(() => {
    act(() => {
      while (store.getState().roulette.current) store.dispatch(dismissRoulette());
    });
  });

  // Regression for #5373.
  it('shows nothing while a wheel spins and the line once it lands', () => {
    act(() => {
      store.dispatch(enqueueRoulette(WHEEL));
    });
    render(<FeedNoteBlock note={fresh(true)} />);

    expect(screen.queryByText('The outcome: Success.')).toBeNull();

    act(() => {
      store.dispatch(setRouletteLanded(true));
    });
    expect(screen.getByText('The outcome: Success.')).toBeInTheDocument();
  });

  it('shows an ordinary line while a wheel spins', () => {
    act(() => {
      store.dispatch(enqueueRoulette(WHEEL));
    });
    render(<FeedNoteBlock note={fresh(false)} />);

    expect(screen.getByText('The outcome: Success.')).toBeInTheDocument();
  });
});
