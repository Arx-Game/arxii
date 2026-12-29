/**
 * Advance Relationship Tier (#3957) — the claim, against a capstone entry and XP.
 *
 * The capstone is not a second piece of prose to write: it is a journal entry this
 * character already wrote about the other one, which is why the search here is over
 * the owner's own entries filtered to that subject rather than a composer.
 *
 * Absent entirely at the top tier — `next_tier_threshold` null means there is nothing
 * left to claim, and a disabled button would be the page apologising for that.
 *
 * The XP cost is the tie payload's `next_tier_cost`, from the function the claim charges by
 * (#5839). The page holds no formula of its own.
 */

import { useState } from 'react';

import { useJournalEntries } from '@/journals/queries';
import { Eyebrow, Ledger, QuietDoor } from '@/character_sheets/components/sheet/primitives';
import { useAdvanceTier, useTieStream } from '@/relationships/queries';
import { tieTargetRef, type Tie } from '../api';

export interface AdvanceTierProps {
  tie: Tie;
}

export function AdvanceTier({ tie }: AdvanceTierProps) {
  const advance = useAdvanceTier();
  const [term, setTerm] = useState('');
  const [picked, setPicked] = useState<{ id: number; title: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The owner's own entries about the other side — public and black alike, since the
  // author is the viewer and the feed's visibility rule already says so.
  const { data } = useJournalEntries({
    author: tie.source ?? undefined,
    about_persona: tie.target_persona ?? undefined,
    page_size: 50,
  });
  // An entry pays for one tier only, and the record already marks the ones that did.
  const { data: stream } = useTieStream(tie.id);

  if (tie.next_tier_threshold == null || tie.depth == null) return null;
  // A capstone entry is about the tie's face; a removed face takes none.
  if (tie.target_persona == null && tie.target_companion == null) return null;

  const target = tieTargetRef(tie);
  const used = new Set(
    (stream ?? []).filter((item) => item.kind === 'entry' && item.is_capstone).map(({ id }) => id)
  );
  const usable = (data?.results ?? []).filter((entry) => !used.has(entry.id));
  const entries = usable.filter((entry) =>
    term.trim() ? entry.title.toLowerCase().includes(term.trim().toLowerCase()) : true
  );
  const reached = tie.depth >= tie.next_tier_threshold;

  function submit() {
    if (!picked) return;
    setError(null);
    advance.mutate(
      { ...target, journal_entry_id: picked.id },
      {
        onSuccess: () => setPicked(null),
        onError: (err: Error) => setError(err.message),
      }
    );
  }

  return (
    <div className="refsheet-block">
      <Eyebrow>Advance Relationship Tier</Eyebrow>
      <Ledger>
        <span>
          {tie.depth} / {tie.next_tier_threshold}
        </span>
      </Ledger>
      <div className="refsheet-field">
        <label htmlFor="capstone-pick">Capstone entry</label>
        <input
          id="capstone-pick"
          type="search"
          className="refsheet-input"
          value={picked ? picked.title : term}
          onChange={(event) => {
            setPicked(null);
            setTerm(event.target.value);
          }}
        />
      </div>
      {!picked && entries.length > 0 && (
        <div className="refsheet-doors">
          {entries.slice(0, 8).map((entry) => (
            <QuietDoor
              key={entry.id}
              onClick={() => setPicked({ id: entry.id, title: entry.title })}
            >
              {entry.title}
            </QuietDoor>
          ))}
        </div>
      )}
      {data && usable.length === 0 && (
        <p className="refsheet-note">Write a journal entry about {tie.target_name} first.</p>
      )}
      {error && (
        <p role="alert" className="refsheet-note refsheet-error">
          {error}
        </p>
      )}
      <div className="refsheet-doors">
        <QuietDoor onClick={submit} disabled={!reached || !picked || advance.isPending}>
          Advance
        </QuietDoor>
        {tie.next_tier_cost != null && (
          <span className="refsheet-note">Cost: {tie.next_tier_cost} XP</span>
        )}
      </div>
    </div>
  );
}
