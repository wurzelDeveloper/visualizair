import { FIRST, LAST } from '@visualizair/tracks';
import { describe, expect, it } from 'vitest';
import { visibleFlights } from '../src/filter.ts';
import { flightsOnMap } from '../src/onMap.ts';
import { LoadedAttributes } from '../src/plugin/attributeTable.ts';
import { Scopes } from '../src/plugin/scope.ts';
import type { AttributeTable } from '../src/plugin/types.ts';
import { recurringPeriods } from '../src/recurring.ts';
import { initialState } from '../src/state.ts';
import { flightColors } from '../src/style/index.ts';
import type {
  ChunkInfo,
  ColumnCondition,
  FlightFilter,
  OpenDataset,
  Range,
  RecurringTime,
  TrackChunk,
  ViewerState,
} from '../src/types.ts';
import { aboutRows, resultTable, style } from './plugin/results.ts';
import { flightsOf } from './table.ts';

/**
 * The flight list, the number on the map, the numbers beside the values of a filter and what an analysis gets are
 * calculated in different places, each as fast as it can. Here all of them are compared with a slow and simple
 * calculation, for many filters.
 */
type Value = string | number | boolean | null;
interface Row {
  [column: string]: Value;
}
interface Flight {
  id: number;
  callsign: string | null;
  typecode: string | null;
  low: number;
  high: number;
  /** Seconds since 1970. */
  times: number[];
  tables: Record<string, Row[]>;
}

const START = 1_789_689_600; // midnight in UTC
const DAY = 86400;
const END = START + 4 * DAY;

/** Always the same numbers from 0 to 1. */
function randomFrom(seed: number): () => number {
  let state = seed;
  return () => (state = (state * 48271) % 2147483647) / 2147483647;
}
const random = randomFrom(4711);
const oneOf = <T>(values: readonly T[]): T => values[Math.floor(random() * values.length)]!;
const someOf = <T>(values: readonly T[]): T[] => values.filter(() => random() < 0.4);

const RUNWAYS = ['05', '23', '15', '33', null];
const MOVEMENTS = ['landing', 'take-off'];
const TYPES = ['A320', 'B738', 'C172', null];

const world: Flight[] = Array.from({ length: 600 }, (_, i) => {
  const begin = Math.floor(START + random() * 3.8 * DAY);
  const steps = 1 + Math.floor(random() * 40);
  const low = Math.floor(random() * 3000);
  return {
    id: 10 + 3 * i,
    callsign: random() < 0.1 ? null : `${oneOf(['DLH', 'EWG', 'KLM'])}${Math.floor(random() * 100)}`,
    typecode: oneOf(TYPES),
    ...{ low, high: low + Math.floor(random() * 9000) },
    times: Array.from({ length: steps }, (_, k) => begin + 60 * k).filter((time) => time <= END),
    tables: {
      'airports.runways': Array.from({ length: Math.floor(random() * 4) }, () => ({
        ...{ movement: oneOf(MOVEMENTS), runway: oneOf(RUNWAYS) },
        time: random() < 0.1 ? null : begin + Math.floor(random() * 3600),
      })),
      'holding.turns': random() < 0.2 ? [{ turns: Math.floor(random() * 5), long: random() < 0.5 }] : [],
    },
  };
});

// ---------------------------------------------------------------- the simple calculation

const meets = (value: Value, condition: ColumnCondition): boolean => {
  if ('in' in condition) return condition.in.includes(value);
  if ('match' in condition) {
    const [begin, end] = condition.match.toLowerCase().split('*');
    const text = typeof value === 'string' ? value.toLowerCase() : null;
    if (end === undefined) return text?.includes(begin!) ?? false;
    return text !== null && text.startsWith(begin!) && text.slice(begin!.length).endsWith(end);
  }
  if (typeof value !== 'number') return false;
  return value >= (condition.min ?? -Infinity) && value <= (condition.max ?? Infinity);
};
const rowMeets = (row: Row, columns: Record<string, ColumnCondition>): boolean =>
  Object.entries(columns).every(([column, condition]) => meets(row[column]!, condition));

/** The time limits of the page. An event counts only if it happened within them. */
interface Times {
  timeWindow: [number, number];
  recurring: RecurringTime | null;
}
function counts(row: Row, { timeWindow: [start, end], recurring }: Times): boolean {
  if (!('time' in row) || (start === START && end === END && !recurring)) return true;
  const { time } = row;
  if (typeof time !== 'number') return false;
  return time >= start && time <= end && (!recurring || isInside(time, recurring));
}

function passes(
  flight: Flight,
  filter: FlightFilter,
  area: number[] | null,
  [low, high]: Range,
  times: Times,
): boolean {
  const { text, columns, attributes, flights } = filter;
  return (
    [flight.callsign, flight.typecode].some((value) => (value ?? '').toLowerCase().includes(text)) &&
    (!columns.typecode || meets(flight.typecode, columns.typecode)) &&
    (!columns.callsign || meets(flight.callsign, columns.callsign)) &&
    (area === null || area.includes(flight.id)) &&
    (flights === null || flights.ids.includes(flight.id)) &&
    (low === null || flight.high >= low) &&
    (high === null || flight.low <= high) &&
    Object.entries(attributes).every(([name, wanted]) => {
      const rows = flight.tables[name]!.filter((row) => counts(row, times));
      return 'none' in wanted ? rows.length === 0 : rows.some((row) => rowMeets(row, wanted.columns));
    })
  );
}

const clocks = new Map<string, ReturnType<typeof clockOf>>();
const clock = (zone: string) => {
  const known = clocks.get(zone) ?? clockOf(zone);
  clocks.set(zone, known);
  return known;
};
const clockOf = (zone: string) => {
  const format = new Intl.DateTimeFormat('en-GB', {
    ...{ timeZone: zone, weekday: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' },
  });
  return (moment: number) => {
    const part = Object.fromEntries(
      format.formatToParts(moment * 1000).map(({ type, value }) => [type, value]),
    );
    const day = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].indexOf(part.weekday!);
    return { day, seconds: 3600 * Number(part.hour) + 60 * Number(part.minute) + Number(part.second) };
  };
};

function isInside(moment: number, { days, from, to, zone }: RecurringTime): boolean {
  const { day, seconds } = clock(zone)(moment);
  const [begin, end] = [from ?? 0, to ?? DAY];
  const isDay = (wanted: number) => days === null || days.includes((wanted + 7) % 7);
  if (begin < end) return isDay(day) && seconds >= begin && seconds < end;
  return (isDay(day) && seconds >= begin) || (isDay(day - 1) && seconds < end);
}

// ---------------------------------------------------------------- the page

const column = (get: (flight: Flight) => Value): Value[] => world.map(get);
const flights = flightsOf({
  flight_id: column(({ id }) => id),
  callsign: column(({ callsign }) => callsign),
  typecode: column(({ typecode }) => typecode),
  altitude_min_m: column(({ low }) => low),
  altitude_max_m: column(({ high }) => high),
  start: column(({ times }) => times[0]!),
  end: column(({ times }) => times.at(-1)!),
});
const tables = new Map<string, AttributeTable>(
  Object.entries({
    'airports.runways': ['movement', 'runway', 'time'],
    'holding.turns': ['turns', 'long'],
  }).map(([name, columns]) => {
    const rows = world.flatMap(({ id, tables }) =>
      tables[name]!.map((row) => ({ flight_id: id, ...row }) as Row),
    );
    const lists = ['flight_id', ...columns].map((key) => [key, rows.map((row) => row[key]!)]);
    const source = resultTable(Object.fromEntries(lists), { times: ['time'], event: 'time' });
    return [name, new LoadedAttributes(aboutRows(source, name), source, flights)];
  }),
);
const tableOf = (name: string) => tables.get(name) ?? null;

const points = world.flatMap(({ times }, flight) =>
  times.map((time, i) => ({
    time: time - START,
    meta: (flight << 2) | (i === 0 ? FIRST : 0) | (i === times.length - 1 ? LAST : 0),
  })),
);
const chunk = {
  ...{ key: 'all', level: 'raw', epoch: START, length: points.length },
  time: Float32Array.from(points, ({ time }) => time),
  altitude: new Float32Array(points.length),
  meta: Uint32Array.from(points, ({ meta }) => meta),
} as TrackChunk;
const info = { key: 'all', start: START, end: END, firstFlight: 0, endFlight: world.length } as ChunkInfo;

const indices = (flags: ArrayLike<number>): number[] =>
  Array.from(flags).flatMap((flag, i) => (flag ? [i] : []));

function randomFilter(): { filter: FlightFilter; area: number[] | null; altitude: Range } {
  const attributes: FlightFilter['attributes'] = {};
  if (random() < 0.8) {
    const columns = {
      ...(random() < 0.6 && { movement: { in: someOf(MOVEMENTS) } }),
      ...(random() < 0.6 && { runway: random() < 0.3 ? { match: '*3' } : { in: someOf(RUNWAYS) } }),
      ...(random() < 0.3 && { time: { min: START + random() * DAY, max: START + 3 * DAY } }),
    };
    attributes['airports.runways'] = random() < 0.15 ? { none: true } : { columns };
  }
  if (random() < 0.3) {
    attributes['holding.turns'] = random() < 0.5 ? { none: true } : { columns: { turns: { min: 2 } } };
  }
  const ids = (share: number) => world.filter(() => random() < share).map(({ id }) => id);
  return {
    filter: {
      text: random() < 0.2 ? oneOf(['dlh', 'ewg1', '7']) : '',
      columns: {
        ...(random() < 0.3 && { typecode: { in: someOf(TYPES) } }),
        ...(random() < 0.3 && { callsign: { match: oneOf(['DLH*', 'w', 'e*7', '*']) } }),
      },
      attributes,
      area: null,
      flights: random() < 0.1 ? { ids: ids(0.5), label: '', version: 'v1' } : null,
    },
    area: random() < 0.2 ? ids(0.6) : null,
    altitude: [random() < 0.2 ? 2000 : null, random() < 0.2 ? 4000 : null],
  };
}

/** From one full hour to another, or the whole recording. */
function randomWindow(): [number, number] {
  if (random() < 0.5) return [START, END];
  const from = Math.floor(random() * 60);
  return [START + 3600 * from, START + 3600 * (from + 2 + Math.floor(random() * 30))];
}

const recurringTimes: (RecurringTime | null)[] = [
  null,
  { days: null, from: 6 * 3600, to: 9 * 3600, zone: 'Europe/Berlin' },
  { days: [5], from: 22 * 3600, to: 6 * 3600, zone: 'America/New_York' },
  { days: [5, 6], from: null, to: null, zone: 'UTC' },
];

describe('the number of flights that pass the filters', () => {
  const cases = Array.from({ length: 80 }, (_, i) => ({
    i,
    ...randomFilter(),
    recurring: recurringTimes[i % 4]!,
    timeWindow: randomWindow(),
  }));

  it('is neither none nor all in most of the cases', () => {
    const counts = cases.map(
      ({ filter, area, altitude, ...times }) =>
        world.filter((flight) => passes(flight, { ...filter, area: null }, area, altitude, times)).length,
    );
    expect(counts.filter((count) => count > 5 && count < world.length - 5).length).toBeGreaterThan(30);
  });

  it.each(cases)('is the same everywhere, case $i', ({ filter, area, altitude, ...times }) => {
    const { timeWindow, recurring } = times;
    const [start, end] = timeWindow;
    const isWhole = start === START && end === END;
    const periods = recurring && recurringPeriods(recurring, START, END);
    const moments = isWhole && !periods ? null : { start, end, periods };
    const wanted = area ? { ...filter, area: { airspace: { set: 's', uid: 'u', name: '' } } } : filter;
    const expected = world.flatMap((flight, i) => (passes(flight, filter, area, altitude, times) ? [i] : []));

    // The list.
    const visible = visibleFlights(flights, wanted, area, altitude, tableOf, moments);
    expect(indices(visible)).toEqual(expected);

    // What an analysis gets.
    const state: ViewerState = {
      ...initialState(),
      ...{ dataset: 'day', timeWindow, filter: wanted, altitude, recurring },
    };
    const open = {
      ...{
        detail: { start: START, end: END },
        flights,
        visible,
        visibleCount: expected.length,
        areaIds: area,
      },
      ...{ searching: false, areaProblem: null, loadingAttributes: [] },
    } as unknown as OpenDataset;
    const scopes = new Scopes(tableOf, () => moments);
    expect(scopes.page(null, open, state).flights).toBe(expected.length);
    const { flightBits, recurring: sent, ...limits } = scopes.of('density.map', open, state)!;
    const bytes = flightBits === null ? null : atob(flightBits);
    const inScope = world.flatMap((_, i) =>
      bytes === null || (bytes.charCodeAt(i >> 3) >> (i & 7)) & 1 ? [i] : [],
    );
    expect(inScope).toEqual(expected);
    expect(sent).toEqual(recurring);
    expect([limits.start, limits.end]).toEqual([start === START ? null : start, end === END ? null : end]);

    // On the map: those of them that have a point at these times. Points are a minute apart and the times begin and end
    // with a full hour, so a line that crosses one without a point inside cannot be.
    const shown = flightsOnMap({
      ...{ flights, infos: [info], chunks: [chunk], timeWindow, altitude: [null, null] },
      colors: flightColors(style, {}, flights, visible, []),
      periods,
    });
    const drawn = expected.filter(
      (i) =>
        (isWhole && !recurring) ||
        world[i]!.times.some(
          (time) => time >= start && time <= end && (recurring === null || isInside(time, recurring)),
        ),
    );
    expect(indices(shown)).toEqual(drawn);

    // The numbers beside the values: each without the conditions on its own column.
    for (const name of tables.keys()) {
      const own = filter.attributes[name];
      const { [name]: _, ...others } = filter.attributes;
      const passing = visibleFlights(
        flights,
        { ...wanted, attributes: others },
        area,
        altitude,
        tableOf,
        moments,
      );
      const columns = own && 'columns' in own ? own.columns : {};
      for (const { name: facet } of tables.get(name)!.columns) {
        const { [facet]: __, ...neighbours } = columns;
        const coded = tables.get(name)!.coded(facet);
        const found = tables.get(name)!.counts(facet, neighbours, passing, moments);
        const plain = coded.values.map(
          (value) =>
            world.filter(
              (flight) =>
                passes(flight, { ...filter, attributes: others }, area, altitude, times) &&
                flight.tables[name]!.some(
                  (row) => row[facet] === value && counts(row, times) && rowMeets(row, neighbours),
                ),
            ).length,
        );
        expect([...found]).toEqual(plain);
      }
    }
  });
});
