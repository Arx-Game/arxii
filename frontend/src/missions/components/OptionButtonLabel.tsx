/**
 * OptionButtonLabel (#5373) — what an option button holds, shared by the single-player and
 * the group beat cards: the option's label with its "because ..." lines, then the check's
 * name and the mission's risk. The check's difficulty word and results are the check card
 * under the button. A way to help a group (#5786) is labelled the same way.
 */
import type { BeatOption } from '../types';

type LabelledOption = Pick<
  BeatOption,
  'label' | 'reasons' | 'feeds' | 'check_type_name' | 'base_risk'
>;

export function OptionButtonLabel({ option }: { option: LabelledOption }) {
  return (
    <>
      <span>
        {option.label}
        {option.reasons.map((reason) => (
          <span
            key={reason}
            className="block text-xs italic text-muted-foreground"
            data-testid="option-reason"
          >
            because {reason}
          </span>
        ))}
        {option.feeds.map((feed) => (
          <span
            key={feed.resonance_name}
            className="block text-xs text-muted-foreground"
            data-testid="option-feeds"
          >
            Pays you {feed.resonance_name} at once
            {feed.reason ? `: ${feed.reason}` : '.'}
          </span>
        ))}
      </span>
      {option.check_type_name ? (
        <span className="ml-2 shrink-0 text-right text-xs text-muted-foreground">
          {option.check_type_name}
          {option.base_risk > 0 ? ` · risk ${option.base_risk}` : ''}
        </span>
      ) : null}
    </>
  );
}
