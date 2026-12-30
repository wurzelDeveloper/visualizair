import type { RecordingSource, SourceArea } from '@visualizair/sdk';
import { fieldsOf, paramsText, type Field } from '../analyses/schema';
import { suggestedName, type AreaLimits } from '../imports/request';

/** The area for the server; null if none was given, or not all of it. */
export function sourceArea([west, south, east, north]: AreaLimits): SourceArea | null {
  const sides = [west, south, east, north];
  if (!sides.every((side): side is number => typeof side === 'number')) return null;
  return { west: west!, south: south!, east: east!, north: north! };
}

/** What the map shows, a little larger, so that the numbers stay short. */
export function areaOfView([west, south, east, north]: readonly [
  number,
  number,
  number,
  number,
]): AreaLimits {
  const down = (value: number) => Math.floor(value * 100) / 100;
  const up = (value: number) => Math.ceil(value * 100) / 100;
  return [
    Math.max(-180, down(west)),
    Math.max(-90, down(south)),
    Math.min(180, up(east)),
    Math.min(90, up(north)),
  ];
}

/** What the source proposes, with a number behind it if it is taken. Windows and macOS do not tell capitals apart. */
export function proposedName(proposed: string, taken: readonly string[]): string {
  const name = suggestedName([proposed]);
  const others = new Set(taken.map((other) => other.toLowerCase()));
  if (!others.has(name.toLowerCase())) return name;
  for (let i = 2; ; i++) if (!others.has(`${name}-${i}`.toLowerCase())) return `${name}-${i}`;
}

export const missingKeys = ({ keys }: RecordingSource) => keys.filter(({ state }) => state === null);

/** "the key", or "both keys" and "the 3 keys" of a source that needs several. */
export const keysWord = (count: number) =>
  count === 1 ? 'the key' : count === 2 ? 'both keys' : `the ${count} keys`;

/** What to type for all keys of a source: the command also takes the id of the source. */
export const keyCommand = (command: string, { id }: RecordingSource) => command.replace('VARIABLE', id);

/** An address that may become a link. Those of a sign-in come from a server far away. */
export function safeAddress(address: string): { href: string; host: string } | null {
  try {
    const { protocol, href, host } = new URL(address);
    return protocol === 'https:' ? { href, host } : null;
  } catch {
    return null;
  }
}

/** A text, taken apart into words and the addresses in it. The full stop behind an address belongs to the sentence. */
export function withAddresses(text: string): { text: string; href: string | null }[] {
  return text
    .split(/(https:\/\/[^\s<>"')]*[^\s<>"').,;:!?])/)
    .filter(Boolean)
    .map((part) => ({
      text: part,
      href: /^https:\/\//.test(part) ? (safeAddress(part)?.href ?? null) : null,
    }));
}

/**
 * What the server says about an option, with the name that the form has for it: "squawk: needs four digits" becomes
 * "Codes: needs four digits". Directly at the field, the name in front of a colon is not needed.
 */
export function inWords(message: string, field: Field | undefined, atField = false): string {
  if (!field || !message.startsWith(field.name)) return message;
  const rest = message.slice(field.name.length);
  if (atField && rest.startsWith(': ')) return rest.charAt(2).toUpperCase() + rest.slice(3);
  return /^[: ]/.test(rest) ? field.label + rest : message;
}

/** Where a recording was downloaded from, as the import has written it down. */
export interface Origin {
  /** Id and title of the source. */
  source: string;
  title: string;
  /** Seconds since 1970. */
  time: number | null;
  options: Record<string, unknown>;
  area: SourceArea | null;
  /** What was missing or is special, in sentences. */
  notes: string[];
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

/** Null for a recording from files. Another version may have written it, so nothing in it is taken for granted. */
export function originOf(manifest: Record<string, unknown>): Origin | null {
  const { download } = manifest;
  if (!isObject(download)) return null;
  const { source, title, time, options, area, notes } = download;
  const moment = typeof time === 'string' ? Date.parse(time) / 1000 : Number.NaN;
  const sides = isObject(area) ? [area.west, area.south, area.east, area.north] : [];
  return {
    source: String(source ?? ''),
    title: String(title ?? source ?? 'a source without a name'),
    time: Number.isFinite(moment) ? moment : null,
    options: isObject(options) ? options : {},
    area:
      sides.length === 4 ? sourceArea(sides.map((side) => (typeof side === 'number' ? side : null))) : null,
    notes: Array.isArray(notes) ? notes.filter((note): note is string => typeof note === 'string') : [],
  };
}

/** "Day: 2026-05-01 · Hours: 2 h". Without the plugin that brought the source, with the names that it has in the program. */
export function choicesText({ source, options }: Origin, sources: readonly RecordingSource[]): string {
  const known = sources.find(({ id }) => id === source);
  if (known) return paramsText(fieldsOf(known.schema), options);
  return Object.entries(options)
    .filter(([, value]) => value !== null && value !== '')
    .map(([name, value]) => `${name}: ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
    .join(' · ');
}

export const areaText = ({ west, south, east, north }: SourceArea): string =>
  `${west} to ${east} degrees east, ${south} to ${north} degrees north`;
