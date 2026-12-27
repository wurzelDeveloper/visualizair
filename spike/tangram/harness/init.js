// Injected before any page script. Wraps requestAnimationFrame so that the main-thread time of
// every animation-frame callback (plus the microtasks it queues, e.g. Vue's watcher flush) is
// accumulated per frame. A "frame" is one distinct rAF timestamp.
(() => {
  const B = (window.__bench = { frames: [], recording: false, cur: null, marks: {}, drawCount: 0 });
  const raf = window.requestAnimationFrame.bind(window);
  const newFrame = ts => ({ ts, busy: 0, deck: 0, map: 0, nDeck: 0, nMap: 0, start: performance.now() });
  window.requestAnimationFrame = cb =>
    raf(ts => {
      if (!B.cur || B.cur.ts !== ts) {
        if (B.cur && B.recording) B.frames.push(B.cur);
        B.cur = newFrame(ts);
      }
      const f = B.cur;
      const t = performance.now();
      try {
        cb(ts);
      } finally {
        const t1 = performance.now();
        f.busy += t1 - t;
        // microtasks queued by cb (Vue flush) run before this one
        Promise.resolve().then(() => { f.busy += performance.now() - t1; });
      }
    });
  B.mark = name => { if (!(name in B.marks)) B.marks[name] = performance.now(); };
  window.addEventListener("drop", () => { B.marks.drop = performance.now(); }, true);
})();
