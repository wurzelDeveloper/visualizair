/** Who a table of values for flights belongs to: the people who label, the recording itself, or a plugin. */
export type Owner = 'labels' | 'points' | 'plugin';

const PART = '[\\w-]+';
const OF_PLUGIN = new RegExp(`^${PART}\\.${PART}$`);
const OF_LABELS = new RegExp(`^labels\\.${PART}\\.${PART}$`);
const POINTS = 'points.';
/** As for every text of a saved view. */
const LONGEST = 300;

/**
 * "airports.runways" is made by a plugin, "labels.eddh-rules.rules" by people, and "points.squawk" of the positions of the
 * recording. After "points." comes the name of a column as it is in the file, dots and spaces too. Null: no such name.
 * The same rule as in the engine (plugins/names.py).
 */
export function ownerOf(name: string): Owner | null {
  if (name.length > LONGEST) return null;
  if (name.startsWith(POINTS)) return name.length > POINTS.length ? 'points' : null;
  if (name.startsWith('labels.')) return OF_LABELS.test(name) ? 'labels' : null;
  return OF_PLUGIN.test(name) ? 'plugin' : null;
}

/** The name of the table for a column of the positions, and the column for the name of a table. */
export const pointsName = (column: string): string => POINTS + column;
export const pointsColumn = (name: string): string => name.slice(POINTS.length);
