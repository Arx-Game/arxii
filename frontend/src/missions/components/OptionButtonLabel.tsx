/**
 * OptionButtonLabel (#5373) — what an option button holds, shared by the single-player and
 * the group beat cards: the option's label with its "because ..." lines, then the check's
 * name with its difficulty word, and the mission's risk.
 */
import { DifficultyWord } from '@/checks/DifficultyWord';

import type { BeatOption } from '../types';

export function OptionButtonLabel({ option }: { option: BeatOption }) {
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
        <span className="ml-2 flex shrink-0 flex-wrap items-center justify-end gap-1.5 text-xs text-muted-foreground">
          <span>
            {option.check_type_name}
            {option.base_risk > 0 ? ` · risk ${option.base_risk}` : ''}
          </span>
          {option.check_card && option.check_card.difficulty_word !== null ? (
            <DifficultyWord
              word={option.check_card.difficulty_word}
              gap={option.check_card.rank_gap}
            />
          ) : null}
        </span>
      ) : null}
    </>
  );
}
