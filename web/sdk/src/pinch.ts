/** The part that is used of the events that only Safari has. */
interface GestureEvent extends UIEvent {
  /** 1 at the beginning, 2 with the fingers twice as far apart. */
  readonly scale: number;
  readonly clientX: number;
  readonly clientY: number;
}

/** With this many, the map follows the fingers: MapLibre makes a hundredth of it, and half of that, into the zoom. */
const PIXELS = 200;

/**
 * Makes the wheel events out of a pinch on the trackpad that other browsers send by themselves. Safari on a Mac sends
 * gestures instead, which MapLibre does not know, and enlarges the whole page.
 */
export function pinchAsWheel(element: HTMLElement): void {
  // An iPad sends gestures beside the events of the fingers, which the map follows already.
  if (navigator.maxTouchPoints > 0) return;
  let last = 1;
  const listen = (type: string, action: (gesture: GestureEvent) => void) =>
    element.addEventListener(
      type,
      (event) => {
        event.preventDefault();
        action(event as GestureEvent);
      },
      { passive: false },
    );
  listen('gesturestart', () => (last = 1));
  listen('gesturechange', ({ target, scale, clientX, clientY }) => {
    const deltaY = -PIXELS * Math.log(scale / last);
    last = scale;
    const wheel = { deltaY, clientX, clientY, ctrlKey: true, bubbles: true, cancelable: true };
    target!.dispatchEvent(new WheelEvent('wheel', wheel));
  });
  listen('gestureend', () => {});
}
