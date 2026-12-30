/**
 * The fields of a form, read from the JSON schema that Pydantic makes of the parameters of an analysis. Plugins are
 * written by others, so whatever is not understood becomes a field that says so, and its default is used.
 */
export type Field = Common &
  (
    | {
        kind: 'number';
        whole: boolean;
        min: number | null;
        max: number | null;
        /** The limits themselves are not allowed. */
        above: number | null;
        below: number | null;
        multipleOf: number | null;
      }
    | { kind: 'choice'; choices: { value: unknown; label: string }[] }
    | { kind: 'switch' }
    | {
        kind: 'text';
        shortest: number;
        longest: number | null;
        pattern: string | null;
        example: string;
        isDate: boolean;
      }
    | { kind: 'unsupported'; what: string }
  );

interface Common {
  name: string;
  label: string;
  unit: string;
  description: string;
  initial: unknown;
  /** Empty is allowed and means null. */
  optional: boolean;
  /** Few people need it: `json_schema_extra={"advanced": True}`. */
  advanced: boolean;
}

/** What stands in a field: text for numbers and texts, a position in the list for choices. */
export type Draft = string | number | boolean;
export type Reading = { value: unknown } | { mistake: string };

type Json = Record<string, unknown>;
const isObject = (value: unknown): value is Json =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const textOf = (value: unknown) => (typeof value === 'string' ? value : '');
const numberOf = (value: unknown) => (typeof value === 'number' && Number.isFinite(value) ? value : null);

export function fieldsOf(schema: Json): Field[] {
  if (!isObject(schema.properties)) return [];
  return Object.entries(schema.properties).map(([name, property]) => fieldOf(name, property, schema));
}

function fieldOf(name: string, property: unknown, root: Json): Field {
  const own = isObject(property) ? property : {};
  const { schema, optional } = simplified(own, root);
  const [label, unit] = splitUnit(textOf(own.title) || textOf(schema.title));
  const common: Common = {
    name,
    label: label || name,
    unit,
    description: textOf(own.description) || textOf(schema.description),
    initial: 'default' in own ? own.default : (schema.default ?? null),
    optional,
    advanced: own.advanced === true,
  };
  return { ...common, ...typePart(schema, unit) } as Field;
}

/** "Ground speed below [kt]": the page writes the unit behind the value. */
export function splitUnit(title: string): [name: string, unit: string] {
  const [, name, unit] = /^(.*?)\s*\[([^\]]+)\]\s*$/s.exec(title) ?? [];
  return name && unit ? [name, unit] : [title, ''];
}

/** Follows references, and takes "or null" out of a type. */
function simplified(schema: Json, root: Json, depth = 0): { schema: Json; optional: boolean } {
  if (depth > 20) return { schema: {}, optional: false };
  const again = (next: unknown) => {
    const { default: _default, title: _title, description: _description, ...rest } = schema;
    const { $ref: _ref, allOf: _allOf, anyOf: _anyOf, oneOf: _oneOf, ...limits } = rest;
    return simplified({ ...(isObject(next) ? next : {}), ...limits }, root, depth + 1);
  };
  if (typeof schema.$ref === 'string') return again(target(schema.$ref, root));
  if (Array.isArray(schema.allOf) && schema.allOf.length === 1) return again(schema.allOf[0]);
  const options = Array.isArray(schema.anyOf) ? schema.anyOf : schema.oneOf;
  if (Array.isArray(options)) {
    const parts = options.map((option) => simplified(isObject(option) ? option : {}, root, depth + 1));
    const values = parts.filter((part) => part.schema.type !== 'null');
    const optional = values.length < parts.length || values.some((part) => part.optional);
    if (values.length === 1) return { schema: again(values[0]!.schema).schema, optional };
    const types = new Set(values.map((part) => part.schema.type));
    // "int or float" is a number.
    if ([...types].every((type) => type === 'integer' || type === 'number'))
      return { schema: { type: 'number' }, optional };
    return { schema: { mixed: true }, optional };
  }
  if (Array.isArray(schema.type)) {
    const types = schema.type.filter((type) => type !== 'null');
    const optional = types.length < schema.type.length;
    return { schema: types.length === 1 ? { ...schema, type: types[0] } : { mixed: true }, optional };
  }
  return { schema, optional: false };
}

function target(reference: string, root: Json): unknown {
  if (!reference.startsWith('#/')) return {};
  let place: unknown = root;
  for (const step of reference.slice(2).split('/')) {
    const name = decodeURIComponent(step).replaceAll('~1', '/').replaceAll('~0', '~');
    place = isObject(place) && Object.hasOwn(place, name) ? place[name] : undefined;
  }
  return place;
}

function typePart(schema: Json, unit: string): object {
  const values = Array.isArray(schema.enum) ? schema.enum : 'const' in schema ? [schema.const] : null;
  if (values)
    return { kind: 'choice', choices: values.map((value) => ({ value, label: choiceLabel(value, unit) })) };
  switch (schema.type) {
    case 'boolean':
      return { kind: 'switch' };
    case 'integer':
    case 'number':
      return {
        kind: 'number',
        whole: schema.type === 'integer',
        min: numberOf(schema.minimum),
        max: numberOf(schema.maximum),
        above: numberOf(schema.exclusiveMinimum),
        below: numberOf(schema.exclusiveMaximum),
        multipleOf: numberOf(schema.multipleOf),
      };
    case 'string':
      return {
        kind: 'text',
        shortest: numberOf(schema.minLength) ?? 0,
        longest: numberOf(schema.maxLength),
        pattern: typeof schema.pattern === 'string' ? schema.pattern : null,
        example: EXAMPLES[textOf(schema.format)] ?? '',
        isDate: schema.format === 'date',
      };
  }
  const what =
    schema.type === 'array'
      ? 'a list'
      : schema.type === 'object'
        ? 'a group of values'
        : schema.mixed
          ? 'a value of several types'
          : 'a value of an unknown type';
  return { kind: 'unsupported', what };
}

const EXAMPLES: Record<string, string> = {
  date: '2026-09-18',
  'date-time': '2026-09-18T06:00:00Z',
  time: '06:00:00',
  duration: 'PT30M',
};

function choiceLabel(value: unknown, unit: string): string {
  if (value === null) return 'None';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') return JSON.stringify(value);
  if (typeof value === 'number') return `${value}${unit && ` ${unit}`}`;
  const text = String(value).replaceAll('_', ' ').trim();
  return text === '' ? '(empty)' : text;
}

export function draftOf(field: Field, value: unknown): Draft {
  switch (field.kind) {
    case 'switch':
      return value === true;
    case 'choice': {
      const at = field.choices.findIndex((choice) => sameJson(choice.value, value));
      return at < 0 && !field.optional ? 0 : at;
    }
    default:
      return value === null || value === undefined ? '' : String(value);
  }
}

/** The value for the analysis, or what is wrong with it as a sentence. */
export function readDraft(field: Field, draft: Draft): Reading {
  switch (field.kind) {
    case 'switch':
      return { value: draft === true };
    case 'choice':
      return { value: field.choices[draft as number]?.value ?? null };
    case 'unsupported':
      return { value: field.initial };
    case 'text': {
      const text = String(draft);
      if (text === '' && field.optional) return { value: null };
      // The browser also gives nothing for a day that is only half typed.
      if (text === '' && field.isDate) return { mistake: 'Choose a day.' };
      if (text.length < field.shortest)
        return {
          mistake: field.shortest === 1 ? 'Enter a text.' : `Needs ${field.shortest} characters or more.`,
        };
      if (field.longest !== null && text.length > field.longest)
        return { mistake: `Has ${text.length} characters; ${field.longest} are allowed.` };
      if (field.pattern !== null && !fits(text, field.pattern))
        return { mistake: `Has to fit the pattern ${field.pattern}` };
      return { value: text };
    }
    case 'number':
      return readNumber(field, String(draft).trim());
  }
}

function readNumber(field: Field & { kind: 'number' }, text: string): Reading {
  if (text === '') return field.optional ? { value: null } : { mistake: 'Enter a number.' };
  // "1,000" is a thousand. "0,5" is a mistake and not 5.
  const clean = /^[+-]?\d{1,3}(,\d{3})+(\.\d*)?$/.test(text) ? text.replaceAll(',', '') : text;
  const value = Number(clean);
  if (!Number.isFinite(value))
    return {
      mistake: /^[+-]?\d*,\d+$/.test(text)
        ? 'Write decimals with a point, as in 0.5.'
        : 'This is not a number.',
    };
  if (field.whole && !Number.isInteger(value)) return { mistake: 'Enter a whole number.' };
  const { min, max, above, below, multipleOf } = field;
  const allowed =
    (min === null || value >= min) &&
    (max === null || value <= max) &&
    (above === null || value > above) &&
    (below === null || value < below);
  if (!allowed) return { mistake: `Has to be ${limitsText(field)}.` };
  if (multipleOf !== null && Math.abs(value / multipleOf - Math.round(value / multipleOf)) > 1e-9)
    return { mistake: `Has to be a multiple of ${multipleOf}.` };
  return { value };
}

/** "1 to 50", "more than 0", or empty without limits. */
export function limitsText({ min, max, above, below }: Field & { kind: 'number' }): string {
  if (min !== null && max !== null) return `${min} to ${max}`;
  const low = min !== null ? `${min} or more` : above !== null ? `more than ${above}` : '';
  const high = max !== null ? `${max} or less` : below !== null ? `less than ${below}` : '';
  return [low, high].filter(Boolean).join(' and ');
}

function fits(text: string, pattern: string): boolean {
  try {
    return new RegExp(pattern, 'u').test(text);
  } catch {
    // Python knows patterns that the browser does not. The server checks again.
    return true;
  }
}

export const sameJson = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Those that a result was calculated with. A field that came to the plugin later has no value in it. */
export const usedParams = (fields: Field[], params: Record<string, unknown>): string =>
  paramsText(
    fields.filter(({ name }) => name in params),
    params,
  );

/** Parameters in words: "Measure: time · Cell width: 5 km · Log scale: yes". Empty ones are left out. */
export function paramsText(fields: Field[], params: Record<string, unknown>): string {
  return fields
    .filter((field) => field.kind !== 'unsupported')
    .map((field) => [field.label, valueText(field, params)])
    .filter(([, value]) => value !== '')
    .map((pair) => pair.join(': '))
    .join(' · ');
}

function valueText({ kind, name, unit, initial }: Field, params: Record<string, unknown>): string {
  const value = name in params ? params[name] : initial;
  if (kind === 'switch') return value ? 'yes' : 'no';
  if (value === null || value === undefined || value === '') return '';
  return kind === 'choice' ? choiceLabel(value, unit) : `${String(value)}${unit && ` ${unit}`}`;
}
