/**
 * OrgPage tests (#1446)
 *
 * Covers:
 *   1. Member case — query resolves an organization, name renders.
 *   2. Non-member / error case — query errors (members-only 404), the
 *      not-yet-public placeholder renders instead of crashing.
 *
 * Renders OrgPageInner directly (avoids router param plumbing), mirroring
 * the CovenantDetailPage test convention.
 */

import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { OrgPageInner } from './OrgPage';
import type { Organization } from '@/orgs/api';

vi.mock('@/orgs/queries', () => ({
  useOrganizationQuery: vi.fn(),
  useChooseCrisisOption: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  })),
  useHouseFeedQuery: vi.fn(() => ({ data: [] })),
  useStandingDeclarationsQuery: vi.fn(() => ({ data: [], isLoading: false })),
  useOrgAppealsQuery: vi.fn(() => ({ data: [], isLoading: false })),
  useLodgeOrgAppealMutation: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  })),
  useSignonOrgAppealMutation: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  })),
  useResolveOrgAppealMutation: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  })),
  useWithdrawOrgAppealMutation: vi.fn(() => ({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  })),
}));

vi.mock('@/tasking/queries', () => ({
  useOrgTasksQuery: vi.fn(() => ({ data: [] })),
  useOrgRosterQuery: vi.fn(() => ({ data: [] })),
  useListenerPostsQuery: vi.fn(() => ({ data: [] })),
}));

// #3290 Standing section deps — gating the "Declare Standing" affordance.
// #3479: useBrowsingIdentity() reads `browsingEntryId` (id 1, matching the
// mocked roster entry below), not `active` (a name) any more.
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { browsingEntryId: 1 } })
  ),
}));

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [{ id: 1, name: 'TestChar', character_id: 42 }],
  })),
}));

vi.mock('@/reputation/queries', () => ({
  useOrganizationMembershipsQuery: vi.fn(() => ({ data: [] })),
}));

// Stubbed to a plain trigger passthrough — its own dispatch/search hooks are
// covered by DeclareStandingDialog's own test file, not here.
vi.mock('@/orgs/components/DeclareStandingDialog', () => ({
  DeclareStandingDialog: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

// OrgPageInner takes characterId as a plain prop (not redux) precisely so this
// file needs no store <Provider> (#3286) — but the Board section's own
// react-query hook still needs mocking, same as the tasking queries above.
vi.mock('@/boards/queries', () => ({
  useBoardForOrgQuery: vi.fn(() => ({ data: undefined })),
}));

import {
  useHouseFeedQuery,
  useOrganizationQuery,
  useStandingDeclarationsQuery,
} from '@/orgs/queries';
import { useOrganizationMembershipsQuery } from '@/reputation/queries';

const mockedUseOrganizationQuery = vi.mocked(useOrganizationQuery);

const ORG: Organization = {
  id: 7,
  name: 'The Gilded Compass',
  society_name: 'Merchant Society',
  org_type_name: 'Guild',
  ranks: [],
  house: null,
};

describe('OrgPageInner', () => {
  it('renders the organization name for a member', () => {
    mockedUseOrganizationQuery.mockReturnValue({
      data: ORG,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );

    expect(screen.getByText('The Gilded Compass')).toBeInTheDocument();
  });

  // Regression for #5796: the house's tidings printed the stored word for the kind.
  it('shows the server’s label beside a house tiding', () => {
    const house = {
      family_name: 'Katta',
      family_id: 3,
      titles: [],
      domains: [],
      vassal_names: [],
      open_crises: [],
      facets: [],
      features: [],
      observances: [],
      stature: null,
    };
    mockedUseOrganizationQuery.mockReturnValue({
      data: { ...ORG, house } as unknown as Organization,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);
    vi.mocked(useHouseFeedQuery).mockReturnValueOnce({
      data: [{ kind: 'stature', category: 'Standing Repriced', subject: 'Katta', headline: 'up' }],
    } as unknown as ReturnType<typeof useHouseFeedQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );

    expect(screen.getByText('Standing Repriced')).toBeInTheDocument();
  });

  it('says only members can open the page on a query error (non-member / 404)', () => {
    mockedUseOrganizationQuery.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
    } as ReturnType<typeof useOrganizationQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );

    expect(screen.getByText("Only members can open an organization's page.")).toBeInTheDocument();
  });

  it('says only members can open the page on an empty (falsy) result', () => {
    mockedUseOrganizationQuery.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );

    expect(screen.getByText("Only members can open an organization's page.")).toBeInTheDocument();
  });

  it('renders stylings, facets, and features for a house org (#2079)', () => {
    const housedOrg: Organization = {
      ...ORG,
      name: 'House Maldrave',
      words: 'The Debt Is Kept',
      colors: 'oxblood and slate',
      sigil_description: 'A black key crossed with a sword.',
      house: {
        family_name: 'Maldrave',
        family_id: 3,
        house_state: 'standing',
        demesne: 0,
        liege_name: 'The Crown',
        vassal_names: [],
        titles: [],
        domains: [],
        open_crises: [],
        stature: null,
        facets: [
          {
            definition: 'Patron Deity',
            option: 'The Chained Judge',
            description: 'Keeper of debts.',
            being_name: 'The Chained Judge',
            target_entry_id: 55,
          },
        ],
        features: [
          {
            name: 'Black Ledger',
            slug: 'black-ledger',
            description: 'The sealed record of schemes, enemies, and prey.',
          },
        ],
        vacancies: [],
        patron: {
          being_id: 12,
          being_name: 'The Chained Judge',
          codex_entry_id: 55,
        },
        observances: [
          {
            ic_month: 10,
            ic_day: 18,
            name: 'Founding Night',
            lore: 'The first fire on the hill.',
            when: 'Masquing 18 (10/18)',
          },
        ],
      },
    };
    mockedUseOrganizationQuery.mockReturnValue({
      data: housedOrg,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);

    // The patron and a god-backed pick render as router links (#4205).
    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );

    expect(screen.getByText(/The Debt Is Kept/)).toBeInTheDocument();
    expect(screen.getByText(/oxblood and slate/)).toBeInTheDocument();
    // The house block's family name opens the family page, by the Family pk (#4209).
    expect(screen.getByRole('link', { name: 'Maldrave' })).toHaveAttribute('href', '/families/3');
    expect(screen.getByText(/Patron Deity: The Chained Judge/)).toBeInTheDocument();
    expect(screen.getByText('Black Ledger')).toBeInTheDocument();
    expect(screen.getByText(/Ways of the House/)).toBeInTheDocument();
    // #4205, #5110: the patron reads by the god's own name and opens its page, and a
    // pick that IS the god opens the same page.
    expect(screen.getByRole('link', { name: 'The Chained Judge' })).toHaveAttribute(
      'href',
      '/codex?entry=55'
    );
    expect(screen.getByRole('link', { name: /Patron Deity: The Chained Judge/ })).toHaveAttribute(
      'href',
      '/codex?entry=55'
    );
    // A day of remembrance (#4206) reads name, the server-spelled date, then the prose.
    expect(screen.getByText(/Days of Remembrance/)).toBeInTheDocument();
    expect(screen.getByText('Founding Night')).toBeInTheDocument();
    expect(screen.getByText(/Masquing 18 \(10\/18\)/)).toBeInTheDocument();
    expect(screen.getByText('The first fire on the hill.')).toBeInTheDocument();
  });

  it('renders an open domain crisis with its judgment-call options (#2238)', () => {
    const crisisOrg: Organization = {
      ...ORG,
      name: 'House Maldrave',
      house: {
        family_name: 'Maldrave',
        family_id: 3,
        house_state: 'standing',
        demesne: 0,
        liege_name: '',
        vassal_names: [],
        titles: [],
        domains: [],
        facets: [],
        features: [],
        stature: null,
        open_crises: [
          {
            id: 7,
            domain_name: 'Westrock Vale',
            severity: 'crisis',
            type_name: 'Bandit Trouble',
            description: 'Roads unsafe after dark.',
            origin: 'unrest',
            opened_at: '2026-07-18T00:00:00Z',
            chosen_kind: '',
            minted_mission_id: null,
            options: [
              {
                id: 1,
                kind: 'pay',
                cost_coppers: 2000,
                mission_template_id: null,
                self_resolve_pct: 0,
                worsen_pct: 0,
              },
              {
                id: 2,
                kind: 'wait',
                cost_coppers: 0,
                mission_template_id: null,
                self_resolve_pct: 20,
                worsen_pct: 30,
              },
            ],
          },
        ],
        vacancies: [],
        patron: null,
        observances: [],
      },
    };
    mockedUseOrganizationQuery.mockReturnValue({
      data: crisisOrg,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );
    expect(screen.getByText(/Bandit Trouble in Westrock Vale/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Pay it off \(2000c\)/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Ride it out/ })).toBeInTheDocument();
  });

  it('renders the stature panel: headline, components, ranks (#3091)', () => {
    const staturedOrg: Organization = {
      ...ORG,
      name: 'House Maldrave',
      house: {
        family_name: 'Maldrave',
        family_id: 3,
        house_state: 'standing',
        demesne: 0,
        liege_name: '',
        vassal_names: [],
        titles: [],
        domains: [],
        facets: [],
        features: [],
        open_crises: [],
        stature: {
          headline: 'None dare test House Maldrave.',
          band_name: 'Formidable',
          trend: 'rising',
          perceived_total: 12400,
          true_total: 13000,
          renown_strength: 6000,
          military_strength: 2500,
          economic_strength: 900,
          allied_strength: 3600,
          crisis_penalty: 800,
          prestige_rank: 3,
          realm_rank: 2,
          realm_cohort_size: 11,
        },
        vacancies: [],
        patron: null,
        observances: [],
      },
    };
    mockedUseOrganizationQuery.mockReturnValue({
      data: staturedOrg,
      isLoading: false,
      isError: false,
    } as ReturnType<typeof useOrganizationQuery>);

    render(
      <MemoryRouter>
        <OrgPageInner orgId={7} />
      </MemoryRouter>
    );
    expect(screen.getByText(/None dare test House Maldrave/)).toBeInTheDocument();
    expect(screen.getByText(/Formidable/)).toBeInTheDocument();
    expect(screen.getByText('12400')).toBeInTheDocument();
    expect(screen.getByText('6000')).toBeInTheDocument();
    expect(screen.getByText('-800')).toBeInTheDocument();
    expect(screen.getByText(/2nd of 11 polities/)).toBeInTheDocument();
    // Regression for the second fact beginning in lower case once the dot before it was gone.
    expect(screen.getByText(/Prestige rank 3/)).toBeInTheDocument();
  });

  describe('Standing Declarations (#3290)', () => {
    const mockedUseStandingDeclarationsQuery = vi.mocked(useStandingDeclarationsQuery);
    const mockedUseOrganizationMembershipsQuery = vi.mocked(useOrganizationMembershipsQuery);

    beforeEach(() => {
      mockedUseOrganizationQuery.mockReturnValue({
        data: ORG,
        isLoading: false,
        isError: false,
      } as ReturnType<typeof useOrganizationQuery>);
    });

    it('renders the declaration history', () => {
      mockedUseStandingDeclarationsQuery.mockReturnValue({
        data: [
          {
            id: 1,
            organization: 7,
            organization_name: 'The Gilded Compass',
            target_persona: 3,
            target_persona_name: 'Serenity Vale',
            declared_by_persona: 9,
            declared_by_persona_name: 'Guildmaster Orrin',
            direction: 'favor',
            citation: 'For tireless service to the guild.',
            created_at: '2026-08-20T00:00:00Z',
          },
        ],
        isLoading: false,
      } as unknown as ReturnType<typeof useStandingDeclarationsQuery>);

      render(
        <MemoryRouter>
          <OrgPageInner orgId={7} />
        </MemoryRouter>
      );

      expect(screen.getByText('Serenity Vale')).toBeInTheDocument();
      expect(screen.getByText(/Guildmaster Orrin/)).toBeInTheDocument();
      expect(screen.getByText(/For tireless service to the guild/)).toBeInTheDocument();
    });

    it('hides the Declare Standing affordance for a non-privileged rank', () => {
      mockedUseStandingDeclarationsQuery.mockReturnValue({
        data: [],
        isLoading: false,
      } as unknown as ReturnType<typeof useStandingDeclarationsQuery>);
      mockedUseOrganizationMembershipsQuery.mockReturnValue({
        data: [
          {
            id: 1,
            organization: 7,
            persona: 1,
            rank: { id: 5, name: 'Initiate', can_declare_standing: false },
          },
        ],
      } as unknown as ReturnType<typeof useOrganizationMembershipsQuery>);

      render(
        <MemoryRouter>
          <OrgPageInner orgId={7} />
        </MemoryRouter>
      );

      expect(screen.queryByRole('button', { name: /Declare Standing/i })).not.toBeInTheDocument();
    });

    it('shows the Declare Standing affordance for a leader rank', () => {
      mockedUseStandingDeclarationsQuery.mockReturnValue({
        data: [],
        isLoading: false,
      } as unknown as ReturnType<typeof useStandingDeclarationsQuery>);
      mockedUseOrganizationMembershipsQuery.mockReturnValue({
        data: [
          {
            id: 1,
            organization: 7,
            persona: 1,
            rank: { id: 1, name: 'Guildmaster', can_declare_standing: true },
          },
        ],
      } as unknown as ReturnType<typeof useOrganizationMembershipsQuery>);

      render(
        <MemoryRouter>
          <OrgPageInner orgId={7} />
        </MemoryRouter>
      );

      expect(screen.getByRole('button', { name: /Declare Standing/i })).toBeInTheDocument();
    });
  });
});
