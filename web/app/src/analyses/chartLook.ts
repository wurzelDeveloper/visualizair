import type { ResolvedStyle } from '@visualizair/sdk';
import { categoryColors } from '@visualizair/sdk';
import type { Spec } from './chartSpec';

/** Fonts and colours of the page for Vega. Only defaults: what a chart sets itself, wins. */
export function chartConfig(style: ResolvedStyle, font: string): Spec {
  const { page, palette, scales } = style;
  const text = String(page.text);
  const muted = String(page.text_muted);
  const line = String(page.border);
  const colors = categoryColors(style);
  const ramp = scales.density?.colors ?? scales.number?.colors ?? colors;
  const size = Number(page.font_size) - 1;
  const label = { labelColor: muted, labelFontSize: size, titleColor: text, titleFontSize: size };
  return {
    background: 'transparent',
    font,
    padding: 2,
    view: { stroke: null, continuousHeight: 170, discreteHeight: { step: 18 } },
    title: { color: text, fontSize: size + 1, fontWeight: 600, anchor: 'start', offset: 8 },
    axis: {
      ...label,
      titleFontWeight: 'normal',
      titlePadding: 6,
      gridColor: line,
      gridOpacity: 0.7,
      domainColor: String(page.control),
      tickColor: String(page.control),
      tickSize: 4,
      labelOverlap: true,
      labelFlush: true,
    },
    axisY: { domain: false, ticks: false, tickCount: 4 },
    axisX: { grid: false },
    axisXTemporal: { tickCount: 6 },
    legend: {
      ...label,
      titleFontWeight: 'normal',
      orient: 'top',
      symbolType: 'square',
      symbolBaseFillColor: muted,
      offset: 6,
    },
    header: { ...label, titleFontWeight: 'normal' },
    range: { category: [...colors, palette.grey ?? muted], ramp, heatmap: ramp, ordinal: ramp },
    mark: { color: colors[0], tooltip: true },
    bar: { binSpacing: 1 },
    line: { strokeWidth: 2, strokeCap: 'round', strokeJoin: 'round' },
    area: { opacity: 0.6 },
    point: { filled: true, size: 45 },
    text: { color: text, fontSize: size },
    rule: { color: muted },
  };
}
