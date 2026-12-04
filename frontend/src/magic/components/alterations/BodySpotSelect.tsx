/** The "Spot on the body" picker for a Mage Scar (#5403). Blank means no spot is picked. */

import { Label } from '@/components/ui/label';
import { BODY_REGIONS, humanizeRegion } from '@/inventory/humanizeRegionLayer';
import type { BodyRegion } from '@/inventory/types';

interface BodySpotSelectProps {
  id: string;
  value: BodyRegion | '';
  onChange: (value: BodyRegion | '') => void;
}

export function BodySpotSelect({ id, value, onChange }: BodySpotSelectProps) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>Spot on the body</Label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value as BodyRegion | '')}
        className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring"
      >
        <option value="">No spot</option>
        {BODY_REGIONS.map((region) => (
          <option key={region} value={region}>
            {humanizeRegion(region)}
          </option>
        ))}
      </select>
    </div>
  );
}
