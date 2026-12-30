/**
 * Deity Editor pages (#3780): the list's tiles and filters, the edit page's sections and
 * highlight dots, the dashboard's header and tabs.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import * as api from '../api';
import { BeingDashboardPage } from '../pages/BeingDashboardPage';
import { BeingEditPage } from '../pages/BeingEditPage';
import { PantheonListPage } from '../pages/PantheonListPage';
import type { StaffBeingList, StaffBeingPage } from '../types';

vi.mock('../api');

const tile: StaffBeingList = {
  id: 1,
  name: 'Fleshreaper',
  tradition_name: 'Liturgy',
  nickname: 'the Crimson',
  domain_chips: ['Carnage', 'Bloodshed'],
  resonance_pool: 48200,
  lifetime_worship: 312900,
  visibility: 'public',
  organization_name: '',
  is_active: true,
};

const page: StaffBeingPage = {
  id: 1,
  name: 'Fleshreaper',
  description: 'Goddess of carnage.',
  domains: 'Carnage, bloodshed',
  tradition: 3,
  is_active: true,
  quote: '',
  nicknames: ['the Crimson'],
  resonances: [{ resonance: 5, tier: 'favored' }],
  facets: [],
  feast_days: [],
  tarot_cards: [],
  relationships: [],
  visibility: 'public',
  organization: null,
  gm_notes: '',
  resonance_pool: 48200,
  codex_entry: 9,
};

const options = {
  traditions: [{ id: 3, name: 'Liturgy' }],
  resonances: [{ id: 5, name: 'Savagery' }],
  facets: [],
  tarot_cards: [],
  organizations: [{ id: 7, name: 'The Silken Thread' }],
  beings: [{ id: 1, name: 'Fleshreaper' }],
};

describe('PantheonListPage', () => {
  beforeEach(() => vi.resetAllMocks());

  it('shows a tile per god with the pool beside the name and filters by tier', async () => {
    vi.mocked(api.fetchBeings).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [tile],
    });
    renderWithProviders(<PantheonListPage />);

    const tileEl = await screen.findByTestId('god-tile');
    expect(within(tileEl).getByText('Fleshreaper')).toBeInTheDocument();
    expect(within(tileEl).getByText('48,200')).toBeInTheDocument();
    expect(within(tileEl).getByText('also called the Crimson')).toBeInTheDocument();
    expect(within(tileEl).getByText('Carnage')).toBeInTheDocument();
    expect(screen.getByTestId('add-god')).toHaveAttribute('href', '/staff/pantheon/new');

    await userEvent.click(screen.getByRole('button', { name: 'Obscure' }));
    await waitFor(() =>
      expect(api.fetchBeings).toHaveBeenLastCalledWith({ search: undefined, visibility: 'obscure' })
    );
  });
});

describe('BeingEditPage', () => {
  beforeEach(() => vi.resetAllMocks());

  it('renders every section, dots the unfilled ones, and saves the page', async () => {
    vi.mocked(api.fetchBeingPage).mockResolvedValue(page);
    vi.mocked(api.fetchEditorOptions).mockResolvedValue(options);
    vi.mocked(api.saveBeingPage).mockResolvedValue(page);
    renderWithProviders(
      <Routes>
        <Route path="/staff/pantheon/:id/edit" element={<BeingEditPage />} />
      </Routes>,
      { initialEntries: ['/staff/pantheon/1/edit'] }
    );

    expect(await screen.findByDisplayValue('Fleshreaper')).toBeInTheDocument();
    for (const section of [
      'identity',
      'nicknames',
      'portfolio',
      'feast',
      'tarot',
      'relationships',
      'visibility',
      'notes',
    ]) {
      expect(screen.getByTestId(`section-${section}`)).toBeInTheDocument();
    }
    // Filled: nicknames and portfolio (domains + a resonance). Unfilled: the quote, feast
    // days, tarot, relationships, notes.
    expect(screen.queryByTestId('dot-nicknames')).not.toBeInTheDocument();
    expect(screen.queryByTestId('dot-portfolio')).not.toBeInTheDocument();
    expect(screen.getByTestId('dot-identity')).toBeInTheDocument();
    expect(screen.getByTestId('dot-feast')).toBeInTheDocument();
    expect(screen.getByTestId('dot-notes')).toBeInTheDocument();
    expect(screen.getByTestId('visibility-public')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('button', { name: '+ Add resonance' })).toHaveAttribute('title');
    // A collapsed section opens on its header and shows its own "+ Add".
    await userEvent.click(screen.getByRole('button', { name: /Theonyms/ }));
    expect(await screen.findByRole('button', { name: '+ Add theonym' })).toHaveAttribute('title');

    await userEvent.click(screen.getByTestId('save-top'));
    await waitFor(() => expect(api.saveBeingPage).toHaveBeenCalledTimes(1));
    const [savedId, saved] = vi.mocked(api.saveBeingPage).mock.calls[0];
    expect(savedId).toBe(1);
    expect(saved.name).toBe('Fleshreaper');
    expect(saved.nicknames).toEqual(['the Crimson']);
    expect(saved.resonances).toEqual([{ resonance: 5, tier: 'favored' }]);
    expect(saved.visibility).toBe('public');
    expect(saved.organization).toBeNull();
  });

  it('offers each card both ways up and saves the orientation and this side of a story', async () => {
    vi.mocked(api.fetchBeingPage).mockResolvedValue({
      ...page,
      tarot_cards: [{ card: 14, is_reversed: true }],
      relationships: [{ other_being: 2, valence: 'feud', story: 'She stole it.' }],
    });
    vi.mocked(api.fetchEditorOptions).mockResolvedValue({
      ...options,
      tarot_cards: [
        { id: 14, name: 'The Tower' },
        { id: 15, name: 'Death' },
      ],
      beings: [...options.beings, { id: 2, name: 'Calyx' }],
    });
    vi.mocked(api.saveBeingPage).mockResolvedValue(page);
    renderWithProviders(
      <Routes>
        <Route path="/staff/pantheon/:id/edit" element={<BeingEditPage />} />
      </Routes>,
      { initialEntries: ['/staff/pantheon/1/edit'] }
    );
    expect(await screen.findByDisplayValue('Fleshreaper')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Tarot Cards/ }));
    const tarot = screen.getByTestId('section-tarot');
    expect(tarot).toHaveTextContent('The Tower, reversed');
    await userEvent.click(within(tarot).getByRole('button', { name: '+ Add card' }));
    await userEvent.click(within(tarot).getByRole('combobox'));
    // A picked card is offered neither way; the other both ways.
    expect(screen.queryByText('The Tower')).not.toBeInTheDocument();
    expect(screen.getByText('Death')).toBeInTheDocument();
    await userEvent.click(screen.getByText('Death, reversed'));
    expect(tarot).toHaveTextContent('Death, reversed');

    await userEvent.click(screen.getByRole('button', { name: /Relationships/ }));
    expect(screen.getByDisplayValue('She stole it.')).toBeInTheDocument();

    await userEvent.click(screen.getByTestId('save-top'));
    await waitFor(() => expect(api.saveBeingPage).toHaveBeenCalledTimes(1));
    const [, saved] = vi.mocked(api.saveBeingPage).mock.calls[0];
    expect(saved.tarot_cards).toEqual([
      { card: 14, is_reversed: true },
      { card: 15, is_reversed: true },
    ]);
    expect(saved.relationships).toEqual([
      { other_being: 2, valence: 'feud', story: 'She stole it.' },
    ]);
  });
});

describe('BeingEditPage unsaved draft', () => {
  const STORED_KEY = 'arxii:unsaved-draft:pantheon-being:1';

  function renderEditor() {
    return renderWithProviders(
      <Routes>
        <Route path="/staff/pantheon/:id/edit" element={<BeingEditPage />} />
      </Routes>,
      { initialEntries: ['/staff/pantheon/1/edit'] }
    );
  }

  beforeEach(() => {
    vi.resetAllMocks();
    window.localStorage.clear();
    vi.mocked(api.fetchBeingPage).mockResolvedValue(page);
    vi.mocked(api.fetchEditorOptions).mockResolvedValue(options);
    vi.mocked(api.saveBeingPage).mockResolvedValue(page);
  });

  it('keeps typing that was never saved and puts it back when the page is reopened', async () => {
    const first = renderEditor();
    await userEvent.type(await screen.findByDisplayValue('Fleshreaper'), ' of Blood');
    expect(screen.getByTestId('draft-state')).toHaveTextContent('Unsaved. Kept in this browser.');
    first.unmount();

    renderEditor();
    expect(await screen.findByDisplayValue('Fleshreaper of Blood')).toBeInTheDocument();
    expect(screen.getByTestId('draft-state')).toHaveTextContent('Unsaved. Kept in this browser.');
    // Restoring fills the form only: nothing was published.
    expect(api.saveBeingPage).not.toHaveBeenCalled();
  });

  it('forgets the kept copy once the page is saved', async () => {
    renderEditor();
    await userEvent.type(await screen.findByDisplayValue('Fleshreaper'), ' of Blood');
    await waitFor(() => expect(window.localStorage.getItem(STORED_KEY)).not.toBeNull());

    await userEvent.click(screen.getByTestId('save-top'));
    await waitFor(() => expect(api.saveBeingPage).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(window.localStorage.getItem(STORED_KEY)).toBeNull());
  });

  it('leaves a kept copy alone when the page was saved since it was started', async () => {
    const stale = {
      base: JSON.stringify({ name: 'Fleshreaper, as it once was' }),
      draft: { name: 'Old unsaved name' },
    };
    window.localStorage.setItem(STORED_KEY, JSON.stringify(stale));

    renderEditor();
    expect(await screen.findByDisplayValue('Fleshreaper')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Old unsaved name')).not.toBeInTheDocument();
    expect(screen.getByTestId('draft-state')).toHaveTextContent('Live the moment you save.');
    expect(window.localStorage.getItem(STORED_KEY)).toBe(JSON.stringify(stale));
  });

  it('warns before the tab closes with unsaved changes, and only then', async () => {
    renderEditor();
    const name = await screen.findByDisplayValue('Fleshreaper');

    const clean = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);

    await userEvent.type(name, '!');
    const dirty = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });
});

describe('BeingDashboardPage', () => {
  beforeEach(() => vi.resetAllMocks());

  it('shows the pool and Send Vision in the header and the prayers tab badges', async () => {
    vi.mocked(api.fetchBeingPage).mockResolvedValue(page);
    vi.mocked(api.fetchOverview).mockResolvedValue({
      resonance_pool: 48200,
      lifetime_worship: 312900,
      most_devoted_name: 'Lily',
      most_devoted_favor: 940,
      site_count: 2,
      recent_activity: [
        { when: new Date().toISOString(), text: 'Lily prayed', note: 'act of devotion' },
      ],
      pledge_type_count: 2,
      answer_count: 5,
      held_answer_count: 1,
      service_builder_url: '/admin/_being_service/1/',
      answer_builder_url: '/admin/_being_answers/1/',
    });
    vi.mocked(api.fetchBeingPrayers).mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      results: [
        {
          id: 1,
          character_sheet: 3,
          character_name: 'Marcus',
          text: 'Not like this.',
          devotion_granted: 0,
          ap_spent: 0,
          dire_straits: 'soulfray',
          answered: true,
          place: '',
          prayed_at: new Date().toISOString(),
        },
        {
          id: 2,
          character_sheet: 4,
          character_name: 'Lily',
          text: 'First blood is yours.',
          devotion_granted: 1,
          ap_spent: 5,
          dire_straits: '',
          answered: false,
          place: 'The Long Watch',
          prayed_at: new Date().toISOString(),
        },
      ],
    });
    renderWithProviders(
      <Routes>
        <Route path="/staff/pantheon/:id" element={<BeingDashboardPage />} />
      </Routes>,
      { initialEntries: ['/staff/pantheon/1'] }
    );
    expect(await screen.findByTestId('header-pool')).toHaveTextContent('48,200');
    expect(screen.getByTestId('send-vision-button')).toBeInTheDocument();
    expect(await screen.findByTestId('activity-row')).toHaveTextContent('Lily prayed');
    expect(api.fetchBeingPage).toHaveBeenCalledWith(1);

    await userEvent.click(screen.getByRole('tab', { name: 'Prayers' }));
    expect(await screen.findByTestId('prayer-dire')).toHaveTextContent(
      'Dire · soulfray · answered'
    );
    expect(screen.getByTestId('prayer-devotion')).toHaveTextContent('Act of devotion');
    expect(screen.getAllByTestId('prayer-card')).toHaveLength(2);
  });

  it('counts pledges and answers, links both builders and lists held answers', async () => {
    vi.mocked(api.fetchBeingPage).mockResolvedValue(page);
    vi.mocked(api.fetchOverview).mockResolvedValue({
      resonance_pool: 5,
      lifetime_worship: 10,
      most_devoted_name: null,
      most_devoted_favor: null,
      site_count: 1,
      recent_activity: [],
      pledge_type_count: 1,
      answer_count: 4,
      held_answer_count: 1,
      service_builder_url: '/admin/_being_service/1/',
      answer_builder_url: '/admin/_being_answers/1/',
    });
    vi.mocked(api.fetchBeingVisions).mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    vi.mocked(api.fetchHeldAnswers).mockResolvedValue([
      {
        id: 9,
        character_name: 'Hobb',
        pledge_name: '[staff-authored pledge name]',
        outcome_name: 'Success',
        answer: 3,
        created_at: new Date().toISOString(),
      },
    ]);
    renderWithProviders(
      <Routes>
        <Route path="/staff/pantheon/:id" element={<BeingDashboardPage />} />
      </Routes>,
      { initialEntries: ['/staff/pantheon/1'] }
    );
    const card = await screen.findByTestId('service-and-answers');
    expect(card).toHaveTextContent(
      '1 pledge type · 4 answers written · 1 held until the pool can pay'
    );
    expect(screen.getByRole('link', { name: 'Answer builder' })).toHaveAttribute(
      'href',
      '/admin/_being_answers/1/'
    );

    await userEvent.click(screen.getByRole('tab', { name: 'Visions' }));
    expect(await screen.findByTestId('held-answer')).toHaveTextContent(
      'Hobb · [staff-authored pledge name] · Success'
    );
  });
});
