/**
 * AuraPicture (#5642, #6102): the aura as a moving picture that names its colours. Pointing at a
 * colour, or touching it, opens a card with the resonance's name, read from what the canvas
 * drew there. An open card stays while the swirl moves on under a still pointer.
 *
 * On the character sheet the card also gives what staff wrote about the resonance, and the
 * keyboard reaches the picture: focus opens a card that lists every resonance.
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
  /** What staff wrote about each resonance, by its name. With none, the card shows names only. */
  descriptions?: Readonly<Record<string, string>>;
  settledRing?: boolean;
  unsettled?: boolean;
  unsettledAffinity?: string;
  className?: string;
}

/** The resonance a card names, and where the pointer was when it opened. */
interface Named {
  name: string;
  x: number;
  y: number;
}

/** Where the pointer is, in the window's own coordinates. */
interface Point {
  x: number;
  y: number;
  touch: boolean;
}

/** Space kept between the card and the edge of the window, in pixels. */
const EDGE = 8;
/** How far the pointer moves, in pixels, before an open card reads the colour again. */
const HOLD = 4;

/** The card's words: each resonance, then what staff wrote about it. */
function CardWords({
  colors,
  descriptions,
}: {
  colors: readonly AuraColor[];
  descriptions: Readonly<Record<string, string>>;
}) {
  return (
    <div className="space-y-2">
      {colors.map((color) => (
        <div key={color.name} className="space-y-1">
          <AuraColorName color={color} />
          {descriptions[color.name] && (
            <p className="text-muted-foreground">{descriptions[color.name]}</p>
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
  const [named, setNamed] = useState<Named | null>(null);
  const [focusedAt, setFocusedAt] = useState<{ x: number; y: number } | null>(null);
  const colors = useMemo(() => swirlColors(picture), [picture]);

  /** The resonance drawn under the pointer now. */
  const underPoint = useCallback((): Named | null => {
    const at = point.current;
    const drawn = canvas.current;
    if (!at || !drawn) return null;
    const { left, top, width, height } = drawn.getBoundingClientRect();
    const index = colorAt(drawn, (at.x - left) / width, (at.y - top) / height);
    const color = index === null ? undefined : picture.colors[index];
    return color ? { name: color.name, x: at.x, y: at.y } : null;
  }, [picture]);

  /** A swirl that reaches a waiting pointer opens the card; one that moves on leaves it open. */
  const readFrame = useCallback(() => setNamed((held) => held ?? underPoint()), [underPoint]);

  const track = (event: PointerEvent) => {
    point.current = {
      x: event.clientX,
      y: event.clientY,
      touch: event.pointerType === 'touch',
    };
  };
  const press = (event: PointerEvent) => {
    track(event);
    setNamed(underPoint());
  };
  const follow = (event: PointerEvent) => {
    track(event);
    const still = named && Math.hypot(event.clientX - named.x, event.clientY - named.y) < HOLD;
    if (!still) setNamed(underPoint());
  };
  const drop = useCallback(() => {
    point.current = null;
    setNamed(null);
  }, []);
  const leave = () => {
    // A touch ends the moment the finger lifts; its card stays until the next touch or scroll.
    if (!point.current?.touch || !named) drop();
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

  const explained = picture.colors.some((color) => descriptions[color.name]);
  const pointed = named && picture.colors.find((color) => color.name === named.name);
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
      onFrame={readFrame}
    />
  );
  const pointing = { onPointerMove: follow, onPointerDown: press, onPointerLeave: leave };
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
