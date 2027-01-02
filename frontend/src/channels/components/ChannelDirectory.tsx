import { Button } from '@/components/ui/button';
import { useJoinChannel } from '../queries';
import type { Channel } from '../types';

/**
 * Channels the account can reach but has not joined. `folded` starts the list closed,
 * for staff on the play page: they can reach every organization's channel.
 */
export function ChannelDirectory({
  channels,
  folded = false,
}: {
  channels: Channel[];
  folded?: boolean;
}) {
  const join = useJoinChannel();
  if (channels.length === 0) return null;
  return (
    <section aria-label="Join a channel">
      <details open={!folded}>
        <summary className="cursor-pointer px-1 text-xs font-semibold text-muted-foreground">
          Join a channel
        </summary>
        <ul className="mt-1 space-y-1">
          {channels.map((channel) => (
            <li key={channel.id} className="flex items-center justify-between gap-2 px-1 text-sm">
              <span className="truncate">{channel.name}</span>
              <Button
                variant="outline"
                size="sm"
                className="h-7"
                disabled={join.isPending}
                onClick={() => join.mutate(channel.id)}
              >
                Join
              </Button>
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}
