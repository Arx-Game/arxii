import { useMemo, useState } from 'react';
import type { FeedNote, InteractionWsPayload } from '@/hooks/types';
import type { GameLifecycleState } from '@/store/gameSlice';
import { PersonaAvatar } from '@/components/PersonaAvatar';
import { PersonaMenu } from '@/scenes/components/PersonaMenu';
import { ActorLine } from '@/scenes/components/ActorLine';
import { MutedDivider, type Revealed } from '@/scenes/components/SceneMessages';
import { FeedNoteBlock } from './FeedNoteBlock';
import { FeedBlockFrame } from './FeedBlockFrame';
import { feedItemKey } from '../feedChips';
import { interleaveNotes } from '../feedRows';
import { useStickToBottom } from '../hooks/useStickToBottom';
import type { RoomData } from './RoomPanel';

interface ExplorationReaderProps {
  room: RoomData | null;
  /** False in a page, whisper or channel conversation, which the room's own text is no part of. */
  showRoom?: boolean;
  ambientInteractions?: InteractionWsPayload[];
  lifecycleState?: GameLifecycleState;
  /** Typed text lines for this character (#3856), shown among the ambient poses by time. */
  notes?: FeedNote[];
  onRetry?: () => void;
  /** Server refusal or untyped entry output, shown before a room exists. */
  entryError?: string;
  /** The scene that just ended, linked under "The scene has ended." */
  endedSceneId?: number;
}

/**
 * The quiet-room reader. Room facts stay structured and ambient interaction
 * frames are rendered as individual readable entries, never as a transcript.
 */
export function ExplorationReader({
  room,
  showRoom = true,
  ambientInteractions = [],
  lifecycleState,
  notes = [],
  onRetry,
  entryError,
  endedSceneId,
}: ExplorationReaderProps) {
  const awaitingSnapshot = lifecycleState === 'entering' && Boolean(room);
  const isStale =
    lifecycleState === 'reconnecting' || lifecycleState === 'entry-error' || awaitingSnapshot;
  const isAftermath = lifecycleState === 'aftermath';
  const visibleEntryError =
    lifecycleState === 'entering' || lifecycleState === 'entry-error'
      ? (entryError ?? notes.at(-1)?.content)
      : undefined;
  // The muted rows the reader has expanded, by interaction id.
  const [revealed, setRevealed] = useState<Record<number, Revealed>>({});
  // One column (#3856): the room's structured poses and the character's own
  // notes (a look, an error, an arrival) in the order they happened, never a
  // section of notes below a section of poses.
  const rows = useMemo(
    () =>
      interleaveNotes(
        ambientInteractions.map((item) => ({ ...item, ...revealed[item.id] })),
        notes
      ),
    [ambientInteractions, notes, revealed]
  );
  // The sorting menu's "all from <name>" and "Minimize all" (#4128).
  const keysOf = (personaId: number) =>
    ambientInteractions
      .filter((item) => item.persona.id === personaId)
      .map((item) => feedItemKey('interaction', item.id));
  const allKeys = () => [
    ...ambientInteractions.map((item) => feedItemKey('interaction', item.id)),
    ...notes.map((note) => feedItemKey('note', note.id)),
  ];
  // The newest line stays in view as poses and notes arrive, until the reader
  // scrolls up to read; this reader owns its scroll container.
  const stick = useStickToBottom();
  return (
    <section
      ref={stick.containerRef}
      className="play-feed-body min-h-0 shrink grow basis-40 overflow-y-auto overscroll-contain [scrollbar-gutter:stable]"
      style={{
        fontFamily: 'var(--play-prose-family)',
        fontSize: 'var(--play-prose-size)',
      }}
      aria-label="Exploration"
      data-testid="exploration-reader"
    >
      <div
        ref={stick.contentRef}
        className="mx-auto w-full max-w-[var(--play-reading-measure,none)] space-y-[var(--play-density-gap,1.25rem)] px-4 py-6 sm:px-6"
      >
        {(showRoom || isStale) && (
          <header className="border-b pb-4">
            {isStale && <p className="section-label">Last known location</p>}
            <h1 className="mt-1 font-serif text-2xl">{room?.name ?? 'The world'}</h1>
            {isStale && (
              <p className="mt-2 text-sm text-muted-foreground" role="status">
                Reconnecting…
              </p>
            )}
          </header>
        )}
        {room && lifecycleState === 'entry-error' && (
          <div
            className="rounded-lg border border-destructive/40 bg-destructive/5 p-4"
            role="alert"
          >
            <p className="font-medium">Connection error.</p>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="mt-3 min-h-11 rounded border px-4 text-sm font-medium hover:bg-accent"
              >
                Try again
              </button>
            )}
          </div>
        )}

        {!room ? (
          <div
            className="rounded-lg border border-dashed p-8 text-center"
            role={lifecycleState === 'entry-error' ? 'alert' : 'status'}
          >
            <h2 className="font-serif text-xl">
              {lifecycleState === 'entry-error'
                ? 'Could not enter the world'
                : 'Entering the world'}
            </h2>
            {visibleEntryError && (
              <p className="mt-2 text-sm text-muted-foreground">{visibleEntryError}</p>
            )}
            {lifecycleState === 'entry-error' && onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="mt-4 min-h-11 rounded border px-4 text-sm font-medium hover:bg-accent"
              >
                Try again
              </button>
            )}
          </div>
        ) : (
          <>
            {showRoom && room.description ? (
              <section aria-labelledby="exploration-description">
                <h2 id="exploration-description" className="sr-only">
                  Surroundings
                </h2>
                <p className="whitespace-pre-wrap text-[length:var(--play-prose-size)] leading-relaxed">
                  {room.description}
                </p>
              </section>
            ) : (
              rows.length === 0 &&
              !(showRoom && isAftermath) && (
                <p className="text-muted-foreground">No messages yet.</p>
              )
            )}

            {rows.length > 0 && (
              <ol aria-label="Activity" className="space-y-3">
                {rows.map((row) => {
                  if (row.type === 'note')
                    return (
                      <li key={row.note.id} data-feed-row={`note:${row.note.id}`}>
                        <FeedNoteBlock note={row.note} allKeys={allKeys} />
                      </li>
                    );
                  if (row.item.is_muted && !(row.item.id in revealed))
                    return (
                      <li key={`${row.item.id}:${row.item.timestamp}`}>
                        <MutedDivider
                          count={1}
                          ids={[row.item.id]}
                          onReveal={(shown) => setRevealed((before) => ({ ...before, ...shown }))}
                        />
                      </li>
                    );
                  return (
                    <li
                      key={`${row.item.id}:${row.item.timestamp}`}
                      data-feed-row={`interaction:${row.item.id}`}
                    >
                      <FeedBlockFrame
                        itemKey={feedItemKey('interaction', row.item.id)}
                        stub={`${row.item.persona.name} at ${new Date(row.item.timestamp).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`}
                        persona={{ id: row.item.persona.id, name: row.item.persona.name }}
                        keysOf={keysOf}
                        allKeys={allKeys}
                      >
                        <article
                          className="group relative -mx-2 rounded-md py-1 pl-2 pr-20 [display:flow-root] hover:bg-muted/40"
                          data-testid="ambient-line"
                        >
                          {/* The avatar is an indent (#4128): left-click is the persona
                              menu, on the avatar and on the name that opens the line
                              (#4791); the right button belongs to the frame's sorting
                              menu. */}
                          <span
                            className="float-left mr-2 flex"
                            data-testid="pose-avatar"
                            data-pose-avatar
                          >
                            <PersonaMenu
                              personaId={row.item.persona.id}
                              personaName={row.item.persona.name}
                              thumbnailUrl={row.item.persona.thumbnail_url}
                              leftClick
                              contextMenu={false}
                            >
                              <PersonaAvatar
                                source={{
                                  name: row.item.persona.name,
                                  thumbnailUrl: row.item.persona.thumbnail_url,
                                }}
                                size="xs"
                              />
                            </PersonaMenu>
                          </span>
                          <time
                            dateTime={row.item.timestamp}
                            title={new Date(row.item.timestamp).toLocaleString()}
                            className="absolute right-2 top-1 text-xs text-muted-foreground opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
                            data-testid="pose-time"
                          >
                            {new Date(row.item.timestamp).toLocaleTimeString([], {
                              hour: 'numeric',
                              minute: '2-digit',
                            })}
                          </time>
                          <div className="whitespace-pre-line">
                            <ActorLine
                              line={row.item.line}
                              content={row.item.content}
                              mode={row.item.mode}
                              actorName={
                                row.item.attributed_companion_name ?? row.item.persona.name
                              }
                              renderName={(name) => (
                                <span data-testid="pose-actor" data-pose-actor>
                                  <PersonaMenu
                                    personaId={row.item.persona.id}
                                    personaName={row.item.persona.name}
                                    thumbnailUrl={row.item.persona.thumbnail_url}
                                    leftClick
                                    contextMenu={false}
                                  >
                                    {name}
                                  </PersonaMenu>
                                </span>
                              )}
                            />
                          </div>
                        </article>
                      </FeedBlockFrame>
                    </li>
                  );
                })}
              </ol>
            )}
          </>
        )}
        {/* Last, because the feed stands at its newest line: above the lines nobody sees it. */}
        {showRoom && isAftermath && (
          <div className="rounded-lg border bg-muted/30 p-4" role="status">
            <p className="font-medium">The scene has ended.</p>
            {endedSceneId !== undefined && (
              // A new tab: leaving the game page takes the character out of the world.
              <a
                href={`/scenes/${endedSceneId}`}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-block text-sm underline"
              >
                Scene log
              </a>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
