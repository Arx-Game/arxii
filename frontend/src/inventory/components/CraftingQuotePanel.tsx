/**
 * CraftingQuotePanel — cost / materials / check / skill-cap / failure-risk summary for a
 * crafting quote. Each material is a row: "1× Fire Primum, Common or better" and what the
 * crafter holds that counts; an optional one is a box she ticks to bring it (#5125).
 *
 * Shared by AttachFacetDialog (facet/style attach) and CreateItemDialog (mint),
 * which quote through the same build_crafting_quote seam (#1031, #2240).
 */

import { LabelParts } from '@/components/LabelParts';

import type { CraftingQuote } from '../api';

type QuoteMaterial = CraftingQuote['costs']['materials'][number];

/** "1× Fire Primum, Common or better (optional)". */
function materialLabel(mat: QuoteMaterial): string {
  const floor = mat.min_quality_name ? `, ${mat.min_quality_name} or better` : '';
  const optional = mat.is_optional ? ' (optional)' : '';
  return `${mat.quantity_required}× ${mat.name}${floor}${optional}`;
}
import { LabStationStatusCard } from './LabStationStatusCard';

const CONSUMPTION_LABELS: Record<string, string> = {
  none: 'nothing lost',
  partial: 'some materials and effort lost',
  full: 'all materials and effort lost',
};

/** The stacks a requirement draws on when the crafter picks none: plainest first, until
 * there is enough (#6158). The server applies the same rule. */
function plainestPicks(mat: QuoteMaterial): number[] {
  const picks: number[] = [];
  let have = 0;
  for (const choice of mat.choices) {
    if (have >= mat.quantity_required) break;
    picks.push(choice.id);
    have += choice.quantity;
  }
  return picks;
}

/** Tick boxes for the held stacks a requirement may draw on; nothing when there is no
 * choice to make. */
function MaterialChoices({
  mat,
  picked = plainestPicks(mat),
  onPick,
}: {
  mat: QuoteMaterial;
  picked?: number[];
  onPick: (ids: number[]) => void;
}) {
  if (mat.choices.length < 2) return null;
  return (
    <ul className="space-y-1 pl-4" data-testid="material-choices">
      {mat.choices.map((choice) => (
        <li key={choice.id}>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={picked.includes(choice.id)}
              disabled={picked.length === 1 && picked[0] === choice.id}
              onChange={(e) =>
                onPick(
                  e.target.checked
                    ? [...picked, choice.id]
                    : picked.filter((id) => id !== choice.id)
                )
              }
            />
            {choice.name}
            <span className="text-muted-foreground">have {choice.quantity}</span>
          </label>
        </li>
      ))}
    </ul>
  );
}

interface CraftingQuotePanelProps {
  isLoading: boolean;
  quote: CraftingQuote | undefined;
  /** Forwarded to `LabStationStatusCard` — invalidate the caller's quote cache on repair. */
  onStationRepaired?: () => void;
  /** Pks of the optional materials the crafter has ticked (#5125). */
  chosenOptional?: number[];
  /** Present when the dialog lets the crafter bring optional materials. */
  onChosenOptionalChange?: (next: number[]) => void;
  /** Stacks the crafter picked, by requirement pk; a requirement left out uses the plainest. */
  pickedMaterials?: Record<number, number[]>;
  /** Present when the dialog lets the crafter pick what the piece is made of (#6158). */
  onPickMaterials?: (next: Record<number, number[]>) => void;
}

export function CraftingQuotePanel({
  isLoading,
  quote,
  onStationRepaired,
  chosenOptional = [],
  onChosenOptionalChange,
  pickedMaterials = {},
  onPickMaterials,
}: CraftingQuotePanelProps) {
  if (isLoading) {
    return <p className="text-xs text-muted-foreground">Loading cost estimate…</p>;
  }
  if (!quote) return null;

  const { costs, affordable, max_quality_tier, minimum_quality_tier, failure_risk } = quote;

  const costParts: string[] = [];
  if (costs.action_points > 0) {
    costParts.push(`${costs.action_points_have}/${costs.action_points} AP`);
  }
  if (costs.anima > 0) {
    costParts.push(`${costs.anima_have}/${costs.anima} Anima`);
  }
  const requiredMaterials = costs.materials.filter((mat) => !mat.is_optional);
  const optionalMaterials = onChosenOptionalChange
    ? costs.materials.filter((mat) => mat.is_optional)
    : [];

  return (
    <div
      className="space-y-1 rounded-md border bg-muted/40 px-3 py-2 text-sm"
      data-testid="crafting-quote-panel"
    >
      {costParts.length > 0 && (
        <p>
          <span className="font-medium">Costs:</span>{' '}
          <LabelParts className={affordable ? '' : 'text-destructive'}>{costParts}</LabelParts>
        </p>
      )}
      {requiredMaterials.length > 0 && (
        <ul className="space-y-1" data-testid="required-materials">
          {requiredMaterials.map((mat) => (
            <li key={mat.requirement_id}>
              <div className="flex items-center justify-between gap-2">
                <span>{materialLabel(mat)}</span>
                <span
                  className={
                    mat.have < mat.quantity_required ? 'text-destructive' : 'text-muted-foreground'
                  }
                >
                  have {mat.have}
                </span>
              </div>
              {onPickMaterials && (
                <MaterialChoices
                  mat={mat}
                  picked={pickedMaterials[mat.requirement_id]}
                  onPick={(ids) =>
                    onPickMaterials({ ...pickedMaterials, [mat.requirement_id]: ids })
                  }
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {optionalMaterials.length > 0 && onChosenOptionalChange && (
        <ul className="space-y-1" data-testid="optional-materials">
          {optionalMaterials.map((mat) => {
            const checked = chosenOptional.includes(mat.requirement_id);
            return (
              <li key={mat.requirement_id}>
                <label className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={mat.have < mat.quantity_required}
                      onChange={() =>
                        onChosenOptionalChange(
                          checked
                            ? chosenOptional.filter((id) => id !== mat.requirement_id)
                            : [...chosenOptional, mat.requirement_id]
                        )
                      }
                    />
                    {materialLabel(mat)}
                  </span>
                  <span className="text-muted-foreground">have {mat.have}</span>
                </label>
              </li>
            );
          })}
        </ul>
      )}
      {quote.check_name && (
        <p>
          <span className="font-medium">Check:</span> {quote.check_name}
        </p>
      )}
      {max_quality_tier != null ? (
        <p>
          <span className="font-medium">Skill cap:</span> {max_quality_tier.name}
        </p>
      ) : (
        <p className="text-muted-foreground">No skill cap</p>
      )}
      {minimum_quality_tier != null && (
        <p>
          <span className="font-medium">Minimum quality:</span> {minimum_quality_tier.name}
        </p>
      )}
      {failure_risk.length > 0 && (
        <p>
          <span className="font-medium">On failure:</span>{' '}
          {failure_risk
            .map((r) => r.label ?? CONSUMPTION_LABELS[r.cost_consumption] ?? r.cost_consumption)
            .join(', ')}
        </p>
      )}
      {quote.station_status && (
        <LabStationStatusCard
          featureInstanceId={quote.station_status.feature_instance_id}
          onRepaired={onStationRepaired}
        />
      )}
    </div>
  );
}
