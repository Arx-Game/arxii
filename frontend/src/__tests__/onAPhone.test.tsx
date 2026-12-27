/**
 * What went wrong for a person on a phone with a bad connection, each on the real component.
 * Only the network is stood in for: `answer` is what the server says to a request.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import userEvent from '@testing-library/user-event';
import type { ReactElement } from 'react';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router-dom';
import { Toaster } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { store } from '@/store/store';
import { Header } from '@/components/Header';
import { RealmThemeProvider } from '@/components/realm-theme-provider';
import { PageBoundary } from '@/components/PageBoundary';
import { CharacterCreationPage } from '@/character-creation';
import { SwatchRow } from '@/character-creation/folio';
import { ContentsRail } from '@/character-creation/folio/ContentsRail';
import { characterCreationKeys, useDraft } from '@/character-creation/queries';
import { AttributesStage } from '@/character-creation/components/AttributesStage';
import { ReviewStage } from '@/character-creation/components/ReviewStage';
import { Stage, type CharacterDraft } from '@/character-creation/types';
import { mockDraftWithArea } from '@/character-creation/__tests__/fixtures';
import { createTestQueryClient } from '@/character-creation/__tests__/testUtils';

type Answer = { status?: number; body?: unknown } | 'cut';
let answer: (path: string, method: string) => Answer | undefined = () => undefined;

const everyStage = Object.values(Stage).filter((stage) => typeof stage === 'number');
const finished = {
  ...mockDraftWithArea,
  stage_completion: Object.fromEntries(everyStage.map((stage) => [stage, true])),
} as CharacterDraft;

function show(page: ReactElement, draft?: CharacterDraft) {
  const queryClient = createTestQueryClient();
  if (draft) queryClient.setQueryData(characterCreationKeys.draft(), draft);
  queryClient.setQueryData(characterCreationKeys.statDefinitions(), []);
  render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <Toaster />
          <RealmThemeProvider>
            <PageBoundary>{page}</PageBoundary>
          </RealmThemeProvider>
        </MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

describe('on a phone', () => {
  beforeEach(() => {
    answer = () => undefined;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        const said = answer(String(url), init?.method ?? 'GET') ?? {};
        if (said === 'cut') throw new TypeError('Failed to fetch');
        return new Response(JSON.stringify(said.body ?? []), { status: said.status ?? 200 });
      })
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  // Regression for the menu left open over the page that was just chosen in it.
  it('the menu closes when one of its links is followed', async () => {
    show(<Header />);
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    const menu = await screen.findByRole('dialog');
    await userEvent.click(within(menu).getByRole('link', { name: 'Roster' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  // Regression for the ten stages of character creation filling the first screen of each stage.
  it('the list of stages starts folded and folds again once a stage is chosen', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    const onStageSelect = vi.fn();
    const { container } = render(
      <ContentsRail
        currentStage={Stage.ORIGIN}
        stageCompletion={finished.stage_completion}
        stageErrors={{}}
        visitedStages={[]}
        optionalStages={[]}
        onStageSelect={onStageSelect}
      />
    );
    const list = container.querySelector('details')!;
    expect(list.open).toBe(false);
    list.open = true;
    await userEvent.click(screen.getByRole('link', { name: /heritage/i }));
    expect(onStageSelect).toHaveBeenCalledWith(Stage.HERITAGE);
    expect(list.open).toBe(false);
  });

  // Regression for colors a finger could not pick: the tap's own hover printed the name above
  // the row, the row moved down, and the click landed beside the swatch.
  it('a tap picks a color and previews nothing first', async () => {
    const onChange = vi.fn();
    const onPreview = vi.fn();
    render(
      <SwatchRow
        labelledBy="hair"
        options={[{ value: 3, label: 'Blue', hex: '#3a6ea8' }]}
        value={null}
        onChange={onChange}
        onPreview={onPreview}
      />
    );
    const blue = screen.getByRole('button', { name: 'Blue' });
    await userEvent.pointer({ keys: '[TouchA]', target: blue });
    expect(onChange).toHaveBeenCalledWith(3);
    expect(onPreview).not.toHaveBeenCalledWith('Blue');
  });

  // Regression for a pick that went back by itself, without a word.
  it('a choice that did not save says so', async () => {
    answer = (_path, method) => (method === 'PATCH' ? 'cut' : undefined);
    const draft = { ...finished, draft_data: { ...finished.draft_data, stats: undefined } };
    function Attributes() {
      const { data } = useDraft();
      return data ? <AttributesStage draft={data} /> : null;
    }
    show(<Attributes />, draft);
    fireEvent.click(await screen.findByRole('button', { name: 'Lower strength' }));
    expect(await screen.findByText('That did not save. Try again.')).toBeInTheDocument();
  });

  // Regression for a character that seemed to be gone: the page offered to begin a new one.
  it('a draft that could not be read is not taken for no draft', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    answer = (path) => {
      if (path.includes('/can-create/')) return { body: { can_create: true, reason: '' } };
      return /\/drafts\/(\?|$)/.test(path) ? 'cut' : undefined;
    };
    show(<CharacterCreationPage />);
    // The boundary's page, with the reason and its Try again.
    expect(
      await screen.findByText('The game could not be reached. Please try again.')
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Begin' })).not.toBeInTheDocument();
  });

  // Regression for a submit that got through while its answer was lost: the page kept asking
  // for it and refused each new try.
  it('a submit whose answer was lost still shows the character as submitted', async () => {
    let sent = false;
    answer = (path, method) => {
      if (method === 'POST' && path.includes('/submit/')) {
        sent = true;
        return 'cut';
      }
      if (path.includes('/application/')) {
        return sent
          ? { body: { id: 1, status: 'submitted', comments: [], events: [] } }
          : { status: 404, body: {} };
      }
      return /\/review\/$/.test(path) ? { status: 404, body: {} } : undefined;
    };
    show(<ReviewStage draft={finished} isStaff={false} onStageSelect={vi.fn()} />, finished);
    await userEvent.click(await screen.findByRole('button', { name: 'Submit for Review' }));
    const anyway = screen.queryByRole('button', { name: 'Submit Anyway' });
    if (anyway) await userEvent.click(anyway);
    expect(await screen.findByText(/submitted and awaiting review/)).toBeInTheDocument();
  });
});
