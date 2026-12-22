/**
 * AuraSwirl (#5231, #5642): a character's aura as one swirling mass of colour. Each colour
 * covers its share of the disc; a kindled one spreads and burns past the edge, and Soulfray
 * breaks the mass apart. Character creation, a look and the character sheet all draw it here.
 *
 * It animates while it is on screen in a visible tab, and draws one still frame when the
 * viewer prefers reduced motion. The drawing is in `auraSwirl.ts`.
 */

import { useEffect, useMemo, useRef, type CSSProperties, type RefObject } from 'react';
import {
  MOST_DAMAGE,
  auraLight,
  auraPaints,
  drawAura,
  type AuraColorInput,
} from '@/magic/auraSwirl';
import { affinitySlug } from '@/magic/aura';

/** Pixels per side of the drawing buffer. */
const CANVAS_SIZE = 168;
/** The shortest wait between two drawn frames, in milliseconds. */
const FRAME_MS = 33;
/** Drawing may take at most one part in this many of the page's time. */
const IDLE_PARTS = 3;
/** The phase the clock starts at, in seconds: a moment the demo opens on. */
const START = 8;

export interface AuraSwirlProps {
  /** The colours, the largest share first. */
  colors: readonly AuraColorInput[];
  /** Soulfray's stage, counted from 1; 0 for none. A stage past the last drawing draws as it. */
  soulfrayStage?: number;
  /** An unsettled aura churns. */
  unsettled?: boolean;
  /** Draws the dashed line that marks who the character is. */
  settledRing?: boolean;
  /** Character creation's look: a wide bloom and a lit rim, with no room kept for a glow. */
  lit?: boolean;
  /** The affinity unsettling the character, which colours the dashed line. */
  unsettledAffinity?: string;
  className?: string;
  /** The canvas, for a caller that asks `colorAt` what is drawn under a point. */
  canvasRef?: RefObject<HTMLCanvasElement | null>;
  /** Called after each frame. */
  onFrame?: () => void;
}

const LAYER: CSSProperties = { position: 'absolute', inset: 0, width: '100%', height: '100%' };

/** Leaves the disc the size it is in creation, though the canvas keeps room for flares. */
const LIT_CANVAS: CSSProperties = { ...LAYER, inset: '-5%', width: '110%', height: '110%' };

const RIM: CSSProperties = {
  position: 'absolute',
  inset: '20%',
  borderRadius: '50%',
  borderWidth: '2px',
  borderStyle: 'solid',
};

const RING: CSSProperties = {
  position: 'absolute',
  inset: '16.5%',
  borderRadius: '50%',
  borderWidth: '1.5px',
  borderStyle: 'dashed',
  borderColor: 'rgb(232 226 212 / 0.6)',
  pointerEvents: 'none',
};

function ringStyle(unsettled: boolean, affinity: string): CSSProperties {
  if (!unsettled || !affinity) return RING;
  return { ...RING, borderColor: `var(--aura-${affinitySlug(affinity)}-glow, var(--aura-other))` };
}

function prefersStill(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function AuraSwirl({
  colors,
  soulfrayStage = 0,
  unsettled = false,
  settledRing = false,
  lit = false,
  unsettledAffinity = '',
  className,
  canvasRef,
  onFrame,
}: AuraSwirlProps) {
  const ownCanvas = useRef<HTMLCanvasElement>(null);
  const held = canvasRef ?? ownCanvas;
  /** The running clock in seconds; a redraw after a prop change keeps this phase. */
  const clock = useRef(START);
  const frameDone = useRef(onFrame);
  useEffect(() => {
    frameDone.current = onFrame;
  }, [onFrame]);
  const spec = useMemo(
    () => ({
      paints: auraPaints(colors),
      damage: Math.min(MOST_DAMAGE, soulfrayStage),
      unsettled,
      lit,
    }),
    [colors, soulfrayStage, unsettled, lit]
  );
  const light = useMemo(() => (lit ? auraLight(colors) : null), [lit, colors]);

  useEffect(() => {
    const canvas = held.current;
    if (!canvas) return undefined;
    const paint = () => {
      drawAura(canvas, spec, clock.current);
      frameDone.current?.();
    };
    paint();
    if (prefersStill() || typeof requestAnimationFrame !== 'function') return undefined;

    let onScreen = true;
    const watcher = new IntersectionObserver((entries) => {
      onScreen = entries.at(-1)?.isIntersecting ?? onScreen;
    });
    watcher.observe(canvas);
    let handle = 0;
    let due = 0;
    let last = 0;
    const tick = (now: number) => {
      handle = requestAnimationFrame(tick);
      // The clock counts only the time the aura was drawn, so it never jumps ahead.
      const passed = Math.min(now - last, 100);
      last = now;
      if (!onScreen || document.hidden) return;
      clock.current += passed / 1000;
      if (now < due) return;
      const began = performance.now();
      paint();
      due = now + Math.max(FRAME_MS, (performance.now() - began) * IDLE_PARTS);
    };
    handle = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(handle);
      watcher.disconnect();
    };
  }, [held, spec]);

  return (
    <div
      className={className}
      style={{ position: 'relative', width: '100%', aspectRatio: '1 / 1' }}
    >
      {light && (
        <i
          aria-hidden="true"
          data-layer="bloom"
          style={{ ...LAYER, borderRadius: '50%', background: light.bloom }}
        />
      )}
      <canvas
        ref={held}
        width={CANVAS_SIZE}
        height={CANVAS_SIZE}
        aria-hidden="true"
        style={light ? LIT_CANVAS : LAYER}
      />
      {light && (
        <i
          aria-hidden="true"
          data-layer="rim"
          style={{
            ...RIM,
            borderColor: light.rimBorderColor,
            boxShadow: light.rimBoxShadow,
            opacity: light.rimOpacity,
          }}
        />
      )}
      {settledRing && (
        <i
          aria-hidden="true"
          data-testid="aura-settled-ring"
          style={ringStyle(unsettled, unsettledAffinity)}
        />
      )}
    </div>
  );
}
