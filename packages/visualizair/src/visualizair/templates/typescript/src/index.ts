/**
 * The part of the plugin that runs in the page: layers and panels. `npm run build` makes web/index.js of it, `npm run
 * watch` does so whenever a file changes, and the page loads the new version at once.
 * The page offers @visualizair/sdk, @deck.gl/core, @deck.gl/layers, @luma.gl/core, @luma.gl/engine and apache-arrow, always
 * its own copies. Other packages can be installed with npm and are built into web/index.js.
 */
import { definePlugin, type LayerInput, type PluginHost } from '@visualizair/sdk';
import { ScatterplotLayer } from '@deck.gl/layers';

const rgb = (hex: string): [number, number, number] => {
  const value = parseInt(hex.slice(1), 16);
  return [value >> 16, (value >> 8) & 255, value & 255];
};

/** Drawn for vz.layers.Custom("rings", table). */
function rings({ id, table, opacity, beforeId, host }: LayerInput): ScatterplotLayer {
  const { ring_color: color, ring_width: width } = host.style.settings;
  return new ScatterplotLayer({
    id,
    // The map below knows this property, the types of deck.gl do not.
    ...({ beforeId } as object),
    data: table.binary({ getPosition: ['longitude', 'latitude'] }),
    getRadius: 14,
    radiusUnits: 'pixels',
    filled: false,
    stroked: true,
    getLineColor: rgb(String(color)),
    getLineWidth: Number(width),
    lineWidthUnits: 'pixels',
    opacity,
  });
}

/** Shown beside the map. Fills `element` and returns what ends it. */
function mountSummary(element: HTMLElement, host: PluginHost): () => void {
  const text = document.createElement('p');
  const button = document.createElement('button');
  button.textContent = 'Show on the map';
  button.onclick = () => host.show('my-plugin.slow');
  element.append(text, button);

  let newest = 0;
  async function update(): Promise<void> {
    if (!host.data.current) return;
    const number = ++newest;
    text.textContent = 'Calculating ...';
    try {
      const result = await host.run('my-plugin.slow');
      const minutes = (await result.table('hours')).numbers('minutes').reduce((sum, value) => sum + value, 0);
      // The filters may have changed since, and then a newer calculation is under way.
      if (number === newest)
        text.textContent = `${Math.round(minutes).toLocaleString('en')} minutes of slow traffic`;
    } catch (error) {
      if (number === newest && !host.signal.aborted) text.textContent = String(error);
    }
  }
  void update();
  return host.data.onChange(() => void update());
}

export default definePlugin({
  api: 1,
  id: 'my-plugin',
  layers: { rings },
  panels: { summary: { title: 'My plugin: summary', mount: mountSummary } },
});
