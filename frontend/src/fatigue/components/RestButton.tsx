/**
 * The Rest control (#5381): spend action points to wipe fatigue.
 *
 * The cost printed on it is the server's (`rest_ap_cost` on the vitals payload, read from
 * `FatigueConfig`), never a number of this file's. Rest has no daily limit, so the button
 * is never "already rested"; where the character may not rest (not at home, in a fight,
 * too few action points) the server refuses and its sentence is shown by the panel that
 * mounts this.
 */

import { Button } from '@/components/ui/button';

interface RestButtonProps {
  /** Action points one Rest costs, as the server sends it. */
  cost: number;
  onRest: () => void;
  disabled?: boolean;
}

export function RestButton({ cost, onRest, disabled }: RestButtonProps) {
  return (
    <Button size="sm" variant="outline" disabled={disabled} onClick={onRest}>
      Rest <span className="text-xs text-muted-foreground">{cost} AP</span>
    </Button>
  );
}
