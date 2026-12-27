import type { ExpressionSpecification, LayerSpecification, StyleSpecification } from 'maplibre-gl';
import type { ResolvedStyle } from './types.ts';

/** The files below /basemap/ that the server brings, from Natural Earth. */
const SOURCES = ['countries', 'urban', 'lakes', 'rivers', 'admin1', 'roads', 'borders', 'places'] as const;
const FONT = 'Noto Sans Regular';

const byZoom = (...stops: number[]): ExpressionSpecification => [
  'interpolate',
  ['linear'],
  ['zoom'],
  ...stops,
];

/** The bundled map in the colours of the style file. `server` is the address of the server without a slash. */
export function basemapStyle({ basemap }: ResolvedStyle, server: string): StyleSpecification {
  const color = (name: string): string => String(basemap[name] ?? '#808080');
  const labelSize = Number(basemap.label_size ?? 12);
  const layers: LayerSpecification[] = [
    { id: 'water', type: 'background', paint: { 'background-color': color('water') } },
    { id: 'land', type: 'fill', source: 'countries', paint: { 'fill-color': color('land') } },
    { id: 'urban', type: 'fill', source: 'urban', paint: { 'fill-color': color('urban') } },
    { id: 'lakes', type: 'fill', source: 'lakes', paint: { 'fill-color': color('water') } },
    {
      id: 'rivers',
      type: 'line',
      source: 'rivers',
      paint: { 'line-color': color('rivers'), 'line-width': byZoom(3, 0.4, 8, 1.4) },
    },
    {
      id: 'regions',
      type: 'line',
      source: 'admin1',
      minzoom: 4,
      paint: { 'line-color': color('regions'), 'line-width': 0.7 },
    },
    {
      id: 'roads',
      type: 'line',
      source: 'roads',
      minzoom: 5,
      paint: { 'line-color': color('roads'), 'line-width': byZoom(5, 0.4, 10, 1.6) },
    },
    {
      id: 'borders',
      type: 'line',
      source: 'borders',
      paint: { 'line-color': color('borders'), 'line-width': byZoom(2, 0.6, 8, 1.6) },
    },
    {
      id: 'labels',
      type: 'symbol',
      source: 'places',
      // Natural Earth ranks places from 0, the world cities, to 10. Closer views show smaller ones.
      filter: ['<=', ['get', 'scalerank'], ['-', ['*', 1.5, ['zoom']], 4]],
      layout: {
        'text-field': ['get', 'name'],
        'text-font': [FONT],
        'text-size': ['interpolate', ['linear'], ['get', 'scalerank'], 0, labelSize * 1.25, 8, labelSize],
        'symbol-sort-key': ['get', 'scalerank'],
        'text-max-width': 8,
        'text-padding': 6,
      },
      paint: {
        'text-color': color('labels'),
        'text-halo-color': color('label_halo'),
        'text-halo-width': 1.4,
      },
    },
  ];
  return {
    version: 8,
    glyphs: `${server}/basemap/glyphs/{fontstack}/{range}.pbf`,
    sources: Object.fromEntries(
      SOURCES.map((name) => [name, { type: 'geojson', data: `${server}/basemap/${name}.geojson` }]),
    ),
    layers,
  };
}
