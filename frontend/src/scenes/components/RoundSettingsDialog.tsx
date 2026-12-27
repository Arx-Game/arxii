import { useEffect, useState } from 'react';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Label } from '@/components/ui/label';
import type { SceneDetail, SceneRoundModeValue } from '../types';
import { useSetRoundMode, type SetRoundModePayload } from '../queries';

const MODE_OPTIONS: { value: SceneRoundModeValue; label: string }[] = [
  { value: 'open', label: 'Open (resolves immediately)' },
  { value: 'pose_order', label: 'Pose order (moves on once enough have acted)' },
  { value: 'strict', label: 'Strict (resolve together)' },
];

export function RoundSettingsDialog({ scene }: { scene: SceneDetail }) {
  const [open, setOpen] = useState(false);
  const round = scene.active_round;
  const mutation = useSetRoundMode(String(scene.id));

  const [mode, setMode] = useState<SceneRoundModeValue>(round?.mode ?? 'pose_order');
  const [quorum, setQuorum] = useState<number>(round?.advance_quorum_pct ?? 60);
  const [maxActions, setMaxActions] = useState<number>(round?.max_actions_per_round ?? 1);
  const [repeatLock, setRepeatLock] = useState<boolean>(round?.per_target_repeat_lock ?? false);

  // Re-sync local form state whenever the dialog opens or the round changes.
  useEffect(() => {
    if (round) {
      setMode(round.mode);
      setQuorum(round.advance_quorum_pct);
      setMaxActions(round.max_actions_per_round);
      setRepeatLock(round.per_target_repeat_lock);
    } else {
      setMode('pose_order');
      setQuorum(60);
      setMaxActions(1);
      setRepeatLock(false);
    }
  }, [round, open]);

  if (!scene.viewer_can_gm || !scene.is_active) return null;

  const noRound = round === null;
  // A danger round is an ordinary STRICT round (#1466), started by an unfolding peril. The
  // server refuses a scene owner's change while somebody is in danger (#5034); the note says so.
  const isDanger = round?.is_danger ?? false;

  function handleSave() {
    const payload: SetRoundModePayload = {
      mode,
      advance_quorum_pct: quorum,
      max_actions_per_round: maxActions,
      per_target_repeat_lock: repeatLock,
    };
    mutation.mutate(payload, { onSuccess: () => setOpen(false) });
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">
          Round settings
        </Button>
      </DialogTrigger>
      <DialogContent {...NO_DESCRIPTION}>
        <DialogHeader>
          <DialogTitle>Round settings</DialogTitle>
        </DialogHeader>

        {noRound ? (
          <p className="text-sm text-muted-foreground">No active round.</p>
        ) : (
          <div className="space-y-4">
            {isDanger && (
              <p className="text-xs text-muted-foreground">
                A danger started this round, and the round ends when the danger is over. While
                somebody in it is in danger, only the scene&apos;s GM or staff can change its
                settings.
              </p>
            )}

            <div className="space-y-1">
              <Label htmlFor="round-mode">Mode</Label>
              <Select value={mode} onValueChange={(v) => setMode(v as SceneRoundModeValue)}>
                <SelectTrigger id="round-mode">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {MODE_OPTIONS.map((o) => (
                    <SelectItem key={o.value} value={o.value}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1">
              <Label htmlFor="round-quorum">Players needed to move on (%)</Label>
              <Input
                id="round-quorum"
                type="number"
                min={0}
                max={100}
                value={quorum}
                onChange={(e) => setQuorum(Number(e.target.value))}
              />
            </div>

            <div className="space-y-1">
              <Label htmlFor="round-max-actions">Max actions per round</Label>
              <Input
                id="round-max-actions"
                type="number"
                min={0}
                value={maxActions}
                onChange={(e) => setMaxActions(Number(e.target.value))}
              />
            </div>

            <div className="flex items-center justify-between">
              <Label htmlFor="round-repeat-lock">Lock repeat actions on the same target</Label>
              <Switch id="round-repeat-lock" checked={repeatLock} onCheckedChange={setRepeatLock} />
            </div>
          </div>
        )}

        <DialogFooter>
          <Button type="button" onClick={handleSave} disabled={noRound || mutation.isPending}>
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
