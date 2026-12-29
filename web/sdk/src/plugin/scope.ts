import { visibleFlights } from '../filter.ts';
import { equal } from '../store.ts';
import { effective } from '../recurring.ts';
import type { Moments, OpenDataset, ViewerState } from '../types.ts';
import type { AnalysisScope, AttributeTable, PageScope, ResultInfo } from './types.ts';

/** The filters of the page for analyses. */
export class Scopes {
  private readonly bits = new WeakMap<Uint8Array, string | null>();
  private readonly attributes: (name: string) => AttributeTable | null;
  private readonly moments: () => Moments | null;
  private wider: { open: OpenDataset; filter: ViewerState['filter']; visible: Uint8Array } | null = null;

  constructor(
    attributes: (name: string) => AttributeTable | null = () => null,
    moments: () => Moments | null = () => null,
  ) {
    this.attributes = attributes;
    this.moments = moments;
  }

  /**
   * What an analysis gets now. Null while the flights in the area of the filter or the attributes that it needs are not
   * known, see `OpenDataset.areaProblem`. The analysis from whose table the shown flights were chosen goes on counting all others too.
   */
  of(analysis: string | null, open: OpenDataset, state: Readonly<ViewerState>): AnalysisScope | null {
    if (open.searching || open.areaProblem !== null || open.loadingAttributes.length > 0) return null;
    const visible = this.visible(analysis, open, state);
    return { ...limits(open, state), flightBits: this.bitsOf(visible) };
  }

  /** The same for people. */
  page(analysis: string | null, open: OpenDataset, state: Readonly<ViewerState>): PageScope {
    const values = limits(open, state);
    const visible = this.visible(analysis, open, state);
    const flights =
      visible === open.visible ? open.visibleCount : visible.reduce((sum, flag) => sum + flag, 0);
    const everything =
      Object.values(values).every((value) => value === null) && flights === open.flights.length;
    return { ...values, flights, everything };
  }

  private visible(analysis: string | null, open: OpenDataset, state: Readonly<ViewerState>): Uint8Array {
    const { filter, altitude } = state;
    if (!analysis || filter.flights?.from !== analysis) return open.visible;
    if (this.wider?.open !== open || this.wider.filter !== filter) {
      const others = { ...filter, flights: null };
      const visible = visibleFlights(
        ...([open.flights, others, open.areaIds, altitude, this.attributes, this.moments()] as const),
      );
      this.wider = { open, filter, visible };
    }
    return this.wider.visible;
  }

  private bitsOf(visible: Uint8Array): string | null {
    let bits = this.bits.get(visible);
    if (bits === undefined) this.bits.set(visible, (bits = flightBits(visible)));
    return bits;
  }
}

/**
 * What is chosen now, for an export. Null while it is not known which flights that are, as in `Scopes.of`.
 */
export const chosenScope = (open: OpenDataset, state: Readonly<ViewerState>): AnalysisScope | null =>
  new Scopes().of(null, open, state);

/** One bit per flight, the lowest first, as base64; null if all are in. */
export function flightBits(visible: Uint8Array): string | null {
  if (visible.every((flag) => flag === 1)) return null;
  const bytes = new Uint8Array(Math.ceil(visible.length / 8));
  for (let i = 0; i < visible.length; i++) if (visible[i]) bytes[i >> 3]! |= 1 << (i & 7);
  let text = '';
  // In pieces, because a function takes only so many arguments.
  for (let at = 0; at < bytes.length; at += 4096)
    text += String.fromCharCode(...bytes.subarray(at, at + 4096));
  return btoa(text);
}

/** Time window, recurring time and altitude band; null where nothing is cut off. In playback the window from before counts. */
function limits(
  { detail }: OpenDataset,
  { timeWindow, recurring, playback, altitude }: Readonly<ViewerState>,
) {
  const [from, to] = playback.window ?? timeWindow;
  return {
    start: from > detail.start ? from : null,
    end: to < detail.end ? to : null,
    altitudeMin: altitude[0],
    altitudeMax: altitude[1],
    recurring: effective(recurring),
  };
}

/**
 * Whether a result that somebody else made, for example a notebook, was calculated with the filters of the page. As a
 * result knows only how many flights it was made from, that is certain only for all `flights` of the recording.
 */
export function hasScope(
  { scope, datasetVersion }: ResultInfo,
  page: PageScope,
  version: string,
  flights: number,
): boolean {
  return (
    datasetVersion === version &&
    scope.flights === flights &&
    page.flights === flights &&
    scope.start === page.start &&
    scope.end === page.end &&
    scope.altitudeMin === page.altitudeMin &&
    scope.altitudeMax === page.altitudeMax &&
    equal(scope.recurring ?? null, page.recurring)
  );
}
