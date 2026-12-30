import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AuraPicture as Picture } from '@/magic/auraPicture';
import { colorAt } from '@/magic/auraSwirl';
import { AuraPicture } from './AuraPicture';

/** The picture fills this square of the window. */
const BOX = { left: 100, top: 200, size: 300 };

const PICTURE: Picture = {
  colors: [
    {
      name: 'Devotion',
      affinity_name: 'Primal',
      color_hex: '#2F8A74',
      percent: 60,
      strength: 0,
      strength_name: '',
    },
    {
      name: 'Fury',
      affinity_name: 'Primal',
      color_hex: '#D23B2A',
      percent: 40,
      strength: 3,
      strength_name: 'blazing',
    },
  ],
  strengths: 3,
  soulfray_stage: 0,
  soulfray_stages: 0,
  soulfray_name: '',
};

/** A place in the window where the drawing put this colour. */
function placeOf(index: number) {
  const canvas = document.querySelector('canvas')!;
  for (let x = 0.05; x < 1; x += 0.01) {
    for (let y = 0.05; y < 1; y += 0.01) {
      if (colorAt(canvas, x, y) === index) {
        return { clientX: BOX.left + x * BOX.size, clientY: BOX.top + y * BOX.size };
      }
    }
  }
  throw new Error(`Nothing is drawn in colour ${index}`);
}

describe('AuraPicture', () => {
  beforeEach(() => {
    // A real pixel buffer, so the names come from what is drawn; one still frame, so a test
    // can point at it.
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(
      () =>
        ({
          createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
          putImageData: () => undefined,
        }) as unknown as CanvasRenderingContext2D
    );
    vi.spyOn(HTMLCanvasElement.prototype, 'getBoundingClientRect').mockReturnValue(
      new DOMRect(BOX.left, BOX.top, BOX.size, BOX.size)
    );
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('names the colour under the mouse, with its strength, until the mouse leaves', () => {
    render(<AuraPicture picture={PICTURE} />);
    const picture = screen.getByRole('img', { name: 'Aura' });
    expect(screen.queryByTestId('aura-card')).not.toBeInTheDocument();

    fireEvent.pointerMove(picture, placeOf(0));
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^DevotionPrimal$/);
    fireEvent.pointerMove(picture, placeOf(1));
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^FuryPrimalBlazing$/);

    // The corner of the picture holds none of the aura.
    fireEvent.pointerMove(picture, { clientX: BOX.left + 2, clientY: BOX.top + 2 });
    expect(screen.queryByTestId('aura-card')).not.toBeInTheDocument();
    fireEvent.pointerMove(picture, placeOf(1));
    fireEvent.pointerLeave(picture);
    expect(screen.queryByTestId('aura-card')).not.toBeInTheDocument();
  });

  it('keeps the name after a touch lifts, until the next touch somewhere else', () => {
    render(<AuraPicture picture={PICTURE} />);
    const picture = screen.getByRole('img', { name: 'Aura' });
    fireEvent.pointerDown(picture, { ...placeOf(1), pointerType: 'touch' });
    fireEvent.pointerLeave(picture, { pointerType: 'touch' });
    expect(screen.getByTestId('aura-card')).toHaveTextContent('Fury');

    fireEvent.pointerDown(document.body, { pointerType: 'touch' });
    expect(screen.queryByTestId('aura-card')).not.toBeInTheDocument();
  });

  it('gives the description of the resonance under the mouse, and lists all on focus', () => {
    const descriptions = { Fury: 'What you feel.', Primal: 'The whole affinity.' };
    render(<AuraPicture picture={PICTURE} descriptions={descriptions} />);
    const picture = screen.getByRole('button', { name: 'Aura' });
    fireEvent.pointerMove(picture, placeOf(1));
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^FuryPrimalBlazingWhat you feel\.$/);
    fireEvent.pointerLeave(picture);

    act(() => picture.focus());
    const card = screen.getByRole('tooltip');
    expect(card).toHaveTextContent(/^DevotionPrimalFuryPrimalBlazingWhat you feel\.$/);
    expect(picture).toHaveAttribute('aria-describedby', card.id);
  });

  it('keeps the card open while the swirl moves on under a still mouse', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
    const queue: FrameRequestCallback[] = [];
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((next) => queue.push(next));
    render(<AuraPicture picture={PICTURE} />);
    const picture = screen.getByRole('img', { name: 'Aura' });
    const canvas = document.querySelector('canvas')!;
    const place = placeOf(1);
    const drawnThere = () =>
      colorAt(canvas, (place.clientX - BOX.left) / BOX.size, (place.clientY - BOX.top) / BOX.size);
    fireEvent.pointerMove(picture, place);

    let now = 1e7;
    for (let i = 0; i < 600 && drawnThere() === 1; i++) {
      act(() => queue.shift()!((now += 1000)));
    }
    expect(drawnThere()).not.toBe(1);
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^FuryPrimalBlazing$/);
    // A hand's tremor is not a move to another colour.
    fireEvent.pointerMove(picture, { clientX: place.clientX + 2, clientY: place.clientY });
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^FuryPrimalBlazing$/);

    fireEvent.pointerMove(picture, placeOf(0));
    expect(screen.getByTestId('aura-card')).toHaveTextContent(/^DevotionPrimal$/);
  });

  it('draws one frame and asks for no more when the reader prefers less motion', () => {
    const frames = vi.spyOn(window, 'requestAnimationFrame');
    render(<AuraPicture picture={PICTURE} />);
    expect(frames).not.toHaveBeenCalled();
    expect(colorAt(document.querySelector('canvas')!, 0.5, 0.5)).not.toBeNull();
  });

  it('does not draw while it is off the screen', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
    let seen: IntersectionObserverCallback = () => undefined;
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        constructor(callback: IntersectionObserverCallback) {
          seen = callback;
        }
        observe = () => undefined;
        disconnect = () => undefined;
      }
    );
    const queue: FrameRequestCallback[] = [];
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((next) => queue.push(next));
    const draws = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(
      () =>
        ({
          createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
          putImageData: draws,
        }) as unknown as CanvasRenderingContext2D
    );
    const visible = (isIntersecting: boolean) =>
      seen([{ isIntersecting } as IntersectionObserverEntry], {} as IntersectionObserver);
    let now = 1e7;
    const frame = () => queue.shift()!((now += 1000));

    render(<AuraPicture picture={PICTURE} />);
    expect(draws).toHaveBeenCalledTimes(1);
    frame();
    expect(draws).toHaveBeenCalledTimes(2);
    visible(false);
    frame();
    frame();
    expect(draws).toHaveBeenCalledTimes(2);
    visible(true);
    frame();
    expect(draws).toHaveBeenCalledTimes(3);
  });
});
