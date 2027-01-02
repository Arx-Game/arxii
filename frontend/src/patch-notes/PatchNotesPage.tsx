/**
 * What each released version changed (#6241). The text is written by hand on the
 * version's GitHub release; the server reads it from there.
 */

import { useQuery } from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Skeleton } from '@/components/ui/skeleton';
import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';
import { markdownProse } from '@/lib/markdownProse';
import { cn } from '@/lib/utils';

type PatchNote = components['schemas']['PatchNote'];

async function fetchPatchNotes(): Promise<PatchNote[]> {
  const res = await apiFetch('/api/patch-notes/');
  if (!res.ok) {
    throw new Error('Failed to load patch notes');
  }
  return res.json();
}

function releaseDate(note: PatchNote): string {
  return new Date(note.published_at).toLocaleDateString(undefined, { dateStyle: 'long' });
}

export function PatchNotesPage() {
  const {
    data: notes,
    isLoading,
    isError,
  } = useQuery({ queryKey: ['patch-notes'], queryFn: fetchPatchNotes });

  return (
    <div className="container mx-auto max-w-3xl space-y-8 px-4 py-12">
      <h1 className="text-3xl font-bold tracking-tight">Patch Notes</h1>
      {isLoading && <Skeleton className="h-40" aria-busy="true" />}
      {isError && !notes && <p role="alert">Patch notes did not load.</p>}
      {notes?.length === 0 && <p className="text-muted-foreground">No patch notes yet.</p>}
      {notes?.map((note) => (
        <article key={note.version} className="space-y-3 border-t border-border pt-6">
          <header className="flex flex-wrap items-baseline gap-x-3">
            <h2 className="text-xl font-semibold">{note.version}</h2>
            <time dateTime={note.published_at} className="text-sm text-muted-foreground">
              {releaseDate(note)}
            </time>
          </header>
          <div
            className={cn(
              markdownProse,
              '[overflow-wrap:anywhere] [&_:is(h1,h2,h3,h4)]:mb-2 [&_:is(h1,h2,h3,h4)]:mt-4',
              '[&_:is(h1,h2,h3,h4)]:font-semibold'
            )}
          >
            {/* The version is this section's h2, so its author's headings start at h3. */}
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ h1: 'h3', h2: 'h3' }}>
              {note.text}
            </ReactMarkdown>
          </div>
        </article>
      ))}
    </div>
  );
}
