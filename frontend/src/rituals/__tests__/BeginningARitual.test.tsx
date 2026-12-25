/**
 * Regression for #5765: what beginning a ritual on the web sends.
 *
 * Only the network is faked, so each test reads the request the server would get.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';

import { BattleStateBanner } from '@/covenants/components/BattleStateBanner';
import { RitesPanel } from '@/covenants/components/RitesPanel';
import { apiFetch } from '@/evennia_replacements/api';
import type { RitualSessionDetail } from '../api';
import { RitualCard } from '../components/RitualCard';
import { RitualSessionResponseDialog } from '../components/RitualSessionResponseDialog';
import type { RitualField, RitualWithSchema } from '../types';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

vi.mock('@/events/queries', () => ({ searchPersonas: vi.fn(() => Promise.resolve([])) }));

const room = { characters: [{ name: 'Corvin', persona_id: 7, thumbnail_url: null }] };
vi.mock('react-redux', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-redux')>()),
  useSelector: (selector: (state: unknown) => unknown) =>
    selector({
      auth: { account: { id: 1 } },
      game: { active: 'Ysmay', sessions: { Ysmay: { room } } },
    }),
}));

const SHEET = 42;
const SESSIONS_URL = '/api/magic/rituals/sessions/';

function ritual(fields: Partial<Record<keyof RitualWithSchema, unknown>>): RitualWithSchema {
  return {
    id: 10,
    name: 'A rite',
    description: '',
    narrative_prose: '',
    execution_kind: 'SERVICE',
    participation_rule: 'FORMATION',
    client_hosted: false,
    begun_on_covenant_page: false,
    input_schema: null,
    ...fields,
  } as unknown as RitualWithSchema;
}

const roles = {
  durance: [
    { id: 31, name: 'Shield' },
    { id: 32, name: 'Blade' },
  ],
  battle: [{ id: 41, name: 'Banner' }],
};

/** What each address answers; anything not listed answers with an empty object. */
let answers: Record<string, unknown>;

function show(page: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{page}</MemoryRouter>
    </QueryClientProvider>
  );
}

/** The body of the invitation that was sent. */
async function sentInvitation(): Promise<Record<string, unknown>> {
  const sent = () =>
    vi.mocked(apiFetch).mock.calls.find(([url, init]) => url === SESSIONS_URL && init?.body);
  await waitFor(() => expect(sent()).toBeDefined());
  return JSON.parse(sent()?.[1]?.body as string) as Record<string, unknown>;
}

async function invite() {
  await userEvent.type(screen.getByTestId('invitee-search-input'), 'corv');
  await userEvent.click(screen.getByRole('button', { name: 'Corvin' }));
}

async function pick(label: string, option: string) {
  const box = screen.getByRole('combobox', { name: label });
  await waitFor(() => expect(box).toBeEnabled());
  await userEvent.click(box);
  await userEvent.click(await screen.findByRole('option', { name: option }));
}

const send = () => screen.getByTestId('draft-submit-button');

beforeEach(() => {
  vi.clearAllMocks();
  answers = {};
  vi.mocked(apiFetch).mockImplementation((url: string) =>
    Promise.resolve({ ok: true, json: async () => answers[url] ?? {} } as Response)
  );
});

describe('which dialog a ritual opens', () => {
  it.each(['FORMATION', 'INDUCTION', 'BILATERAL', 'A_RULE_ADDED_LATER'])(
    'asks whom to invite when the rule is %s',
    async (rule) => {
      show(<RitualCard ritual={ritual({ participation_rule: rule })} characterSheetId={SHEET} />);
      await userEvent.click(screen.getByRole('button', { name: 'Begin Session' }));
      expect(screen.getByTestId('invitee-search-input')).toBeInTheDocument();
      expect(screen.queryByTestId('ritual-perform-button')).not.toBeInTheDocument();
    }
  );

  it('performs a ritual for one person', async () => {
    show(
      <RitualCard
        ritual={ritual({ participation_rule: 'SINGLE_ACTOR' })}
        characterSheetId={SHEET}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Perform' }));
    expect(screen.getByTestId('ritual-perform-button')).toBeInTheDocument();
    expect(screen.queryByTestId('invitee-search-input')).not.toBeInTheDocument();
  });

  it('points to the covenants for a rite with a button on their page', () => {
    show(<RitualCard ritual={ritual({ begun_on_covenant_page: true })} characterSheetId={SHEET} />);
    expect(screen.getByRole('link', { name: 'Covenants' })).toHaveAttribute('href', '/covenants');
    expect(screen.queryByRole('button', { name: /begin|perform/i })).not.toBeInTheDocument();
  });
});

describe('the part of the player who begins', () => {
  it('sends the Soul Tether role and the number of the resonance itself', async () => {
    const held = [
      { id: 900, resonance: 3, resonance_name: 'Ruin' },
      { id: 901, resonance: 4, resonance_name: 'Dusk' },
    ];
    answers['/api/magic/character-resonances/'] = held;
    answers[`/api/magic/character-resonances/?character_sheet=${SHEET}`] = held;
    show(
      <RitualCard
        ritual={ritual({
          participation_rule: 'BILATERAL',
          input_schema: {
            fields: [
              {
                name: 'resonance_id',
                label: 'Resonance',
                type: 'resonance_picker',
                required: true,
              },
            ],
            participant_fields: [
              {
                name: 'soul_tether_role',
                label: 'Your Role',
                type: 'soul_tether_role_picker',
                required: true,
              },
            ],
          },
        })}
        characterSheetId={SHEET}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Begin Session' }));
    await invite();
    await pick('Resonance', 'Dusk');
    expect(send()).toBeDisabled();
    await pick('Your Role', 'Sinner');
    await userEvent.click(send());

    expect(await sentInvitation()).toMatchObject({
      ritual_id: 10,
      invitee_persona_ids: [7],
      session_kwargs: { resonance_id: 4 },
      initiator_participant_kwargs: { soul_tether_role: 'SINNER' },
    });
  });

  it('says so when a list to pick from is empty', async () => {
    show(
      <RitualCard
        ritual={ritual({
          participation_rule: 'SINGLE_ACTOR',
          input_schema: {
            fields: [{ name: 'item', label: 'Item', type: 'select', required: true, choices: [] }],
          },
        })}
        characterSheetId={SHEET}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Perform' }));
    expect(screen.getByText('You have nothing to choose here.')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(screen.getByTestId('ritual-perform-button')).toBeDisabled();
  });

  const formation: { fields: RitualField[]; participant_fields: RitualField[] } = {
    fields: [
      { name: 'name', label: 'Covenant name', type: 'text', required: true },
      {
        name: 'covenant_type',
        label: 'Covenant type',
        type: 'select',
        required: true,
        choices: [
          { value: 'durance', label: 'Of the Durance' },
          { value: 'battle', label: 'Of Battle' },
        ],
      },
      {
        name: 'battle_binding',
        label: 'Battle binding',
        type: 'select',
        required: true,
        show_if: { covenant_type: 'battle' },
        choices: [{ value: 'standing', label: 'Standing' }],
      },
      { name: 'sworn_objective', label: 'Sworn objective', type: 'textarea', required: true },
    ],
    participant_fields: [
      {
        name: 'chosen_covenant_role',
        label: 'Covenant role',
        type: 'covenant_role_picker',
        depends_on: 'covenant_type',
        emits_reference: 'COVENANT_ROLE',
        required: true,
      },
    ],
  };

  it('sends the role a founder picks, and only what the last choices still ask for', async () => {
    answers['/api/covenants/roles/?covenant_type=durance'] = roles.durance;
    answers['/api/covenants/roles/?covenant_type=battle'] = roles.battle;
    show(<RitualCard ritual={ritual({ input_schema: formation })} characterSheetId={SHEET} />);
    await userEvent.click(screen.getByRole('button', { name: 'Begin Session' }));
    await invite();
    await userEvent.type(screen.getByLabelText('Covenant name'), 'The Lantern Oath');
    await userEvent.type(screen.getByLabelText('Sworn objective'), 'Keep the light.');
    expect(screen.queryByText('Battle binding')).not.toBeInTheDocument();
    await pick('Covenant type', 'Of Battle');
    await pick('Battle binding', 'Standing');
    await pick('Covenant role', 'Banner');
    expect(send()).toBeEnabled();

    // Another type takes the binding off the form and unmakes the role of the old one.
    await pick('Covenant type', 'Of the Durance');
    expect(screen.queryByText('Battle binding')).not.toBeInTheDocument();
    expect(send()).toBeDisabled();
    await pick('Covenant role', 'Blade');
    await userEvent.click(send());

    const sent = await sentInvitation();
    expect(sent.session_kwargs).toEqual({
      name: 'The Lantern Oath',
      covenant_type: 'durance',
      sworn_objective: 'Keep the light.',
    });
    expect(sent.initiator_references).toEqual([
      { kind: 'COVENANT_ROLE', ref_covenant_role_id: 32 },
    ]);
  });

  it('is not asked for what only the invited one chooses', async () => {
    show(
      <RitualCard
        ritual={ritual({
          participation_rule: 'INDUCTION',
          input_schema: {
            fields: [],
            participant_fields: [
              { ...formation.participant_fields[0], applies_to: 'candidate_only' },
            ],
          },
        })}
        characterSheetId={SHEET}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Begin Session' }));
    await invite();
    expect(screen.queryByText('Covenant role')).not.toBeInTheDocument();
    expect(send()).toBeEnabled();
  });

  it('sends what the ritual is about as a reference', async () => {
    show(
      <RitualCard
        ritual={ritual({
          participation_rule: 'BILATERAL',
          input_schema: {
            fields: [
              {
                name: 'organization',
                label: 'Organization',
                type: 'select',
                required: true,
                emits_reference: 'ORGANIZATION',
                choices: [{ value: 88, label: 'The Lamplighters' }],
              },
            ],
          },
        })}
        characterSheetId={SHEET}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Begin Session' }));
    await invite();
    await pick('Organization', 'The Lamplighters');
    await userEvent.click(send());

    const sent = await sentInvitation();
    expect(sent.session_references).toEqual([{ kind: 'ORGANIZATION', ref_organization_id: 88 }]);
    expect(sent.session_kwargs).toBeUndefined();
  });
});

describe('a rite begun on the covenant’s page', () => {
  const covenantField: RitualField = {
    name: 'target_covenant',
    label: 'Covenant',
    type: 'covenant_picker',
    required: true,
    emits_reference: 'COVENANT',
  };

  it('names the covenant when the banners are called, and does not ask for it', async () => {
    answers['/api/magic/rituals/?page_size=100'] = {
      results: [
        ritual({
          name: 'Call the Banners',
          input_schema: {
            fields: [
              covenantField,
              { name: 'declaration', label: 'Declaration', type: 'textarea', required: true },
            ],
          },
        }),
      ],
    };
    show(
      <BattleStateBanner
        covenant={
          { id: 55, covenant_type: 'battle', is_dormant: true } as unknown as Parameters<
            typeof BattleStateBanner
          >[0]['covenant']
        }
        characterSheetId={SHEET}
        isActiveMember={true}
      />
    );
    const raise = await screen.findByTestId('battle-raise-button');
    await waitFor(() => expect(raise).toBeEnabled());
    await userEvent.click(raise);
    await invite();
    expect(within(screen.getByRole('dialog')).queryByText('Covenant')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Declaration'), 'To war.');
    await userEvent.click(send());

    expect(await sentInvitation()).toMatchObject({
      session_kwargs: { declaration: 'To war.' },
      session_references: [{ kind: 'COVENANT', ref_covenant_id: 55 }],
    });
  });

  it('names the covenant when a group ability is performed', async () => {
    answers['/api/magic/rituals/?page_size=100'] = {
      results: [
        ritual({ id: 12, name: 'Renew the Oath', input_schema: { fields: [covenantField] } }),
      ],
    };
    answers['/api/covenants/covenants/55/powers/'] = {
      rites: [
        {
          id: 3,
          ritual: 12,
          level_met: true,
          members_present_met: true,
          duration_rounds: null,
          max_severity: null,
        },
      ],
    };
    show(<RitesPanel covenantId={55} isActiveMember={true} characterSheetId={SHEET} />);
    const perform = await screen.findByTestId('rite-perform-button');
    await waitFor(() => expect(perform).toBeEnabled());
    await userEvent.click(perform);
    await invite();
    await userEvent.click(send());

    expect(await sentInvitation()).toMatchObject({
      ritual_id: 12,
      session_references: [{ kind: 'COVENANT', ref_covenant_id: 55 }],
    });
  });
});

describe('the part of the player who is invited', () => {
  it('asks a Sinner for a resonance of the character they play, and a Sineater for none', async () => {
    answers['/api/magic/character-resonances/'] = [
      { id: 900, resonance: 3, resonance_name: 'Of another character' },
    ];
    answers[`/api/magic/character-resonances/?character_sheet=${SHEET}`] = [
      { id: 901, resonance: 4, resonance_name: 'Dusk' },
      { id: 902, resonance: 6, resonance_name: 'Ruin' },
    ];
    show(
      <RitualSessionResponseDialog
        session={
          {
            id: 5,
            initiator_id: 77,
            // What the Sineater picked, and what telnet may have named for the Sinner.
            session_kwargs: { resonance_id: 9, sinner_resonance_id: 6 },
            session_references: [],
          } as unknown as RitualSessionDetail
        }
        participantId={SHEET}
        open={true}
        onOpenChange={() => {}}
        participantFieldsSchema={{
          fields: [
            {
              name: 'soul_tether_role',
              label: 'Your Role',
              type: 'soul_tether_role_picker',
              required: true,
            },
            {
              name: 'sinner_resonance_id',
              label: 'Resonance',
              type: 'resonance_picker',
              required: true,
              applies_to: 'candidate_only',
              show_if: { soul_tether_role: 'SINNER' },
            },
          ],
        }}
      />
    );
    const accept = screen.getByTestId('accept-button');
    await pick('Your Role', 'Sineater');
    expect(screen.queryByText('Resonance')).not.toBeInTheDocument();
    expect(accept).toBeEnabled();
    await pick('Your Role', 'Sinner');
    expect(accept).toBeDisabled();
    await pick('Resonance', 'Dusk');
    expect(screen.getByRole('combobox', { name: 'Resonance' })).toHaveTextContent('Dusk');
    await userEvent.click(accept);

    const url = `${SESSIONS_URL}5/accept/`;
    await waitFor(() =>
      expect(vi.mocked(apiFetch).mock.calls.map(([sent]) => sent)).toContain(url)
    );
    const [, init] = vi.mocked(apiFetch).mock.calls.find(([sent]) => sent === url) ?? [];
    expect(JSON.parse(init?.body as string)).toEqual({
      participant_kwargs: { soul_tether_role: 'SINNER', sinner_resonance_id: 4 },
    });
  });
});
