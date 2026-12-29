/**
 * Measures the frame rate of the track layer in headless Chromium at 1920x1080.
 *
 *   node web/tracks/bench/run.mjs CHUNKS [--gpu intel|nvidia] [--runs 3] [--scenes full,play] [--shot FOLDER]
 *        [VARIANT...]
 *
 * CHUNKS is a folder written by convert.py. A variant is a query for the page, such as "by=altitude&scale=10&pitch=55",
 * or the address of another page that has `window.ready` and `window.run()`. Variants take turns, so that a busy
 * computer slows down all of them. With --shot FOLDER it takes one picture per variant instead of measuring.
 */
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { createServer } from 'vite';
import { launch, median, quiet } from '../../bench/browser.mjs';

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    gpu: { type: 'string', default: 'intel' },
    runs: { type: 'string', default: '3' },
    scenes: { type: 'string', default: 'full,pan,play,markers,filter,pick' },
    shot: { type: 'string' },
  },
});
const [chunks, ...variants] = positionals;
if (!chunks) throw new Error('Needed: the folder that convert.py wrote');
if (!variants.length) variants.push('');

process.env.TRACKS_DATA = chunks;
const server = await createServer({
  configFile: fileURLToPath(new URL('vite.config.ts', import.meta.url)),
  server: { host: '127.0.0.1', port: 0, hmr: false },
});
await server.listen();
const address = server.resolvedUrls.local[0];

/** Results of one scene over all runs, per variant. */
const collected = new Map(variants.map((variant) => [variant, {}]));
for (let run = 0; run < (values.shot ? 1 : Number(values.runs)); run++) {
  for (const variant of run % 2 ? variants.toReversed() : variants) {
    if (!values.shot) await quiet();
    const browser = await launch({ gpu: values.gpu, free: true });
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    page.on('pageerror', (error) => console.log(variant, error.stack));
    page.on('console', (message) => {
      if (['error', 'warning'].includes(message.type())) console.log(variant, message.text().slice(0, 600));
    });
    await page.goto(variant.startsWith('http') ? variant : `${address}?${variant}`);
    await page.waitForFunction('window.ready', null, { timeout: 60000 });
    if (values.shot) {
      const name = variant.replaceAll(/[^\w.=-]+/g, '_') || 'default';
      console.log(await page.evaluate(() => window.show()));
      await page.screenshot({ path: `${values.shot}/${name}.png` });
      await browser.close();
      continue;
    }
    const result = await page.evaluate((scenes) => window.run(scenes), values.scenes.split(','));
    if (result.errors?.length || result.glError) console.log(variant, result.errors, result.glError);
    if (run === 0 && variant === variants[0]) console.log(result.gpu);
    for (const [scene, value] of Object.entries(result)) {
      const number = value?.mean ?? value?.ms;
      if (number !== undefined) (collected.get(variant)[scene] ??= []).push(number);
    }
    await browser.close();
  }
}
await server.close();

if (values.shot) process.exit();

for (const [variant, scenes] of collected) {
  const text = Object.entries(scenes).map(
    ([name, numbers]) => `${name} ${median(numbers)} (${numbers.join(' ')})`,
  );
  console.log(`${variant || 'default'}\n  ${text.join('\n  ')}`);
}
