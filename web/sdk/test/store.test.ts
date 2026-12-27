import { describe, expect, it, vi } from 'vitest';
import { createStore } from '../src/store.ts';

const start = { a: 1, list: [1, 2], nested: { x: { y: 1 } } as object, text: null as string | null };

describe('store', () => {
  it('does not call anybody for values with equal content', () => {
    const store = createStore(start);
    const listener = vi.fn();
    store.subscribe(null, listener);
    const before = store.get();
    store.set({ a: 1, list: [1, 2], nested: { x: { y: 1 } }, text: null });
    expect(listener).not.toHaveBeenCalled();
    expect(store.get()).toBe(before);
  });

  it('calls once per change and only for the wanted keys', () => {
    const store = createStore(start);
    const onList = vi.fn();
    const onAny = vi.fn();
    store.subscribe(['list', 'text'], onList);
    store.subscribe(null, onAny);
    store.set({ a: 2 });
    expect(onList).not.toHaveBeenCalled();
    store.set({ list: [1, 2, 3], text: 'x', a: 2 });
    expect(onList).toHaveBeenCalledTimes(1);
    expect([...onList.mock.calls[0]![1]].sort()).toEqual(['list', 'text']);
    expect(onAny).toHaveBeenCalledTimes(2);
  });

  it('notices a longer list, a removed key and a list instead of an object', () => {
    const store = createStore<{ value: unknown }>({ value: { a: 1, b: undefined } });
    const listener = vi.fn();
    store.subscribe(['value'], listener);
    for (const value of [{ a: 1 }, { a: 1, c: 1 }, [], {}, [undefined], null]) store.set({ value });
    expect(listener).toHaveBeenCalledTimes(6);
  });

  it('delivers a change made by a listener after the current one, in the same order to everybody', () => {
    const store = createStore({ a: 0, b: 0 });
    const seen: string[] = [];
    store.subscribe(['a'], ({ a }) => store.set({ b: a * 10 }));
    store.subscribe(null, (_, changed) => seen.push([...changed].join()));
    store.set({ a: 1 });
    expect(seen).toEqual(['a', 'b']);
    expect(store.get()).toEqual({ a: 1, b: 10 });
  });

  it('stops after unsubscribing, also from inside a listener, and survives an error in a listener', () => {
    const store = createStore({ a: 0 });
    const later = vi.fn();
    store.subscribe(null, () => stop());
    const stop = store.subscribe(null, later);
    store.set({ a: 1 });
    expect(later).not.toHaveBeenCalled();
    const stopThrowing = store.subscribe(null, () => {
      throw new Error('broken');
    });
    expect(() => store.set({ a: 2 })).toThrow('broken');
    stopThrowing();
    store.subscribe(null, later);
    store.set({ a: 3 });
    expect(later).toHaveBeenCalledTimes(1);
  });
});
