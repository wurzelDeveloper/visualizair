import type {
  AeroSetInfo,
  AeroView,
  PointKind,
  PointPlace,
  Procedure,
  ProcedureKind,
  ProcedureLeg,
  ProcedureRef,
} from '@visualizair/sdk';

/** In the order in which the page lists them. */
export const PROCEDURES: { kind: ProcedureKind; name: string; one: string }[] = [
  { kind: 'sid', name: 'Departures (SID)', one: 'SID' },
  { kind: 'star', name: 'Arrivals (STAR)', one: 'STAR' },
  { kind: 'approach', name: 'Approaches', one: 'Approach' },
  { kind: 'vfr_route', name: 'VFR routes', one: 'VFR route' },
  { kind: 'other', name: 'Other lines', one: 'Other line' },
];

export const POINTS: { kind: PointKind; name: string; one: string }[] = [
  { kind: 'vfr', name: 'VFR reporting points', one: 'VFR reporting' },
  { kind: 'ifr', name: 'Waypoints', one: 'Waypoint' },
  { kind: 'other', name: 'Other points', one: 'Other point' },
];

/** What one has to do at a point for VFR. The dot of the last one is only on this map, charts have no symbol for it. */
export const REPORTS = [
  { compulsory: true, name: 'compulsory' },
  { compulsory: false, name: 'on request' },
  { compulsory: null, name: 'reporting duty not published' },
] as const;

/** "VFR reporting point, compulsory, EDXX" */
export function pointText({ kind, name, ident, compulsory, airports }: PointPlace): string {
  const kinds = { vfr: 'VFR reporting point', ifr: 'Waypoint', other: 'Other point' };
  const report = REPORTS.find((entry) => entry.compulsory === compulsory)!.name;
  return [
    kinds[kind],
    kind === 'vfr' && report,
    kind === 'ifr' && compulsory && 'compulsory reporting point',
    ident !== name && ident,
    airports.join(', '),
  ]
    .filter(Boolean)
    .join(', ');
}

export const sameProcedure = (a: ProcedureRef | null, b: ProcedureRef | null): boolean =>
  a !== null && b !== null && a.set === b.set && a.uid === b.uid;

/** "runways 05, 23", or empty if none is named. */
export const runwaysText = (runways: readonly string[]): string =>
  runways.length === 0 ? '' : `runway${runways.length > 1 ? 's' : ''} ${runways.join(', ')}`;

/** "SID, EDXX, runway 23" */
export function procedureText({ kind, airport, runways }: Procedure): string {
  // A kind that only a newer server knows is some line, too.
  const name = PROCEDURES.find((entry) => entry.kind === kind)?.one ?? 'Other line';
  return [name, airport, runwaysText(runways)].filter(Boolean).join(', ');
}

/** What a part is for, or null if there is nothing to say about it. */
export function partTitle({ name, role, runways }: Procedure['parts'][number]): string | null {
  switch (role) {
    case 'runway':
      return `For ${runwaysText(runways) || (name ?? 'one runway')}`;
    case 'enroute':
      return name ? `Transition ${name}` : 'Transition';
    case 'approach':
      return name ? `Approach from ${name}` : 'Way to the approach';
    case 'final':
      return 'Final approach';
    case 'missed':
      return 'Missed approach';
    default:
      return name;
  }
}

/** What ends a leg that does not end at a named point, by the second letter of its type. */
const ENDS: Record<string, string> = {
  A: 'Until the height',
  C: 'Until a distance',
  D: 'Until a distance',
  I: 'Until the next course',
  M: 'Until the controller says otherwise',
  R: 'Until a radial',
};

/** Where a leg leads to. */
export function legEnd({ type, end }: ProcedureLeg, isLast = false): string {
  if (end !== null) return end;
  if (type === 'PI') return 'Procedure turn';
  if (type?.startsWith('H')) return 'Holding';
  return ENDS[type?.[1] ?? ''] ?? (isLast ? 'End of the line' : 'Unnamed point');
}

/** The point at which a way begins, if the first leg does not lead to it. */
export function wayStart(legs: readonly ProcedureLeg[]): string | null {
  const first = legs[0];
  return first?.start && first.start !== first.end ? first.start : null;
}

/** What is flown to get there: "left turn, 251° true, 4.2 NM". Empty for the first point of a way. */
export function legWay({ turn, course, length }: ProcedureLeg): string {
  return [
    turn && `${turn} turn`,
    // "360", as pilots say it, and never "0".
    course !== null && `${String(Math.round(course) % 360 || 360).padStart(3, '0')}° true`,
    length !== null && `${(length / 1852).toFixed(1)} NM`,
  ]
    .filter(Boolean)
    .join(', ');
}

/** No rule stands with this height: the publisher has only calculated it. */
export const isCalculated = ({ height, heightRule }: ProcedureLeg): boolean =>
  height !== null && heightRule === null;

/** What to know before comparing the heights of a procedure with those of flights, in sentences. Empty if nothing. */
export function heightNotes({ kind, parts }: Pick<Procedure, 'kind' | 'parts'>): string[] {
  const calculated = parts.filter(({ legs }) => legs.some(isCalculated));
  const isClimb = calculated.some(({ role }) => kind === 'sid' || role === 'missed');
  const heights = parts.flatMap(({ legs }) => legs.map(({ height }) => height ?? ''));
  return [
    calculated.length > 0 && 'A calculated height is no restriction.',
    isClimb &&
      `${kind === 'sid' ? 'It' : 'In the missed approach it'} comes from the slowest climb that the procedure is built on. ` +
        'Aircraft are usually much higher there, also than the line in 3D.',
    // Flight levels are pressure altitudes themselves.
    heights.some((height) => /\d (ft|m)\b/.test(height)) &&
      'Heights above sea level cannot be compared exactly with the pressure altitude that aircraft send.',
  ].filter((note) => note !== false);
}

/** What the map shows where a turn is estimated, for the legends. */
export const TURN_LEGEND = 'Estimated turn (dotted: published)';

/** The same for holding patterns. */
export const HOLD_LEGEND = 'Holding pattern (size estimated)';

/** How turns are estimated, and what is published there. null: none of them is. */
export const turnNote = ({ parts }: Pick<Procedure, 'parts'>): string | null =>
  parts.some(({ legs }) => legs.some(({ estimatedTurn }) => estimatedTurn !== null))
    ? 'Estimated turns use 3° per second at 250 kt, or at the published limit if that is lower, without wind. ' +
      'The published corner is dotted on the map.'
    : null;

/** How large holding patterns are drawn. null: there is none. */
export const holdNote = ({ parts }: Pick<Procedure, 'parts'>): string | null =>
  parts.some(({ legs }) => legs.some(({ estimatedHold }) => estimatedHold !== null))
    ? 'The size of a holding pattern is estimated: its turns are drawn with 3° per second, but with a bank of 25° at most, at the speed given after “drawn at”, without wind.'
    : null;

/** Of which kinds points are on the map, of those that there are. */
export const shownPoints = ({ points, pointKinds }: AeroView, there: readonly PointKind[]): PointKind[] =>
  points ? there.filter((kind) => pointKinds?.includes(kind) ?? true) : [];

/** The state after one kind of points was switched. */
export function withPoints(
  view: AeroView,
  there: readonly PointKind[],
  kind: PointKind,
  on: boolean,
): Pick<AeroView, 'points' | 'pointKinds'> {
  const others = shownPoints(view, there).filter((entry) => entry !== kind);
  const next = on ? [...others, kind] : others;
  // With all of them switched on, those of a set that comes later appear, too.
  const isPlain = next.length === 0 || next.length === there.length;
  return { points: next.length > 0, pointKinds: isPlain ? null : next };
}

/** "EDXX/23", as it stands in the state. */
export const runwayKey = (airport: string, runway: string): string => `${airport}/${runway}`;

/** The runways of an airport that are chosen, empty for all. */
export const chosenRunways = ({ procedureRunways }: AeroView, airport: string): string[] =>
  (procedureRunways ?? [])
    .filter((key) => key.startsWith(`${airport}/`))
    .map((key) => key.slice(airport.length + 1));

/** Adds an entry to a filter, or takes it out. Without any, it is no filter: null means all. */
export function toggled<T>(list: readonly T[] | null, entry: T): T[] | null {
  const next = list?.includes(entry) ? list.filter((other) => other !== entry) : [...(list ?? []), entry];
  return next.length > 0 ? next : null;
}

/** Whether it passes the choice of runways. One that names no runway always does. */
export const isForRunways = ({ runways }: Procedure, chosen: readonly string[]): boolean =>
  chosen.length === 0 || runways.length === 0 || runways.some((runway) => chosen.includes(runway));

/** "Only EDXX (runway 23) and EDYY." or "EDXX: only runway 23." Empty without a choice of airports or runways. */
export function choiceText(view: AeroView): string {
  const withRunways = new Set(view.procedureRunways?.map((key) => key.slice(0, key.indexOf('/'))));
  const ofRunways = (airport: string) => runwaysText(chosenRunways(view, airport));
  if (view.procedureAirports) {
    const airports = view.procedureAirports.map((airport) =>
      withRunways.has(airport) ? `${airport} (${ofRunways(airport)})` : airport,
    );
    return `Only ${airports.join(' and ')}.`;
  }
  return [...withRunways].map((airport) => `${airport}: only ${ofRunways(airport)}.`).join(' ');
}

/** How many procedures of the chosen kinds have nothing that could be drawn, so that nobody misses them on the map. */
export const withoutPath = (
  sets: readonly Pick<AeroSetInfo, 'procedures'>[],
  chosen: readonly ProcedureKind[],
): number =>
  sets
    .flatMap(({ procedures }) => procedures)
    .filter(({ kind }) => chosen.includes(kind))
    .reduce((sum, { procedures, drawn }) => sum + procedures - drawn, 0);
