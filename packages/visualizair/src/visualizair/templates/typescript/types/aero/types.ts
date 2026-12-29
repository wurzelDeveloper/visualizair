/**
 * The types of aeronautical data: what the server answers, and what the page may use of it.
 * Heights are in metres like everywhere; the texts beside them are as published.
 */

// ---------------------------------------------------------------- server answers

export interface AeroAnswer {
  /** False if the server was started with `--offline`: nothing can be downloaded, files can still be added. */
  online: boolean;
  sources: AeroSourceInfo[];
  /** What is on this computer, the newest of a source and country first. */
  sets: AeroSetInfo[];
  /** Sets that cannot be read, for example after a crash of the computer. They can only be removed. */
  damaged: { id: string; reason: string }[];
  /** All of the world by name, for own files. A source may offer less. */
  countries: { code: string; name: string }[];
}

/** Somebody who offers data for download. */
export interface AeroSourceInfo {
  /** "openaip" */
  id: string;
  title: string;
  /** In words, for example "CC BY-NC 4.0: not for commercial use". */
  licence: string;
  url: string;
  /** What to know before downloading. */
  note: string;
  countries: { code: string; name: string }[];
}

/** The data of one source, country and date. */
export interface AeroSetInfo {
  /** "openaip/DE/2026-12-28"; part of addresses. */
  id: string;
  source: string;
  title: string;
  /** Two letters, null if the file does not say. */
  country: string | null;
  /** ISO dates. `effective…` null: the source does not say. */
  retrieved: string;
  effectiveFrom: string | null;
  effectiveTo: string | null;
  publisher: string | null;
  licence: string | null;
  /** What the publisher demands in the file itself. */
  terms: string | null;
  attribution: string | null;
  /** null: not known, and then to be treated like true. */
  noncommercial: boolean | null;
  /** A file of the user, not a download. */
  added: boolean;
  version: string;
  counts: {
    airspaces: number;
    navaids: number;
    points: number;
    procedures: number;
    rejected: number;
    warnings: number;
  };
  /** Kinds of procedures that occur; `drawn` is how many of them have a path. The others are published in words only. */
  procedures: { kind: ProcedureKind; procedures: number; drawn: number }[];
  /** Kinds of points that occur. */
  pointKinds: { kind: PointKind; points: number }[];
  /** Kinds and classes that occur, with the number of airspaces. */
  kinds: { kind: AirspaceKind; group: AirspaceGroup; airspaces: number }[];
  classes: { icaoClass: string | null; airspaces: number }[];
  /** west, south, east, north */
  box: [number, number, number, number] | null;
}

export type AirspaceGroup =
  | 'controlled'
  | 'uncontrolled'
  | 'special_use'
  | 'equipment'
  | 'aerodrome'
  | 'information'
  | 'atc'
  | 'activity'
  | 'region'
  | 'planning'
  | 'other';

/** The list is in `visualizair/aero/model.py`. */
export type AirspaceKind = string;

/** "other" is any line that is not one of these, such as a line of a study. */
export type ProcedureKind = 'sid' | 'star' | 'approach' | 'vfr_route' | 'other';

export type PointKind = 'ifr' | 'vfr' | 'other';

/** What an import could not use, or had to repair. */
export interface AeroIssue {
  severity: 'rejected' | 'warning' | 'info';
  /** Short name of the reason: the page groups by it. */
  code: string;
  name: string;
  detail: string;
  file: string;
}

export interface AeroInspectRequest {
  paths: string[];
  /** Fields of the options of the reader. */
  options: Record<string, unknown>;
  /** Id of an own set that the files shall replace: what was chosen for it is proposed again, as far as it fits. */
  replace?: string;
}

export interface AeroInspection {
  reader: string;
  /** "AIXM 5.1", and what is in the files. */
  title: string;
  contents: { label: string; count: number }[];
  /** What the files say about themselves; the user can change it. */
  proposed: AeroSetFields;
  /** JSON schema of the options of the reader, with proposed values as defaults. */
  options: Record<string, unknown>;
  /** Names of options that somebody has to confirm. */
  confirm: string[];
  notes: string[];
}

export interface AeroSetFields {
  title: string;
  country: string | null;
  publisher: string | null;
  licence: string | null;
  attribution: string | null;
  effectiveFrom: string | null;
}

export interface AeroImportRequest extends AeroInspectRequest {
  set: AeroSetFields;
  /** Id of an own set that is removed as soon as the new one is stored. If something fails, it stays. */
  replace?: string;
}

// ---------------------------------------------------------------- state

/** What of the aeronautical data is on the map. Part of the state, so it comes back with a saved view. */
export interface AeroView {
  /** Ids of the sets that are shown. */
  sets: string[];
  airspaces: boolean;
  /** null: the kinds that are shown at first, see DEFAULT_KINDS. */
  kinds: AirspaceKind[] | null;
  /** "A" to "G", null for airspaces without a class; null instead of the list: all. */
  classes: (string | null)[] | null;
  labels: boolean;
  /** From the bundled list, so they need no set. */
  airports: boolean;
  runways: boolean;
  navaids: boolean;
  points: boolean;
  /** null: all. */
  pointKinds: PointKind[] | null;
  procedures: boolean;
  /** null: DEFAULT_PROCEDURE_KINDS, which is all but approaches. */
  procedureKinds: ProcedureKind[] | null;
  /** ICAO codes. null: all. Procedures without an airport are always shown. */
  procedureAirports: string[] | null;
  /** "EDDF/25C". null: all. A procedure that names no runway is always shown. */
  procedureRunways: string[] | null;
  /** An airspace and a procedure are never selected at the same time. */
  selected: AirspaceRef | null;
  selectedProcedure: ProcedureRef | null;
}

export interface ProcedureRef {
  set: string;
  uid: string;
  /** For texts while the data is not loaded. */
  name: string;
}

export interface AirspaceRef {
  set: string;
  uid: string;
  /** For the text of a filter while the data is not loaded. */
  name: string;
  /** Finds the airspace again in the next date of a source that gives its airspaces new ids each time. */
  matchKey?: string;
}

// ---------------------------------------------------------------- loaded data

export interface AirspaceVolume {
  /** null: unlimited, or not published; `text` says which. */
  lower: { metres: number | null; text: string; basis: LimitBasis };
  upper: { metres: number | null; text: string; basis: LimitBasis };
  icaoClass: string | null;
}

/** How far a height can be compared with the pressure altitude of an aircraft. */
export type LimitBasis =
  'surface' | 'above_ground' | 'msl' | 'pressure' | 'ellipsoid' | 'assumed_msl' | 'unlimited' | 'missing';

export interface Airspace {
  ref: AirspaceRef;
  name: string;
  designator: string | null;
  kind: AirspaceKind;
  group: AirspaceGroup;
  activity: string | null;
  /** The codes of the source. */
  sourceType: string;
  /** Times and conditions in words, as far as the source gives them. */
  activation: string | null;
  remarks: string | null;
  volumes: AirspaceVolume[];
  /** Larger airspace that is shown instead of this one. */
  coveredBy: string | null;
}

/**
 * How a height of a leg is meant. null: it is no restriction. The publisher has calculated it from the gradient that the
 * procedure is built on. For departures and missed approaches that is the slowest climb (often 3.3 or 2.5 %), so aircraft are
 * usually much higher there.
 */
export type LegRule = 'at' | 'at_or_above' | 'at_or_below' | 'between';

export interface ProcedureLeg {
  /** The two letters of ARINC 424. */
  type: string | null;
  start: string | null;
  end: string | null;
  /** As published, with the rule in words: "at or above 5000 ft MSL". null: nothing published. */
  height: string | null;
  heightRule: LegRule | null;
  /** "max 220 kt" */
  speed: string | null;
  /** Degrees from true north. */
  course: number | null;
  /** Metres. */
  length: number | null;
  turn: 'left' | 'right' | null;
  /** Whether one has to fly over the point at its end, or may turn before it (fly-by). null: the source does not say. */
  flyOver: boolean | null;
  /** The speed with which the turn at its end was estimated: "210 kt", "210 to 250 kt". null: no turn is estimated. */
  estimatedTurn: string | null;
  /** How the size of the holding pattern was estimated. null: this leg is no hold, or only its inbound track is drawn. */
  estimatedHold: {
    /** "230 kt" */
    speed: string;
    /** false: no limit is published, so this is the highest speed that ICAO allows for holds at this height. */
    isPublished: boolean;
  } | null;
  remarks: string | null;
  hasPath: boolean;
}

export interface Procedure {
  ref: ProcedureRef;
  name: string;
  designator: string | null;
  kind: ProcedureKind;
  airport: string | null;
  runways: string[];
  rnav: boolean | null;
  /** The way in words, as published. */
  description: string | null;
  remarks: string | null;
  /** What of its way is not in the data. */
  incomplete: string | null;
  sourceType: string;
  /** False: it is published in words only, so nothing of it is on the map. */
  hasPath: boolean;
  /** Empty in lists, see `AeroApi.getProcedure`. */
  parts: {
    name: string | null;
    role: 'common' | 'runway' | 'enroute' | 'approach' | 'final' | 'missed';
    runways: string[];
    legs: ProcedureLeg[];
  }[];
}

/** A named point, for flights by sight (VFR) or by instruments (IFR), or another one. */
export interface PointPlace {
  set: string;
  uid: string;
  name: string;
  /** "N" */
  ident: string | null;
  kind: PointKind;
  /** Whether every flight has to report there, or only on request. null: the source does not say. */
  compulsory: boolean | null;
  /** ICAO codes. */
  airports: string[];
  remarks: string | null;
  longitude: number;
  latitude: number;
}

export interface AirportPlace {
  /** ICAO code, or that of the country if it has none. */
  code: string;
  name: string;
  municipality: string | null;
  longitude: number;
  latitude: number;
}

export interface AeroApi {
  readonly answer: AeroAnswer | null;
  readonly loading: boolean;
  /** Airspaces on the map now, after kinds, classes and altitude band. */
  readonly shownCount: number;
  /** Downloads. Resolves when the job has started; `viewer.jobs` follows it. */
  fetch(source: string, countries: string[]): Promise<void>;
  /** Puts a stored set on the map, with its kinds if nothing of it could be seen otherwise. New sets come by themselves. */
  show(set: string): Promise<void>;
  remove(set: string): Promise<void>;
  /** To the area that its content covers. */
  flyToSet(set: string): void;
  issues(set: string): Promise<AeroIssue[]>;
  /** Sets that the state wants to show and that are not on this computer. */
  readonly missing: readonly string[];
  /** All shown airspaces at a place, the highest first. */
  at(longitude: number, latitude: number): Airspace[];
  get(ref: AirspaceRef): Promise<Airspace | null>;
  /**
   * Airspaces of the shown sets with this text in name, designator or kind, the best first; `more` is how many others there
   * are. Spaces and hyphens do not matter: "ED-R 10" is "EDR10".
   */
  find(text: string, limit: number): { airspaces: Airspace[]; more: number };
  flyTo(ref: AirspaceRef): void;
  /** Procedures on the map now, after kinds, airports and runways. */
  readonly shownProcedures: number;
  /** Whether the map shows turns that are estimated, with the published corners beside them. */
  readonly estimatesTurns: boolean;
  /** Whether the map shows holding patterns, whose size is estimated. */
  readonly estimatesHolds: boolean;
  /** All procedures of the shown sets at an airport (null: those without one), with those that are filtered out. */
  proceduresOf(airport: string | null): Procedure[];
  /** Airports with procedures in the shown sets, in the order of their codes. Counts are those of the chosen kinds. */
  procedureAirports(): {
    code: string | null;
    name: string | null;
    procedures: number;
    /** Without those that are published in words only. */
    drawn: number;
    runways: { name: string; procedures: number }[];
  }[];
  /** How many procedures of the shown sets have each kind, with the filters for airports and runways applied. */
  procedureCounts(): Map<ProcedureKind, number>;
  /** With its parts and legs. null if it is gone. */
  getProcedure(ref: ProcedureRef): Promise<Procedure | null>;
  /** Text in name, designator, airport or the names of its fixes. */
  findProcedures(text: string, limit: number): { procedures: Procedure[]; more: number };
  flyToProcedure(ref: ProcedureRef): void;
  /** Procedures drawn at this place on the screen, the nearest first. */
  proceduresAt(x: number, y: number): Procedure[];
  /** Points whose symbol is drawn at this place on the screen, the nearest first. */
  pointsAt(x: number, y: number): PointPlace[];
  /** Text in name, short name or airport of the points of the shown sets. Nothing while points are switched off. */
  findPoints(text: string, limit: number): { points: PointPlace[]; more: number };
  flyToPoint(point: PointPlace): void;
  /** What the VFR points on the map say about reporting, see `PointPlace.compulsory`: each answer that occurs. */
  readonly vfrReports: readonly PointPlace['compulsory'][];
  /** Marks a procedure as long as the pointer is on its name in the page. */
  highlightProcedure(ref: ProcedureRef | null): void;
  /** Marks an airspace as long as the pointer is on its name in the page. */
  highlight(ref: AirspaceRef | null): void;
  /**
   * Airports of the bundled list with this text in code, name or town, large ones first. They need no set and do not have
   * to be on the map. Nothing before the list is loaded, which the first call begins; `onChange` tells when it is there.
   */
  findAirports(text: string, limit: number): AirportPlace[];
  flyToAirport(code: string): void;
  /** How many airspaces of the shown sets have each kind and class, with the other filters applied. */
  counts(): { kinds: Map<AirspaceKind, number>; classes: Map<string | null, number> };
  onChange(listener: () => void): () => void;
}
