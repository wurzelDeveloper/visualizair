/** Layers and panels with the mistakes that authors make, see web/sdk/dev/plugins.mjs. */
import { Layer } from '@deck.gl/core';
import { ScatterplotLayer } from '@deck.gl/layers';
import { Model } from '@luma.gl/engine';
import { definePlugin } from '@visualizair/sdk';
import { hello } from './parts/hello.js';

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class DrawMistake extends ScatterplotLayer {
  static layerName = 'DrawMistake';
  draw() {
    throw new Error('mistake in draw');
  }
}

class UpdateMistake extends ScatterplotLayer {
  static layerName = 'UpdateMistake';
  updateState() {
    throw new Error('mistake in updateState');
  }
}

class ShaderMistake extends ScatterplotLayer {
  static layerName = 'ShaderMistake';
  getShaders() {
    const shaders = super.getShaders();
    return { ...shaders, fs: shaders.fs.replace('void main(void) {', 'void main(void) { nonsense();') };
  }
}

/** Has no getNumInstances, so deck.gl counts nothing for it. */
class NoInstances extends Layer {
  static layerName = 'NoInstances';
  initializeState() {
    const { device } = this.context;
    this.state.model = new Model(device, {
      id: this.props.id,
      vs: '#version 300 es\nin vec3 places;\nvoid main() { gl_Position = vec4(places, 1.0); }',
      fs: '#version 300 es\nprecision highp float;\nout vec4 color;\nvoid main() { color = vec4(1.0); }',
      topology: 'triangle-list',
      isInstanced: true,
      instanceCount: 0,
      vertexCount: 3,
      bufferLayout: [{ name: 'places', format: 'float32x3' }],
      attributes: { places: device.createBuffer({ data: new Float32Array(9) }) },
    });
  }
  draw({ renderPass }) {
    this.state.model.draw(renderPass);
  }
}

class NoModel extends Layer {
  static layerName = 'NoModel';
  initializeState() {}
}

const circles =
  (Kind, more = {}) =>
  ({ id, table, options, opacity, beforeId }) =>
    new Kind({
      ...{ id, beforeId, opacity, pickable: true, radiusMinPixels: 10 },
      data: table.binary({ getPosition: ['longitude', 'latitude'], getRadius: 'size' }),
      getFillColor: options.color,
      ...more,
    });

const own = (Kind, color) =>
  new Kind({
    ...{ id: 'mine', data: [[9.5, 50.2]], getPosition: (place) => place },
    ...{ getRadius: 9000, getFillColor: color },
  });

export default definePlugin({
  api: 1,
  id: 'demo',
  layers: {
    dots: circles(ScatterplotLayer),
    two: (input) => ['a', 'b'].map((id) => circles(ScatterplotLayer)({ ...input, id })),
    click: circles(ScatterplotLayer, {
      onClick: ({ index }) => (window.clicked = index),
      onHover: ({ index }) => (window.hovered = index),
    }),
    clickMistake: circles(ScatterplotLayer, {
      onClick: () => {
        throw new Error('mistake in onClick');
      },
    }),
    drawMistake: circles(DrawMistake),
    updateMistake: circles(UpdateMistake),
    shaderMistake: circles(ShaderMistake),
    noInstances: ({ id }) => new NoInstances({ id, data: [] }),
    noModel: ({ id }) => new NoModel({ id, data: [1] }),
    functionMistake: () => {
      throw new Error('mistake in the function');
    },
    accessorMistake: circles(ScatterplotLayer, {
      data: [1, 2],
      getPosition: () => {
        throw new Error('mistake in an accessor');
      },
    }),
  },
  panels: {
    hello: { title: 'Hello', description: 'Says hello', mount: hello },
    mountMistake: {
      title: 'Fails half way',
      mount(element) {
        element.textContent = 'half';
        throw new Error('mistake in mount');
      },
    },
    never: {
      title: 'Never finishes',
      async mount(element) {
        element.textContent = 'waiting';
        await new Promise(() => {});
      },
    },
    late: {
      title: 'Finishes late',
      async mount() {
        await pause(300);
        return () => (window.lateEnded = true);
      },
    },
    button: {
      title: 'Has a button that fails',
      mount(element) {
        const button = document.createElement('button');
        button.onclick = () => {
          throw new Error('mistake in a button');
        };
        element.append(button);
      },
    },
    promise: {
      title: 'Forgets a promise',
      mount() {
        setTimeout(() => Promise.reject(new Error('mistake in a promise')), 20);
      },
    },
    forgets: {
      title: 'Forgets its subscriptions',
      mount(_, host) {
        const count = () => (window.calls = (window.calls ?? 0) + 1);
        host.state.subscribe(null, count);
        host.data.onChange(count);
        host.style.onChange(count);
      },
    },
    layer: {
      title: 'Has a layer on the map',
      mount: (_, host) => host.map.setLayers([own(ScatterplotLayer, [0, 255, 0])]),
    },
    layerMistake: {
      title: 'Has a layer that fails',
      mount: (_, host) => host.map.setLayers([own(DrawMistake, [0, 0, 0])]),
    },
    tracks: {
      title: 'Colours half of the flights and hides the others',
      mount(_, host) {
        const { length } = host.data.current.flights;
        host.tracks.style({
          colors: Array.from({ length }, () => '#ff00ff'),
          hidden: Uint8Array.from({ length }, (_flight, index) => index % 2),
        });
      },
    },
    run: {
      title: 'Runs an analysis',
      async mount(element, host) {
        const result = await host.run('demo.grid', { level: 9, half: 5 });
        element.textContent = `${(await result.table('cells')).numRows} rows`;
      },
    },
  },
});
