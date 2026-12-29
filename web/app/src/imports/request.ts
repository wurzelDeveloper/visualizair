import type { FolderAnswer, InspectionAnswer } from '@visualizair/sdk';

export type Question = InspectionAnswer['questions'][number];
export type FreeRole = InspectionAnswer['freeRoles'][number];
/** west, south, east, north */
export type AreaLimits = (number | null)[];

/** What the user has said, beside the files. */
export interface Answers {
  /** By `questionKey`. */
  questions: Record<string, string>;
  area: AreaLimits;
  source: string;
  licence: string;
}

export const NO_ANSWERS: Answers = {
  questions: {},
  area: [null, null, null, null],
  source: '',
  licence: '',
};

export const questionKey = ({ option, key }: Pick<Question, 'option' | 'key'>) =>
  JSON.stringify([option, key]);

const columnOf = (role: string) => questionKey({ option: 'columns', key: role });
const unitOf = (role: string) => questionKey({ option: 'units', key: role });

/** The role that the user has given a column, with its unit. */
export function roleOf(answers: Answers, column: string, roles: FreeRole[]): { role: string; unit: string } {
  const role = roles.find((entry) => answers.questions[columnOf(entry.role)] === column)?.role ?? '';
  return { role, unit: answers.questions[unitOf(role)] ?? '' };
}

/** Gives a column a role, or takes it away with ''. A role has one column, and a column has one role. */
export function withRole(
  answers: Answers,
  column: string,
  role: string,
  unit: string,
  roles: FreeRole[],
): Answers {
  const questions = { ...answers.questions };
  for (const name of [roleOf(answers, column, roles).role, role]) {
    delete questions[columnOf(name)];
    delete questions[unitOf(name)];
  }
  if (role) questions[columnOf(role)] = column;
  if (role && unit) questions[unitOf(role)] = unit;
  return { ...answers, questions };
}

/** With a role the files have to be looked at once more: its unit is measured, or asked. */
export const hasRoles = (answers: Answers, roles: FreeRole[]): boolean =>
  roles.some(({ role }) => answers.questions[columnOf(role)]);

/** The answers as fields of `ImportOptions` in Python. */
export function importOptions({ questions, area, source, licence }: Answers): Record<string, unknown> {
  const options: Record<string, unknown> = {};
  for (const [id, answer] of Object.entries(questions)) {
    if (answer.trim() === '') continue;
    const [option, key] = JSON.parse(id) as [string, string | null];
    if (key === null) options[option] = answer.trim();
    else options[option] = { ...(options[option] as object | undefined), [key]: answer.trim() };
  }
  const [west, south, east, north] = area;
  if (area.every((side) => side !== null)) options.area = { west, south, east, north };
  if (source.trim()) options.source_name = source.trim();
  if (licence.trim()) options.licence = licence.trim();
  return options;
}

/** What is wrong with an area, or null. All four sides or none. */
export function areaMistake([west, south, east, north]: AreaLimits): string | null {
  const sides = [west, south, east, north];
  if (sides.every((side) => side === null)) return null;
  if (sides.some((side) => side === null || side === undefined)) return 'An area needs all four sides.';
  if (Math.abs(west!) > 180 || Math.abs(east!) > 180) return 'West and east are degrees from -180 to 180.';
  if (Math.abs(south!) > 90 || Math.abs(north!) > 90) return 'South and north are degrees from -90 to 90.';
  return south! < north! ? null : 'South has to be smaller than north.';
}

/** Windows keeps these names for devices, also with an ending. The dataset may be carried there later. */
const DEVICE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?=\.|$)/i;

/** The name becomes a folder and a part of addresses. The server checks it again. */
export function nameMistake(name: string): string | null {
  if (name === '') return 'Give the dataset a name.';
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(name))
    return 'Use letters, digits, dash, underscore and dot, and begin with a letter or digit.';
  if (DEVICE.test(name)) return 'Windows keeps this name for itself. Choose another one.';
  return name.length > 80 ? 'The name is too long.' : null;
}

/** A first name for the dataset, from what was chosen. */
export function suggestedName(paths: string[]): string {
  const [first = ''] = paths;
  const last = first.split(/[\\/]/).filter(Boolean).at(-1) ?? '';
  return last
    .replace(/(\.(csv|parquet|tar|gz|zst|json|zip|txt|tsv|feather|arrow))+$/i, '')
    .normalize('NFKD')
    .replace(/\p{M}+/gu, '')
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/^[^A-Za-z0-9]+|[^A-Za-z0-9]+$/g, '')
    .slice(0, 60)
    .replace(DEVICE, '$1-data');
}

/** The folder of a file and the name in it. */
export function splitPath(path: string): { folder: string; name: string } {
  const at = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
  const folder = path.slice(0, Math.max(at, 1));
  // "D:" alone would be the folder that a program last used there.
  return { folder: /^[A-Za-z]:$/.test(folder) ? `${folder}\\` : folder, name: path.slice(at + 1) };
}

/** What was typed or pasted. "Copy as path" of Windows puts quotation marks around it. */
export const typedPath = (text: string): string => text.trim().replace(/^"(.*)"$/, '$1');

/**
 * The file with this name. Windows and macOS also open it by other capitals, and a Mac may write "ü" as two characters,
 * but on Linux these can be several files.
 */
export function fileCalled<File extends { name: string }>(files: File[], name: string): File | undefined {
  const plain = (text: string) => text.normalize('NFC').toLowerCase();
  const similar = files.filter((file) => plain(file.name) === plain(name));
  return files.find((file) => file.name === name) ?? (similar.length === 1 ? similar[0] : undefined);
}

export function sizeText(bytes: number): string {
  if (bytes < 1000) return `${bytes} B`;
  const steps = ['kB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 'B';
  while (value >= 999.5 && steps.length > 0) {
    value /= 1000;
    unit = steps.shift()!;
  }
  return `${value < 9.95 ? value.toFixed(1) : Math.round(value)} ${unit}`;
}

/** "3 files, 1.2 GB" */
export function chosenText(folder: FolderAnswer, chosen: ReadonlySet<string>): string {
  const files = folder.files.filter((file) => chosen.has(file.path));
  const bytes = files.reduce((sum, file) => sum + file.bytes, 0);
  return `${files.length} ${files.length === 1 ? 'file' : 'files'}, ${sizeText(bytes)}`;
}
