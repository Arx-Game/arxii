/**
 * MageScarLookCard (#5403): where one resolved Mage Scar sits on the body, and what a magical
 * sight reads of it. Saved through POST mage-scars/<id>/look/. A scar that does not mark the
 * body has no spot to pick.
 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import type { BodyRegion } from '@/inventory/types';
import { extractErrorMessage } from '@/lib/errors';
import { useSetMageScarLook } from '../../queries';
import type { MageScar } from '../../types';
import { BodySpotSelect } from './BodySpotSelect';

export function MageScarLookCard({ scar }: { scar: MageScar }) {
  const [spot, setSpot] = useState(scar.body_region as BodyRegion | '');
  const [sightText, setSightText] = useState(scar.sight_text);
  const save = useSetMageScarLook();
  const sightId = `mage-scar-${scar.id}-sight-text`;

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    save.mutate({
      scarId: scar.id,
      ...(scar.marks_body ? { body_region: spot } : {}),
      sight_text: sightText,
    });
  }

  return (
    <Card data-testid={`mage-scar-${scar.id}`}>
      <CardHeader>
        <CardTitle>{scar.name}</CardTitle>
        <CardDescription>{scar.character_name}</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-3">
          {scar.marks_body && (
            <BodySpotSelect id={`mage-scar-${scar.id}-spot`} value={spot} onChange={setSpot} />
          )}
          <div className="space-y-1">
            <Label htmlFor={sightId}>Sight text</Label>
            <Textarea
              id={sightId}
              value={sightText}
              onChange={(e) => setSightText(e.target.value)}
              rows={2}
            />
          </div>
          {save.error && (
            <p role="alert" className="text-sm text-destructive">
              {extractErrorMessage(save.error, 'Failed to save the Mage Scar.')}
            </p>
          )}
          <div className="flex justify-end">
            <Button type="submit" disabled={save.isPending}>
              Save
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
