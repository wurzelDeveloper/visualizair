import { describe, expect, it } from 'vitest';
import { draftOf, fieldsOf, limitsText, paramsText, readDraft, type Field } from '../src/analyses/schema';

/** As Pydantic 2.14 writes it, with the awkward cases that plugins really have. */
const SCHEMA = {
  type: 'object',
  title: 'Params',
  $defs: {
    Measure: { enum: ['time', 'distance_flown'], title: 'Measure', type: 'string' },
    Box: { type: 'object', title: 'Box', properties: { west: { type: 'number' } } },
  },
  properties: {
    below_kt: { type: 'number', title: 'Ground speed below [kt]', default: 180, minimum: 0, maximum: 600 },
    count: { type: 'integer', title: 'Count', default: 3, exclusiveMinimum: 0 },
    measure: { $ref: '#/$defs/Measure', default: 'time' },
    size: { enum: [1, 2, 5], title: 'Size', type: 'integer', default: 2 },
    one: { const: 'only', title: 'One', type: 'string', default: 'only' },
    log: { type: 'boolean', title: 'Log', default: true },
    text: { type: 'string', title: 'Text', default: 'DLH', maxLength: 5, pattern: '^[A-Z]*$' },
    limit: { anyOf: [{ type: 'number', minimum: 1 }, { type: 'null' }], title: 'Limit', default: null },
    either: { anyOf: [{ type: 'integer' }, { type: 'number' }], default: 1.5 },
    maybe: { anyOf: [{ $ref: '#/$defs/Measure' }, { type: 'null' }], default: null },
    mixed: { anyOf: [{ type: 'integer' }, { type: 'string' }], title: 'Mixed', default: 1 },
    list: { type: 'array', items: { type: 'number' }, title: 'List', default: [1, 2] },
    box: { $ref: '#/$defs/Box', default: { west: 1 } },
    loop: { $ref: '#/properties/loop', default: 4 },
    nothing: {},
  },
};
const fields = fieldsOf(SCHEMA);
const field = (name: string) => fields.find((entry) => entry.name === name)!;
const read = (name: string, draft: string | number | boolean) => readDraft(field(name), draft);

describe('fieldsOf', () => {
  it('finds a field for every type of the interface', () => {
    const kinds = Object.fromEntries(fields.map(({ name, kind }) => [name, kind]));
    expect(kinds).toEqual({
      ...{ below_kt: 'number', count: 'number', measure: 'choice', size: 'choice', one: 'choice' },
      ...{ log: 'switch', text: 'text', limit: 'number', either: 'number', maybe: 'choice' },
      ...{ mixed: 'unsupported', list: 'unsupported', box: 'unsupported', loop: 'unsupported' },
      nothing: 'unsupported',
    });
    expect((field('list') as Field & { kind: 'unsupported' }).what).toBe('a list');
  });

  it('takes the unit out of the title, and the name where there is none', () => {
    expect(field('below_kt')).toMatchObject({ label: 'Ground speed below', unit: 'kt' });
    expect(field('either')).toMatchObject({ label: 'either', unit: '' });
  });

  it('knows which ones few people need', () => {
    const [rare, usual] = fieldsOf({
      properties: { rare: { type: 'number', advanced: true }, usual: { type: 'number', advanced: 'no' } },
    });
    expect([rare!.advanced, usual!.advanced]).toEqual([true, false]);
  });

  it('is empty for an analysis without parameters or a broken schema', () => {
    expect(fieldsOf({})).toEqual([]);
    expect(fieldsOf({ properties: null })).toEqual([]);
    expect(fieldsOf({ properties: { a: 'text' } })[0]!.kind).toBe('unsupported');
  });
});

describe('readDraft', () => {
  it('reads what every default is written as', () => {
    for (const entry of fields) {
      const draft = draftOf(entry, entry.initial);
      expect(readDraft(entry, draft), entry.name).toEqual({ value: entry.initial });
    }
  });

  it('refuses numbers outside of the limits and says which', () => {
    expect(read('below_kt', '600')).toEqual({ value: 600 });
    expect(read('below_kt', '601')).toEqual({ mistake: 'Has to be 0 to 600.' });
    expect(read('count', '0')).toEqual({ mistake: 'Has to be more than 0.' });
    expect(read('count', '1.5')).toEqual({ mistake: 'Enter a whole number.' });
    expect(limitsText(field('limit') as Field & { kind: 'number' })).toBe('1 or more');
  });

  it('never takes a decimal comma for thousands', () => {
    expect(read('either', '1,500')).toEqual({ value: 1500 });
    expect(read('either', '0,5')).toEqual({ mistake: 'Write decimals with a point, as in 0.5.' });
    expect(read('either', 'ten')).toEqual({ mistake: 'This is not a number.' });
  });

  it('knows an empty field', () => {
    expect(read('limit', '')).toEqual({ value: null });
    expect(read('below_kt', ' ')).toEqual({ mistake: 'Enter a number.' });
    expect(read('maybe', -1)).toEqual({ value: null });
  });

  it('checks texts', () => {
    expect(read('text', 'TOOLONG')).toHaveProperty('mistake');
    expect(read('text', 'dlh')).toHaveProperty('mistake');
    expect(read('text', 'KLM')).toEqual({ value: 'KLM' });
  });

  it('keeps the type of a choice', () => {
    expect(read('size', 2)).toEqual({ value: 5 });
  });
});

it('says the parameters in words', () => {
  const some = fields.filter(({ name }) => ['below_kt', 'measure', 'log', 'list'].includes(name));
  expect(paramsText(some, { below_kt: 90, measure: 'distance_flown', log: false })).toBe(
    'Ground speed below: 90 kt · Measure: distance flown · Log: no',
  );
});

it('writes a unit behind the numbers of a choice, but not behind words', () => {
  const [width] = fieldsOf({
    properties: { w: { enum: [5, 10, 'auto'], title: 'Cell width [km]', default: 5 } },
  });
  expect(width).toMatchObject({
    label: 'Cell width',
    choices: [{ label: '5 km' }, { label: '10 km' }, { label: 'auto' }],
  });
  expect(paramsText([width!], { w: 10 })).toBe('Cell width: 10 km');
});
