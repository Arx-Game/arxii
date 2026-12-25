/**
 * The cards follow the answers that open them: an answer about the family, a part of the
 * life left unremembered, a changed Tradition, the reason an enemy has, the life before
 * undeath, a restarted life, and a save the server refused.
 *
 * Real components, hooks and query client; only the server is a stand-in. It keeps the two
 * rules of the real one: an offer is listed while its opener holds (`visible_offers`), and a
 * save that names an offer the draft no longer has is refused (`_resolve_offer`).
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { distinctionKeys } from '@/hooks/useDistinctions';
import { queryClient } from '@/queryClient';
import type { DraftDistinctionEntry, SyncDistinctionEntry } from '@/types/distinctions';
import { FinalTouchesStage } from '../components/FinalTouchesStage';
import { HeritageStage } from '../components/HeritageStage';
import { LineagePageTurn } from '../components/lineage/LineagePageTurn';
import { LifeGrids } from '../components/lineage/LifeGrids';
import { UpbringingPrompts } from '../components/lineage/UpbringingPrompts';
import { TraditionPicker } from '../components/TraditionPicker';
import { useDraft, useUpdateDraft } from '../queries';
import type {
  BeatPoolEntry,
  CharacterDraft,
  DraftData,
  OriginTemplate,
  OriginTemplateSlotChoice,
  Tradition,
  VisibleOffer,
} from '../types';
import {
  createMockDraft,
  mockBeginnings,
  mockSpeciesElf,
  mockSpeciesHuman,
  mockStartingArea,
  mockTradition,
} from './fixtures';
import { renderWithCharacterCreationProviders } from './testUtils';

interface Card {
  id: number;
  name: string;
  chapter: VisibleOffer['chapter'];
  openerKey: string;
  open: (draft: CharacterDraft) => boolean;
}

const answered = (choice: number) => (draft: CharacterDraft) =>
  draft.draft_data.origin_choices?.['500'] === choice;
const remembered = (beat: number) => (draft: CharacterDraft) =>
  !draft.draft_data.beats?.[String(beat)]?.unknown;

const CARDS: Card[] = [
  { id: 11, name: 'Leal Agent', chapter: 'lineage', openerKey: '', open: answered(601) },
  { id: 13, name: 'Always Broke', chapter: 'lineage', openerKey: '', open: answered(602) },
  { id: 21, name: 'Patient', chapter: 'backgrounds', openerKey: 'beat:1', open: remembered(1) },
  { id: 22, name: 'Bookish', chapter: 'backgrounds', openerKey: 'beat:2', open: remembered(2) },
  {
    id: 31,
    name: 'Tradition Training',
    chapter: 'tradition_step',
    openerKey: '',
    open: (draft) => draft.selected_tradition?.id === 1,
  },
  {
    id: 41,
    name: 'Light Sleeper',
    chapter: 'enemy',
    openerKey: 'reason:1',
    open: (draft) => draft.draft_data.enemy?.reason_id === 1,
  },
  {
    id: 42,
    name: 'Old Debts',
    chapter: 'enemy',
    openerKey: 'reason:1',
    // A Final Touches line opened by a card held in the life.
    open: (draft) => (draft.draft_data.distinctions ?? []).some((e) => e.distinction_id === 21),
  },
  {
    id: 51,
    name: 'Night Eyes',
    chapter: 'backgrounds',
    openerKey: 'beat:1',
    open: (draft) => draft.selected_base_species?.id === mockSpeciesHuman.id,
  },
];

function offerOf(card: Card): VisibleOffer {
  return {
    offer_id: card.id,
    distinction_id: card.id,
    name: card.name,
    distinction_name: card.name,
    distinction_description: '',
    player_line: '',
    chapter: card.chapter,
    arrives_as: 'choice',
    opener_label: '',
    cost_per_rank: 1,
    max_rank: 1,
    is_locked: false,
    lock_reason: '',
    opener_key: card.openerKey,
    first_look: false,
    held: false,
    effect_line: '',
    group: '',
    asks_figure_name: false,
    effects: [],
  };
}

function held(id: number): DraftDistinctionEntry {
  const name = CARDS.find((card) => card.id === id)!.name;
  return {
    distinction_id: id,
    distinction_name: name,
    distinction_slug: name,
    category_slug: '',
    rank: 1,
    max_rank: 1,
    cost: 1,
    notes: '',
    offer_ids: [id],
    sources: [''],
    arrivals: ['choice'],
  };
}

const TRADITIONS: Tradition[] = [
  { ...mockTradition, id: 1, name: 'The Whispering Path', schooling: [] },
  { ...mockTradition, id: 2, name: 'Unbound', state: 'self_taught', schooling: [] },
];

const BEATS: BeatPoolEntry[] = [1, 2].map((id) => ({
  beat_id: id,
  name: id === 1 ? 'Early Upbringing' : 'Influences',
  prompt: '',
  life_stage: 'childhood',
  selection: 'any',
  taken: false,
  unknown: false,
  line: '',
  answer_offer_ids: id === 1 ? [21, 51] : [22],
  allowance: null,
  allowance_is_points: false,
}));

let draft: CharacterDraft;
let refused: string[];

const VAMPIRE = { ...mockSpeciesElf, id: 90, name: 'Vampire', is_layered: true };
const SPECIES = [mockSpeciesHuman, mockSpeciesElf, VAMPIRE];
const PEERAGE = {
  ...mockBeginnings,
  allowed_species_ids: [VAMPIRE.id],
  allowed_base_species_ids: [mockSpeciesHuman.id, mockSpeciesElf.id],
};

/** The held cards as `_entries` sends them: the stored pick plus what is never stored. */
const shownEntries = () =>
  (draft.draft_data.distinctions ?? []).map((entry) => ({
    ...entry,
    offer_ids: entry.offer_ids ?? [],
    sources: entry.sources ?? [],
    arrivals: entry.arrivals ?? [],
    max_rank: entry.distinction_id === 22 ? 3 : 1,
  }));

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
const cardOf = (id: number) => CARDS.find((card) => card.id === id)!;
const heldIds = () => (draft.draft_data.distinctions ?? []).map((entry) => entry.distinction_id);

/** What every write ends with: a card whose opener is gone leaves the draft. */
function reconcile(data: DraftData) {
  draft = { ...draft, draft_data: data };
  const kept = (data.distinctions ?? []).filter((e) => cardOf(e.distinction_id).open(draft));
  draft = { ...draft, draft_data: { ...data, distinctions: kept } };
}

async function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const url = new URL(String(input), 'http://arx.test');
  const path = url.pathname;
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  // The answer is worked out when the request arrives, before any later one.
  if (path.endsWith('/offers/')) {
    const chapter = url.searchParams.get('chapter');
    const open = CARDS.filter((card) => card.chapter === chapter && card.open(draft));
    return json({ offers: open.map(offerOf), terms: [], glimpse_cards: [] });
  }
  if (path.endsWith('/beats/')) {
    return json(BEATS.map((beat) => ({ ...beat, unknown: !remembered(beat.beat_id)(draft) })));
  }
  if (path.endsWith('/distinctions/sync/')) {
    const wanted = body.distinctions as SyncDistinctionEntry[];
    const gone = wanted.find((entry) => !cardOf(entry.id).open(draft));
    if (gone) {
      const detail = `${cardOf(gone.id).name} is not offered to you here.`;
      refused.push(detail);
      return json({ detail }, 400);
    }
    reconcile({ ...draft.draft_data, distinctions: wanted.map((entry) => held(entry.id)) });
    return json({ distinctions: draft.draft_data.distinctions });
  }
  if (path.endsWith('/distinctions/')) return json(shownEntries());
  if (path.endsWith('/select-tradition/')) {
    const picked = TRADITIONS.find((tradition) => tradition.id === body.tradition_id) ?? null;
    draft = { ...draft, selected_tradition: picked };
    reconcile(draft.draft_data);
    return json(draft);
  }
  if (path === '/api/character-creation/drafts/1/' && init?.method === 'PATCH') {
    const { draft_data: sent = {}, ...rest } = body;
    draft = { ...draft, ...rest };
    if ('selected_base_species_id' in rest) {
      const base = SPECIES.find((species) => species.id === rest.selected_base_species_id);
      draft = { ...draft, selected_base_species: base ?? null };
    }
    reconcile({ ...draft.draft_data, ...sent, distinctions: draft.draft_data.distinctions });
    return json(draft);
  }
  if (path.endsWith('/clear-life/')) {
    const kept = (draft.draft_data.distinctions ?? []).filter(
      (entry) => cardOf(entry.distinction_id).chapter !== 'backgrounds'
    );
    reconcile({ ...draft.draft_data, beats: {}, distinctions: kept });
    return json(draft);
  }
  if (path === '/api/character-creation/drafts/') return json([draft]);
  if (path === '/api/character-creation/species/') return json(SPECIES);
  if (path === '/api/character-creation/beginnings/') return json([PEERAGE]);
  if (path.endsWith('/traditions/')) return json(TRADITIONS);
  if (path.endsWith('/explanations/') || path.endsWith('/cg-points/')) return json({});
  return json([]);
}

/** A stage as the page draws it: from the draft the query holds. */
function Page({ stage }: { stage: (draft: CharacterDraft) => React.ReactNode }) {
  const { data } = useDraft();
  return <>{data && stage(data)}</>;
}

/** A page turn: a draft save that sends no answer. */
function PageTurn({ draftId }: { draftId: number }) {
  const update = useUpdateDraft();
  return (
    <button type="button" onClick={() => update.mutate({ draftId, data: { current_stage: 3 } })}>
      Turn the page
    </button>
  );
}

const show = (stage: (draft: CharacterDraft) => React.ReactNode) =>
  renderWithCharacterCreationProviders(<Page stage={stage} />, { queryClient });

async function settled() {
  await waitFor(() => {
    expect(queryClient.isMutating()).toBe(0);
    expect(queryClient.isFetching()).toBe(0);
  });
}

const card = (name: string) => screen.findByRole('button', { name });

beforeEach(() => {
  queryClient.clear();
  refused = [];
  vi.stubGlobal('fetch', vi.fn(server));
});

afterEach(async () => {
  await settled();
  vi.unstubAllGlobals();
});

function choice(id: number, name: string, offerId: number): OriginTemplateSlotChoice {
  return {
    id,
    name,
    description: '',
    cg_point_cost: 0,
    cost_per_influence: 0,
    sort_order: id,
    offers: [
      {
        offer_id: offerId,
        distinction_id: offerId,
        name: cardOf(offerId).name,
        player_line: '',
        arrives_as: 'choice',
        cost_per_rank: 1,
        max_rank: 1,
      },
    ],
  };
}

const TEMPLATE: OriginTemplate = {
  id: 900,
  name: 'Work Crews',
  frame_narrative: '',
  is_active: true,
  sort_order: 1,
  cg_point_cost: 0,
  allows_claim_family: false,
  allows_name_family: false,
  allows_no_family: true,
  parentage: 'known',
  parentage_note: '',
  claimable_kind_ids: [],
  family_templates: [],
  max_claim_tier: '',
  slots: [
    {
      id: 500,
      name: 'road_out',
      prompt: 'How it ended',
      example: '',
      sort_order: 1,
      is_required: true,
      applies_to: 'any',
      allows_text: false,
      kind: 'pick',
      connection_kind: '',
      life_stage: '',
      anchor_source: '',
      same_anchor_as: null,
      follow_up_to: null,
      shown_for_choice_ids: [],
      groups: [],
      choices: [choice(601, 'Bought out', 11), choice(602, 'Ran', 13)],
    },
  ],
};

describe('the cards follow the answers', () => {
  it('another answer about the family shows its own cards, and one can be picked', async () => {
    // Regression for a list of cards kept from before the answer: the new answer's cards
    // never came, and the old answer's card was sent along and refused.
    const user = userEvent.setup();
    draft = createMockDraft({ draft_data: { origin_choices: { '500': 601 } } });
    show((shown) => (
      <UpbringingPrompts
        draft={shown}
        template={TEMPLATE}
        path="none"
        influence={0}
        copy={undefined}
        scope="any"
      />
    ));
    await user.click(await card('Leal Agent'));
    await settled();
    expect(heldIds()).toEqual([11]);

    await user.click(screen.getByRole('button', { name: /^Ran/ }));
    await user.click(await card('Always Broke'));
    await settled();

    expect(refused).toEqual([]);
    expect(heldIds()).toEqual([13]);
  });

  it('a card can still be picked after a part of the life is left unremembered', async () => {
    // Regression for a card the server had let go, sent along with the next pick and refused.
    const user = userEvent.setup();
    draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      draft_data: { life_loaded_for: mockBeginnings.id, distinctions: [held(21)] },
    });
    show((shown) => <LifeGrids draft={shown} copy={undefined} />);
    expect(await card('Patient')).toHaveAttribute('aria-pressed', 'true');
    await settled();

    const early = screen.getByRole('article', { name: 'Early Upbringing' });
    await user.click(within(early).getByRole('button', { name: /^Amnesiac/ }));
    await settled();
    expect(heldIds()).toEqual([]);

    await user.click(await card('Bookish'));
    await settled();

    expect(refused).toEqual([]);
    expect(heldIds()).toEqual([22]);
  });

  it('a card can still be picked after another Tradition is chosen', async () => {
    // Regression for the first Tradition's training, sent along with the next pick and refused.
    const user = userEvent.setup();
    draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      selected_tradition: TRADITIONS[0],
      draft_data: { life_loaded_for: mockBeginnings.id, distinctions: [held(31)] },
    });
    show((shown) => (
      <>
        <TraditionPicker draft={shown} beginningId={mockBeginnings.id} />
        <LifeGrids draft={shown} copy={undefined} />
      </>
    ));
    await card('Bookish');
    await settled();

    await user.click((await screen.findAllByRole('button', { name: 'Select Unbound' }))[0]);
    await settled();
    expect(heldIds()).toEqual([]);

    await user.click(await card('Bookish'));
    await settled();

    expect(refused).toEqual([]);
    expect(heldIds()).toEqual([22]);
  });

  it('a page turn keeps what the held cards list carries and the draft does not', async () => {
    // Regression for the draft's stored picks written over the held cards: Review lost a
    // card's rank, and a pick stored before the offers system stopped the Lineage page.
    const user = userEvent.setup();
    // A pick as it was stored before the offers system: no lists and no `max_rank`.
    const stored = {
      distinction_id: 22,
      distinction_name: 'Bookish',
      distinction_slug: 'bookish',
      category_slug: '',
      rank: 2,
      cost: 2,
      notes: '',
    };
    draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      draft_data: {
        life_loaded_for: mockBeginnings.id,
        distinctions: [stored as DraftDistinctionEntry],
      },
    });
    show((shown) => (
      <>
        <PageTurn draftId={shown.id} />
        <LifeGrids draft={shown} copy={undefined} />
      </>
    ));
    await card('Patient');
    await settled();

    await user.click(screen.getByRole('button', { name: 'Turn the page' }));
    await settled();

    expect(queryClient.getQueryData(distinctionKeys.draftDistinctions(draft.id))).toEqual([
      expect.objectContaining({ rank: 2, max_rank: 3, offer_ids: [] }),
    ]);
  });

  it('the reason an enemy has shows its cards once it is saved', async () => {
    // Regression for a list asked for before the reason was saved, and kept empty after it.
    const user = userEvent.setup();
    draft = createMockDraft({
      final_touches_prompts: ['enemy'],
      final_touches_cards: [
        { distinction_id: 5, name: 'Hunted', prompt: 'enemy', detail: '', choices: [] },
      ],
      enemy_reasons: [{ id: 1, name: 'A debt', player_line: '', fits: 'either' }],
      draft_data: {
        enemy: {
          kind: 'person',
          organization_id: null,
          name: 'Rouault',
          power_tier: '',
          degree: 'annoyed',
          why: '',
          public_line: '',
          reason_id: null,
        },
      },
    } as Partial<CharacterDraft>);
    let leave: (() => Promise<boolean>) | null = null;
    show((shown) => (
      <FinalTouchesStage
        draft={shown}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    ));
    await user.click(await card('A debt'));
    await settled();
    expect(screen.queryByRole('button', { name: 'Light Sleeper' })).not.toBeInTheDocument();

    await leave!();

    expect(await card('Light Sleeper')).toBeInTheDocument();
  });

  it('another life before undeath lets its card go, and a card can still be picked', async () => {
    // Regression for a species pick the page did not count as moving cards.
    const user = userEvent.setup();
    draft = createMockDraft({
      selected_area: mockStartingArea,
      selected_beginnings: PEERAGE,
      selected_species: VAMPIRE,
      selected_base_species: mockSpeciesHuman,
      draft_data: { life_loaded_for: PEERAGE.id, distinctions: [held(51)] },
    });
    show((shown) => (
      <>
        <HeritageStage draft={shown} onStageSelect={vi.fn()} />
        <LifeGrids draft={shown} copy={undefined} />
      </>
    ));
    expect(await card('Night Eyes')).toHaveAttribute('aria-pressed', 'true');
    await settled();

    await user.click((await screen.findAllByRole('button', { name: 'Select Elf' }))[0]);
    await settled();
    await user.click(await card('Bookish'));
    await settled();

    expect(refused).toEqual([]);
    expect(heldIds()).toEqual([22]);
    expect(screen.queryByRole('button', { name: 'Night Eyes' })).not.toBeInTheDocument();
  });

  it('a restarted life takes back the lines its cards had opened', async () => {
    // Regression for a restart that read only the life's cards again.
    const user = userEvent.setup();
    draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      final_touches_prompts: ['enemy'],
      final_touches_cards: [
        { distinction_id: 5, name: 'Hunted', prompt: 'enemy', detail: '', choices: [] },
      ],
      enemy_reasons: [{ id: 1, name: 'A debt', player_line: '', fits: 'either' }],
      draft_data: {
        distinctions: [held(21)],
        enemy: {
          kind: 'person',
          organization_id: null,
          name: 'Rouault',
          power_tier: '',
          degree: 'annoyed',
          why: '',
          public_line: '',
          reason_id: 1,
        },
      },
    } as Partial<CharacterDraft>);
    show((shown) => (
      <>
        <LineagePageTurn draft={shown} copy={undefined} />
        <FinalTouchesStage draft={shown} onRegisterBeforeLeave={() => {}} />
      </>
    ));
    await card('Old Debts');
    await settled();

    await user.click(screen.getByRole('button', { name: 'Restart: Clear All Choices' }));
    await user.click(await screen.findByRole('button', { name: 'Clear all choices' }));
    await settled();

    expect(screen.queryByRole('button', { name: 'Old Debts' })).not.toBeInTheDocument();
  });

  it('a pick refused for a card another tab let go goes through the next time', async () => {
    // Regression for the refused list being kept and sent again with every later pick.
    const user = userEvent.setup();
    draft = createMockDraft({
      selected_beginnings: mockBeginnings,
      draft_data: { life_loaded_for: mockBeginnings.id, distinctions: [held(21)] },
    });
    show((shown) => <LifeGrids draft={shown} copy={undefined} />);
    await card('Bookish');
    await settled();

    // Another tab leaves the early part unremembered: this page has not heard.
    reconcile({ ...draft.draft_data, beats: { '1': { unknown: true } } });
    await user.click(await card('Bookish'));
    await settled();
    expect(refused).toEqual(['Patient is not offered to you here.']);

    await user.click(await card('Bookish'));
    await settled();

    expect(refused).toHaveLength(1);
    expect(heldIds()).toEqual([22]);
  });
});
