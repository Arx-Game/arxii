/**
 * AuraPicture (#5642): the aura as a moving picture that names its colours. Pointing at a
 * colour, or touching it, opens a card with the resonance's name. The name is read from what
 * the canvas drew there, so it follows the swirl under a still pointer.
 *
 * On the character sheet the card also gives what staff wrote about the resonance's affinity,
 * and the keyboard reaches the picture: focus opens a card that lists every resonance.
 */

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { swirlColors, type AuraColor, type AuraPicture as Picture } from '@/magic/auraPicture';
import { colorAt } from '@/magic/auraSwirl';
import { cn } from '@/lib/utils';
import { AuraColorName } from './AuraColorName';
import { AuraSwirl } from './AuraSwirl';

export interface AuraPictureProps {
  picture: Picture;
  /** What staff wrote about each affinity, by its name. With none, the card shows names only. */
  descriptions?: Readonly<Record<string, string>>;
  settledRing?: boolean;
  unsettled?: boolean;
  unsettledAffinity?: string;
  className?: string;
}

/** Where the pointer is, in the window's own coordinates. */
interface Point {
  x: number;
  y: number;
  touch: boolean;
}

/** Space kept between the card and the edge of the window, in pixels. */
const EDGE = 8;

/** The colours grouped by affinity, in the order they first come. */
function byAffinity(colors: readonly AuraColor[]): [string, AuraColor[]][] {
  const groups = new Map<string, AuraColor[]>();
  colors.forEach((color) => {
    groups.set(color.affinity_name, [...(groups.get(color.affinity_name) ?? []), color]);
  });
  return [...groups];
}

/** The card's words: each affinity's resonances, then what staff wrote about it. */
function CardWords({
  colors,
  descriptions,
}: {
  colors: readonly AuraColor[];
  descriptions: Readonly<Record<string, string>>;
}) {
  return (
    <div className="space-y-2">
      {byAffinity(colors).map(([affinity, rows]) => (
        <div key={affinity} className="space-y-1">
          {rows.map((color) => (
            <AuraColorName key={color.name} color={color} />
          ))}
          {descriptions[affinity] && (
            <p className="text-muted-foreground">{descriptions[affinity]}</p>
          )}
        </div>
      ))}
    </div>
  );
}

/** The card, placed above and beside `at` and kept inside the window. */
function Card({
  id,
  at,
  children,
}: {
  id: string;
  at: { x: number; y: number };
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const card = ref.current;
    if (!card) return;
    const { offsetWidth: width, offsetHeight: height } = card;
    const right = Math.max(EDGE, window.innerWidth - width - EDGE);
    const above = at.y - height - 12;
    const top = above >= EDGE ? above : at.y + 20;
    card.style.left = `${Math.min(at.x + 14, right)}px`;
    card.style.top = `${Math.max(EDGE, Math.min(top, window.innerHeight - height - EDGE))}px`;
  });
  return createPortal(
    <div
      ref={ref}
      id={id}
      role="tooltip"
      data-testid="aura-card"
      className="pointer-events-none fixed z-[70] max-w-72 rounded-md border bg-popover px-3 py-2 text-sm text-popover-foreground shadow-md"
    >
      {children}
    </div>,
    document.body
  );
}

const NO_DESCRIPTIONS: Readonly<Record<string, string>> = {};

export function AuraPicture({
  picture,
  descriptions = NO_DESCRIPTIONS,
  settledRing,
  unsettled,
  unsettledAffinity,
  className,
}: AuraPictureProps) {
  const cardId = useId();
  const box = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const point = useRef<Point | null>(null);
  const [named, setNamed] = useState<{ index: number; x: number; y: number } | null>(null);
  const [focusedAt, setFocusedAt] = useState<{ x: number; y: number } | null>(null);
  const colors = useMemo(() => swirlColors(picture), [picture]);

  /** Read the colour under the pointer again: the swirl moves while the pointer is still. */
  const readPoint = useCallback(() => {
    const at = point.current;
    const drawn = canvas.current;
    if (!at || !drawn) return;
    const { left, top, width, height } = drawn.getBoundingClientRect();
    const index = colorAt(drawn, (at.x - left) / width, (at.y - top) / height);
    setNamed((held) => {
      if (index === null) return null;
      const same = held?.index === index && held.x === at.x && held.y === at.y;
      return same ? held : { index, x: at.x, y: at.y };
    });
  }, []);

  const follow = (event: PointerEvent) => {
    point.current = {
      x: event.clientX,
      y: event.clientY,
      touch: event.pointerType === 'touch',
    };
    readPoint();
  };
  const drop = useCallback(() => {
    point.current = null;
    setNamed(null);
  }, []);
  const leave = () => {
    // A touch ends the moment the finger lifts; its card stays until the next touch or scroll.
    if (!point.current?.touch) drop();
  };

  const open = named !== null;
  useEffect(() => {
    if (!open) return undefined;
    const elsewhere = (event: globalThis.PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) drop();
    };
    document.addEventListener('pointerdown', elsewhere);
    document.addEventListener('scroll', drop, { passive: true, capture: true });
    return () => {
      document.removeEventListener('pointerdown', elsewhere);
      document.removeEventListener('scroll', drop, { capture: true });
    };
  }, [open, drop]);

  const explained = picture.colors.some((color) => descriptions[color.affinity_name]);
  const pointed = named ? picture.colors[named.index] : undefined;
  let card: ReactNode = null;
  if (named && pointed) {
    card = (
      <Card id={cardId} at={named}>
        <CardWords colors={[pointed]} descriptions={descriptions} />
      </Card>
    );
  } else if (focusedAt) {
    card = (
      <Card id={cardId} at={focusedAt}>
        <CardWords colors={picture.colors} descriptions={descriptions} />
      </Card>
    );
  }

  const swirl = (
    <AuraSwirl
      colors={colors}
      soulfrayStage={picture.soulfray_stage}
      settledRing={settledRing}
      unsettled={unsettled}
      unsettledAffinity={unsettledAffinity}
      canvasRef={canvas}
      onFrame={readPoint}
    />
  );
  const pointing = { onPointerMove: follow, onPointerDown: follow, onPointerLeave: leave };
  const shape = cn('block w-full cursor-help touch-pan-y', className);

  return (
    <>
      {explained ? (
        <button
          ref={box as React.RefObject<HTMLButtonElement>}
          type="button"
          aria-label="Aura"
          aria-describedby={focusedAt ? cardId : undefined}
          data-testid="aura-picture"
          className={cn(shape, 'border-0 bg-transparent p-0')}
          // A click names a colour and nothing more; only the keyboard opens the whole card.
          onMouseDown={(event) => event.preventDefault()}
          onFocus={(event) => {
            const { right, top } = event.currentTarget.getBoundingClientRect();
            setFocusedAt({ x: right, y: top });
          }}
          onBlur={() => setFocusedAt(null)}
          {...pointing}
        >
          {swirl}
        </button>
      ) : (
        <div
          ref={box as React.RefObject<HTMLDivElement>}
          role="img"
          aria-label="Aura"
          data-testid="aura-picture"
          className={shape}
          {...pointing}
        >
          {swirl}
        </div>
      )}
      {card}
    </>
  );
}
