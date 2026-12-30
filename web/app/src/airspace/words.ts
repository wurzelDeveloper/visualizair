import type { Airspace, AirspaceGroup, AirspaceKind } from '@visualizair/sdk';
import type { Field } from '../analyses/schema';
import { POINTS, PROCEDURES } from './procedures';

/** The page without a recording. */
export const AIRSPACE_ONLY = 'Airspace only';

/** In the order in which the page lists them: what matters for most flights comes first. */
export const GROUPS: { group: AirspaceGroup; name: string }[] = [
  { group: 'controlled', name: 'Controlled' },
  { group: 'uncontrolled', name: 'Class F and G' },
  { group: 'special_use', name: 'Restricted and military' },
  { group: 'equipment', name: 'Radio or transponder' },
  { group: 'aerodrome', name: 'Aerodrome zones' },
  { group: 'activity', name: 'Gliding, parachuting, …' },
  { group: 'information', name: 'Information sectors' },
  { group: 'atc', name: 'Control sectors' },
  { group: 'region', name: 'Flight information regions' },
  { group: 'planning', name: 'For flight plans only' },
  { group: 'other', name: 'Other areas' },
];

const KINDS: Record<AirspaceKind, string> = {
  fir: 'FIR',
  uir: 'UIR',
  cta: 'CTA',
  uta: 'UTA',
  tma: 'TMA',
  ctr: 'CTR',
  airway: 'Airway',
  class_area: 'Area with a class only',
  sector: 'Control sector',
  delegation: 'Delegated area',
  free_route: 'Free route area',
  atz: 'ATZ',
  info_zone: 'Traffic information zone',
  fis_sector: 'FIS sector',
  vfr_sector: 'VFR sector',
  tmz: 'TMZ',
  rmz: 'RMZ',
  prohibited: 'Prohibited',
  restricted: 'Restricted',
  danger: 'Danger',
  tra: 'TRA',
  tsa: 'TSA',
  alert: 'Alert',
  warning: 'Warning',
  adiz: 'ADIZ',
  mil_training: 'Military training',
  mil_route: 'Military route',
  protected: 'Protected (people, nature)',
  activity: 'Activity',
  drone_zone: 'Drone zone',
  planning: 'Flight planning',
  other: 'Other',
};

const ACTIVITIES: Record<string, string> = {
  hang_gliding: 'Hang gliding',
  uav: 'Drones',
  aeroclub: 'Aeroclub',
};

/** "hang_gliding" becomes "Hang gliding". */
const spaced = (word: string) => {
  const text = word.replaceAll('_', ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export const kindName = (kind: AirspaceKind): string => KINDS[kind] ?? spaced(kind);

/** "CTR, class D". An area for gliding says so instead of "Activity". */
export function kindText({ kind, activity, volumes }: Airspace): string {
  const name =
    activity && (kind === 'activity' || kind === 'other')
      ? (ACTIVITIES[activity] ?? spaced(activity))
      : kindName(kind);
  const classes = [...new Set(volumes.map((volume) => volume.icaoClass))].filter((entry) => entry !== null);
  if (classes.length === 0) return name;
  const letters = classes.sort().join(', ');
  // "Area with a class only, class E" would say it twice.
  if (kind === 'class_area') return `Class ${letters}`;
  return `${name}, class ${letters}`;
}

/** "FRANKFURT (CTR, class D)": around an airport, several airspaces have its name. */
export function fullName(airspace: Airspace): string {
  const { name, kind } = airspace;
  return name.split(' ').includes(kindName(kind)) ? name : `${name} (${kindText(airspace)})`;
}

export const className = (icaoClass: string | null): string => icaoClass ?? 'none';

/** Choices of the form for own files that mean a kind, by the name of the option. */
const CHOICES: Record<string, Record<string, string>> = {
  default_line_kind: Object.fromEntries(PROCEDURES.map(({ kind, one }) => [kind, one])),
  default_point_kind: Object.fromEntries(POINTS.map(({ kind, one }) => [kind, one])),
};

/** The fields with the words of this page for the kinds of lines and points. */
export const withWords = (fields: Field[]): Field[] =>
  fields.map((field) => {
    const words = CHOICES[field.name];
    if (!words || field.kind !== 'choice') return field;
    const choices = field.choices.map(({ value, label }) => ({
      value,
      label: words[String(value)] ?? label,
    }));
    return { ...field, choices };
  });
