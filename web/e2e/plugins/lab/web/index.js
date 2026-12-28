import { definePlugin } from '@visualizair/sdk';
import { ScatterplotLayer } from '@deck.gl/layers';

export default definePlugin({
  api: 1,
  id: 'lab',
  layers: {
    middles: ({ id, table, opacity, beforeId }) =>
      new ScatterplotLayer({
        id,
        beforeId,
        data: table.binary({ getPosition: ['longitude', 'latitude'] }),
        getRadius: 20,
        radiusUnits: 'pixels',
        getFillColor: [255, 0, 255],
        opacity,
        pickable: true,
      }),
  },
  panels: {
    count: {
      title: 'Counter',
      mount(element, host) {
        const update = () => {
          element.textContent = `First panel: ${host.data.current?.visibleCount ?? 0} flights`;
        };
        update();
        return host.data.onChange(update);
      },
    },
  },
});
