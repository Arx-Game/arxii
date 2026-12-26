import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { MapPin } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { TargetMenu } from '@/game/target-menu/TargetMenu';
import { useAppSelector } from '@/store/hooks';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { fetchPlaces, joinPlace, leavePlace } from '../actionQueries';
import type { Place } from '../actionTypes';
import { sceneFeedSceneKey } from '@/scenes/sceneFeedCache';

interface Props {
  sceneId: string;
  /** Active `/game` viewer key; omitted for legacy SceneDetailPage. */
  character?: string;
  currentPlaceId?: number | null;
  actorId?: number | null;
  accountId?: number | null;
}

export function PlaceBar({
  sceneId,
  character,
  currentPlaceId = null,
  actorId: suppliedActorId,
  accountId: suppliedAccountId,
}: Props) {
  const [localPlaceId, setLocalPlaceId] = useState<number | null>(null);
  const controlled = character !== undefined;
  const selectedPlaceId = controlled ? currentPlaceId : localPlaceId;
  const queryClient = useQueryClient();
  const storeAccountId = useAppSelector((state) => state.auth.account?.id ?? null);
  const accountId = suppliedAccountId ?? storeAccountId;
  const activeCharacter = useAppSelector((state) => state.game.active);
  const { data: roster = [] } = useMyRosterEntriesQuery();
  const actorId =
    suppliedActorId ??
    (character === undefined
      ? roster.find((entry) => entry.name === activeCharacter)?.character_id
      : null) ??
    null;

  const { data, isLoading } = useQuery({
    queryKey: ['scene-places', sceneId, ...(character ? [character] : [])],
    queryFn: () => fetchPlaces(sceneId),
  });

  /** The page reads the seat from the list of places, so a change of seat reads it again (#5778). */
  const refreshSeat = () => queryClient.invalidateQueries({ queryKey: ['scene-places', sceneId] });

  const join = useMutation({
    mutationFn: (placeId: number) => joinPlace(sceneId, placeId),
    onSuccess: (_data, placeId) => {
      if (!controlled) setLocalPlaceId(placeId);
      refreshSeat();
      queryClient.invalidateQueries({
        queryKey: sceneFeedSceneKey(sceneId),
      });
    },
  });

  const leave = useMutation({
    mutationFn: (placeId: number) => leavePlace(sceneId, placeId),
    onSuccess: () => {
      if (!controlled) setLocalPlaceId(null);
      refreshSeat();
      queryClient.invalidateQueries({
        queryKey: sceneFeedSceneKey(sceneId),
      });
    },
  });

  const places = data?.results ?? [];

  if (isLoading || places.length === 0) return null;

  // The server's own words for the last click, until the next one (#5774).
  const refusal = join.error ?? leave.error;

  function handlePlaceClick(place: Place) {
    join.reset();
    leave.reset();
    if (selectedPlaceId === place.id) {
      leave.mutate(place.id);
    } else {
      join.mutate(place.id);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 border-b px-2 py-1.5">
      <MapPin className="h-4 w-4 shrink-0 text-muted-foreground" />
      <span className="text-xs font-medium text-muted-foreground">Places:</span>
      <div className="flex gap-1">
        {places.map((place) => {
          const isCurrent = selectedPlaceId === place.id;
          return (
            <TargetMenu
              key={place.id}
              partition={accountId === null ? '' : `account-${accountId}`}
              actorId={actorId}
              target={{ kind: 'places', target_id: place.id }}
            >
              <Button
                size="sm"
                variant={isCurrent ? 'default' : 'ghost'}
                className={isCurrent ? 'underline underline-offset-2' : ''}
                onClick={() => handlePlaceClick(place)}
                disabled={join.isPending || leave.isPending}
                title={place.description}
              >
                {place.name}
              </Button>
            </TargetMenu>
          );
        })}
      </div>
      {refusal && (
        <span role="alert" className="text-xs text-destructive">
          {refusal.message}
        </span>
      )}
    </div>
  );
}
