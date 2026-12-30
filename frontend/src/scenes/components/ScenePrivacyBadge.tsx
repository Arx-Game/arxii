import { Badge } from '@/components/ui/badge';
import type { ScenePrivacyMode } from '@/hooks/types';

const LABELS: Record<ScenePrivacyMode, string> = {
  public: 'Public',
  private: 'Private',
  ephemeral: 'Not recorded',
};

/** Who may read the scene, in a word. */
export function ScenePrivacyBadge({ mode }: { mode: ScenePrivacyMode }) {
  return (
    <Badge variant="outline" className="text-xs" data-testid="scene-privacy-badge">
      {LABELS[mode]}
    </Badge>
  );
}
