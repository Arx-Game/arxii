/**
 * ScenarioCard - the mission scenario a scene's beats run on (#3565).
 *
 * Fetches `GET /api/scenes/{id}/scenario/` (`useSceneScenarioQuery`). Renders
 * nothing when there is no running instance, or when the viewer is not a
 * participant on it - the card self-hides rather than erroring, mirroring
 * `GMStoryRail`'s tolerate-and-hide convention. While an active encounter has
 * the scenario paused, shows a plain notice instead of the group-beat card;
 * otherwise mounts the existing `GroupBeatCard` (missions system, #1036),
 * whose own polling drives picks and votes through the unchanged journal
 * endpoints. The server names no scenario once the run has ended, so an ending
 * that this player's own choice brought about stays here until Continue (#5686).
 */

import { useState } from 'react';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useResultHeld } from '@/checks/wheelHold';
import { BeatResult } from '@/missions/components/BeatCard';
import { GroupBeatCard } from '@/missions/components/GroupBeatCard';
import { useEndedMissions } from '@/missions/queries';
import { useSceneScenarioQuery } from '../queries';
import type { SceneDetail } from '../types';

export interface ScenarioCardProps {
  scene: SceneDetail;
}

export function ScenarioCard({ scene }: ScenarioCardProps) {
  const { data: scenario } = useSceneScenarioQuery(String(scene.id), scene.is_active);
  const running = scenario?.viewer_is_participant ? scenario.instance_id : null;
  const [lastRunning, setLastRunning] = useState<number | null>(null);
  if (running !== null && running !== lastRunning) setLastRunning(running);
  const { ended, dismiss } = useEndedMissions();
  const ending = ended.find((row) => row.instanceId === lastRunning);
  const held = useResultHeld();

  const renderScenario = () => {
    if (running === null) {
      if (!ending) return null;
      return (
        <BeatResult
          result={ending.result}
          held={held}
          onContinue={() => dismiss(ending.instanceId)}
        />
      );
    }
    if (scenario?.is_paused) {
      return (
        <p className="text-sm text-muted-foreground" data-testid="scenario-card-paused">
          A fight is underway. The scenario continues when it ends.
        </p>
      );
    }
    return <GroupBeatCard instanceId={running} roomKey={`scene-${scene.id}`} />;
  };

  const content = renderScenario();
  if (content === null) return null;

  return (
    <Card className="mb-3" data-testid="scenario-card">
      <CardHeader>
        <CardTitle className="text-base">Scenario</CardTitle>
      </CardHeader>
      <CardContent>{content}</CardContent>
    </Card>
  );
}
