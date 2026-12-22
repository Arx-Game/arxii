/**
 * The staff editor for one card (#5654).
 *
 * Opened from a card's Edit mark while the Edit switch is on. It holds the four kinds of
 * words a card shows: its name, its description, and for each effect the words on its line
 * and its hover text. An effect's words belong to its modifier target, so rewording one
 * rewords it on every card that has that effect and on the sheet.
 *
 * The owner's rulings for the heading editor (2026-11-29) hold here too:
 * - It saves words only. There is no field for a price, a rank or any other setting.
 * - It cannot delete anything.
 * - A save that would empty or change text staff had written asks first and shows what
 *   was there.
 * - Every text a save replaces is kept by the server and listed under its field with a
 *   Restore control.
 *
 * An effect's words box left empty reads as the words in code, shown as the box's
 * placeholder. The hover text of an effect on a statistic, a skill or an aspect is that
 * row's own description: it is shown here and edited where it lives.
 *
 * The server refuses every one of these reads and saves from an account that is not staff.
 */

import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { characterCreationKeys } from '@/character-creation/queries';
import { distinctionKeys } from '@/hooks/useDistinctions';
import { extractErrorMessage } from '@/lib/errors';
import {
  restoreCardWordVersion,
  restoreTargetWordVersion,
  saveCardWords,
  saveTargetWords,
  type CardWords,
  type TargetWords,
} from './cardWordsApi';
import { VersionList } from './HelpEditor';
import { useHelp } from './helpContext';
import { helpKeys, useCardWords, useCardWordVersions, useTargetWordVersions } from './queries';
import type { HelpEditTarget, TextVersion } from './types';

/** `hover_owner` when the hover text is the target's own description. */
const OWN_HOVER = 'target';

interface EffectWords {
  words: string;
  hover: string;
}

interface Words {
  name: string;
  description: string;
  /** By the id of the effect's target. */
  effects: Record<number, EffectWords>;
}

interface Replaced {
  label: string;
  was: string;
}

/** The words an effect's line shows now: staff's own, or the words in code. */
function shownWords(effect: TargetWords): string {
  return effect.player_words || effect.default_words;
}

function wordsOf(card: CardWords): Words {
  const effects: Record<number, EffectWords> = {};
  for (const effect of card.effects) {
    effects[effect.id] = { words: shownWords(effect), hover: effect.description };
  }
  return { name: card.name, description: card.description, effects };
}

/** The texts staff had written that this save would empty or change. */
function replacedBy(card: CardWords, before: Words, after: Words): Replaced[] {
  const replaced: Replaced[] = [];
  if (before.name !== after.name) replaced.push({ label: 'Name', was: before.name });
  if (before.description !== '' && before.description !== after.description) {
    replaced.push({ label: 'Description', was: before.description });
  }
  for (const effect of card.effects) {
    const was = before.effects[effect.id];
    const now = after.effects[effect.id];
    // Words in code are not staff's text: typing over them replaces nothing.
    if (effect.player_words !== '' && was.words !== now.words) {
      replaced.push({ label: 'Words on the card', was: was.words });
    }
    if (effect.hover_owner === OWN_HOVER && was.hover !== '' && was.hover !== now.hover) {
      replaced.push({ label: 'Hover text', was: was.hover });
    }
  }
  return replaced;
}

/** One effect's two boxes, with the earlier versions of each. */
function EffectFields({
  effect,
  value,
  busy,
  onChange,
  onRestore,
}: {
  effect: TargetWords;
  value: EffectWords;
  busy: boolean;
  onChange: (next: EffectWords) => void;
  onRestore: (version: TextVersion) => void;
}) {
  const versions = useTargetWordVersions(effect.id);
  const versionsOf = (field: string) => versions.data?.filter((v) => v.field === field);
  const ownHover = effect.hover_owner === OWN_HOVER;
  const wordsId = `help-card-words-${effect.id}`;
  const hoverId = `help-card-hover-${effect.id}`;
  return (
    <fieldset className="help-effect" aria-label={shownWords(effect)}>
      <label htmlFor={wordsId}>Words on the card</label>
      {/* Two rows: the panel is narrow and the words are one line of a card. */}
      <textarea
        id={wordsId}
        rows={2}
        maxLength={200}
        value={value.words}
        placeholder={effect.default_words}
        onChange={(event) => onChange({ ...value, words: event.target.value.replace(/\n/g, ' ') })}
      />
      <VersionList versions={versionsOf('player_words')} onRestore={onRestore} busy={busy} />

      <label htmlFor={hoverId}>
        {ownHover ? 'Hover text' : `Hover text (${effect.hover_owner_name})`}
      </label>
      <textarea
        id={hoverId}
        rows={3}
        value={ownHover ? value.hover : effect.hover_text}
        disabled={!ownHover}
        onChange={(event) => onChange({ ...value, hover: event.target.value })}
      />
      {ownHover && (
        <VersionList versions={versionsOf('description')} onRestore={onRestore} busy={busy} />
      )}
    </fieldset>
  );
}

function CardForm({
  card,
  justSaved,
  failure,
  onDone,
}: {
  card: CardWords;
  /** The save that reloaded this form succeeded; said until the next edit. */
  justSaved: boolean;
  /** What the save that reloaded this form could not write, when part of it failed. */
  failure: string | null;
  /** Reload the form and the page from the server. */
  onDone: (failure: string | null) => Promise<void>;
}) {
  const help = useHelp();
  // What the server held when this form opened. A refetch behind an open form must not
  // move it, or a box staff did not touch would read as changed.
  const [initial] = useState(() => wordsOf(card));
  const [words, setWords] = useState<Words>(initial);
  const [asking, setAsking] = useState<Replaced[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(failure);
  const [saved, setSaved] = useState(justSaved);
  const askRef = useRef<HTMLDivElement>(null);
  const cardVersions = useCardWordVersions(card.id);
  const versionsOf = (field: string) => cardVersions.data?.filter((v) => v.field === field);

  // The question sits at the foot of the editor; bring it into view when it appears.
  useEffect(() => {
    if (asking) askRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [asking]);

  const change = (next: Partial<Words>) => {
    setSaved(false);
    setAsking(null);
    setWords((current) => ({ ...current, ...next }));
  };

  /** Run a save or a restore. `action` calls `wrote` after each request that succeeded. */
  async function run(action: (wrote: () => void) => Promise<void>) {
    setBusy(true);
    setError(null);
    let written = 0;
    try {
      await action(() => {
        written += 1;
      });
      await onDone(null);
    } catch (error_) {
      if (written === 0) {
        setError(extractErrorMessage(error_, 'The save failed. Nothing was changed.'));
      } else {
        // Part of the save is on the server: reload, so the form and the page show it.
        const message = `Only part of this was saved: ${extractErrorMessage(error_, 'the rest failed')}`;
        await onDone(message).catch(() => setError(message));
      }
    } finally {
      setBusy(false);
      setAsking(null);
    }
  }

  async function write(wrote: () => void) {
    if (words.name !== initial.name || words.description !== initial.description) {
      await saveCardWords(card.id, { name: words.name, description: words.description });
      wrote();
    }
    for (const effect of card.effects) {
      const was = initial.effects[effect.id];
      const now = words.effects[effect.id];
      if (was.words === now.words && was.hover === now.hover) continue;
      const typed = now.words.trim();
      await saveTargetWords(effect.id, {
        // The words in code are what an empty box reads as, so they are not stored.
        player_words: typed === effect.default_words ? '' : typed,
        // Hover text another row owns is not edited here, so it is not sent.
        ...(effect.hover_owner === OWN_HOVER ? { description: now.hover } : {}),
      });
      wrote();
    }
  }

  function save() {
    const replaced = replacedBy(card, initial, words);
    if (replaced.length > 0 && asking === null) {
      setAsking(replaced);
      return;
    }
    void run(write);
  }

  const restoreCard = (version: TextVersion) =>
    void run(async () => {
      await restoreCardWordVersion(card.id, version.id);
    });
  const restoreTarget = (targetId: number) => (version: TextVersion) =>
    void run(async () => {
      await restoreTargetWordVersion(targetId, version.id);
    });

  return (
    <section className="help-editor" aria-label={`Editing ${card.name}`}>
      <div className="help-card-top">
        <h2 className="help-editor-title">Editing: {card.name}</h2>
        <button type="button" className="help-close" onClick={() => help?.closeEditor()}>
          Close
        </button>
      </div>

      <label htmlFor="help-card-name">Name</label>
      <input
        id="help-card-name"
        type="text"
        value={words.name}
        onChange={(event) => change({ name: event.target.value })}
      />
      <VersionList versions={versionsOf('name')} onRestore={restoreCard} busy={busy} />

      <label htmlFor="help-card-description">Description</label>
      <textarea
        id="help-card-description"
        rows={4}
        value={words.description}
        onChange={(event) => change({ description: event.target.value })}
      />
      <VersionList versions={versionsOf('description')} onRestore={restoreCard} busy={busy} />

      {card.effects.map((effect) => (
        <EffectFields
          key={effect.id}
          effect={effect}
          value={words.effects[effect.id]}
          busy={busy}
          onChange={(next) => change({ effects: { ...words.effects, [effect.id]: next } })}
          onRestore={restoreTarget(effect.id)}
        />
      ))}

      {asking && (
        <div
          ref={askRef}
          className="help-ask"
          role="alertdialog"
          aria-label="Replace existing text"
        >
          <p>This save replaces text that was already there:</p>
          {asking.map((item) => (
            <div key={`${item.label}-${item.was}`} className="help-ask-item">
              <b>{item.label}</b>
              <span>{item.was}</span>
            </div>
          ))}
          <div className="help-editor-actions">
            <button type="button" className="help-save" disabled={busy} onClick={save}>
              Replace and save
            </button>
            <button type="button" className="help-close" onClick={() => setAsking(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {!asking && (
        <div className="help-editor-actions">
          <button type="button" className="help-save" disabled={busy} onClick={save}>
            Save
          </button>
          {saved && <output>Saved.</output>}
        </div>
      )}
      {error && (
        <p className="help-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/** The character creation queries whose rows carry a card's or an effect's words. */
const CARD_WORD_QUERIES = new Set(['draft-offers', 'waiting-sheet']);

/** A query that shows a card's or an effect's words, so a save must reload it: the page's
 * offers, the Review stage's sheet, and the draft's own list of picks. */
function showsCardWords(queryKey: readonly unknown[]): boolean {
  const [root, kind] = queryKey;
  if (root === distinctionKeys.all[0]) return true;
  return (
    root === characterCreationKeys.all[0] && typeof kind === 'string' && CARD_WORD_QUERIES.has(kind)
  );
}

export function CardWordsEditor({ target }: { target: HelpEditTarget }) {
  const help = useHelp();
  const queryClient = useQueryClient();
  const distinctionId = target.distinctionId as number;
  const card = useCardWords(distinctionId);
  // Each save or restore reloads the form from what the server now holds.
  const [round, setRound] = useState(0);
  const [failure, setFailure] = useState<string | null>(null);

  if (!help || !card.data) {
    return (
      <section className="help-editor" aria-label={`Editing ${target.name}`}>
        <div className="help-card-top">
          <h2 className="help-editor-title">Editing: {target.name}</h2>
          <button type="button" className="help-close" onClick={() => help?.closeEditor()}>
            Close
          </button>
        </div>
        {card.isError && (
          <p className="help-error" role="alert">
            This card could not be loaded.
          </p>
        )}
      </section>
    );
  }

  async function refresh(failed: string | null) {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: helpKeys.cardWords(distinctionId) }),
      queryClient.invalidateQueries({ queryKey: helpKeys.cardWordVersions(distinctionId) }),
      queryClient.invalidateQueries({ queryKey: [...helpKeys.all, 'target-word-versions'] }),
      queryClient.invalidateQueries({ predicate: (query) => showsCardWords(query.queryKey) }),
    ]);
    setFailure(failed);
    setRound((current) => current + 1);
  }

  return (
    <CardForm
      key={round}
      card={card.data}
      justSaved={round > 0 && failure === null}
      failure={failure}
      onDone={refresh}
    />
  );
}
