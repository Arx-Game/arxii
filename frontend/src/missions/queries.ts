/**
 * Mission Studio React Query hooks.
 *
 * Hierarchical key namespace per project convention. Mutations
 * invalidate the closest parent key so the Studio's listing/detail
 * views update on copy/assign/edit without manual refetch glue.
 */

import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseQueryResult,
} from '@tanstack/react-query';

import { toast } from 'sonner';

import { formatCoppers } from '@/lib/currency';
import { refreshReveries } from '@/quirks/queries';
import type { CheckContextFields } from '@/quirks/types';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';

import {
  assignMission,
  getBeat,
  getBoardPostings,
  getGroupBeat,
  getOpportunities,
  inviteToMission,
  listJournal,
  listPendingInvites,
  reportMission,
  resolveBeat,
  respondToMissionInvite,
  castGroupVote,
  declareSupport,
  submitGroupPick,
  copyNode,
  copySubtree,
  copyTemplate,
  createGiver,
  createMissionNode,
  createMissionOption,
  createMissionRoute,
  deleteMissionNode,
  deleteMissionOption,
  deleteMissionRoute,
  getGraphCheck,
  listOutcomeTiers,
  patchMissionRoute,
  createMissionTemplate,
  deleteGiver,
  deleteMissionInstance,
  getMissionTemplate,
  listGivers,
  listMissionCategories,
  listMissionNodes,
  listMissionOptions,
  listMissionRoutes,
  listMissionTemplates,
  listPredicateLeaves,
  listRouteCandidates,
  listRouteRewards,
  patchGiver,
  patchMissionNode,
  patchMissionTemplate,
  takeBoardPosting,
  tellTale,
} from './api';
import type { PredicateLeaf, PredicateLeafParam, PredicateParamType } from './api';
export type { PredicateLeaf, PredicateLeafParam, PredicateParamType };
import type {
  BeatView,
  GroupBeatResult,
  JournalEntry,
  PendingMissionInvite,
  ResolvedBeat,
  MissionCategory,
  MissionGiver,
  MissionGiverRequest,
  MissionInstance,
  MissionNode,
  MissionOption,
  MissionOptionRoute,
  MissionOptionRouteCandidate,
  MissionOptionRouteReward,
  GraphProblem,
  MissionTemplate,
  MissionTemplateDetail,
  MissionTemplateFilters,
  OutcomeTier,
  PaginatedResponse,
  ReportStyle,
} from './types';

export const missionKeys = {
  all: ['missions'] as const,
  templates: () => [...missionKeys.all, 'templates'] as const,
  templateList: (filters: MissionTemplateFilters & { page?: number }) =>
    [...missionKeys.templates(), 'list', filters] as const,
  templateDetail: (id: number) => [...missionKeys.templates(), 'detail', id] as const,
  nodes: () => [...missionKeys.all, 'nodes'] as const,
  nodesFor: (filters: object) => [...missionKeys.nodes(), filters] as const,
  options: () => [...missionKeys.all, 'options'] as const,
  optionsFor: (filters: object) => [...missionKeys.options(), filters] as const,
  routes: () => [...missionKeys.all, 'routes'] as const,
  routesFor: (filters: object) => [...missionKeys.routes(), filters] as const,
  candidates: () => [...missionKeys.all, 'candidates'] as const,
  candidatesFor: (filters: object) => [...missionKeys.candidates(), filters] as const,
  rewards: () => [...missionKeys.all, 'rewards'] as const,
  rewardsFor: (filters: object) => [...missionKeys.rewards(), filters] as const,
  graphCheck: (templateId: number) => [...missionKeys.all, 'graph-check', templateId] as const,
  graphChecks: () => [...missionKeys.all, 'graph-check'] as const,
  outcomeTiers: () => [...missionKeys.all, 'outcome-tiers'] as const,
  predicateLeaves: () => [...missionKeys.all, 'predicate-leaves'] as const,
  categories: () => [...missionKeys.all, 'categories'] as const,
  givers: () => [...missionKeys.all, 'givers'] as const,
  // Player-scoped read keys carry the tab's browsing identity (#3479) as a
  // trailing `entryId` so a browsing-identity switch refetches; the bare
  // parent keys remain for prefix invalidation in the mutation hooks.
  journal: () => [...missionKeys.all, 'journal'] as const,
  journalFor: (entryId: number | null) => [...missionKeys.journal(), { entryId }] as const,
  pendingInvites: () => [...missionKeys.all, 'pending-invites'] as const,
  pendingInvitesFor: (entryId: number | null) =>
    [...missionKeys.pendingInvites(), { entryId }] as const,
  // Client-only: endings the player has not dismissed yet (#5746).
  ended: () => [...missionKeys.all, 'ended'] as const,
  endedFor: (entryId: number | null) => [...missionKeys.ended(), { entryId }] as const,
  opportunities: () => [...missionKeys.all, 'opportunities'] as const,
  opportunitiesFor: (entryId: number | null) =>
    [...missionKeys.opportunities(), { entryId }] as const,
  // roomKey threads the player's current room into the key so a move
  // refetches liveness — the server computes "live here" from the puppet.
  beat: (instanceId: number, roomKey: string, entryId: number | null) =>
    [...missionKeys.all, 'beat', instanceId, roomKey, { entryId }] as const,
  // Same roomKey threading for the group beat (options are per-viewer +
  // location-gated).
  groupBeat: (instanceId: number, roomKey: string, entryId: number | null) =>
    [...missionKeys.all, 'group-beat', instanceId, roomKey, { entryId }] as const,
  giversFor: (filters: object) => [...missionKeys.givers(), filters] as const,
  boardPostings: (boardObjectId: number) =>
    [...missionKeys.all, 'board-postings', boardObjectId] as const,
  boardPostingsFor: (boardObjectId: number, entryId: number | null) =>
    [...missionKeys.boardPostings(boardObjectId), { entryId }] as const,
};

const FIVE_MINUTES = 5 * 60 * 1000;

/** The result of a mission's last step, held until the player dismisses it. */
export interface EndedMission {
  instanceId: number;
  templateName: string;
  result: ResolvedBeat;
}

const NO_ENDINGS: EndedMission[] = [];

/**
 * Keep a terminal result (#5746). The mission leaves the active list as soon as the journal
 * is read again, which unmounts the card that was showing how it ended. A second answer that
 * found the mission already ended has no closing text, and does not replace the one that has.
 */
function keepEnding(
  queryClient: QueryClient,
  entryId: number | null,
  result: ResolvedBeat | null | undefined
): void {
  if (!result?.is_terminal) return;
  const instanceId = result.instance_id;
  const entry = queryClient
    .getQueriesData<PaginatedResponse<JournalEntry>>({ queryKey: missionKeys.journal() })
    .flatMap(([, page]) => page?.results ?? [])
    .find((row) => row.instance_id === instanceId);
  queryClient.setQueryDefaults(missionKeys.ended(), { gcTime: Infinity });
  queryClient.setQueryData<EndedMission[]>(missionKeys.endedFor(entryId), (kept = NO_ENDINGS) => {
    const before = kept.find((ending) => ending.instanceId === instanceId);
    if (before?.result.epilogue && !result.epilogue) return kept;
    return [
      ...kept.filter((ending) => ending !== before),
      { instanceId, templateName: entry?.template_name ?? '', result },
    ];
  });
}

/** The endings this tab's character has not dismissed, and the way to dismiss one. */
export function useEndedMissions() {
  const queryClient = useQueryClient();
  const { entryId } = useBrowsingIdentity();
  const { data = NO_ENDINGS } = useQuery<EndedMission[]>({
    queryKey: missionKeys.endedFor(entryId),
    queryFn: () => NO_ENDINGS,
    enabled: false,
    staleTime: Infinity,
    gcTime: Infinity,
  });
  const dismiss = (instanceId: number) =>
    queryClient.setQueryData<EndedMission[]>(missionKeys.endedFor(entryId), (kept = NO_ENDINGS) =>
      kept.filter((ending) => ending.instanceId !== instanceId)
    );
  return { ended: data, dismiss };
}

/**
 * A mission moved on without this tab asking: an act done on another screen, a fight, a party
 * decision (the server tags that text frame `missions_changed`). A first fetch still in flight
 * is cancelled first, because invalidating alone would join it and keep its older answer.
 */
export function refreshMissionRuns(queryClient: QueryClient): void {
  for (const queryKey of [
    missionKeys.journal(),
    [...missionKeys.all, 'beat'],
    [...missionKeys.all, 'group-beat'],
    missionKeys.opportunities(),
  ]) {
    queryClient
      .cancelQueries({ queryKey })
      .then(() => queryClient.invalidateQueries({ queryKey }))
      .catch(() => {});
  }
}

export function useMissionTemplates(
  filters: MissionTemplateFilters & { page?: number; page_size?: number } = {}
): UseQueryResult<PaginatedResponse<MissionTemplate>> {
  return useQuery({
    queryKey: missionKeys.templateList(filters),
    queryFn: () => listMissionTemplates(filters),
    staleTime: 30_000,
    // No throwOnError: MissionBrowserPage handles isError inline so a list
    // fetch failure shows a "couldn't load" card rather than crashing to the
    // global ErrorBoundary. Other drill-down hooks still use throwOnError —
    // tracked as a follow-up to align them; out of scope for this PR.
  });
}

export function useMissionTemplate(id: number | undefined): UseQueryResult<MissionTemplateDetail> {
  return useQuery({
    queryKey: missionKeys.templateDetail(id ?? 0),
    queryFn: () => getMissionTemplate(id as number),
    enabled: id !== undefined && id !== 0 && Number.isFinite(id),
  });
}

export function useMissionNodes(
  filters: {
    template?: number;
    is_entry?: boolean;
    needs_rewrite?: boolean;
  } = {}
): UseQueryResult<PaginatedResponse<MissionNode>> {
  return useQuery({
    queryKey: missionKeys.nodesFor(filters),
    queryFn: () => listMissionNodes(filters),
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

export function useMissionOptions(
  filters: { node?: number; template?: number; needs_rewrite?: boolean } = {}
): UseQueryResult<PaginatedResponse<MissionOption>> {
  return useQuery({
    queryKey: missionKeys.optionsFor(filters),
    queryFn: () => listMissionOptions(filters),
    enabled: Boolean(filters.node ?? filters.template),
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

export function useMissionRoutes(
  filters: { option?: number; template?: number; needs_rewrite?: boolean } = {}
): UseQueryResult<PaginatedResponse<MissionOptionRoute>> {
  return useQuery({
    queryKey: missionKeys.routesFor(filters),
    queryFn: () => listMissionRoutes(filters),
    enabled: Boolean(filters.option ?? filters.template),
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

export function useRouteCandidates(
  filters: { route?: number } = {}
): UseQueryResult<PaginatedResponse<MissionOptionRouteCandidate>> {
  return useQuery({
    queryKey: missionKeys.candidatesFor(filters),
    queryFn: () => listRouteCandidates(filters),
    enabled: Boolean(filters.route),
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

export function useRouteRewards(
  filters: { route?: number; candidate?: number } = {}
): UseQueryResult<PaginatedResponse<MissionOptionRouteReward>> {
  return useQuery({
    queryKey: missionKeys.rewardsFor(filters),
    queryFn: () => listRouteRewards(filters),
    enabled: Boolean(filters.route ?? filters.candidate),
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

export function useMissionRouteCandidates(
  filters: { template?: number; route?: number } = {}
): UseQueryResult<PaginatedResponse<MissionOptionRouteCandidate>> {
  return useQuery({
    queryKey: missionKeys.candidatesFor(filters),
    queryFn: () => listRouteCandidates(filters),
    enabled: Boolean(filters.template ?? filters.route),
  });
}

export function useGraphCheck(templateId: number | undefined): UseQueryResult<GraphProblem[]> {
  return useQuery({
    queryKey: missionKeys.graphCheck(templateId ?? 0),
    queryFn: () => getGraphCheck(templateId as number),
    enabled: templateId !== undefined,
  });
}

export function useOutcomeTiers(): UseQueryResult<OutcomeTier[]> {
  return useQuery({
    queryKey: missionKeys.outcomeTiers(),
    queryFn: listOutcomeTiers,
    staleTime: FIVE_MINUTES,
  });
}

export function usePredicateLeaves(): UseQueryResult<PredicateLeaf[]> {
  return useQuery({
    queryKey: missionKeys.predicateLeaves(),
    queryFn: listPredicateLeaves,
    staleTime: FIVE_MINUTES,
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

// ---------------------------------------------------------------------------
// Mutations — invalidate the closest parent key on success.
// ---------------------------------------------------------------------------

/** Any graph edit can change what the graph check reports, so refresh all of it. */
export function invalidateGraph(qc: QueryClient) {
  qc.invalidateQueries({ queryKey: missionKeys.nodes() });
  qc.invalidateQueries({ queryKey: missionKeys.options() });
  qc.invalidateQueries({ queryKey: missionKeys.routes() });
  qc.invalidateQueries({ queryKey: missionKeys.candidates() });
  qc.invalidateQueries({ queryKey: missionKeys.graphChecks() });
}

export function useCreateMissionNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: createMissionNode,
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useDeleteMissionNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteMissionNode(id),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useCreateMissionOption() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: createMissionOption,
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useDeleteMissionOption() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteMissionOption(id),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useCreateMissionRoute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: createMissionRoute,
    onSuccess: () => invalidateGraph(qc),
  });
}

export function usePatchMissionRoute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<MissionOptionRoute> }) =>
      patchMissionRoute(id, body),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useDeleteMissionRoute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteMissionRoute(id),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function usePatchMissionTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<MissionTemplate> }) =>
      patchMissionTemplate(id, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: missionKeys.templateDetail(id) });
      qc.invalidateQueries({ queryKey: missionKeys.templates() });
    },
  });
}

export function usePatchMissionNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<MissionNode> }) =>
      patchMissionNode(id, body),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useCopyTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, new_name }: { id: number; new_name?: string }) =>
      copyTemplate(id, { new_name }),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.templates() }),
  });
}

export function useCopyNode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, new_key }: { id: number; new_key: string }) => copyNode(id, { new_key }),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useCopySubtree() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, new_key_prefix }: { id: number; new_key_prefix: string }) =>
      copySubtree(id, { new_key_prefix }),
    onSuccess: () => invalidateGraph(qc),
  });
}

export function useAssignMission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, character }: { id: number; character: number }) =>
      assignMission(id, { character }),
    onSuccess: (_inst: MissionInstance, { id }) => {
      qc.invalidateQueries({ queryKey: missionKeys.templateDetail(id) });
    },
  });
}

export function useDeleteMissionInstance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteMissionInstance(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.templates() }),
  });
}

export function useCreateMissionTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<MissionTemplate>) => createMissionTemplate(body),
    onSuccess: (created) => {
      // Prime the detail cache with the create response so MissionCanvasPage
      // renders instantly on the post-create navigate instead of firing a
      // cold fetch and showing a spinner. Invalidate the list so the browser
      // shows the new row.
      qc.setQueryData(missionKeys.templateDetail(created.id), created);
      qc.invalidateQueries({ queryKey: missionKeys.templates() });
    },
  });
}

export function useMissionCategories(): UseQueryResult<PaginatedResponse<MissionCategory>> {
  return useQuery({
    queryKey: missionKeys.categories(),
    queryFn: listMissionCategories,
    staleTime: FIVE_MINUTES,
    // Intentionally no throwOnError here: the picker consumers (CreateMissionPage,
    // EditCategoriesDialog) check isError and render inline so a categories
    // fetch failure doesn't nuke the user's half-filled form.
  });
}

// ---------------------------------------------------------------------------
// MissionGiver hooks (#729 — trigger-based giver editor)
// ---------------------------------------------------------------------------

export function useGivers(
  filters: { giver_kind?: string; is_active?: boolean; name?: string; page_size?: number } = {}
): UseQueryResult<PaginatedResponse<MissionGiver>> {
  return useQuery({
    queryKey: missionKeys.giversFor(filters),
    queryFn: () => listGivers(filters),
    staleTime: 30_000,
  });
}

export function useCreateGiver() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<MissionGiverRequest>) => createGiver(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.givers() }),
  });
}

export function usePatchGiver() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<MissionGiverRequest> }) =>
      patchGiver(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.givers() }),
  });
}

export function useDeleteGiver() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteGiver(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.givers() }),
  });
}

// ---------------------------------------------------------------------------
// #885 player journal/beat hooks.
//
// Every player-scoped hook below acts as the tab's character: `apiFetch` sends
// it as `X-Character-ID` (#5593), and the server falls back to the account's
// durable selection when the tab has none. The read hooks keep the browsing
// identity in their query key so a switch of character refetches.
// ---------------------------------------------------------------------------

/** `poll` off is for a reader that only counts: the tray and the journal page keep it on. */
export function useJournal({ poll = true } = {}): UseQueryResult<PaginatedResponse<JournalEntry>> {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: missionKeys.journalFor(entryId),
    queryFn: () => listJournal(),
    // Acts anywhere in the game move missions on, so opening the journal or tray reads again.
    refetchOnMount: 'always',
    // A companion who joins turns the holder's card into the group's.
    refetchInterval: poll ? 15_000 : false,
  });
}

/** Pending mission invites for the puppet (#audit2) — surfaces even with an empty journal. */
export function usePendingInvites(): UseQueryResult<PendingMissionInvite[]> {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: missionKeys.pendingInvitesFor(entryId),
    queryFn: () => listPendingInvites(),
    refetchInterval: 15_000,
  });
}

export function useOpportunities() {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: missionKeys.opportunitiesFor(entryId),
    queryFn: () => getOpportunities(),
  });
}

/**
 * The current beat for one run. `roomKey` is any stable identifier of the
 * player's current room (name from game state is fine) — moving rooms
 * changes the key, which refetches the live-here option set.
 */
export function useBeat(
  instanceId: number | undefined,
  roomKey: string
): UseQueryResult<BeatView | null> {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: missionKeys.beat(instanceId ?? 0, roomKey, entryId),
    queryFn: () => getBeat(instanceId as number),
    enabled: instanceId !== undefined,
    // Liveness (2026-07 audit): a beat can be resolved by another participant
    // or fast-forwarded by an external act — nothing pushes that, so poll
    // while the card is mounted.
    refetchInterval: 10_000,
  });
}

export function useResolveBeat() {
  const qc = useQueryClient();
  const { entryId } = useBrowsingIdentity();
  return useMutation({
    mutationFn: ({
      instanceId,
      option_id,
      approach_id,
      invoke_being_id,
      invoke_line,
      tag_goal_id,
      tag_quirk_id,
      spend_reverie,
    }: {
      instanceId: number;
      option_id: number;
      approach_id?: number | null;
      invoke_being_id?: number | null;
      invoke_line?: string;
    } & CheckContextFields) =>
      resolveBeat(instanceId, {
        option_id,
        approach_id,
        invoke_being_id,
        invoke_line,
        // The context of the step's roll (#5381).
        tag_goal_id,
        tag_quirk_id,
        spend_reverie,
      }),
    onSuccess: (resolved) => {
      keepEnding(qc, entryId, resolved);
      // Position, deeds, status, and liveness all changed; an invocation spent a use.
      // A roll may have spent a reverie or earned one (#5381).
      refreshReveries(qc);
      qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
      qc.invalidateQueries({ queryKey: ['worship', 'invocation-options'] }).catch(() => {});
      qc.invalidateQueries({ queryKey: [...missionKeys.all, 'beat'] }).catch(() => {});
    },
    // A refused choice means the card is out of date. Somebody may have joined since it was
    // read, which makes the beat a group's (#5780): the journal then shows the group's card.
    onError: () => refreshMissionRuns(qc),
  });
}

export function useTellTale() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ instanceId, text }: { instanceId: number; text: string }) =>
      tellTale(instanceId, text),
    onSuccess: () => qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {}),
  });
}

/** Report a RESOLVED run's outcome to its report-to Functionary (#1753/#3040). */
export function useReportMission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ instanceId, style }: { instanceId: number; style: ReportStyle }) =>
      reportMission(instanceId, style),
    // Here and not in the dialog: the fresh journal takes the dialog's row off the screen.
    onSuccess: ({ money }) => {
      toast.success(money > 0 ? `Reported. ${formatCoppers(money)} earned.` : 'Reported.');
      return qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
    },
  });
}

/**
 * Postings on a notice-board room object (#2044/#3044). Disabled until a board
 * dialog is actually open — `boardObjectId` is only meaningful then.
 */
export function useBoardPostings(boardObjectId: number | null) {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: missionKeys.boardPostingsFor(boardObjectId ?? 0, entryId),
    queryFn: () => getBoardPostings(boardObjectId as number),
    enabled: boardObjectId != null,
  });
}

/** Take a posting off a notice board — re-runs eligibility server-side (#2044/#3044). */
export function useTakeBoardPosting(boardObjectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (templateId: number) => takeBoardPosting(boardObjectId, templateId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: missionKeys.boardPostings(boardObjectId) }).catch(() => {});
      // The opportunities tab lists the same board, which now makes the taker wait (#5780).
      qc.invalidateQueries({ queryKey: missionKeys.opportunities() }).catch(() => {});
      qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// #1036 group beat + #887 invite hooks (#2049).
// ---------------------------------------------------------------------------

export function useGroupBeat(
  instanceId: number | undefined,
  roomKey: string
): UseQueryResult<GroupBeatResult> {
  const { entryId } = useBrowsingIdentity();
  const qc = useQueryClient();
  return useQuery({
    queryKey: missionKeys.groupBeat(instanceId ?? 0, roomKey, entryId),
    queryFn: async () => {
      const view = await getGroupBeat(instanceId as number);
      keepEnding(qc, entryId, view.resolved);
      return view;
    },
    enabled: instanceId !== undefined,
    // Liveness (2026-07 audit): group ballots are inherently multiplayer —
    // without a poll, participant B never saw A's vote land, and the
    // "waiting for the server to resolve" countdown state waited forever
    // (only a tab refocus ever refetched). 5s matches the rituals inbox.
    refetchInterval: 5_000,
  });
}

/** A pick, a vote or help went in: keep an ending, and read the group's card again. */
function afterGroupAnswer(qc: QueryClient, entryId: number | null, view: GroupBeatResult): void {
  keepEnding(qc, entryId, view.resolved);
  qc.invalidateQueries({ queryKey: [...missionKeys.all, 'group-beat'] }).catch(() => {});
  qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
}

export function useSubmitGroupPick() {
  const qc = useQueryClient();
  const { entryId } = useBrowsingIdentity();
  return useMutation({
    mutationFn: ({
      instanceId,
      option_id,
      approach_id,
      invoke_being_id,
      invoke_line,
    }: {
      instanceId: number;
      option_id: number;
      approach_id?: number | null;
      invoke_being_id?: number | null;
      invoke_line?: string;
    }) => submitGroupPick(instanceId, { option_id, approach_id, invoke_being_id, invoke_line }),
    onSuccess: (view) => afterGroupAnswer(qc, entryId, view),
  });
}

export function useCastGroupVote() {
  const qc = useQueryClient();
  const { entryId } = useBrowsingIdentity();
  return useMutation({
    mutationFn: ({ instanceId, option_id }: { instanceId: number; option_id: number }) =>
      castGroupVote(instanceId, { option_id }),
    onSuccess: (view) => afterGroupAnswer(qc, entryId, view),
  });
}

export function useDeclareSupport() {
  const qc = useQueryClient();
  const { entryId } = useBrowsingIdentity();
  return useMutation({
    mutationFn: ({
      instanceId,
      source_kind,
      source_id,
    }: {
      instanceId: number;
      source_kind: string;
      source_id: number;
    }) => declareSupport(instanceId, { source_kind, source_id }),
    onSuccess: (view) => afterGroupAnswer(qc, entryId, view),
  });
}

export function useInviteToMission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      instanceId,
      invitee_persona_id,
    }: {
      instanceId: number;
      invitee_persona_id: number;
    }) => inviteToMission(instanceId, { invitee_persona_id }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
      qc.invalidateQueries({ queryKey: missionKeys.pendingInvites() }).catch(() => {});
    },
  });
}

export function useRespondToMissionInvite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { invite_id: number; response: 'accept' | 'decline' }) =>
      respondToMissionInvite(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: missionKeys.journal() }).catch(() => {});
      qc.invalidateQueries({ queryKey: missionKeys.pendingInvites() }).catch(() => {});
    },
  });
}
