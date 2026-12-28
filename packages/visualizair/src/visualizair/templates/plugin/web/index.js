/**
 * The part of the plugin that runs in the page: layers and panels. Plain JavaScript; no build is needed.
 * The page offers these modules: @visualizair/sdk, @deck.gl/core, @deck.gl/layers, @luma.gl/core, @luma.gl/engine and
 * apache-arrow. Anything else has to be in this folder. The types are described in docs/plugins.md, and
 * `visualizair plugin new NAME --typescript` adds them as files.
 */
import { definePlugin } from '@visualizair/sdk';
import { ScatterplotLayer } from '@deck.gl/layers';

/**
 * @param {string} hex "#rrggbb"
 * @returns {[number, number, number]}
 */
const rgb = (hex) => {
  const value = parseInt(hex.slice(1), 16);
  return [value >> 16, (value >> 8) & 255, value & 255];
};

/**
 * Drawn for vz.layers.Custom("rings", table).
 * @param {import('@visualizair/sdk').LayerInput} input
 */
function rings({ id, table, opacity, beforeId, host }) {
  const { ring_color: color, ring_width: width } = host.style.settings;
  return new ScatterplotLayer({
    id,
    beforeId,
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

/**
 * Shown beside the map. Fills `element` and returns what ends it.
 * @param {HTMLElement} element
 * @param {import('@visualizair/sdk').PluginHost} host
 */
function mountSummary(element, host) {
  const text = document.createElement('p');
  const button = document.createElement('button');
  button.textContent = 'Show on the map';
  button.onclick = () => host.show('my-plugin.slow');
  element.append(text, button);

  let newest = 0;
  async function update() {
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
  update();
  return host.data.onChange(update);
}

export default definePlugin({
  api: 1,
  id: 'my-plugin',
  layers: { rings },
  panels: { summary: { title: 'My plugin: summary', mount: mountSummary } },
});
