// A plugin with its own shader (needs deck.gl and luma.gl) and a panel in plain DOM code.
import {Layer, project32, picking} from '@deck.gl/core';
import {Model, Geometry} from '@luma.gl/engine';
const vs = `#version 300 es
in vec3 positions; in float lon; in float lat; out vec2 uv;
void main(void) { uv = positions.xy; geometry.worldPosition = vec3(lon, lat, 0.0);
  geometry.pickingColor = picking_getPickingColorFromIndex(uint(gl_InstanceID));
  vec4 c = project_position_to_clipspace(vec3(lon, lat, 0.0), vec3(0.0), vec3(0.0));
  DECKGL_FILTER_GL_POSITION(c, geometry);
  gl_Position = c + vec4(project_pixel_size_to_clipspace(positions.xy * 30.0), 0.0, 0.0); vec4 col = vec4(1.0); DECKGL_FILTER_COLOR(col, geometry); }`;
const fs = `#version 300 es
precision highp float; in vec2 uv; out vec4 fragColor;
void main(void) { if (length(uv) > 1.0) discard; fragColor = vec4(1.0, 0.7, 0.2, 1.0); DECKGL_FILTER_COLOR(fragColor, geometry); }`;
class RingLayer extends Layer {
  initializeState() {
    const {device} = this.context, {rows} = this.props;
    const mk = data => device.createBuffer({data, usage: 0x20 | 0x08});
    this.state.model = new Model(device, {...super.getShaders({vs, fs, modules: [project32, picking]}), id: this.props.id, isInstanced: true, instanceCount: rows.lon.length,
      geometry: new Geometry({topology: 'triangle-strip', attributes: {positions: {size: 3, value: new Float32Array([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0])}}}),
      bufferLayout: [{name: 'lon', format: 'float32', stepMode: 'instance'}, {name: 'lat', format: 'float32', stepMode: 'instance'}],
      attributes: {lon: mk(rows.lon), lat: mk(rows.lat)}});
  }
  getNumInstances() { return this.props.rows.lon.length; }
  draw() { this.state.model.draw(this.context.renderPass); }
}
RingLayer.layerName = 'RingLayer';
RingLayer.defaultProps = {rows: {type: 'object', value: null, compare: false}};
export default {
  api: 1, id: 'rings',
  layers: {rings: ({id, rows}) => new RingLayer({id, data: [], rows, pickable: true})},
  panels: {count: {mount(el, {rows, host}) { el.innerHTML = `<button>${rows.lon.length} airports</button>`; el.firstChild.onclick = () => host.onSelect({kind: 'airport', id: 1}); return () => { el.innerHTML = ''; }; }}}
};
