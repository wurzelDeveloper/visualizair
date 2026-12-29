import type { AeroView, AirspaceGroup, AirspaceKind, PointKind, ProcedureKind } from './types.ts';

/** What is shown at first: where somebody needs a clearance, or must not fly at all. */
export const DEFAULT_KINDS: readonly AirspaceKind[] = [
  ...['ctr', 'tma', 'cta', 'class_area'],
  ...['atz', 'info_zone'],
  ...['prohibited', 'restricted', 'danger', 'tra', 'tsa'],
];

/** All kinds, in the order in which they are drawn: the last ones above the others. */
export const PROCEDURE_KINDS: readonly ProcedureKind[] = ['approach', 'star', 'sid', 'vfr_route', 'other'];

/** Legs that are a hold: until told otherwise, once around, or until a height. */
const HOLDS: readonly (string | null)[] = ['HM', 'HF', 'HA'];
export const isHold = (type: string | null): boolean => HOLDS.includes(type);

/** In the order in which they get their names. */
export const POINT_KINDS: readonly PointKind[] = ['vfr', 'ifr', 'other'];

/** Approaches are many, and all of them lie on top of each other in front of the runways. */
export const DEFAULT_PROCEDURE_KINDS: readonly ProcedureKind[] = ['sid', 'star', 'vfr_route', 'other'];

export const DEFAULT_AERO: AeroView = {
  sets: [],
  airspaces: true,
  kinds: null,
  classes: null,
  labels: true,
  airports: false,
  runways: false,
  navaids: false,
  points: false,
  pointKinds: null,
  procedures: true,
  procedureKinds: null,
  procedureAirports: null,
  procedureRunways: null,
  selected: null,
  selectedProcedure: null,
};

export const DASHES = { solid: 0, dashed: 1, dotted: 2 } as const;
/** The coloured strip inside the edge. It says on which side of the line the airspace is, as on printed charts. */
export const BANDS = { none: 0, soft: 1, hatched: 2 } as const;

/** What tells an airspace apart besides its colour. */
export interface KindLook {
  /** Those with a higher one are drawn above the others, and get their label first. */
  rank: number;
  /** Multiplied with the line width of the style. */
  width: number;
  /** Of the lines. */
  opacity: number;
  dash: keyof typeof DASHES;
  band: keyof typeof BANDS;
  /** Whether the area is filled, very lightly. Large areas are not, or they would colour the whole map. */
  filled: boolean;
}

const BY_GROUP: Record<AirspaceGroup, KindLook> = {
  region: { rank: 0, width: 1, opacity: 0.8, dash: 'dashed', band: 'none', filled: false },
  planning: { rank: 1, width: 0.7, opacity: 0.6, dash: 'dotted', band: 'none', filled: false },
  information: { rank: 2, width: 0.8, opacity: 0.7, dash: 'dashed', band: 'none', filled: false },
  atc: { rank: 3, width: 0.8, opacity: 0.7, dash: 'solid', band: 'none', filled: false },
  // Mostly the study areas of the user.
  other: { rank: 9, width: 1, opacity: 0.9, dash: 'solid', band: 'soft', filled: true },
  activity: { rank: 5, width: 0.8, opacity: 0.8, dash: 'dotted', band: 'none', filled: true },
  uncontrolled: { rank: 6, width: 0.8, opacity: 0.6, dash: 'dashed', band: 'none', filled: false },
  equipment: { rank: 7, width: 1, opacity: 0.9, dash: 'dashed', band: 'none', filled: false },
  controlled: { rank: 8, width: 1, opacity: 0.9, dash: 'solid', band: 'soft', filled: false },
  aerodrome: { rank: 10, width: 1, opacity: 0.9, dash: 'dashed', band: 'soft', filled: true },
  special_use: { rank: 11, width: 0.8, opacity: 1, dash: 'solid', band: 'hatched', filled: true },
};

export function kindLook(kind: AirspaceKind, group: AirspaceGroup, icaoClass: string | null): KindLook {
  // A group that only a newer server knows stays in the background.
  const look = BY_GROUP[group] ?? BY_GROUP.planning;
  // The zones around airports are small, and what a pilot looks for first.
  if (kind === 'ctr') return { ...look, rank: 9, width: 1.4, filled: true };
  // Class E is controlled for flights by instruments only, and lies nearly everywhere.
  if (group === 'controlled' && icaoClass === 'E')
    return { ...look, rank: 6, width: 0.7, opacity: 0.5, band: 'none' };
  // The area of a control centre, from the ground up, and not airspace that needs a clearance as such.
  if (kind === 'cta' && icaoClass === null)
    return { ...look, rank: BY_GROUP.atc.rank, width: 0.7, opacity: 0.5, band: 'none' };
  return look;
}
