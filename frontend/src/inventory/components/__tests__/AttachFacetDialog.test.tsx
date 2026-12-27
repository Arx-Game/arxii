/**
 * AttachFacetDialog component tests.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { AttachFacetDialog } from '../AttachFacetDialog';

// ---------------------------------------------------------------------------
// Module mocks
// ---------------------------------------------------------------------------

vi.mock('../../hooks/useItemFacets', () => ({
  useItemFacets: vi.fn(),
  useCraftAttachFacet: vi.fn(),
  useRemoveItemFacet: vi.fn(),
  useCraftingQuote: vi.fn(),
  // Real (non-mocked) key-builder — plain data, matches the module's actual
  // shape so `AttachFacetDialog`'s cache-invalidation call builds a real key.
  itemFacetKeys: {
    all: ['item-facets'],
    list: (itemInstanceId: number) => ['item-facets', itemInstanceId],
    qualityTiers: ['quality-tiers'],
    quote: (itemInstanceId: number, facetId: number) => ['crafting-quote', itemInstanceId, facetId],
  },
}));

vi.mock('@/character-creation/queries', () => ({
  useFacets: vi.fn(),
  useNearFacets: () => ({ data: [], isPending: false }),
  useCreateFacet: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock('../../hooks/useLabStation', () => ({
  useLabStationStatus: vi.fn(),
  useRepairLabStation: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

import * as itemFacetsHooks from '../../hooks/useItemFacets';
import * as characterCreationQueries from '@/character-creation/queries';
import * as labStationHooks from '../../hooks/useLabStation';
import { toast } from 'sonner';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeCraftMock() {
  const mutate = vi.fn();
  vi.mocked(itemFacetsHooks.useCraftAttachFacet).mockReturnValue({
    mutate,
    mutateAsync: vi.fn(),
    isPending: false,
    isSuccess: false,
    isError: false,
    isIdle: true,
    error: null,
    data: undefined,
    variables: undefined,
    status: 'idle',
    reset: vi.fn(),
    context: undefined,
    failureCount: 0,
    failureReason: null,
    isPaused: false,
    submittedAt: 0,
  } as unknown as ReturnType<typeof itemFacetsHooks.useCraftAttachFacet>);
  return mutate;
}

function makeRemoveMock() {
  const mutate = vi.fn();
  vi.mocked(itemFacetsHooks.useRemoveItemFacet).mockReturnValue({
    mutate,
    mutateAsync: vi.fn(),
    isPending: false,
    isSuccess: false,
    isError: false,
    isIdle: true,
    error: null,
    data: undefined,
    variables: undefined,
    status: 'idle',
    reset: vi.fn(),
    context: undefined,
    failureCount: 0,
    failureReason: null,
    isPaused: false,
    submittedAt: 0,
  } as unknown as ReturnType<typeof itemFacetsHooks.useRemoveItemFacet>);
  return mutate;
}

function makeRepairMock() {
  const mutate = vi.fn();
  vi.mocked(labStationHooks.useRepairLabStation).mockReturnValue({
    mutate,
    mutateAsync: vi.fn(),
    isPending: false,
    isSuccess: false,
    isError: false,
    isIdle: true,
    error: null,
    data: undefined,
    variables: undefined,
    status: 'idle',
    reset: vi.fn(),
    context: undefined,
    failureCount: 0,
    failureReason: null,
    isPaused: false,
    submittedAt: 0,
  } as unknown as ReturnType<typeof labStationHooks.useRepairLabStation>);
  return mutate;
}

function setupDefaultMocks() {
  // No existing facets on the item by default.
  vi.mocked(itemFacetsHooks.useItemFacets).mockReturnValue({
    data: [],
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof itemFacetsHooks.useItemFacets>);

  // One available facet in the library.
  vi.mocked(characterCreationQueries.useFacets).mockReturnValue({
    data: [
      {
        id: 7,
        name: 'Spider',
        description: '',
      },
    ],
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof characterCreationQueries.useFacets>);

  // LabStationStatusCard's hooks — only exercised when a quote's
  // station_status is present; default to an empty/idle shape so tests that
  // don't care about stations don't need to configure these.
  vi.mocked(labStationHooks.useLabStationStatus).mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof labStationHooks.useLabStationStatus>);
  makeRepairMock();

  // No quote loaded by default (no facet selected yet).
  vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: false,
    error: null,
  } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);
}

const ITEM_INSTANCE_ID = 42;

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('AttachFacetDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setupDefaultMocks();
  });

  it('renders the dialog title and description when open', () => {
    makeCraftMock();
    makeRemoveMock();
    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );
    expect(screen.getByText('Attach Facet')).toBeInTheDocument();
  });

  it('does not render when open=false', () => {
    makeCraftMock();
    makeRemoveMock();
    renderWithProviders(
      <AttachFacetDialog open={false} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );
    expect(screen.queryByText('Attach Facet')).not.toBeInTheDocument();
  });

  it('disables the Attach button when no facet is selected', () => {
    makeCraftMock();
    makeRemoveMock();
    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );
    const attachBtn = screen.getByRole('button', { name: /attach/i });
    expect(attachBtn).toBeDisabled();
  });

  // -------------------------------------------------------------------------
  // Test 1: Submit posts { item_instance, facet } with no tier
  // -------------------------------------------------------------------------
  it('calls mutate with { item_instance, facet } when Spider is selected and Attach clicked', async () => {
    // Radix Popover sets `pointer-events: none` on <body> while closed;
    // user-event guards against this by default. Disable that check so we can
    // interact with the cmdk-backed Combobox popover in jsdom.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mutate = makeCraftMock();
    makeRemoveMock();

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    // Open the picker by clicking its button.
    const triggerButton = screen.getByRole('button', { name: '+ Choose a facet' });
    await user.click(triggerButton);

    // Click the 'Spider' option in the open popover.
    const spiderOption = await screen.findByText('Spider');
    await user.click(spiderOption);

    // Click the Attach button.
    const attachBtn = screen.getByRole('button', { name: /attach/i });
    await user.click(attachBtn);

    expect(mutate).toHaveBeenCalledWith(
      { item_instance: ITEM_INSTANCE_ID, facet: 7 },
      expect.any(Object)
    );

    // Confirm the payload does NOT include attachment_quality_tier.
    const [payload] = mutate.mock.calls[0] as [Record<string, unknown>, unknown];
    expect(Object.keys(payload)).not.toContain('attachment_quality_tier');
  });

  // -------------------------------------------------------------------------
  // Test 2: Success result shows the rolled tier
  // -------------------------------------------------------------------------
  it('shows toast.success with quality tier name on attached=true result', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mutate = makeCraftMock();
    makeRemoveMock();

    mutate.mockImplementation(
      (
        _vars: unknown,
        callbacks: { onSuccess?: (r: unknown) => void; onError?: (e: unknown) => void }
      ) => {
        callbacks?.onSuccess?.({
          attached: true,
          outcome_name: 'Success',
          quality_tier: { id: 2, name: 'Fine', color_hex: '#888', sort_order: 2 },
          item_facet: { id: 99, item_instance: ITEM_INSTANCE_ID, facet: 7 },
        });
      }
    );

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    // Open the picker and select Spider.
    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    // Click Attach.
    await user.click(screen.getByRole('button', { name: /attach/i }));

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('Fine'));
    });
  });

  // -------------------------------------------------------------------------
  // Test 3: Failed roll shows failure toast
  // -------------------------------------------------------------------------
  it('shows toast.error with failure message on attached=false result', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mutate = makeCraftMock();
    makeRemoveMock();

    mutate.mockImplementation(
      (
        _vars: unknown,
        callbacks: { onSuccess?: (r: unknown) => void; onError?: (e: unknown) => void }
      ) => {
        callbacks?.onSuccess?.({
          attached: false,
          outcome_name: 'Botch',
          quality_tier: null,
          item_facet: null,
        });
      }
    );

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    // Open the picker and select Spider.
    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    // Click Attach.
    await user.click(screen.getByRole('button', { name: /attach/i }));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('not attached'));
    });
  });

  // -------------------------------------------------------------------------
  // Additional: existing facets show as chips with remove buttons
  // -------------------------------------------------------------------------
  it('renders current facet chips with remove buttons', () => {
    const mutate = makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useItemFacets).mockReturnValue({
      data: [
        {
          id: 11,
          item_instance: ITEM_INSTANCE_ID,
          facet: 3,
          attachment_quality_tier: 2,
          applied_by_account: null,
          applied_at: '2026-01-01T00:00:00Z',
        },
      ],
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useItemFacets>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    expect(screen.getByText('Unknown facet')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /remove facet unknown facet/i })).toBeInTheDocument();

    // Suppress unused variable warning — mutate is set up but not clicked here.
    expect(mutate).not.toHaveBeenCalled();
  });

  // -------------------------------------------------------------------------
  // CraftingQuotePanel: cost line renders from mocked quote
  // -------------------------------------------------------------------------
  it('renders cost line and quality cap from a loaded quote', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: true,
        costs: {
          action_points: 2,
          action_points_have: 5,
          anima: 10,
          anima_have: 8,
          materials: [
            {
              requirement_id: 11,
              item_template_id: 1,
              name: 'Spider Silk',
              quantity_required: 3,
              have: 5,
              is_optional: false,
              min_quality_name: 'Common',
            },
          ],
        },
        max_quality_tier: { id: 3, name: 'Excellent', color_hex: '#gold', sort_order: 3 },
        failure_risk: [{ outcome_name: 'Botch', cost_consumption: 'partial', label: null }],
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    // Select Spider to trigger panel visibility.
    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    const panel = screen.getByTestId('crafting-quote-panel');
    expect(panel).toBeInTheDocument();

    // Cost line: AP have/need and cap tier name.
    expect(panel).toHaveTextContent('5/2 AP');
    expect(panel).toHaveTextContent('Excellent');
  });

  it('sends the optional Primum the crafter ticks', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mutate = makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: true,
        costs: {
          action_points: 0,
          action_points_have: 5,
          anima: 0,
          anima_have: 8,
          materials: [
            {
              requirement_id: 11,
              material_category_id: null,
              item_template_id: 1,
              name: 'Spider Silk',
              quantity_required: 3,
              have: 5,
              is_optional: false,
            },
            {
              requirement_id: 12,
              material_category_id: null,
              item_template_id: 2,
              name: 'Fire Primum',
              quantity_required: 1,
              have: 2,
              is_optional: true,
            },
          ],
        },
        max_quality_tier: null,
        failure_risk: [],
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    expect(screen.getByTestId('crafting-quote-panel')).not.toHaveTextContent('2/1 Fire Primum');
    await user.click(screen.getByRole('checkbox', { name: /Fire Primum/ }));
    await user.click(screen.getByRole('button', { name: /attach/i }));

    expect(mutate).toHaveBeenCalledWith(
      { item_instance: ITEM_INSTANCE_ID, facet: 7, optional_requirements: [12] },
      expect.any(Object)
    );
  });

  it('renders cost/cap/risk panel after facet selection', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: true,
        costs: {
          action_points: 2,
          action_points_have: 5,
          anima: 10,
          anima_have: 8,
          materials: [
            {
              requirement_id: 11,
              item_template_id: 1,
              name: 'Spider Silk',
              quantity_required: 3,
              have: 5,
              is_optional: false,
              min_quality_name: 'Common',
            },
          ],
        },
        max_quality_tier: { id: 3, name: 'Excellent', color_hex: '#gold', sort_order: 3 },
        failure_risk: [{ outcome_name: 'Botch', cost_consumption: 'partial', label: null }],
        check_name: 'Tailoring',
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    const panel = screen.getByTestId('crafting-quote-panel');
    expect(panel).toBeInTheDocument();

    // Cost line
    expect(panel).toHaveTextContent('5/2 AP');
    expect(panel).toHaveTextContent('8/10 Anima');
    expect(panel).toHaveTextContent('3× Spider Silk, Common or better');
    expect(panel).toHaveTextContent('have 5');

    // Check and cap lines
    expect(panel).toHaveTextContent('Check: Tailoring');
    expect(panel).toHaveTextContent('Excellent');

    // Risk line — 'partial' maps to 'some materials and effort lost'
    expect(panel).toHaveTextContent('some materials and effort lost');
  });

  // -------------------------------------------------------------------------
  // CraftingQuotePanel: submit disabled when affordable=false
  // -------------------------------------------------------------------------
  it('disables submit and shows "Can\'t afford" when quote.affordable is false', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: false,
        costs: {
          action_points: 5,
          action_points_have: 2,
          anima: 0,
          anima_have: 0,
          materials: [],
        },
        max_quality_tier: null,
        failure_risk: [],
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    const attachBtn = screen.getByRole('button', { name: /can't afford/i });
    expect(attachBtn).toBeDisabled();
  });

  // -------------------------------------------------------------------------
  // Success toast includes consequence_label when present
  // -------------------------------------------------------------------------
  it('includes consequence_label in success toast when craft result provides it', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const mutate = makeCraftMock();
    makeRemoveMock();

    mutate.mockImplementation(
      (
        _vars: unknown,
        callbacks: { onSuccess?: (r: unknown) => void; onError?: (e: unknown) => void }
      ) => {
        callbacks?.onSuccess?.({
          attached: true,
          outcome_name: 'Success',
          quality_tier: { id: 2, name: 'Fine', color_hex: '#888', sort_order: 2 },
          item_facet: { id: 99, item_instance: ITEM_INSTANCE_ID, facet: 7 },
          consumed: { action_points: 2, anima: 10 },
          consequence_label: 'Lost 2 AP and 10 Anima',
        });
      }
    );

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));
    await user.click(screen.getByRole('button', { name: /attach/i }));

    await waitFor(() => {
      expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('Lost 2 AP and 10 Anima'));
    });
  });

  // -------------------------------------------------------------------------
  // Station status (#1234): LabStationStatusCard wiring inside CraftingQuotePanel
  // -------------------------------------------------------------------------
  it('renders a broken-station message when quote.station_status.is_broken is true', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();

    vi.mocked(labStationHooks.useLabStationStatus).mockReturnValue({
      data: { durability: 0, max_durability: 20, level: 1, is_broken: true },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof labStationHooks.useLabStationStatus>);

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: false,
        costs: {
          action_points: 0,
          action_points_have: 0,
          anima: 0,
          anima_have: 0,
          materials: [],
        },
        max_quality_tier: null,
        failure_risk: [],
        station_status: {
          present: true,
          durability: 0,
          max_durability: 20,
          is_broken: true,
          feature_instance_id: 5,
        },
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    const stationCard = screen.getByTestId('lab-station-status-card');
    expect(stationCard).toHaveTextContent('(broken)');
  });

  it('renders "no Lab station" messaging when quote.station_status.present is false', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: false,
        costs: {
          action_points: 0,
          action_points_have: 0,
          anima: 0,
          anima_have: 0,
          materials: [],
        },
        max_quality_tier: null,
        failure_risk: [],
        station_status: {
          present: false,
          durability: 0,
          max_durability: 0,
          is_broken: true,
          feature_instance_id: null,
        },
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    expect(screen.getByText(/no lab station in this room/i)).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Repair invalidates the crafting-quote cache (#1234 whole-branch review
  // finding) — repairing from LabStationStatusCard previously left the
  // "Attach" button reading a stale ["crafting-quote", ...] query until the
  // dialog was closed and reopened.
  // -------------------------------------------------------------------------
  it('invalidates the crafting-quote cache when the Lab station is repaired', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    makeCraftMock();
    makeRemoveMock();
    const repairMutate = makeRepairMock();
    repairMutate.mockImplementation(
      (
        _vars: unknown,
        callbacks: { onSuccess?: (r: unknown) => void; onError?: (e: unknown) => void }
      ) => {
        callbacks?.onSuccess?.({ durability: 20, max_durability: 20 });
      }
    );

    vi.mocked(labStationHooks.useLabStationStatus).mockReturnValue({
      data: { durability: 15, max_durability: 20, level: 1, is_broken: false },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof labStationHooks.useLabStationStatus>);

    vi.mocked(itemFacetsHooks.useCraftingQuote).mockReturnValue({
      data: {
        affordable: true,
        costs: {
          action_points: 0,
          action_points_have: 0,
          anima: 0,
          anima_have: 0,
          materials: [],
        },
        max_quality_tier: null,
        failure_risk: [],
        station_status: {
          present: true,
          durability: 15,
          max_durability: 20,
          is_broken: false,
          feature_instance_id: 5,
        },
      },
      isLoading: false,
      isError: false,
      error: null,
    } as unknown as ReturnType<typeof itemFacetsHooks.useCraftingQuote>);

    const invalidateSpy = vi
      .spyOn(QueryClient.prototype, 'invalidateQueries')
      .mockResolvedValue(undefined);

    renderWithProviders(
      <AttachFacetDialog open={true} onOpenChange={vi.fn()} itemInstanceId={ITEM_INSTANCE_ID} />
    );

    await user.click(screen.getByRole('button', { name: '+ Choose a facet' }));
    await user.click(await screen.findByText('Spider'));

    await user.click(screen.getByRole('button', { name: /repair/i }));

    expect(invalidateSpy).toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: ['crafting-quote', ITEM_INSTANCE_ID, 7] })
    );

    invalidateSpy.mockRestore();
  });
});
