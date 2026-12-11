/**
 * ItemDetailPanel — slide-in side drawer for reading an item.
 *
 * Layout (top to bottom):
 *   - hero image (or initial fallback) with quality color as the left border
 *   - item name + quality tier badge
 *   - markdown description (react-markdown + remark-gfm) in a manual prose wrapper
 *   - stats grid (weight / size / value)
 *   - facet chips (live data from useItemFacets; facetLabels prop accepted but unused)
 *   - actions row (Wear/Remove, Drop, Give, Put in, Deposit, Attach Facet)
 *   - Secure control (container access policy) for containers, #1909
 *
 * Open/close is parent-controlled via `open` + `onOpenChange` (standard
 * shadcn Sheet pattern). Action callbacks are optional — the parent decides
 * which buttons fire which mutations.
 */

import { useState } from 'react';
import { Coins, Eye, Hand, Lock, Package, Sparkles, Trash2, Users, X, Zap } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { Separator } from '@/components/ui/separator';
import { cn } from '@/lib/utils';
import { markdownProse } from '@/lib/markdownProse';
import { CheckLine } from '@/checks/CheckLine';
import { useFacets } from '@/character-creation/queries';
import type { ContainerAccessPolicy, ItemInstance, UseItemResult } from '../types';
import { useItemFacets, useQualityTiers, useRemoveItemFacet } from '../hooks/useItemFacets';
import { useUseItem } from '../hooks/useUseItem';
import { TargetMenu } from '@/game/target-menu/TargetMenu';
import { useDispatchPlayerAction } from '@/combat/queries';
import { AttachFacetDialog } from './AttachFacetDialog';
import { ItemLifecycleControls } from './ItemLifecycleControls';
import { KeepsakeSection } from './KeepsakeSection';

const ACCESS_POLICY_LABELS: Record<ContainerAccessPolicy, string> = {
  open: 'Open',
  friends: 'Friends',
  owner_only: 'Owner only',
};

interface ItemDetailPanelProps {
  /** Item to display. When null the panel renders nothing of substance. */
  item: ItemInstance | null;
  /** Accepted for backward-compat; live facet data is loaded internally. */
  facetLabels?: string[];
  /** True when the parent has determined this item is currently equipped. */
  isEquipped?: boolean;
  /** Character id — required for the Use mutation; optional so existing tests compile. */
  characterId?: number;
  accountId?: number | null;

  // Sheet state
  open: boolean;
  onOpenChange: (open: boolean) => void;

  // Actions — all optional, parent decides what to wire up.
  onWear?: (itemId: number) => void;
  onRemove?: (itemId: number) => void;
  onDrop?: (itemId: number) => void;
  onGive?: (itemId: number) => void;
  onPutIn?: (itemId: number) => void;
  /** Redeem a coin instrument back into the purse (#1909). Renders only when
   * `item.is_currency_instrument`. */
  onDeposit?: (itemId: number) => void;
  /** Owner-only container access-policy control (#1909). Renders only when
   * `item.template?.is_container`. */
  onSetContainerPolicy?: (itemId: number, policy: ContainerAccessPolicy) => void;
}

export function ItemDetailPanel({
  item,
  // facetLabels accepted for backward-compat; live data replaces it internally.
  facetLabels: _facetLabels = [],
  isEquipped = false,
  characterId,
  accountId = null,
  open,
  onOpenChange,
  onWear,
  onRemove,
  onDrop,
  onGive,
  onPutIn,
  onDeposit,
  onSetContainerPolicy,
}: ItemDetailPanelProps) {
  // Hooks must be called unconditionally — pass item?.id (undefined when null)
  // which is already enabled-guarded inside useItemFacets.
  const itemFacetsQuery = useItemFacets(item?.id);
  const facetsQuery = useFacets();
  const tiersQuery = useQualityTiers();

  const [attachOpen, setAttachOpen] = useState(false);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="flex w-full flex-col gap-0 overflow-y-auto p-0 sm:max-w-md"
      >
        {item ? (
          <>
            <ItemContent
              key={item.id}
              item={item}
              itemFacetsQuery={itemFacetsQuery}
              facetsQuery={facetsQuery}
              tiersQuery={tiersQuery}
              isEquipped={isEquipped}
              characterId={characterId}
              accountId={accountId}
              onWear={onWear}
              onRemove={onRemove}
              onDrop={onDrop}
              onGive={onGive}
              onPutIn={onPutIn}
              onDeposit={onDeposit}
              onSetContainerPolicy={onSetContainerPolicy}
              onAttachFacet={() => setAttachOpen(true)}
            />
            <AttachFacetDialog
              open={attachOpen}
              onOpenChange={setAttachOpen}
              itemInstanceId={item.id}
            />
            <div className="border-t px-6 py-4">
              <ItemLifecycleControls item={item} onRecycled={() => onOpenChange(false)} />
            </div>
          </>
        ) : (
          <SheetHeader className="p-6">
            <SheetTitle>No item selected</SheetTitle>
            <SheetDescription>Choose an item to inspect its details.</SheetDescription>
          </SheetHeader>
        )}
      </SheetContent>
    </Sheet>
  );
}

interface ItemFacetRow {
  id: number;
  item_instance: number;
  facet: number;
  /** Stamped from the template at creation (#3776); the API refuses to detach it. */
  is_inherent: boolean;
  attachment_quality_tier: number;
  applied_by_account: number | null;
  applied_at: string;
}

interface FacetRecord {
  id: number;
  name: string;
}

interface QualityTierRecord {
  id: number;
  name: string;
  color_hex: string;
}

interface ItemContentProps {
  item: ItemInstance;
  itemFacetsQuery: { data?: ItemFacetRow[] };
  facetsQuery: { data?: FacetRecord[] };
  tiersQuery: { data?: QualityTierRecord[] };
  isEquipped: boolean;
  characterId?: number;
  accountId: number | null;
  onWear?: (itemId: number) => void;
  onRemove?: (itemId: number) => void;
  onDrop?: (itemId: number) => void;
  onGive?: (itemId: number) => void;
  onPutIn?: (itemId: number) => void;
  onDeposit?: (itemId: number) => void;
  onSetContainerPolicy?: (itemId: number, policy: ContainerAccessPolicy) => void;
  onAttachFacet: () => void;
}

function ItemContent({
  item,
  itemFacetsQuery,
  facetsQuery,
  tiersQuery,
  isEquipped,
  characterId,
  accountId,
  onWear,
  onRemove,
  onDrop,
  onGive,
  onPutIn,
  onDeposit,
  onSetContainerPolicy,
  onAttachFacet,
}: ItemContentProps) {
  const tier = item.quality_tier;
  const tierColor = tier?.color_hex || '';
  const tintedBackground = tierColor ? `${tierColor}20` : undefined;
  const initial = item.display_name.trim().charAt(0).toUpperCase() || '?';

  const removeMutation = useRemoveItemFacet(item.id);

  // characterId is optional on the panel; ?? -1 mirrors useInventory's sentinel.
  // Use is only rendered when item.is_usable, and real renders always supply characterId.
  const useMutation = useUseItem(characterId ?? -1);
  const [useResult, setUseResult] = useState<UseItemResult | null>(null);
  const { mutateAsync: dispatchStudy, isPending: isStudyPending } = useDispatchPlayerAction(
    characterId ?? -1
  );
  const [studyNote, setStudyNote] = useState<string | null>(null);

  // Study the thing for its credits and enchantments (#5423), on the one roll a scene gives.
  function handleStudy() {
    dispatchStudy({
      ref: { backend: 'registry', registry_key: 'study_item' },
      kwargs: { menu_target: { kind: 'items', target_id: item.id } },
    })
      .then((result) => setStudyNote(result.message ?? null))
      .catch((err: unknown) => {
        toast.error(err instanceof Error ? err.message : 'Failed to study the item.');
      });
  }
  const isConsumable = item.template?.is_consumable ?? false;
  const useDisabled = useMutation.isPending || (isConsumable && item.charges <= 0);

  function handleUse() {
    useMutation.mutate(item.id, {
      onSuccess: (result) => {
        setUseResult(result);
      },
      onError: (err) => {
        setUseResult(null);
        toast.error(err instanceof Error ? err.message : 'Failed to use item.');
      },
    });
  }

  const liveFacets = itemFacetsQuery.data ?? [];
  const facetMap = new Map<number, FacetRecord>((facetsQuery.data ?? []).map((f) => [f.id, f]));
  const tierMap = new Map<number, QualityTierRecord>((tiersQuery.data ?? []).map((t) => [t.id, t]));

  function handleRemoveFacet(rowId: number) {
    removeMutation.mutate(rowId, {
      onSuccess: () => {
        toast.success('Facet removed.');
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : 'Failed to remove facet.');
      },
    });
  }

  // Takes the result rather than closing over `useResult`: the call site sits
  // inside a `{useResult && ...}` guard, and that narrowing does not reach a
  // closure declared above it.
  const renderUseOutcome = (result: NonNullable<typeof useResult>) => {
    if (!isConsumable) {
      return 'Used.';
    }
    return result.destroyed
      ? 'Consumed: last charge spent.'
      : `Used: ${result.charges_remaining} charge(s) remaining.`;
  };

  return (
    <>
      <div className="flex flex-col gap-4 p-6 pb-4">
        <div
          style={tierColor ? { borderLeftColor: tierColor } : undefined}
          className="mx-auto flex aspect-square w-full max-w-[280px] items-center justify-center overflow-hidden rounded-lg border border-l-[3px] bg-muted"
        >
          {item.display_image_url ? (
            <img
              src={item.display_image_url}
              alt={item.display_name}
              className="h-full w-full object-cover"
            />
          ) : (
            <span data-fallback-initial className="text-6xl font-bold text-muted-foreground">
              {initial}
            </span>
          )}
        </div>

        <SheetHeader className="space-y-2 text-left">
          {accountId !== null && characterId !== undefined ? (
            <>
              <SheetTitle className="sr-only">{item.display_name}</SheetTitle>
              <TargetMenu
                partition={`account-${accountId}`}
                actorId={characterId}
                target={{ kind: 'items', target_id: item.id }}
              >
                <button
                  type="button"
                  aria-label={`Item actions for ${item.display_name}`}
                  className="text-left text-2xl font-bold text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {item.display_name}
                </button>
              </TargetMenu>
            </>
          ) : (
            <SheetTitle className="text-2xl font-bold">{item.display_name}</SheetTitle>
          )}
          <div className="flex items-center gap-2">
            {tier?.name && (
              <Badge
                variant="outline"
                style={tintedBackground ? { backgroundColor: tintedBackground } : undefined}
                className="border-transparent"
              >
                {tier.name}
              </Badge>
            )}
            {isEquipped && (
              <Badge variant="secondary" className="text-xs">
                Worn
              </Badge>
            )}
          </div>
          {/* SheetDescription required for Radix a11y; description content lives below */}
          <SheetDescription className="sr-only">
            Detailed view of {item.display_name}
          </SheetDescription>
        </SheetHeader>
      </div>

      <Separator />

      <div className="flex flex-col gap-6 p-6">
        {item.display_description && (
          <div className={cn('max-w-none text-base leading-relaxed', markdownProse)}>
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{item.display_description}</ReactMarkdown>
          </div>
        )}

        {item.crafted_provenance && (
          <p className="text-sm text-muted-foreground" data-testid="item-credits">
            {item.crafted_provenance}
          </p>
        )}

        <StatsGrid item={item} />

        {item.carries.length > 0 && (
          <div className="flex flex-col gap-0.5 text-sm font-medium" data-testid="item-carries">
            {item.carries.map((name) => (
              <p key={name}>Carries {name}</p>
            ))}
          </div>
        )}

        {liveFacets.length > 0 && (
          <div className="flex flex-col gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Facets
            </h4>
            <div className="flex flex-wrap gap-1.5">
              {liveFacets.map((row) => {
                const facetRecord = facetMap.get(row.facet);
                const facetLabel = facetRecord?.name ?? `Facet #${row.facet}`;
                const tierRecord = tierMap.get(row.attachment_quality_tier);
                const dotColor = tierRecord?.color_hex;
                return (
                  <span
                    key={row.id}
                    className="flex items-center gap-1 rounded-full bg-muted px-2.5 py-0.5 text-xs text-muted-foreground"
                  >
                    {dotColor && (
                      <span
                        aria-hidden="true"
                        className="inline-block h-2 w-2 flex-shrink-0 rounded-full"
                        style={{ backgroundColor: dotColor }}
                      />
                    )}
                    {facetLabel}
                    {/* Inherent facets are the archetype's own identity (#3776) and the
                        service refuses to detach them, so no remove affordance. */}
                    {!row.is_inherent && (
                      <button
                        type="button"
                        aria-label={`Remove facet ${row.facet}`}
                        onClick={() => handleRemoveFacet(row.id)}
                        className="ml-0.5 opacity-60 hover:opacity-100"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    )}
                  </span>
                );
              })}
            </div>
          </div>
        )}

        {characterId !== undefined && <KeepsakeSection item={item} characterId={characterId} />}
      </div>

      {studyNote && (
        <div
          data-testid="study-result"
          className="mx-4 mb-2 whitespace-pre-wrap rounded-md border bg-muted/40 p-3 text-sm text-foreground"
        >
          {studyNote}
        </div>
      )}

      {useResult && (
        <div
          data-testid="use-result"
          className="mx-4 mb-2 rounded-md border bg-muted/40 p-3 text-sm text-foreground"
        >
          {renderUseOutcome(useResult)}
          {useResult.check_line ? (
            <div className="mb-2">
              <CheckLine
                line={useResult.check_line}
                who={useResult.check_line.roller_name || 'You'}
                isMine={false}
              />
            </div>
          ) : null}
          {useResult.applied_effect_count > 0 && (
            <span className="ml-1 text-muted-foreground">
              {useResult.applied_effect_count} effect(s) applied.
            </span>
          )}
        </div>
      )}

      <div className="mt-auto border-t bg-muted/30 p-4">
        <div className="flex flex-wrap items-center gap-2">
          {item.is_usable && (
            <Button
              size="sm"
              variant="default"
              onClick={handleUse}
              disabled={useDisabled}
              title={isConsumable && item.charges <= 0 ? 'No uses left' : undefined}
            >
              <Zap className="mr-1.5 h-3.5 w-3.5" />
              Use
            </Button>
          )}
          {isEquipped ? (
            <Button size="sm" variant="default" onClick={() => onRemove?.(item.id)}>
              Remove
            </Button>
          ) : (
            <Button size="sm" variant="default" onClick={() => onWear?.(item.id)}>
              Wear
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => onDrop?.(item.id)}>
            <Trash2 className="mr-1.5 h-3.5 w-3.5" />
            Drop
          </Button>
          <Button size="sm" variant="outline" onClick={() => onGive?.(item.id)}>
            <Users className="mr-1.5 h-3.5 w-3.5" />
            Give
          </Button>
          <Button size="sm" variant="outline" onClick={() => onPutIn?.(item.id)}>
            <Package className="mr-1.5 h-3.5 w-3.5" />
            Put in
          </Button>
          {item.is_currency_instrument && (
            <Button size="sm" variant="outline" onClick={() => onDeposit?.(item.id)}>
              <Coins className="mr-1.5 h-3.5 w-3.5" />
              Deposit
            </Button>
          )}
          {characterId !== undefined && (
            <Button size="sm" variant="outline" onClick={handleStudy} disabled={isStudyPending}>
              <Eye className="mr-1.5 h-3.5 w-3.5" />
              Study
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={onAttachFacet}>
            <Sparkles className="mr-1.5 h-3.5 w-3.5" />
            Attach Facet
          </Button>
        </div>

        {item.template?.is_container && onSetContainerPolicy && (
          <div className="mt-3 flex items-center gap-2">
            <Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
            <label htmlFor="container-access-policy" className="shrink-0 text-xs font-medium">
              Secure
            </label>
            <Select
              value={item.access_policy}
              onValueChange={(value) =>
                onSetContainerPolicy(item.id, value as ContainerAccessPolicy)
              }
            >
              <SelectTrigger id="container-access-policy" className="h-8 flex-1 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(ACCESS_POLICY_LABELS) as ContainerAccessPolicy[]).map((policy) => (
                  <SelectItem key={policy} value={policy}>
                    {ACCESS_POLICY_LABELS[policy]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
      </div>
    </>
  );
}

interface StatsGridProps {
  item: ItemInstance;
}

function StatsGrid({ item }: StatsGridProps) {
  const template = item.template;
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
      <Stat label="Weight" value={template?.weight ?? '-'} />
      <Stat label="Size" value={template ? String(template.size) : '-'} />
      <Stat label="Value" value={template ? String(template.value) : '-'} />
      {item.quantity > 1 && <Stat label="Quantity" value={String(item.quantity)} />}
      {item.charges > 0 && <Stat label="Charges" value={String(item.charges)} />}
    </div>
  );
}

interface StatProps {
  label: string;
  value: string;
}

function Stat({ label, value }: StatProps) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="flex items-center gap-1.5 text-muted-foreground">
        <Hand className="h-3 w-3 opacity-60" aria-hidden="true" />
        {label}
      </span>
      <span className="font-medium text-foreground">{value}</span>
    </div>
  );
}
