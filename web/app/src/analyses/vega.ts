/** Everything of Vega. Loaded with the first chart, because it is larger than the rest of the page. */
import embed, { type Result, type VisualizationSpec } from 'vega-embed';
import type { Loader, LoggerInterface } from 'vega';
import type { Spec } from './chartSpec';
import { canvasWithNote, svgWithNote } from './sourceNote';

export interface DrawnChart {
  /** Columns that should be drawn as numbers, but have none. */
  empty: string[];
  resize(width: number): void;
  end(): void;
}

/** SVG has text that can be read aloud, but thousands of marks are too much for it. */
const MOST_SVG_ROWS = 3000;
const TOOLTIP_GAP = 12;
const PNG_SCALE = 3;

export async function drawChart(
  element: HTMLElement,
  spec: Spec,
  config: Spec,
  rows: number,
): Promise<DrawnChart> {
  const problems: string[] = [];
  const empty: string[] = [];
  const tooltip = new Tooltip();
  let result: Result;
  try {
    result = await embed(element, spec as unknown as VisualizationSpec, {
      ast: true, // the page forbids code made from text
      defaultStyle: false,
      actions: false,
      renderer: rows > MOST_SVG_ROWS ? 'canvas' : 'svg',
      config: config as never,
      loader: NOTHING_FROM_OUTSIDE,
      logger: collector(problems, empty),
      tooltip: (_handler, event, _item, value) => tooltip.show(event as MouseEvent, value),
    });
  } catch (error) {
    tooltip.end();
    throw error;
  }
  const { view } = result;
  if (problems.length > 0) {
    result.finalize();
    tooltip.end();
    throw new Error(problems[0]);
  }
  return {
    empty,
    resize: (width) => void view.width(width).runAsync(),
    end() {
      tooltip.end();
      result.finalize();
    },
  };
}

/**
 * The chart as a file, with source and licence below it. It is drawn anew, because paper is white, also when the page
 * is dark.
 */
export async function chartPicture(
  spec: Spec,
  config: Spec,
  format: 'svg' | 'png',
  note: string,
  fontFamily: string,
): Promise<Blob> {
  const options = { ast: true, defaultStyle: false, actions: false, loader: NOTHING_FROM_OUTSIDE };
  const { view, finalize } = await embed(
    document.createElement('div'),
    spec as unknown as VisualizationSpec,
    { ...options, config: { ...config, background: '#ffffff' } as never, logger: collector([]) },
  );
  try {
    if (format === 'svg')
      return new Blob([svgWithNote(await view.toSVG(), note, fontFamily)], { type: 'image/svg+xml' });
    const chart = (await view.toCanvas(PNG_SCALE)) as HTMLCanvasElement;
    const canvas = canvasWithNote(chart, PNG_SCALE, note, fontFamily);
    return await new Promise((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('The picture is too large')))),
    );
  } finally {
    finalize();
  }
}

const refuse = (address: string) =>
  Promise.reject(new Error(`Charts cannot load anything from an address (${address})`));
const NOTHING_FROM_OUTSIDE = {
  load: refuse,
  sanitize: refuse,
  http: refuse,
  file: refuse,
} as unknown as Loader;

/** Vega reports mistakes in the data flow only here. Most warnings are for the author, so they go to the console. */
function collector(problems: string[], empty: string[] = []): LoggerInterface {
  const logger: LoggerInterface = {
    level: (() => logger) as LoggerInterface['level'],
    error(...messages) {
      problems.push(messages.map(String).join(' '));
      return logger;
    },
    warn(...messages) {
      // Rows of bars have a fixed height. That the chart then fits only the width is what the page wants.
      if (String(messages[0]).startsWith('Dropping "fit-')) return logger;
      const [, column] = /^Infinite extent for field "(.*?)"/.exec(String(messages[0])) ?? [];
      if (column && !empty.includes(column)) empty.push(column);
      console.warn('Chart:', ...messages);
      return logger;
    },
    info: () => logger,
    debug: () => logger,
  };
  return logger;
}

/** Looks like the label of a flight on the map. Only text goes into it, whatever is in the data. */
class Tooltip {
  private readonly element = document.createElement('div');

  constructor() {
    this.element.className = 'chart-tooltip';
    this.element.hidden = true;
    document.body.append(this.element);
  }

  show(event: MouseEvent, value: unknown): void {
    const { element } = this;
    element.hidden = value === null || value === undefined || value === '';
    if (element.hidden) return;
    element.replaceChildren(...(typeof value === 'object' ? lines(value as Spec) : [String(value)]));
    const { width, height } = element.getBoundingClientRect();
    const { clientX: x, clientY: y } = event;
    const left = x + TOOLTIP_GAP + width > innerWidth ? x - TOOLTIP_GAP - width : x + TOOLTIP_GAP;
    const top = y + TOOLTIP_GAP + height > innerHeight ? y - TOOLTIP_GAP - height : y + TOOLTIP_GAP;
    element.style.transform = `translate(${Math.max(4, left)}px, ${Math.max(4, top)}px)`;
  }

  end(): void {
    this.element.remove();
  }
}

function lines(values: Spec): HTMLElement[] {
  return Object.entries(values).map(([label, value]) => {
    const line = document.createElement('div');
    const name = document.createElement('span');
    name.textContent = label;
    const text = document.createElement('strong');
    text.textContent = String(value);
    line.append(name, text);
    return line;
  });
}
