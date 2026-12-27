import type { ReactNode } from 'react';
import { FormattedContent } from '@/components/FormattedContent';
import { markMatches, useFeedFind } from '@/game/feedFind';

interface ActorLineProps {
  /** The whole sentence the server rendered for this viewer (#3858); absent on older rows. */
  line?: string | null;
  /** The recorded text, the fallback when no line came. */
  content: string;
  /** The name on the card: the companion's for a companion pose, else the persona's. */
  actorName: string;
  /**
   * Wraps the semibold name once it is found at the line's opening (#4791): the
   * caller's play menu around it, so the name carries the avatar's interactions.
   * Called only when the line opens with the name; a line that does not is
   * rendered as sent, with nothing to wrap.
   */
  renderName?: (name: ReactNode) => ReactNode;
}

/**
 * A lead-in the server puts before the actor (#4128): the whisper emote's
 * "Quietly, " and tabletalk's "At <place>, ", alone or together. The server's
 * grammar is the one source; this only finds where the name starts.
 */
const LEAD_IN = /^(?:At [^,]+, )?(?:Quietly, )?/;

const ARTICLES = ['a', 'an', 'the'];

/**
 * The name `text` opens with: the actor's, or their first name alone, which a pose may open
 * with too (#5994). The server decides when that first word is a name: where it is not, the
 * line opens with the whole name.
 */
function openingName(text: string, actorName: string): string | null {
  if (!actorName) return null;
  if (text.startsWith(actorName)) return actorName;
  const [first] = actorName.split(' ');
  if (ARTICLES.includes(first.toLowerCase()) || !text.startsWith(first)) return null;
  return /^[\s'’,]/.test(text.slice(first.length)) ? first : null;
}

/**
 * The body of a pose or a say (#3858): the server's `line`, the actor in the
 * sentence, with the name set semibold so the eye finds the actor, after any
 * lead-in (#4128). Presentation only: the name is the one the line already
 * carries, and the split happens only when the line opens with it, or with a
 * lead-in and then it (an emit, or a pose that placed the name elsewhere,
 * renders as sent). Without a line, the recorded content renders as it always
 * did.
 */
export function ActorLine({ line, content, actorName, renderName }: ActorLineProps) {
  const find = useFeedFind();
  if (!line) return <FormattedContent content={content} />;
  const leadIn = LEAD_IN.exec(line)?.[0] ?? '';
  const opening = openingName(line.slice(leadIn.length), actorName);
  if (opening === null) {
    return (
      <span data-testid="actor-line">
        <FormattedContent content={line} />
      </span>
    );
  }
  const name = <span className="font-semibold">{markMatches(opening, find)}</span>;
  return (
    <span data-testid="actor-line" data-actor={actorName}>
      {markMatches(leadIn, find)}
      {renderName ? renderName(name) : name}
      <FormattedContent content={line.slice(leadIn.length + opening.length)} />
    </span>
  );
}
