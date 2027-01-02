import type { FeedNote } from '@/hooks/types';
import { EvenniaMessage } from './EvenniaMessage';
import { cn } from '@/lib/utils';
import { FeedBlockFrame } from './FeedBlockFrame';
import { KIND_LABELS, feedItemKey } from '../feedChips';
import { VISION_FRAME_CLASS, VISION_GLYPH } from '@/worship/visionStyle';
import { HiddenDivider } from '@/components/HiddenDivider';
import { MessageModeration } from '@/channels/components/MessageModeration';
import { afterSpeaker } from '@/channels/spokenLine';
import { useAccount } from '@/store/hooks';
import { markMatches, useFeedFind } from '../feedFind';
import { Button } from '@/components/ui/button';
import { requestSettleAura } from '@/magic/settleAuraRequest';
import { placeHintTone } from '@/magic/placeHintTone';
import { useResultHeld } from '@/checks/wheelHold';
import type { ReactNode } from 'react';

interface FeedNoteBlockProps {
  note: FeedNote;
  /** Every loaded line's key, for the sorting menu's Minimize all / Expand all (#4128). */
  allKeys?: () => string[];
}

/** The glyph a boxed note leads with; every other boxed kind gets ✦. */
const BOX_GLYPHS: Partial<Record<FeedNote['kind'], string>> = { look: '◎', error: '!' };

/**
 * One typed text line in the feed (#3856), its kind told by glyph, frame,
 * italics and colour:
 *
 * - `look`: a boxed note with a ◎ glyph, the subject as a title when the server
 *   names one, and the appearance as prose.
 * - `item` and `system`: the same box with no glyph, one muted line.
 * - `error`: the box in the destructive tokens with a ! glyph.
 * - `arrive` and `move`: a bare italic muted line, no box.
 * - `ambience`: the italic line with a hairline on the left.
 * - `vision` (#3779): the emerald frame and glyph shared with the sheet's
 *   `VisionCard`.
 * - `ooc` (#4337): a player talking out of character, in full ink like speech
 *   and set off by a sky rule, so it never reads as a pose or a system note.
 * - `channel` (#3299): the same sky rule and ink, led by the channel's name and
 *   the speaker's label; a run of a blocked author's lines is the "N hidden"
 *   rule. Staff get Delete and Ban on a line.
 * - `warning` (#3771): a bare line from a place that tests casts, in the cast
 *   card's amber, or its green when the server marks the line good news.
 *
 * **No note sets its own size, face or width** (#4330): every one inherits the
 * reader's Display settings (`--play-prose-size`, `--play-prose-family`, the
 * column's line length) the way a pose does. #3856's demo drew them at 12px sans
 * in a 64-character box when the whole column was capped at 90ch; once Display
 * settings let the column fill the pane, that box became a narrow strip.
 *
 * Every body goes through `EvenniaMessage` in prose presentation: a look
 * result, an item line and a gemit all reach the client as Evennia's HTML
 * (colour spans, `<br>`), and the terminal face would read as a transcript.
 */
export function FeedNoteBlock({ note, allKeys }: FeedNoteBlockProps) {
  const time = new Date(note.timestamp).toLocaleTimeString([], {
    hour: 'numeric',
    minute: '2-digit',
  });
  // Any block minimizes or dismisses, per viewer (#3856 PR 2); the stub names
  // the kind and the time, the way a pose's stub names its author.
  const block = (
    <FeedBlockFrame
      itemKey={feedItemKey('note', note.id)}
      stub={`${note.channel?.name ?? KIND_LABELS[note.kind]} at ${time}`}
      allKeys={allKeys}
    >
      <FeedNoteBody note={note} time={time} />
    </FeedBlockFrame>
  );
  // A line that names a roll's result is not shown while the wheel that decides it is open.
  return note.rollResult ? (
    <RollResultGate timestamp={note.timestamp}>{block}</RollResultGate>
  ) : (
    block
  );
}

function RollResultGate({ timestamp, children }: { timestamp: string; children: ReactNode }) {
  const held = useResultHeld(timestamp);
  return held ? null : <>{children}</>;
}

function ChannelLine({ note, time }: { note: FeedNote; time: string }) {
  const find = useFeedFind();
  const isStaff = useAccount()?.is_staff ?? false;
  const channel = note.channel;
  if (!channel) return null;
  if (channel.hiddenCount > 0) {
    return (
      <div data-testid="feed-note" data-kind="channel">
        <HiddenDivider label={`${channel.hiddenCount} hidden`} />
      </div>
    );
  }
  return (
    <div
      data-testid="feed-note"
      data-kind="channel"
      className={cn(
        'border-l-2 border-sky-500/70 pl-2.5 text-foreground [overflow-wrap:anywhere]',
        'dark:border-sky-400/70'
      )}
    >
      <span className="text-muted-foreground">[{channel.name}]</span>{' '}
      <span className="font-medium">{channel.speaker}</span>
      <span>{markMatches(afterSpeaker(note.content), find)}</span>
      {isStaff ? <MessageModeration channelId={channel.id} messageId={channel.messageId} /> : null}
      <span className="sr-only">{time}</span>
    </div>
  );
}

function FeedNoteBody({ note, time }: { note: FeedNote; time: string }) {
  const { kind } = note;

  if (kind === 'channel') return <ChannelLine note={note} time={time} />;

  if (kind === 'vision') {
    return (
      <div
        data-testid="feed-note"
        data-kind={kind}
        className={cn(VISION_FRAME_CLASS, 'flex items-start gap-2 px-3 py-2')}
      >
        <span
          aria-hidden="true"
          className="w-[1em] flex-none text-center text-emerald-600 dark:text-emerald-400"
        >
          {VISION_GLYPH}
        </span>
        <div className="min-w-0 flex-1">
          <EvenniaMessage
            content={note.content}
            presentation="prose"
            className="leading-relaxed text-foreground"
          />
        </div>
        <span className="sr-only">{time}</span>
      </div>
    );
  }

  if (kind === 'ooc') {
    return (
      <div
        data-testid="feed-note"
        data-kind={kind}
        className={cn(
          'border-l-2 border-sky-500/70 pl-2.5 text-foreground',
          'dark:border-sky-400/70'
        )}
      >
        <EvenniaMessage content={note.content} presentation="prose" />
        <span className="sr-only">{time}</span>
      </div>
    );
  }

  if (kind === 'warning') {
    // A line's tone takes the colour of the stage that reads the same way.
    const stage = note.tone ? { good: 'fortified', bad: 'second' }[note.tone] : 'first';
    return (
      <div data-testid="feed-note" data-kind={kind} className={placeHintTone(stage)}>
        <EvenniaMessage content={note.content} presentation="prose" />
        <span className="sr-only">{time}</span>
      </div>
    );
  }

  if (kind === 'arrive' || kind === 'move' || kind === 'ambience') {
    return (
      <div
        data-testid="feed-note"
        data-kind={kind}
        className={cn(
          'italic text-muted-foreground',
          kind === 'ambience' && 'border-l-2 pl-2.5 opacity-85'
        )}
      >
        <EvenniaMessage content={note.content} presentation="prose" />
        <span className="sr-only">{time}</span>
      </div>
    );
  }

  const isError = kind === 'error';
  const isLook = kind === 'look';
  const glyph = BOX_GLYPHS[kind];
  return (
    <div
      data-testid="feed-note"
      data-kind={kind}
      role={isError ? 'alert' : undefined}
      className={cn(
        'flex items-start gap-2 rounded-sm border-l-2 bg-muted/50 px-2.5 py-1.5 text-muted-foreground',
        // The dark palette's `destructive` is a deep red that vanishes on a
        // dark ground; the app's other error text pairs it with red-400.
        isError &&
          'border-destructive bg-destructive/10 text-destructive dark:border-red-400/70 dark:text-red-400'
      )}
    >
      {glyph && (
        <span aria-hidden="true" className="w-[1em] flex-none text-center opacity-80">
          {glyph}
        </span>
      )}
      <div className="min-w-0 flex-1">
        {/* Plain weight, as the demo draws it: only the description below is in full ink. */}
        {isLook && note.subject && <div>{note.subject}</div>}
        <EvenniaMessage
          content={note.content}
          presentation="prose"
          className={cn(isLook && 'text-foreground')}
        />
        {note.settle && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-1.5"
            data-testid="feed-note-settle"
            onClick={requestSettleAura}
          >
            Settle the aura
          </Button>
        )}
      </div>
      <span className="sr-only">{time}</span>
    </div>
  );
}
