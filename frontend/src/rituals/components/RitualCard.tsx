/**
 * RitualCard — single ritual row in the Rituals list.
 *
 * Shows name, description, a snippet of narrative_prose, and an action button:
 *
 * - execution_kind === 'SCENE_ACTION' (the personal anima ritual): a "Manage"
 *   button that expands a RitualSceneActionDetailPanel with check spec + edit
 *   controls. It has no Perform button: the ritual is a scene with a partner, so
 *   it is performed from the partner's menu in a scene (#5280).
 * - begun_on_covenant_page: a link to the covenants, whose page has the ritual's button.
 * - A ritual for one person (participation_rule SINGLE_ACTOR): "Perform", which opens
 *   RitualPerformDialog.
 * - Any other rule: "Begin Session", which opens RitualSessionDraftDialog to invite the
 *   others. The server refuses to perform such a ritual alone (#5765).
 *
 * Pattern mirrors TableCard.tsx.
 */

import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { RitualPerformDialog } from './RitualPerformDialog';
import { RitualSessionDraftDialog } from './RitualSessionDraftDialog';
import { RitualSceneActionDetailPanel } from './RitualSceneActionDetailPanel';
import type { RitualWithSchema } from '../types';

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface RitualCardProps {
  ritual: RitualWithSchema;
  characterSheetId: number;
  onSuccess?: () => void;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function isSceneAction(ritual: RitualWithSchema): boolean {
  return (ritual.execution_kind as string) === 'SCENE_ACTION';
}

/**
 * True for every rule but the one for a single person, so a rule that is added later invites
 * the others too.
 */
function needsOthers(ritual: RitualWithSchema): boolean {
  return ritual.participation_rule !== 'SINGLE_ACTOR';
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function RitualCard({ ritual, characterSheetId, onSuccess }: RitualCardProps) {
  const navigate = useNavigate();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);

  const sceneAction = isSceneAction(ritual);
  const group = needsOthers(ritual);

  function renderAction() {
    if (sceneAction) {
      return (
        <Button
          variant="outline"
          size="sm"
          className="shrink-0"
          onClick={() => setDetailOpen((prev) => !prev)}
          data-testid="ritual-manage-button"
        >
          Manage
        </Button>
      );
    }
    if (ritual.begun_on_covenant_page) {
      return (
        <Button asChild variant="outline" size="sm" className="shrink-0">
          <Link to="/covenants">Covenants</Link>
        </Button>
      );
    }
    return (
      <Button variant="outline" size="sm" className="shrink-0" onClick={() => setDialogOpen(true)}>
        {group ? 'Begin Session' : 'Perform'}
      </Button>
    );
  }

  return (
    <>
      <Card>
        <CardContent className="py-4">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0 flex-1">
              <span className="text-base font-semibold">{ritual.name}</span>
              {ritual.description && (
                <p className="mt-1 text-sm text-muted-foreground">{ritual.description}</p>
              )}
              {!sceneAction && ritual.narrative_prose && (
                <p className="mt-2 line-clamp-3 text-sm italic text-muted-foreground">
                  {ritual.narrative_prose}
                </p>
              )}
            </div>

            {renderAction()}
          </div>

          {/* SCENE_ACTION detail panel (expanded inline) */}
          {sceneAction && detailOpen && (
            <RitualSceneActionDetailPanel
              ritual={ritual}
              characterSheetId={characterSheetId}
              onEditSuccess={() => {
                onSuccess?.();
              }}
            />
          )}
        </CardContent>
      </Card>

      {!sceneAction && group && (
        <RitualSessionDraftDialog
          ritual={ritual}
          characterSheetId={characterSheetId}
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          onSuccess={(session) => {
            setDialogOpen(false);
            onSuccess?.();
            navigate(`/rituals/sessions/${session.id}`);
          }}
        />
      )}

      {!sceneAction && !group && (
        <RitualPerformDialog
          ritual={ritual}
          characterSheetId={characterSheetId}
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          onSuccess={() => {
            setDialogOpen(false);
            onSuccess?.();
          }}
        />
      )}
    </>
  );
}
