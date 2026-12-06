import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { WhitelistManager } from './WhitelistManager';
import { BlacklistManager } from './BlacklistManager';
import { useUpsertCategoryRule, useDeleteCategoryRule } from '../queries';
import {
  ASKING_MODE_ORDER,
  INHERIT_VALUE,
  MODE_ORDER,
  findNearestRule,
  modeLabel,
  resolveEffectiveMode,
  type ConsentMode,
} from '../consentModes';
import type { SocialConsentCategory, SocialConsentCategoryRule } from '../types';

interface Props {
  tenureId: number;
  preferenceId: number;
  category: SocialConsentCategory;
  rule: SocialConsentCategoryRule | undefined;
  /** All categories keyed by id — used to resolve the inherited mode up the parent chain. */
  categoriesById: Map<number, SocialConsentCategory>;
  /** This player's rules keyed by category id — for the inheritance walk. */
  ruleByCategoryId: Map<number, SocialConsentCategoryRule>;
  /** ConsentMode value → pros/cons guidance copy (from the modes endpoint). */
  guidanceByMode: Map<string, string>;
  /** Nesting depth (0 = root) — drives the left indent of a child row. */
  depth: number;
}

export function CategoryConsentRow({
  tenureId,
  preferenceId,
  category,
  rule,
  categoriesById,
  ruleByCategoryId,
  guidanceByMode,
  depth,
}: Props) {
  const upsertRule = useUpsertCategoryRule();
  const deleteRule = useDeleteCategoryRule();

  // No rule of my own = inherit from the parent chain (the Select shows "Inherit …").
  const selectValue: string = rule?.mode ?? INHERIT_VALUE;
  // The mode that actually governs this category right now — the explicit rule, or the
  // resolved inherited mode. Drives which manager (whitelist/blacklist) to show + the copy.
  const effectiveMode: ConsentMode =
    rule?.mode ?? resolveEffectiveMode(category.id, categoriesById, ruleByCategoryId);
  // A player rule on a group above this one is what applies when this group has no rule of
  // its own; with no rule anywhere on the chain the group's own default applies (#5412).
  const ruleAbove =
    rule == null ? findNearestRule(category.id, categoriesById, ruleByCategoryId) : undefined;
  // A category that asks before acting (a makeover, #4187) offers Ask me / Always allow /
  // Never in place of the social-action modes, and both person lists always apply.
  const asking = Boolean(category.asks_before_acting);
  const modeOrder = asking ? ASKING_MODE_ORDER : MODE_ORDER;
  const label = (mode: ConsentMode) => modeLabel(mode, asking);

  function handleModeChange(value: string) {
    if (value === INHERIT_VALUE) {
      if (rule?.id) {
        deleteRule.mutate({ id: rule.id, preferenceId });
      }
      // No rule yet → already inheriting; nothing to do.
    } else {
      upsertRule.mutate({
        preference: preferenceId,
        category: category.id,
        mode: value as ConsentMode,
      });
    }
  }

  // With no player rule on the chain the option names the group's own default; with a rule
  // above, it names the mode that rule hands down.
  const inheritOptionLabel = ruleAbove
    ? `Inherit from parent (${label(effectiveMode)})`
    : `Default (${label(effectiveMode)})`;

  return (
    <div className="space-y-2" style={{ marginLeft: depth * 20 }} data-testid="category-row">
      <div className="flex items-center justify-between gap-3">
        <div className="space-y-0.5">
          <p className="font-medium">{category.name}</p>
          {category.description ? (
            <p className="text-sm text-muted-foreground">{category.description}</p>
          ) : null}
          {ruleAbove ? (
            <p className="text-xs italic text-muted-foreground">
              Inheriting {label(effectiveMode)} from “{ruleGroupName(ruleAbove, categoriesById)}”.
            </p>
          ) : null}
        </div>
        <Select
          value={selectValue}
          onValueChange={handleModeChange}
          disabled={upsertRule.isPending || deleteRule.isPending}
        >
          <SelectTrigger className="w-64 shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={INHERIT_VALUE}>{inheritOptionLabel}</SelectItem>
            {modeOrder.map((mode) => (
              <SelectItem key={mode} value={mode}>
                {label(mode)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {guidanceByMode.get(effectiveMode) ? (
        <p className="text-xs text-muted-foreground">{guidanceByMode.get(effectiveMode)}</p>
      ) : null}
      {/* Allowlist / friends / rivals all consult the whitelist (friends & mutual rivals
          auto-pass), keyed off the EFFECTIVE mode so an inherited allowlist still surfaces
          its whitelist manager. The blacklist refuses in every mode (#5412), so its manager
          always shows: a player can see and undo a "deny and blacklist". */}
      {asking ? (
        <>
          {/* PLACEHOLDER (agent-drafted player-facing copy, #4187). */}
          <p className="text-xs text-muted-foreground">
            People on your allow list skip the ask; people on your blacklist are refused.
          </p>
          <WhitelistManager tenureId={tenureId} categoryId={category.id} />
          <BlacklistManager tenureId={tenureId} categoryId={category.id} />
        </>
      ) : (
        <>
          {(effectiveMode === 'allowlist' ||
            effectiveMode === 'friends_whitelist' ||
            effectiveMode === 'rivals') && (
            <WhitelistManager tenureId={tenureId} categoryId={category.id} />
          )}
          <BlacklistManager tenureId={tenureId} categoryId={category.id} />
        </>
      )}
    </div>
  );
}

function ruleGroupName(
  rule: SocialConsentCategoryRule,
  categoriesById: Map<number, SocialConsentCategory>
): string {
  return categoriesById.get(rule.category)?.name ?? 'default';
}
