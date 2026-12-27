/**
 * AttachFacetDialog — modal for attaching a facet to an item instance.
 *
 * The quality of the attached facet is determined server-side by the
 * crafter's Enchanting skill — the player selects only which facet to attach.
 *
 * Current facets on the item are displayed as removable chips so the player
 * can see (and remove) what is already applied before attaching more.
 */

import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { toast } from 'sonner';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { FacetPicker } from '@/magic/components/FacetPicker';
import { useFacets } from '@/character-creation/queries';
import {
  itemFacetKeys,
  useCraftAttachFacet,
  useCraftingQuote,
  useItemFacets,
  useRemoveItemFacet,
} from '../hooks/useItemFacets';
import { CraftingQuotePanel } from './CraftingQuotePanel';

interface AttachFacetDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  itemInstanceId: number;
}

export function AttachFacetDialog({ open, onOpenChange, itemInstanceId }: AttachFacetDialogProps) {
  const [selectedFacetId, setSelectedFacetId] = useState('');
  const [chosenOptional, setChosenOptional] = useState<number[]>([]);

  const qc = useQueryClient();
  const facetsQuery = useFacets();
  const itemFacetsQuery = useItemFacets(itemInstanceId);
  const craftMutation = useCraftAttachFacet(itemInstanceId);
  const removeMutation = useRemoveItemFacet(itemInstanceId);

  const selectedFacetIdNum = selectedFacetId ? Number(selectedFacetId) : undefined;
  const quoteQuery = useCraftingQuote(itemInstanceId, selectedFacetIdNum);

  // Repairing the room's Lab station from LabStationStatusCard changes
  // affordability but lives under a separate cache key
  // (["crafting-quote", itemInstanceId, facetId]) that useRepairLabStation
  // doesn't know about — invalidate it here on repair so "Attach" reflects
  // the restored durability without the player closing/reopening the dialog
  // (#1234 whole-branch review finding).
  function handleStationRepaired() {
    if (selectedFacetIdNum == null) return;
    qc.invalidateQueries({
      queryKey: itemFacetKeys.quote(itemInstanceId, selectedFacetIdNum),
    }).catch(() => {});
  }

  // Reset selection when the dialog opens.
  useEffect(() => {
    if (open) {
      setSelectedFacetId('');
      setChosenOptional([]);
    }
  }, [open]);

  const selectedFacet = (facetsQuery.data ?? []).find((f) => String(f.id) === selectedFacetId);

  function handleOpenChange(next: boolean) {
    if (craftMutation.isPending) return;
    onOpenChange(next);
  }

  function handleRemoveFacet(facetRowId: number) {
    removeMutation.mutate(facetRowId, {
      onSuccess: () => {
        toast.success('Facet removed.');
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : 'Failed to remove facet.');
      },
    });
  }

  function handleSubmit() {
    if (!selectedFacetId || craftMutation.isPending) return;
    craftMutation.mutate(
      {
        item_instance: itemInstanceId,
        facet: Number(selectedFacetId),
        optional_requirements: chosenOptional.length > 0 ? chosenOptional : undefined,
      },
      {
        onSuccess: (result) => {
          if (result.attached) {
            const parts = [
              `${result.outcome_name}: ${result.quality_tier?.name ?? 'unknown'} quality`,
            ];
            if (result.consequence_label) parts.push(result.consequence_label);
            toast.success(parts.join('. '));
            setSelectedFacetId('');
            setChosenOptional([]);
          } else {
            const failParts = ['The facet was not attached.'];
            if (result.consequence_label) failParts.push(result.consequence_label);
            toast.error(failParts.join(' '));
          }
        },
        onError: (err) => {
          toast.error(err instanceof Error ? err.message : 'Failed to attach facet.');
        },
      }
    );
  }

  const currentFacets = itemFacetsQuery.data ?? [];
  const facetName = (id: number) =>
    facetsQuery.data?.find((facet) => facet.id === id)?.name ?? 'Unknown facet';

  const renderCraftMutation = () => {
    if (craftMutation.isPending) {
      return 'Attaching…';
    }
    if (quoteQuery.data != null && !quoteQuery.data.affordable) {
      return "Can't afford";
    }
    return 'Attach';
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent {...NO_DESCRIPTION} className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Attach Facet</DialogTitle>
        </DialogHeader>

        <div className="grid gap-4">
          {currentFacets.length > 0 && (
            <div className="space-y-1.5">
              <p className="text-sm font-medium">Attached facets</p>
              <ul className="flex flex-wrap gap-2">
                {currentFacets.map((row) => (
                  <li
                    key={row.id}
                    className="flex items-center gap-1 rounded-full bg-muted px-3 py-1 text-sm"
                  >
                    <span>{facetName(row.facet)}</span>
                    {/* Inherent facets are the archetype's own identity (#3776) and the
                        service refuses to detach them, so no remove affordance. */}
                    {!row.is_inherent && (
                      <button
                        type="button"
                        aria-label={`Remove facet ${facetName(row.facet)}`}
                        onClick={() => handleRemoveFacet(row.id)}
                        className="ml-1 opacity-60 hover:opacity-100"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="space-y-1.5">
            <p className="text-sm font-medium">Select a facet to attach</p>
            {selectedFacet ? (
              <div className="flex items-center gap-2 text-sm">
                <span className="rounded-full bg-muted px-3 py-1">{selectedFacet.name}</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setSelectedFacetId('');
                    setChosenOptional([]);
                  }}
                  disabled={craftMutation.isPending}
                >
                  Change
                </Button>
              </div>
            ) : (
              <FacetPicker
                facets={facetsQuery.data}
                label="Choose a facet"
                onPick={(facet) => setSelectedFacetId(String(facet.id))}
              />
            )}
          </div>

          {selectedFacetId && (
            <CraftingQuotePanel
              isLoading={quoteQuery.isLoading}
              quote={quoteQuery.data}
              onStationRepaired={handleStationRepaired}
              chosenOptional={chosenOptional}
              onChosenOptionalChange={setChosenOptional}
            />
          )}
        </div>

        <DialogFooter className="mt-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => handleOpenChange(false)}
            disabled={craftMutation.isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            onClick={handleSubmit}
            disabled={
              !selectedFacetId ||
              craftMutation.isPending ||
              (quoteQuery.data != null && !quoteQuery.data.affordable)
            }
          >
            {renderCraftMutation()}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
