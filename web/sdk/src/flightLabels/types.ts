/**
 * Labels that people give to flights: what the server answers, and what the page uses as `viewer.flightLabels`. In the page
 * `labels` alone are the texts on the map.
 */

// ---------------------------------------------------------------- server answers

/** One of the values, several of them, yes or no, a number, or a text. */
export type LabelKind = 'choice' | 'choices' | 'yesno' | 'number' | 'text';
/** As the kind of the column wants it: id of a value, ids, truth, number or text. Null takes a label back. */
export type LabelContent = boolean | number | string | string[] | null;
/** What a flight has: nobody else has judged, all agree, settled by a decision, no value, no value, only a rule. */
export type LabelAgreement = 'one' | 'agreed' | 'decided' | 'differ' | 'unclear' | 'rule';
/** By a person, after the labels of others were seen, to settle a disagreement, judged elsewhere, by a rule or a model. */
export type LabelHow = 'hand' | 'check' | 'decision' | 'import' | 'rule';

export interface PersonCount {
  name: string;
  labels: number;
}

export interface LabelValueInfo {
  id: string;
  title: string;
  /** "#rrggbb" or a name of the palette; null: the page chooses one. */
  color: string | null;
  key: string | null;
  /** It cannot be chosen any more, but labels with it still count. */
  retired: boolean;
}

export interface LabelColumnInfo {
  id: string;
  title: string;
  description: string;
  kind: LabelKind;
  /** Of `choices`: whether the order counts. */
  ordered: boolean;
  unit: string;
  hidden: boolean;
  values: LabelValueInfo[];
  /** Also those that newer ones have replaced. */
  labels: number;
  people: PersonCount[];
}

export interface LabelSetInfo {
  /** In addresses and in names of tables. */
  name: string;
  id: string;
  title: string;
  note: string;
  folder: string;
  writable: boolean;
  /** From an export without names: nothing can be added. */
  anonymous: boolean;
  version: string;
  labels: number;
  columns: LabelColumnInfo[];
  people: PersonCount[];
  problems: string[];
}

export interface LabelsAnswer {
  /** The short name that this computer proposes. */
  me: string | null;
  /** Where new sets go. */
  folder: string;
  /** Of all sets together. */
  version: string;
  sets: LabelSetInfo[];
  /** Why some sets cannot be used. */
  problems: string[];
}

export interface NewLabelColumn {
  by: string;
  title: string;
  kind: LabelKind;
  description?: string;
  ordered?: boolean;
  unit?: string;
  values?: { title: string; color?: string | null; key?: string | null }[];
}

/** Only what is named changes. A value without an id is a new one, and one that is not in the list stays as it is. */
export interface ChangedLabelColumn {
  by: string;
  title?: string;
  description?: string;
  hidden?: boolean;
  unit?: string;
  values?: { id?: string; title?: string; color?: string | null; key?: string | null; retired?: boolean }[];
}

export interface NewLabel {
  /** `DatasetDetail.version`: in another one the flights have other ids. */
  version: string;
  /** `LabelSetInfo.id`: a server with other folders can have another set of the same name. */
  setId: string;
  /** 1 to 1,000 ids. */
  flights: number[];
  column: string;
  value: LabelContent;
  by: string;
  /** `['others']` if labels of others or of a rule were on the screen. */
  seen: 'others'[];
  note?: string;
  /** Makes it a decision about one flight: ids of the labels that were compared. */
  over?: string[] | null;
}

/** What counts for a flight in one column. Of `choices` there is one row for each value. */
export interface LabelRow {
  flightId: number;
  /** Null if people differ or it is unclear. */
  value: boolean | number | string | null;
  /** Only of `choices`: 1, 2, ... */
  place: number | null;
  agreement: LabelAgreement;
  /** How many have judged, and how many of them without seeing what others said. */
  people: number;
  blind: number;
  /** Only from a label for a longer or shorter flight. */
  carried: boolean;
  how: LabelHow;
  /** Seconds since 1970. */
  labelledAt: number;
}

export interface LabelChange {
  datasetVersion: string;
  /** Version of the set just before. If it is not the one that the page knows, others have written too. */
  before: string;
  version: string;
  /** All whose rows may be others now. */
  flights: number[];
  rows: LabelRow[];
}

/** One label of the history of a flight. */
export interface LabelEntry {
  id: string;
  /** ISO 8601, UTC. */
  at: string;
  by: string;
  column: string;
  value: LabelContent;
  how: LabelHow;
  /** Null: not known. */
  seen: string[] | null;
  note: string;
  /** Where an imported label comes from, or the name of the rule. */
  from: string;
  /** Of a decision: ids of the labels that it settles. */
  over: string[] | null;
  /** `part`: it was given for a longer or shorter flight. */
  fit: 'exact' | 'part';
  /** Whether the flight has its value from it. */
  counts: boolean;
}

export interface LabelsOfFlight {
  datasetVersion: string;
  version: string;
  rows: (LabelRow & { column: string })[];
  /** Newest first, also those that were replaced. */
  labels: LabelEntry[];
}

/** How the labels of a set meet the flights of the recording, by column. */
export interface LabelSummary {
  datasetVersion: string;
  version: string;
  columns: {
    column: string;
    /** Labels that belong to no flight of this recording. */
    noFlight: number;
    /** That cover too little of a flight to give it a value. */
    tooLittle: number;
    /** That count for more than one flight. */
    several: number;
    /** That were found by callsign or track, because they have no address. */
    withoutAddress: number;
  }[];
}

// ---------------------------------------------------------------- viewer.flightLabels

/** Which column of which set. */
export interface LabelColumnRef {
  set: string;
  column: string;
}

/**
 * What somebody says about flights. For which recording and which set is said by whoever shows the flights, and not looked up
 * when it is saved: by then both may be others.
 */
export interface GivenLabel extends LabelColumnRef {
  /** `LabelSetInfo.id`. */
  setId: string;
  /** Id and version of the recording. In another version the flights have other ids. */
  dataset: string;
  version: string;
  flights: readonly number[];
  /** What people call these flights, for a message after the recording is gone. */
  about: string;
  value: LabelContent;
  by: string;
  /** A decision about one flight: ids of the labels that were compared. */
  over?: readonly string[];
}

/** A label on its way to the server. */
export interface LabelWrite extends GivenLabel {
  readonly id: number;
  /** `saved` only after the server has said that it is on the disk. */
  readonly state: 'saving' | 'saved' | 'failed';
  readonly error: string | null;
  /** The recording was replaced by another one, so it can never be saved: `flights` are other flights there. */
  readonly isObsolete: boolean;
  /** When it was saved, for `ReadLabels.moment`; Infinity until then. */
  readonly moment: number;
}

/** What is known of one flight. A write that was saved at a later `moment` is not in it yet. */
export type ReadLabels = LabelsOfFlight & { readonly moment: number };

/** A new object after every change, for `useSyncExternalStore`. */
export interface FlightLabelsState {
  /** The sets of this computer; null until the server has answered. */
  readonly answer: LabelsAnswer | null;
  /** Why there is no answer. */
  readonly problem: string | null;
  /** The oldest first: all that are not saved, and the last ones that are. */
  readonly writes: readonly LabelWrite[];
  /** Sets that were there since this page was opened, and are not any more: their folders are gone or cannot be reached. */
  readonly gone: readonly LabelSetInfo[];
}

export interface FlightLabelsApi {
  readonly state: FlightLabelsState;
  onChange(listener: () => void): () => void;
  /** Asks for the sets once more. */
  reload(): Promise<void>;
  /** These four reject with a sentence for the user. */
  create(title: string, by: string): Promise<LabelSetInfo>;
  addColumn(set: string, column: NewLabelColumn): Promise<LabelSetInfo>;
  changeColumn(set: string, column: string, change: ChangedLabelColumn): Promise<LabelSetInfo>;
  /** Proposes a short name to pages that are opened later on. */
  propose(name: string): Promise<void>;
  /**
   * Saves a label, also if its recording is not open any more. What becomes of it is in `state.writes`. One after the other,
   * so that the last one counts. A newer one takes the place of one that waits or has failed.
   */
  give(label: GivenLabel): void;
  /** Tries to save again what has failed: one of the writes, or all. Not what is obsolete. */
  again(id?: number): void;
  /** Gives up a label that could not be saved. */
  forget(id: number): void;
  /** All labels of a flight of the open recording. */
  read(set: string, flight: number, signal?: AbortSignal): Promise<ReadLabels>;
  summary(set: string, signal?: AbortSignal): Promise<LabelSummary>;
  /**
   * What others said about this flight, or about any with a table such as "labels.eddh-rules.rules", was on the screen. A
   * label that is given afterwards says so, until the recording closes. Filters and colours of the viewer are noted by itself.
   */
  saw(what: (LabelColumnRef & { flight: number }) | string): void;
  hasSeen(column: LabelColumnRef, flights: readonly number[]): boolean;
}
