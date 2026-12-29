// @vitest-environment happy-dom
import { afterEach, expect, it, vi } from 'vitest';
import { pinchAsWheel } from '../src/pinch.ts';

afterEach(() => vi.restoreAllMocks());

/** A map with its canvas, and the wheel events that reach it. */
function setup() {
  const map = document.createElement('div');
  const canvas = map.appendChild(document.createElement('canvas'));
  pinchAsWheel(map);
  const wheels: WheelEvent[] = [];
  map.addEventListener('wheel', (event) => wheels.push(event));
  const pinch = (type: string, scale: number) => {
    const event = new Event(type, { bubbles: true, cancelable: true });
    canvas.dispatchEvent(Object.assign(event, { scale }));
    return event;
  };
  return { wheels, pinch };
}

it('gives the map a wheel for a pinch in Safari, and leaves the page as large as it is', () => {
  const { wheels, pinch } = setup();
  for (let twice = 0; twice < 2; twice++) {
    expect(pinch('gesturestart', 1).defaultPrevented).toBe(true);
    for (const scale of [1.2, 2, 1]) expect(pinch('gesturechange', scale).defaultPrevented).toBe(true);
    expect(pinch('gestureend', 1).defaultPrevented).toBe(true);
  }
  expect(wheels).toHaveLength(6);
  const [closer, more, back, again] = wheels.map(({ deltaY }) => deltaY);
  expect(closer).toBeLessThan(0);
  expect(more).toBeLessThan(closer!);
  // Whatever the steps are, the same scale is the same zoom.
  expect(closer! + more! + back!).toBeCloseTo(0);
  expect(again).toBe(closer);
});

it('leaves the fingers on a screen to the map', () => {
  vi.spyOn(navigator, 'maxTouchPoints', 'get').mockReturnValue(5);
  const { wheels, pinch } = setup();
  expect(pinch('gesturechange', 2).defaultPrevented).toBe(false);
  expect(wheels).toHaveLength(0);
});
