import { refreshMissions } from '@/missions/queries';
import { queryClient } from '@/queryClient';

/** A mission this character is on started, moved or ended (#5686): fetch it again. */
export function handleMissionChangedPayload() {
  refreshMissions(queryClient);
}
