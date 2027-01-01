/**
 * OptionPage — edit one MissionOption, list its routes.
 *
 * Mounted twice: /staff/missions/:id/nodes/:nodeId/options/:optionId
 * (StaffRoute) and /stories/scenarios/:id/nodes/:nodeId/options/:optionId
 * (GMRoute, #3565) - studioPaths derives which mount is live from the
 * current URL. PATCH on save via D2's MissionOptionViewSet. Routes are
 * edited in place by RouteEditor (#4558); per-route candidate / reward
 * editing is a future enhancement.
 *
 * ENCOUNTER options (#3565) author a risk level + opponent lines:
 * check-only fields (base risk) hide the same way they hide for BRANCH.
 *
 * The visibility_rule predicate tree is rendered raw here (JSON);
 * PredicateBuilder integration lands in E4.
 */

import { useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import { OpponentLineDraft, OpponentLinesEditor } from '@/stories/components/OpponentLinesEditor';
import { placementFieldsFromLine, placementPayload } from '@/stories/components/placementDraft';
import { useChallengeTemplateCatalog, useCheckTypeCatalog } from '@/gm-adjudication/queries';
import { DifficultyWordPicker } from '@/checks/DifficultyWordPicker';

import {
  coercePredicate,
  PredicateBuilder,
  validatePredicate,
  type PredicateNode,
} from '../components/PredicateBuilder';
import { DeleteOptionDialog } from '../components/NodeActionDialogs';
import { RouteEditor } from '../components/RouteEditor';
import { ServerChangedBanner } from '../components/ServerChangedBanner';
import { StudioBreadcrumb } from '../components/StudioBreadcrumb';
import { getMissionOption, patchMissionOption } from '../api';
import { useServerDraft } from '../hooks/useServerDraft';
import {
  invalidateGraph,
  missionKeys,
  usePredicateLeaves,
  useMissionNodes,
  useMissionRoutes,
  useGraphCheck,
  useOutcomeTiers,
  useMissionTemplate,
  type PredicateLeaf,
} from '../queries';
import { optionLabel } from '../optionLabel';
import { studioBaseFromPath, studioPaths } from '../studioPaths';
import type { MissionOption, MissionTemplate } from '../types';
import { useMutation } from '@tanstack/react-query';

const KINDS = ['branch', 'check', 'contest', 'external_act', 'encounter'] as const;
const SOURCES = ['authored', 'challenge'] as const;
const EXTERNAL_ACTS = [
  { value: 'technique_cast', label: 'Technique Cast' },
  { value: 'thread_woven', label: 'Thread Woven' },
  { value: 'covenant_sworn', label: 'Covenant Sworn' },
  { value: 'anima_ritual_learned', label: 'Anima Ritual Learned' },
  { value: 'style_chosen', label: 'Fighting Style Chosen' },
] as const;
const RISK_LEVELS = ['low', 'moderate', 'high', 'extreme', 'lethal'] as const;

function opponentLineDraftsFromOption(lines: MissionOption['opponent_lines']): OpponentLineDraft[] {
  return (lines ?? []).map((line) => ({
    id: line.id,
    creature_template: String(line.creature_template),
    count: String(line.count ?? 1),
    position_name: line.position_name ?? '',
    ...placementFieldsFromLine(line),
  }));
}

function opponentLineDraftsToPayload(
  drafts: OpponentLineDraft[]
): NonNullable<MissionOption['opponent_lines']> {
  return drafts
    .filter((d) => d.creature_template !== '')
    .map((d) => ({
      ...(d.id !== undefined ? { id: d.id } : {}),
      creature_template: Number(d.creature_template),
      count: d.count !== '' ? Number(d.count) : 1,
      position_name: d.position_name.trim(),
      order: 0,
      ...placementPayload(d),
    }));
}

export function OptionPage() {
  const {
    id: idStr,
    nodeId,
    optionId,
  } = useParams<{
    id: string;
    nodeId: string;
    optionId: string;
  }>();
  const templateId = idStr ? Number(idStr) : undefined;
  const numericOptionId = Number(optionId);
  const numericNodeId = Number(nodeId);
  const { data: template } = useMissionTemplate(templateId);
  const { data: option, isLoading, isError } = useOption(numericOptionId);
  const { data: routesPage } = useMissionRoutes({ option: numericOptionId });
  const { data: nodesPage } = useMissionNodes({ template: templateId });
  const { data: tiers } = useOutcomeTiers();
  const { data: problems } = useGraphCheck(templateId);
  const [deleting, setDeleting] = useState(false);
  const missingTierNames = (problems ?? [])
    .filter((p) => p.kind === 'missing_tiers' && p.option === numericOptionId)
    .flatMap((p) => p.missing_tiers);
  const navigate = useNavigate();
  const location = useLocation();
  const base = studioBaseFromPath(location.pathname);
  const paths = studioPaths(base, templateId ?? 0, template?.story_id);

  if (Number.isNaN(numericOptionId)) {
    return <div className="p-6 text-destructive">Bad option id.</div>;
  }

  if (isError) {
    return (
      <div className="container mx-auto max-w-3xl px-4 py-6">
        <div
          className="rounded border border-destructive bg-destructive/10 p-4 text-sm"
          role="alert"
        >
          <p className="font-medium">Couldn't load this option.</p>
          <Button variant="outline" className="mt-3" onClick={() => navigate(paths.browser)}>
            ← Back to {paths.browserLabel}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="container mx-auto space-y-4 px-4 py-6">
      <StudioBreadcrumb
        crumbs={[
          { label: paths.browserLabel, to: paths.browser },
          {
            label: template?.name ?? (templateId ? `#${templateId}` : '…'),
            to: paths.canvas,
          },
          {
            label: 'Node',
            to:
              templateId !== undefined && Number.isFinite(templateId)
                ? paths.node(numericNodeId)
                : paths.browser,
          },
          { label: option ? `Option #${option.order}` : '…' },
        ]}
      />
      {isLoading || !option ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <OptionEditor option={option} template={template} />
      )}
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle>Routes</CardTitle>
          {option ? (
            <Button variant="destructive" onClick={() => setDeleting(true)}>
              Delete option
            </Button>
          ) : null}
        </CardHeader>
        <CardContent>
          {option && routesPage && tiers ? (
            <RouteEditor
              option={option}
              node={(nodesPage?.results ?? []).find((n) => n.id === option.node)}
              routes={routesPage.results}
              nodes={nodesPage?.results ?? []}
              tiers={tiers}
              missingTierNames={missingTierNames}
            />
          ) : (
            <Skeleton className="h-16 w-full" />
          )}
        </CardContent>
      </Card>
      {option ? (
        <DeleteOptionDialog
          open={deleting}
          onOpenChange={setDeleting}
          option={option}
          label={optionLabel(option)}
          onDeleted={() => navigate(paths.node(option.node))}
        />
      ) : null}
    </div>
  );
}

function useOption(id: number) {
  return useQuery({
    queryKey: [...missionKeys.options(), 'detail', id],
    queryFn: () => getMissionOption(id),
    enabled: !Number.isNaN(id) && id > 0,
    // Consumers check isError and render inline so a fetch failure doesn't
    // nuke the whole drill-down view.
  });
}

function optionDraftFromOption(o: MissionOption) {
  return {
    order: o.order,
    option_kind: o.option_kind,
    source_kind: o.source_kind,
    challenge: o.challenge ?? null,
    authored_ic_framing: o.authored_ic_framing ?? '',
    authored_ic_framing_needs_rewrite: o.authored_ic_framing_needs_rewrite ?? false,
    authored_base_risk: o.authored_base_risk ?? 0,
    difficulty_word: o.difficulty_word ?? 'normal',
    authored_check_type: o.authored_check_type ?? null,
    visibility_rule: (o.visibility_rule ?? {}) as PredicateNode,
    encounter_risk_level: o.encounter_risk_level ?? '',
    opens_as_standoff: o.opens_as_standoff ?? false,
    opponent_lines: opponentLineDraftsFromOption(o.opponent_lines),
    opposition_sheet: o.opposition_sheet ?? null,
    opposition_check_type: o.opposition_check_type ?? null,
    required_act: (o.required_act ?? '') as '' | (typeof EXTERNAL_ACTS)[number]['value'],
  };
}

type OptionDraft = ReturnType<typeof optionDraftFromOption>;

function optionPatchPayload(draft: OptionDraft, leaves: PredicateLeaf[] | undefined) {
  const isCheck = draft.option_kind === 'check';
  const isContest = draft.option_kind === 'contest';
  const isChallenge = draft.source_kind === 'challenge';

  return {
    ...draft,
    challenge: isChallenge ? draft.challenge : null,
    // A challenge brings its own ways, risk and text; the server refuses these beside it.
    ...(isChallenge ? { authored_base_risk: 0, authored_ic_framing: '' } : {}),
    // Coerce string-typed leaf params per the catalog before saving.
    visibility_rule: coercePredicate(draft.visibility_rule, leaves ?? []),
    // Non-encounter options cannot carry these fields after a re-kind.
    encounter_risk_level: draft.option_kind === 'encounter' ? draft.encounter_risk_level : '',
    opens_as_standoff: draft.option_kind === 'encounter' ? draft.opens_as_standoff : false,
    opponent_lines:
      draft.option_kind === 'encounter' ? opponentLineDraftsToPayload(draft.opponent_lines) : [],
    // Authored check type is valid only for authored checks and contests.
    authored_check_type: (isCheck && !isChallenge) || isContest ? draft.authored_check_type : null,
    opposition_sheet: isContest ? draft.opposition_sheet : null,
    opposition_check_type: isContest ? draft.opposition_check_type : null,
    // Only an external act carries an act; the server forbids it elsewhere.
    required_act: draft.option_kind === 'external_act' ? draft.required_act : '',
  };
}

function saveButtonText(isPending: boolean) {
  return isPending ? 'Saving…' : 'Save';
}

function optionalSelectId(value: number | null): string {
  return value === null ? 'none' : String(value);
}

/** The level a mission's checks are measured from: the bottom of its range, at least 1 (#5405). */
function missionLevelText(template: Pick<MissionTemplate, 'level_band_min' | 'level_band_max'>) {
  const { level_band_min: min = 1, level_band_max: max = 1 } = template;
  return `${Math.max(1, min)}, the bottom of the range ${min} to ${max}`;
}

function OptionMissionLevel({
  template,
}: {
  template: Pick<MissionTemplate, 'level_band_min' | 'level_band_max'> | undefined;
}) {
  return template ? (
    <div className="md:col-span-2" data-testid="option-mission-level">
      <p className="text-sm font-medium leading-none">Mission level</p>
      <p className="mt-1 text-sm">{missionLevelText(template)}</p>
    </div>
  ) : null;
}

function OptionEditor({
  option,
  template,
}: {
  option: MissionOption;
  template: Pick<MissionTemplate, 'level_band_min' | 'level_band_max'> | undefined;
}) {
  const qc = useQueryClient();
  const leaves = usePredicateLeaves();
  const { data: checkTypes = [] } = useCheckTypeCatalog('', true);
  const { data: challenges = [] } = useChallengeTemplateCatalog(true);
  const { draft, setDraft, dirty, serverChanged, pullFromServer } = useServerDraft(
    option,
    optionDraftFromOption
  );

  // Validate the predicate tree before save — blocks empty leaves, missing
  // required params, and malformed NOT groups so we don't ship a tree that
  // crashes _eligible_templates at evaluate time.
  const ruleErrors = validatePredicate(draft.visibility_rule, leaves.data ?? []);
  const ruleValid = ruleErrors.length === 0;

  const isEncounter = draft.option_kind === 'encounter';
  const isCheck = draft.option_kind === 'check';
  const isContest = draft.option_kind === 'contest';
  const isChallenge = draft.source_kind === 'challenge';

  const mutation = useMutation({
    mutationFn: () => patchMissionOption(option.id, optionPatchPayload(draft, leaves.data)),
    // Re-kinding an option changes what the graph check reports, so refresh all of it.
    onSuccess: () => invalidateGraph(qc),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Option settings</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-4 md:grid-cols-2">
        {serverChanged ? (
          <ServerChangedBanner onPull={pullFromServer} className="md:col-span-2" />
        ) : null}
        <div>
          <Label htmlFor="opt-order">Order</Label>
          <Input
            id="opt-order"
            type="number"
            value={draft.order}
            onChange={(e) => setDraft({ ...draft, order: Number(e.target.value || 0) })}
          />
        </div>
        <div>
          <Label htmlFor="opt-kind">Kind</Label>
          <Select
            value={draft.option_kind}
            onValueChange={(v) => setDraft({ ...draft, option_kind: v as (typeof KINDS)[number] })}
          >
            <SelectTrigger id="opt-kind">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {KINDS.map((k) => (
                <SelectItem key={k} value={k}>
                  {k}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label htmlFor="opt-source">Source</Label>
          <Select
            value={draft.source_kind}
            onValueChange={(v) =>
              setDraft({
                ...draft,
                source_kind: v as (typeof SOURCES)[number],
                // Every way over a challenge is rolled.
                option_kind: v === 'challenge' ? 'check' : draft.option_kind,
              })
            }
          >
            <SelectTrigger id="opt-source">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SOURCES.map((s) => (
                <SelectItem key={s} value={s}>
                  {s}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {isChallenge ? (
          <div>
            <Label htmlFor="opt-challenge">Challenge</Label>
            <Select
              value={optionalSelectId(draft.challenge)}
              onValueChange={(v) =>
                setDraft({ ...draft, challenge: v === 'none' ? null : Number(v) })
              }
            >
              <SelectTrigger id="opt-challenge">
                <SelectValue placeholder="Select a challenge" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unset</SelectItem>
                {challenges.map((c) => (
                  <SelectItem key={c.id} value={String(c.id)}>
                    {c.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        {/* Base risk is a CHECK-only field - it hides for BRANCH and ENCOUNTER
            the same way (an encounter's risk comes from encounter_risk_level). */}
        {isCheck && !isChallenge ? (
          <div>
            <Label htmlFor="opt-risk">Base risk</Label>
            <Input
              id="opt-risk"
              type="number"
              value={draft.authored_base_risk}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  authored_base_risk: Number(e.target.value || 0),
                })
              }
            />
          </div>
        ) : null}
        {/* An AUTHORED CHECK reads its difficulty word at the mission's level (#5405). */}
        {isCheck && !isChallenge ? (
          <>
            <OptionMissionLevel template={template} />
            <div className="space-y-1 md:col-span-2">
              <p className="text-sm font-medium leading-none">Difficulty</p>
              <DifficultyWordPicker
                value={draft.difficulty_word}
                onChange={(key) =>
                  setDraft({ ...draft, difficulty_word: key as OptionDraft['difficulty_word'] })
                }
                showGap={false}
              />
            </div>
          </>
        ) : null}
        {/* authored_check_type resolves an AUTHORED CHECK or a CONTEST (#3568). */}
        {(isCheck && !isChallenge) || isContest ? (
          <div>
            <Label htmlFor="opt-check-type">Check type</Label>
            <Select
              value={optionalSelectId(draft.authored_check_type)}
              onValueChange={(v) =>
                setDraft({
                  ...draft,
                  authored_check_type: v === 'none' ? null : Number(v),
                })
              }
            >
              <SelectTrigger id="opt-check-type">
                <SelectValue placeholder="Select a check type" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unset</SelectItem>
                {checkTypes.map((c) => (
                  <SelectItem key={c.id} value={String(c.id)}>
                    {c.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        {isContest ? (
          <div>
            <Label htmlFor="opt-opposition-sheet">Opposition sheet id</Label>
            <Input
              id="opt-opposition-sheet"
              type="number"
              min={1}
              value={draft.opposition_sheet ?? ''}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  opposition_sheet: e.target.value === '' ? null : Number(e.target.value),
                })
              }
            />
          </div>
        ) : null}
        {isContest ? (
          <div>
            <Label htmlFor="opt-opposition-check-type">Opposition check type</Label>
            <Select
              value={optionalSelectId(draft.opposition_check_type)}
              onValueChange={(v) =>
                setDraft({
                  ...draft,
                  opposition_check_type: v === 'none' ? null : Number(v),
                })
              }
            >
              <SelectTrigger id="opt-opposition-check-type">
                <SelectValue placeholder="Select a check type" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unset</SelectItem>
                {checkTypes.map((c) => (
                  <SelectItem key={c.id} value={String(c.id)}>
                    {c.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        {draft.option_kind === 'external_act' ? (
          <div>
            <Label htmlFor="opt-required-act">Act</Label>
            <Select
              value={draft.required_act || 'none'}
              onValueChange={(v) =>
                setDraft({
                  ...draft,
                  required_act: v === 'none' ? '' : (v as (typeof EXTERNAL_ACTS)[number]['value']),
                })
              }
            >
              <SelectTrigger id="opt-required-act">
                <SelectValue placeholder="Select an act" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unset</SelectItem>
                {EXTERNAL_ACTS.map((a) => (
                  <SelectItem key={a.value} value={a.value}>
                    {a.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        {isEncounter ? (
          <div>
            <Label htmlFor="opt-encounter-risk">Encounter risk level</Label>
            <Select
              value={draft.encounter_risk_level || 'none'}
              onValueChange={(v) =>
                setDraft({
                  ...draft,
                  encounter_risk_level: v === 'none' ? '' : (v as (typeof RISK_LEVELS)[number]),
                })
              }
            >
              <SelectTrigger id="opt-encounter-risk">
                <SelectValue placeholder="Select a risk level" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="none">Unset</SelectItem>
                {RISK_LEVELS.map((r) => (
                  <SelectItem key={r} value={r}>
                    {r}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        {isEncounter ? (
          <div className="flex items-center gap-2">
            <Switch
              id="opt-opens-as-standoff"
              checked={draft.opens_as_standoff}
              onCheckedChange={(v) => setDraft({ ...draft, opens_as_standoff: v })}
            />
            <Label htmlFor="opt-opens-as-standoff">Opens as a standoff</Label>
          </div>
        ) : null}
        {isChallenge ? null : (
          <div className="md:col-span-2">
            <Label htmlFor="opt-framing">IC framing</Label>
            <Textarea
              id="opt-framing"
              value={draft.authored_ic_framing}
              onChange={(e) => setDraft({ ...draft, authored_ic_framing: e.target.value })}
              rows={3}
            />
          </div>
        )}
        <div className="flex items-center gap-2">
          <Switch
            id="opt-needs-rewrite"
            checked={draft.authored_ic_framing_needs_rewrite}
            onCheckedChange={(v) => setDraft({ ...draft, authored_ic_framing_needs_rewrite: v })}
          />
          <Label htmlFor="opt-needs-rewrite">Framing needs rewrite</Label>
        </div>
        {isEncounter ? (
          <div className="border-t pt-3 md:col-span-2">
            <OpponentLinesEditor
              lines={draft.opponent_lines}
              onChange={(lines) => setDraft({ ...draft, opponent_lines: lines })}
              rowErrors={undefined}
              showPlacement
            />
          </div>
        ) : null}
        <div className="border-t pt-3 md:col-span-2">
          <PredicateBuilder
            label="Visibility rule"
            value={draft.visibility_rule}
            onChange={(next) => setDraft({ ...draft, visibility_rule: next })}
          />
        </div>
        {!ruleValid && dirty ? (
          <div
            className="rounded border border-destructive/60 bg-destructive/10 px-3 py-2 text-sm text-destructive md:col-span-2"
            data-testid="visibility-rule-errors"
          >
            <div className="font-medium">Visibility rule is not safe to save:</div>
            <ul className="list-inside list-disc">
              {ruleErrors.map((err) => (
                <li key={err}>{err}</li>
              ))}
            </ul>
          </div>
        ) : null}
        {mutation.error ? (
          <div className="text-sm text-destructive md:col-span-2" data-testid="option-save-error">
            {String(mutation.error.message)}
          </div>
        ) : null}
        <div className="flex items-center justify-end gap-2 md:col-span-2">
          <Button
            onClick={() => mutation.mutate()}
            disabled={!dirty || !ruleValid || mutation.isPending}
          >
            {saveButtonText(mutation.isPending)}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
