import { useState, type ReactNode } from 'react';
import { HelpEditSwitch, HelpPanelSlot } from '@/help/HelpPanel';
import { HelpWord } from '@/help/HelpWord';
import { Stage } from '../types';
import { ChapterRailContext } from './chapterRail';
import { stageEyebrow } from './ContentsRail';

interface ChapterLeafProps {
  stage: Stage;
  title: string;
  /** The `CGExplanation` key the title comes from, so staff can reword it in place (#5346). */
  titleKey?: string;
  /** Admin-editable intro copy; rendered as one paragraph, absent when empty (render-or-vanish). */
  intro?: string;
  /** The `CGExplanation` key of the intro, so staff can edit or empty it in place (#5346). */
  introKey?: string;
  /** The right-hand panel: the "CG selections" every stage shows, then the stage's notes. */
  aside?: ReactNode;
  /**
   * The leaf is grids and takes the whole room instead of a reading column, and the
   * panel ends with a slot the stage fills from deep inside itself with
   * `useChapterRail` (the life page's choices, under the same "CG selections" as every
   * other stage; #5148).
   */
  railSlot?: boolean;
  /**
   * The leaf holds a grid of cards and takes the whole room, with no slot in the panel
   * (#5630, the personality grid of Final Touches). The stage keeps its single-column
   * parts at reading width itself.
   */
  grids?: boolean;
  className?: string;
  children: ReactNode;
}

export function ChapterLeaf({
  stage,
  title,
  titleKey,
  intro,
  introKey,
  aside,
  railSlot,
  grids,
  className,
  children,
}: ChapterLeafProps) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const kind = railSlot || grids ? 'chapter-grids' : '';
  return (
    <div className={['chapter', kind, className ?? ''].filter(Boolean).join(' ')}>
      <div className="chapter-main">
        <span className="chapter-no">{stageEyebrow(stage)}</span>
        <HelpEditSwitch />
        <h1>
          <HelpWord copyKey={titleKey} paragraphKey={introKey}>
            {title}
          </HelpWord>
        </h1>
        {intro && (
          <div className="leaf-body">
            <p>{intro}</p>
          </div>
        )}
        <ChapterRailContext.Provider value={slot}>{children}</ChapterRailContext.Provider>
      </div>
      {(aside || railSlot) && (
        <aside aria-label="Marginalia">
          <HelpPanelSlot />
          {aside}
          {railSlot && <div className="rail-slot" ref={setSlot} />}
        </aside>
      )}
    </div>
  );
}
