import type { LegendEntry, LegendModel } from '@visualizair/sdk';

/** What the line on the map looks like, so that it can be told from others without its colour. */
export type LineLook = 'solid' | 'dashed' | 'turn' | 'hold';
type CaptionEntry = LegendEntry & { look?: LineLook };

export type CaptionLegend = Omit<LegendModel, 'by' | 'entries'> & {
  entries: CaptionEntry[];
  /** From what it was calculated. */
  note?: string;
};

/** What stands below the map in the picture. All texts are ready to be drawn. */
export interface Caption {
  /** Empty without a recording, like the next two. */
  title: string;
  /** Period in UTC. */
  period: string;
  /** "733 of 19,895 flights", and the filters in words. */
  flights: string;
  filters: string;
  /** Of the results and of the tracks, from top to bottom as on the map. */
  legends: CaptionLegend[];
  /** Source and licence of the data and of the map. */
  source: string;
}

export interface PictureColors {
  background: string;
  text: string;
  muted: string;
  line: string;
}

const PADDING = 14;
const LINE = 19;
const FONT = 13;
/** The widest column of the legend. Longer names are cut. */
const COLUMN = 320;
const SWATCH = 22;
/** Where the pieces of a line begin, and how long they are. */
const PIECES = {
  solid: [[0, 16]],
  dashed: [
    [0, 6],
    [10, 6],
  ],
};
/** The published corner beside an estimated turn, from the beginning of the text. */
const CORNER_DOTS = [
  [9, -1],
  [12, -1],
  [15, -1],
  [15, -4],
  [15, -7],
] as const;
const RAMP_WIDTH = 330;
const RAMP_HEIGHT = 10;
const MOST_ENTRIES = 24;

/** The picture of the map with the caption below it. `width` is that of the map on the screen, in CSS pixels. */
export async function withCaption(
  map: Blob,
  width: number,
  caption: Caption,
  colors: PictureColors,
  fontFamily: string,
): Promise<Blob> {
  const image = await createImageBitmap(map);
  const scale = image.width / width;
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d')!;
  const drawing = new CaptionDrawing(context, width, colors, fontFamily);
  // Drawn twice: the first time shows how high it is, because long texts take several lines.
  const height = drawing.draw(caption, 0);
  const top = image.height / scale;
  canvas.width = image.width;
  canvas.height = image.height + Math.ceil(height * scale);
  context.drawImage(image, 0, 0);
  image.close();
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.fillStyle = colors.background;
  context.fillRect(0, top, width, height + 1);
  drawing.draw(caption, top);
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error('The browser could not make a picture this large'))),
      'image/png',
    );
  });
}

export class CaptionDrawing {
  constructor(
    private readonly context: CanvasRenderingContext2D,
    private readonly width: number,
    private readonly colors: PictureColors,
    private readonly fontFamily: string,
  ) {}

  /** Returns the height. */
  draw({ title, period, flights, filters, legends, source }: Caption, top: number): number {
    const { context, colors, width } = this;
    context.textBaseline = 'alphabetic';
    let y = top + PADDING + FONT;
    const heading = [title, period, flights].filter(Boolean).join('   ·   ');
    if (heading) y = this.text(heading, y, colors.text, 600);
    if (filters) y = this.text(filters, y, colors.muted);
    for (const legend of legends) y = this.legend(legend, y + 8);
    context.fillStyle = colors.line;
    context.fillRect(PADDING, y - 4, width - 2 * PADDING, 1);
    y = this.text(source, y + LINE - 2, colors.muted);
    return y - LINE + PADDING - top;
  }

  /** Text over the whole width, in as many lines as it needs. Returns where the next line stands. */
  private text(text: string, y: number, color: string, weight = 400): number {
    const { context, width } = this;
    context.font = `${weight} ${FONT}px ${this.fontFamily}`;
    context.fillStyle = color;
    context.textAlign = 'left';
    for (const line of wrap(text, width - 2 * PADDING, (part) => context.measureText(part).width)) {
      context.fillText(line, PADDING, y);
      y += LINE;
    }
    return y;
  }

  private legend({ title, unit, ramp, entries, missing, rules, note }: CaptionLegend, y: number): number {
    y = this.text(unit ? `${title} ${unit}` : title, y, this.colors.text, 600);
    if (note) y = this.text(note, y, this.colors.muted);
    if (ramp) y = this.ramp(ramp, y - FONT + 3);
    y = this.entries([...entries, ...(missing ? [missing] : [])], y);
    if (rules.length > 0) {
      y = this.text('Rules of the style file', y, this.colors.text, 600);
      y = this.entries(rules, y);
    }
    return y;
  }

  private ramp({ colors, ticks }: NonNullable<LegendModel['ramp']>, y: number): number {
    const { context } = this;
    const width = Math.min(RAMP_WIDTH, this.width - 2 * PADDING - 40);
    const left = PADDING + 14;
    colors.forEach((color, i) => {
      context.fillStyle = color;
      // One pixel wider than its share, so that no seams show.
      context.fillRect(left + (i / colors.length) * width, y, width / colors.length + 1, RAMP_HEIGHT);
    });
    context.font = `400 ${FONT - 2}px ${this.fontFamily}`;
    context.fillStyle = this.colors.muted;
    context.textAlign = 'center';
    for (const { at, label } of ticks) context.fillText(label, left + at * width, y + RAMP_HEIGHT + 14);
    return y + RAMP_HEIGHT + 14 + LINE;
  }

  private entries(entries: CaptionEntry[], y: number): number {
    const { context, colors } = this;
    if (entries.length === 0) return y;
    context.font = `400 ${FONT}px ${this.fontFamily}`;
    context.textAlign = 'left';
    const measure = (text: string) => context.measureText(text).width;
    const shown = entries.slice(0, MOST_ENTRIES).map(({ color, label, count, hidden, look }) => ({
      ...{ color, label, look },
      amount: hidden ? ' (hidden)' : count === null ? '' : ` (${count.toLocaleString('en-US')})`,
    }));
    const around = SWATCH + 16;
    const room = Math.min(
      COLUMN - around,
      this.width - 2 * PADDING - around,
      Math.max(...shown.map(({ label, amount }) => measure(label + amount))),
    );
    const columns = Math.max(1, Math.floor((this.width - 2 * PADDING) / (room + around)));
    shown.forEach(({ color, label, amount, look = 'solid' }, i) => {
      const x = PADDING + (i % columns) * (room + around);
      const line = y + Math.floor(i / columns) * LINE;
      if (look === 'turn') this.turn(x, line);
      else if (look === 'hold') this.hold(x, line);
      else if (color) {
        context.fillStyle = color;
        for (const [from, width] of PIECES[look]) context.fillRect(x + from!, line - 7, width!, 4);
      }
      context.fillStyle = colors.text;
      context.fillText(shorten(label, amount, room, measure), x + SWATCH, line);
    });
    y += Math.ceil(shown.length / columns) * LINE;
    return entries.length > shown.length
      ? this.text(`and ${entries.length - shown.length} more`, y, colors.muted)
      : y;
  }

  /** Once around a holding pattern, for all kinds of procedures. */
  private hold(x: number, y: number): void {
    const { context, colors } = this;
    context.strokeStyle = colors.text;
    context.lineWidth = 2;
    context.beginPath();
    context.roundRect(x + 1, y - 9, 15, 9, 4.5);
    context.stroke();
  }

  /** The arc of an estimated turn, and dots for the corner. It is for all kinds of procedures, so it has no colour. */
  private turn(x: number, y: number): void {
    const { context, colors } = this;
    context.strokeStyle = colors.text;
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(x, y);
    context.lineTo(x + 5, y);
    context.arcTo(x + 16, y, x + 16, y - 11, 11);
    context.stroke();
    context.fillStyle = colors.muted;
    for (const [right, down] of CORNER_DOTS) context.fillRect(x + right, y + down, 2, 2);
  }
}

/** Lines of words that fit into the width. A word that is too long gets a line of its own. */
export function wrap(text: string, width: number, measure: (text: string) => number): string[] {
  const lines: string[] = [];
  let line = '';
  for (const word of text.split(' ')) {
    const longer = line ? `${line} ${word}` : word;
    if (line && measure(longer) > width) {
      lines.push(line);
      line = word;
    } else line = longer;
  }
  return line ? [...lines, line] : lines;
}

/** The beginning of a name, with the number behind it always whole. */
export function shorten(name: string, end: string, width: number, measure: (text: string) => number): string {
  if (measure(name + end) <= width) return name + end;
  let length = name.length;
  while (length > 1 && measure(`${name.slice(0, length)}…${end}`) > width) length--;
  return `${name.slice(0, length)}…${end}`;
}
