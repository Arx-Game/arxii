import { type ReactNode, useEffect } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { GripVertical } from 'lucide-react';

import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Notice, SectionHeading } from '@/components/DetailsBoxText';
import { PersonaAvatar } from '@/components/PersonaAvatar';
import { FormattedContent } from '@/components/FormattedContent';
import { TargetMenu } from '@/game/target-menu/TargetMenu';
import type { VisibleWornItem } from '@/inventory/api';
import { cn } from '@/lib/utils';
import type { SoulfrayWarningData } from '@/scenes/actionTypes';
import { SoulfrayWarning } from '@/scenes/components/SoulfrayWarning';

import { CharacterLookView } from './CharacterLookView';
import type { CharacterLook, FindingLine, SightChoice, StudyChoice } from './lookData';
import { useDraggable } from './useDraggable';
import { NO_DESCRIPTION } from '@/components/ui/dialog';

export interface LookDialogProps {
  partition?: string;
  actorId?: number | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  personaName: string;
  thumbnailUrl?: string | null;
  text: string;
  isLoading: boolean;
  visibleWornItems?: VisibleWornItem[];
  /** The character's parts (#5403); without them the dialog draws `text`. */
  look?: CharacterLook | null;
  /** The sight techniques the viewer can cast and then study with (#5423). */
  sights?: SightChoice[];
  /** The hidden things a sense caught, each studied by its handle. */
  findings?: FindingLine[];
  /** Study them: a general study, a named question, a finding, or with a sight. */
  onStudy?: (choice: StudyChoice) => void;
  /** What the last study read, kept above the look. */
  studyNote?: string | null;
  /** A sight just cast: the line it answered and the status chips, kept above its look. */
  cast?: { message: string; chips: string[] } | null;
  /** A sight cast waiting for the player to accept the Soulfray it would cost. */
  soulfray?: {
    warning: SoulfrayWarningData;
    techniqueName: string;
    onConfirm: () => void;
    onCancel: () => void;
  } | null;
  /** Omitted for a glance, which has no footer. */
  onViewSheet?: () => void;
  /** The report page with this face filled in; omitted for a look at oneself. */
  reportHref?: string;
}

/** The line a cast sight answered and the status chips it raised. */
function CastNote({ message, chips }: { message: string; chips: string[] }) {
  return (
    <div className="mb-2 space-y-2">
      {message && <Notice>{message}</Notice>}
      <ul className="flex flex-wrap gap-2">
        {chips.map((chip, index) => (
          // The first chip names the sight, and is the filled one.
          <li
            key={chip}
            className={cn(
              'rounded-xl border px-2.5 py-0.5 text-xs font-semibold',
              index === 0 && 'border-primary bg-primary text-primary-foreground'
            )}
          >
            {chip}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The named questions the Study menu asks, beside a general study and the sights. */
const STUDY_PURPOSES: { purpose: string; label: string }[] = [
  { purpose: 'identity', label: 'Identity' },
  { purpose: 'mood', label: 'Mood' },
  { purpose: 'threat', label: 'Threat' },
];

function StudyMenu({
  sights,
  onStudy,
}: {
  sights: SightChoice[];
  onStudy: (choice: StudyChoice) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm">
          Study
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => onStudy({})}>Hidden things</DropdownMenuItem>
        {STUDY_PURPOSES.map(({ purpose, label }) => (
          <DropdownMenuItem key={purpose} onSelect={() => onStudy({ purpose })}>
            {label}
          </DropdownMenuItem>
        ))}
        {sights.length > 0 && <DropdownMenuSeparator />}
        {sights.map((sight) => (
          <DropdownMenuItem
            key={sight.technique_id}
            onSelect={() => onStudy({ technique_id: sight.technique_id })}
          >
            Cast {sight.name}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The hidden things a sense caught, numbered as telnet numbers them, each one to study. */
function Findings({
  findings,
  onStudy,
}: {
  findings: FindingLine[];
  onStudy?: (choice: StudyChoice) => void;
}) {
  if (findings.length === 0) return null;
  return (
    <ol className="mb-2 list-decimal space-y-1 pl-5" aria-label="Findings">
      {findings.map((finding) => (
        <li key={finding.handle}>
          <span className="mr-2">{finding.text}</span>
          {onStudy && (
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0"
              onClick={() => onStudy({ purpose: finding.handle })}
            >
              Study
            </Button>
          )}
        </li>
      ))}
    </ol>
  );
}

/**
 * A draggable, overlay-less "Look" dialog (#4030 demo Screen 2). Built directly on
 * @radix-ui/react-dialog rather than components/ui/dialog.tsx's `DialogContent`,
 * which always renders the black overlay — this panel floats over the play column
 * without dimming it, so the reader stays readable while the dialog is open.
 */
export function LookDialog({
  partition = '',
  actorId = null,
  open,
  onOpenChange,
  personaName,
  thumbnailUrl,
  text,
  isLoading,
  visibleWornItems = [],
  look = null,
  sights = [],
  findings = [],
  onStudy,
  studyNote = null,
  cast = null,
  soulfray = null,
  onViewSheet,
  reportHref,
}: LookDialogProps) {
  const { offset, handleProps, reset } = useDraggable();

  useEffect(() => {
    if (!open) {
      reset();
    }
    // reset() is intentionally excluded: it is a fresh function each render, and
    // including it would re-run this effect (and reset the offset) every render
    // while the dialog is closed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const worn =
    visibleWornItems.length > 0 ? (
      <section className="mt-3 border-t pt-3" aria-label="Visible worn items">
        <SectionHeading className="mb-2">Wearing</SectionHeading>
        <ul className="space-y-1">
          {visibleWornItems.map((item) => (
            <li key={`${item.id}-${item.body_region}-${item.equipment_layer}`}>
              <TargetMenu
                partition={partition}
                actorId={actorId}
                target={
                  item.owner_persona_id === undefined
                    ? { kind: 'items', target_id: item.id }
                    : {
                        kind: 'items',
                        target_id: item.id,
                        owner_persona_id: item.owner_persona_id,
                      }
                }
              >
                <button type="button" className="text-left hover:underline">
                  {item.display_name}{' '}
                  <span className="text-muted-foreground">({item.body_region})</span>
                </button>
              </TargetMenu>
            </li>
          ))}
        </ul>
      </section>
    ) : undefined;

  let body: ReactNode;
  if (isLoading) {
    body = 'Looking…';
  } else if (look) {
    body = <CharacterLookView look={look} wearing={worn} />;
  } else {
    body = (
      <>
        <FormattedContent content={text} className="whitespace-pre-wrap" />
        {worn}
      </>
    );
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange} modal={false}>
      <Dialog.Portal>
        <Dialog.Content
          {...NO_DESCRIPTION}
          className={cn(
            'fixed left-1/2 top-24 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2',
            'max-h-[70vh] overflow-y-auto rounded-lg border bg-background shadow-lg'
          )}
          style={{
            transform: `translate(calc(-50% + ${offset.x}px), ${offset.y}px)`,
          }}
        >
          <div
            data-testid="look-dialog-handle"
            className="flex cursor-move items-center gap-2 border-b px-3 py-2"
            onPointerDown={handleProps.onPointerDown}
          >
            <GripVertical className="size-4 shrink-0 text-muted-foreground" />
            <PersonaAvatar source={{ name: personaName, thumbnailUrl }} size="sm" />
            <Dialog.Title className="flex-1 truncate text-sm font-semibold">
              {personaName}
            </Dialog.Title>
            <Dialog.Close
              aria-label="Close"
              className="rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2"
            >
              &times;
            </Dialog.Close>
          </div>
          <div className="px-3 py-3 text-sm">
            {soulfray && (
              <div className="mb-3">
                <SoulfrayWarning {...soulfray} />
              </div>
            )}
            {cast && <CastNote message={cast.message} chips={cast.chips} />}
            {studyNote && (
              <div className="mb-2">
                <Notice>
                  <FormattedContent content={studyNote} className="whitespace-pre-wrap" />
                </Notice>
              </div>
            )}
            {!isLoading && <Findings findings={findings} onStudy={onStudy} />}
            {body}
          </div>
          {onViewSheet && (
            <div className="flex flex-wrap justify-end gap-2 border-t px-3 py-2">
              {onStudy && !isLoading && <StudyMenu sights={sights} onStudy={onStudy} />}
              <Button variant="outline" size="sm" onClick={onViewSheet}>
                View sheet
              </Button>
              {reportHref && (
                <Button asChild variant="ghost" size="sm">
                  {/* A new tab, so the scene stays where it is. */}
                  <a href={reportHref} target="_blank" rel="noopener">
                    Report
                  </a>
                </Button>
              )}
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
