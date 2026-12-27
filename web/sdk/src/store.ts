import type { Store } from './types.ts';

/** True if two plain JSON values have the same content. */
export function equal(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  if (keys.length !== Object.keys(b).length) return false;
  return keys.every(
    (key) => Object.hasOwn(b, key) && equal(a[key as keyof typeof a], b[key as keyof typeof b]),
  );
}

type Listener<S> = (state: Readonly<S>, changed: ReadonlySet<keyof S>) => void;

export function createStore<S extends object>(initial: S): Store<S> {
  let state = { ...initial };
  const subscriptions = new Set<{ keys: (keyof S)[] | null; listener: Listener<S> }>();
  // A listener may call `set`. Its change waits until every subscriber has seen the current one, so that all of them
  // see the changes in the same order.
  const waiting: ReadonlySet<keyof S>[] = [];
  let notifying = false;

  function notify(): void {
    if (notifying) return;
    notifying = true;
    try {
      for (let changed = waiting.shift(); changed; changed = waiting.shift()) {
        for (const subscription of [...subscriptions]) {
          const { keys, listener } = subscription;
          if (subscriptions.has(subscription) && (!keys || keys.some((key) => changed.has(key)))) {
            listener(state, changed);
          }
        }
      }
    } finally {
      notifying = false;
      // Only filled if a listener threw: its error must not make later changes report old keys.
      waiting.length = 0;
    }
  }

  return {
    get: () => state,
    set(patch) {
      const changed = new Set<keyof S>();
      for (const key of Object.keys(patch) as (keyof S)[]) {
        const value = patch[key];
        if (value !== undefined && !equal(state[key], value)) changed.add(key);
      }
      if (changed.size === 0) return;
      state = { ...state };
      for (const key of changed) state[key] = patch[key] as S[typeof key];
      waiting.push(changed);
      notify();
    },
    subscribe(keys, listener) {
      const subscription = { keys, listener };
      subscriptions.add(subscription);
      return () => void subscriptions.delete(subscription);
    },
  };
}
