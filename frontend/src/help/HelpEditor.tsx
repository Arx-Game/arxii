/**
 * The staff editor for one heading or label (#5346).
 *
 * Opened from a word's Edit mark while the Edit switch is on. For a heading stored in
 * the admin it holds three things: the heading's own words, the paragraph under it and
 * its help entry. For a label fixed in the code it holds the help entry alone.
 *
 * What it does and does not do, by owner ruling (2026-11-29):
 * - It saves words only. There is no field for an entry's lock or category.
 * - It cannot delete anything.
 * - A save that would empty or change text that was already there asks first and shows
 *   what was there. Writing into an empty field does not ask.
 * - Every text a save replaces is kept by the server and listed under its field with a
 *   Restore control.
 * - Rewording a heading keeps its help entry: the server renames the entry in the same
 *   save and keeps the old words as an alias.
 *
 * The server refuses every one of these saves from an account that is not staff.
 */

import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { LabelParts } from '@/components/LabelParts';
import { characterCreationKeys, useCGExplanations } from '@/character-creation/queries';
import { extractErrorMessage } from '@/lib/errors';
import { restoreCGCopyVersion, restoreHelpVersion, saveCGCopy, saveHelpEntry } from './api';
import { useHelp } from './helpContext';
import { helpKeys, useCGCopyVersions, useHelpEntry, useHelpVersions } from './queries';
import { normalizeHelpName, type HelpEditTarget, type TextVersion } from './types';

interface Words {
  heading: string;
  paragraph: string;
  hover: string;
  text: string;
  aliases: string;
}

interface Replaced {
  label: string;
  was: string;
}

function splitAliases(raw: string): string[] {
  return raw
    .split(',')
    .map((alias) => alias.trim())
    .filter(Boolean);
}

/** The fields whose existing words this save would empty or change. */
function replacedBy(before: Words, after: Words, target: HelpEditTarget): Replaced[] {
  const fields: [keyof Words, string, boolean][] = [
    ['heading', 'Heading', !!target.copyKey],
    ['paragraph', 'Paragraph under it', !!target.paragraphKey],
    ['hover', 'Help: mouse-over text', true],
    ['text', 'Help: text', true],
  ];
  return fields
    .filter(([key, , shown]) => shown && before[key] !== '' && before[key] !== after[key])
    .map(([key, label]) => ({ label, was: before[key] }));
}

export function VersionList({
  versions,
  onRestore,
  busy,
}: {
  versions: TextVersion[] | undefined;
  onRestore: (version: TextVersion) => void;
  busy: boolean;
}) {
  if (!versions || versions.length === 0) return null;
  return (
    <>
      <p className="help-versions-label">Earlier versions</p>
      <ul className="help-versions" aria-label="Earlier versions">
        {versions.map((version) => (
          <li key={version.id}>
            <span className="help-version-what">
              <span className="help-version-text">{version.text}</span>
              <span className="help-version-when">
                <LabelParts className="flex-nowrap">
                  {new Date(version.created_at).toLocaleString(undefined, {
                    month: 'short',
                    day: 'numeric',
                    hour: 'numeric',
                    minute: '2-digit',
                  })}
                  {version.saved_by}
                </LabelParts>
              </span>
            </span>
            <button
              type="button"
              className="help-close"
              disabled={busy}
              onClick={() => onRestore(version)}
            >
              Restore
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function EditorForm({
  target,
  entryId,
  initial,
  justSaved,
  onDone,
}: {
  target: HelpEditTarget;
  entryId: number | null;
  initial: Words;
  /** The save that reloaded this form succeeded; said until the next edit. */
  justSaved: boolean;
  onDone: (name: string) => Promise<void>;
}) {
  const help = useHelp();
  const [words, setWords] = useState<Words>(initial);
  const [asking, setAsking] = useState<Replaced[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(justSaved);
  const askRef = useRef<HTMLDivElement>(null);

  // The question sits at the foot of the editor; bring it into view when it appears.
  useEffect(() => {
    if (asking) askRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [asking]);

  const headingVersions = useCGCopyVersions(target.copyKey, true);
  const paragraphVersions = useCGCopyVersions(target.paragraphKey, true);
  const helpVersions = useHelpVersions(entryId, true);
  const versionsOf = (field: 'text' | 'hover') =>
    helpVersions.data?.filter((version) => version.field === field);

  const set = (key: keyof Words) => (value: string) => {
    setSaved(false);
    setAsking(null);
    setWords((current) => ({ ...current, [key]: value }));
  };

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setError(null);
    try {
      const name = await action();
      await onDone(name);
    } catch (error_) {
      setError(extractErrorMessage(error_, 'The save failed. Nothing was changed.'));
    } finally {
      setBusy(false);
      setAsking(null);
    }
  }

  async function write(): Promise<string> {
    let name = target.name;
    const headingChanged = !!target.copyKey && words.heading !== initial.heading;
    if (target.copyKey && headingChanged) {
      await saveCGCopy(target.copyKey, words.heading, initial.heading);
      if (words.heading.trim()) name = words.heading.trim();
    }
    if (target.paragraphKey && words.paragraph !== initial.paragraph) {
      await saveCGCopy(target.paragraphKey, words.paragraph, '');
    }
    const aliases = splitAliases(words.aliases);
    const helpChanged =
      words.hover !== initial.hover ||
      words.text !== initial.text ||
      words.aliases !== initial.aliases;
    if (entryId !== null && (helpChanged || name !== target.name)) {
      // The server kept the old words as an alias when it renamed the entry; keep it here too.
      if (
        name !== target.name &&
        !aliases.some((alias) => normalizeHelpName(alias) === normalizeHelpName(target.name))
      ) {
        aliases.push(target.name);
      }
      await saveHelpEntry(entryId, {
        name,
        text: words.text,
        hover_text: words.hover,
        aliases,
      });
    } else if (entryId === null && (words.text.trim() || words.hover.trim())) {
      await saveHelpEntry(null, { name, text: words.text, hover_text: words.hover, aliases });
    }
    return name;
  }

  function save() {
    const replaced = replacedBy(initial, words, target);
    if (replaced.length > 0 && asking === null) {
      setAsking(replaced);
      return;
    }
    void run(write);
  }

  const restoreCopy = (key: string) => (version: TextVersion) =>
    void run(async () => {
      await restoreCGCopyVersion(key, version.id);
      return key === target.copyKey && version.text.trim() ? version.text.trim() : target.name;
    });
  const restoreHelp = (version: TextVersion) =>
    void run(async () => {
      if (entryId !== null) await restoreHelpVersion(entryId, version.id);
      return target.name;
    });

  return (
    <section className="help-editor" aria-label={`Editing ${target.name}`}>
      <div className="help-card-top">
        <h2 className="help-editor-title">Editing: {target.name}</h2>
        <button type="button" className="help-close" onClick={() => help?.closeEditor()}>
          Close
        </button>
      </div>

      {target.copyKey && (
        <>
          <label htmlFor="help-edit-heading">Heading</label>
          <input
            id="help-edit-heading"
            type="text"
            value={words.heading}
            onChange={(event) => set('heading')(event.target.value)}
          />
          <VersionList
            versions={headingVersions.data}
            onRestore={restoreCopy(target.copyKey)}
            busy={busy}
          />
        </>
      )}
      {target.paragraphKey && (
        <>
          <label htmlFor="help-edit-paragraph">Paragraph under it</label>
          <textarea
            id="help-edit-paragraph"
            rows={4}
            value={words.paragraph}
            onChange={(event) => set('paragraph')(event.target.value)}
          />
          <VersionList
            versions={paragraphVersions.data}
            onRestore={restoreCopy(target.paragraphKey)}
            busy={busy}
          />
        </>
      )}

      <label htmlFor="help-edit-hover">Help: mouse-over text</label>
      <textarea
        id="help-edit-hover"
        rows={3}
        value={words.hover}
        onChange={(event) => set('hover')(event.target.value)}
      />
      <VersionList versions={versionsOf('hover')} onRestore={restoreHelp} busy={busy} />

      <label htmlFor="help-edit-text">Help: text</label>
      <textarea
        id="help-edit-text"
        rows={6}
        value={words.text}
        onChange={(event) => set('text')(event.target.value)}
      />
      <VersionList versions={versionsOf('text')} onRestore={restoreHelp} busy={busy} />

      <label htmlFor="help-edit-aliases">Help: aliases</label>
      <input
        id="help-edit-aliases"
        type="text"
        value={words.aliases}
        onChange={(event) => set('aliases')(event.target.value)}
      />

      {asking && (
        <div
          ref={askRef}
          className="help-ask"
          role="alertdialog"
          aria-label="Replace existing text"
        >
          <p>This save replaces text that was already there:</p>
          {asking.map((item) => (
            <div key={item.label} className="help-ask-item">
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

export function HelpEditor({ target }: { target: HelpEditTarget }) {
  const help = useHelp();
  const queryClient = useQueryClient();
  const { data: copy } = useCGExplanations();
  const entry = help?.find(target.name);
  const detail = useHelpEntry(entry?.id ?? null);
  // Each save or restore reloads the form from what the server now holds.
  const [round, setRound] = useState(0);

  const needsCopy = !!target.copyKey || !!target.paragraphKey;
  const waiting = (needsCopy && !copy) || (!!entry && !detail.data);
  if (!help || waiting) {
    return (
      <section className="help-editor" aria-label={`Editing ${target.name}`}>
        <h2 className="help-editor-title">Editing: {target.name}</h2>
      </section>
    );
  }

  const initial: Words = {
    heading: target.name,
    paragraph: (target.paragraphKey && copy?.[target.paragraphKey]) || '',
    hover: detail.data?.hover_text ?? '',
    text: detail.data?.text ?? '',
    aliases: (detail.data?.aliases ?? []).join(', '),
  };

  async function refresh(name: string) {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: helpKeys.all }),
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.explanations() }),
    ]);
    setRound((current) => current + 1);
    if (name !== target.name) help?.edit({ ...target, name });
  }

  return (
    <EditorForm
      key={round}
      target={target}
      entryId={entry?.id ?? null}
      initial={initial}
      justSaved={round > 0}
      onDone={refresh}
    />
  );
}
