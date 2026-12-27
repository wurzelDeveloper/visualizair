import type { FlightTable, RuleCondition, RuleScalar, TrackRule } from '../types.ts';

type Test = (value: unknown) => boolean;

const known = new WeakMap<TrackRule, WeakMap<FlightTable, Uint8Array | null>>();

/** `match`, computed once: map and legend ask again after every change of a filter. */
export function matchRule(rule: TrackRule, flights: FlightTable): Uint8Array | null {
  let answers = known.get(rule);
  if (!answers) known.set(rule, (answers = new WeakMap()));
  let matches = answers.get(flights);
  if (matches === undefined) answers.set(flights, (matches = match(rule, flights)));
  return matches;
}

/**
 * For each flight 1 if every condition of the rule holds, else 0; null if the dataset lacks a column of the rule.
 * A flight without a value in the column never matches.
 */
function match(rule: TrackRule, flights: FlightTable): Uint8Array | null {
  const matches = new Uint8Array(flights.length).fill(1);
  for (const [name, condition] of Object.entries(rule.when)) {
    const column = flights.column(name);
    if (!column) return null;
    const test = compile(condition);
    for (let i = 0; i < matches.length; i++) if (matches[i] && !test(column[i])) matches[i] = 0;
  }
  return matches;
}

/** Same result as `matches` in style/flights.py; the shared cases are in tests/style_cases.json. */
function compile(condition: RuleCondition): Test {
  if (Array.isArray(condition)) {
    // A list may name thousands of callsigns, so only patterns are tried one by one.
    const plain = new Set<unknown>(condition.filter((wanted) => !isPattern(wanted)));
    const patterns = condition.filter(isPattern).map(compileScalar);
    return (value) => plain.has(value) || patterns.some((test) => test(value));
  }
  if (typeof condition === 'object') {
    const { min = -Infinity, max = Infinity } = condition;
    return (value) => typeof value === 'number' && value >= min && value <= max;
  }
  return compileScalar(condition);
}

const isPattern = (wanted: RuleScalar): wanted is string =>
  typeof wanted === 'string' && wanted.includes('*');

function compileScalar(wanted: RuleScalar): Test {
  if (isPattern(wanted)) {
    const parts = wanted.split('*');
    return (value) => typeof value === 'string' && matchesPattern(value, parts);
  }
  return (value) => value === wanted;
}

/** Without a regular expression, because a pattern such as "*a*a*a*b" from a foreign file could take forever. */
function matchesPattern(text: string, parts: string[]): boolean {
  const first = parts[0]!;
  const last = parts[parts.length - 1]!;
  if (text.length < first.length + last.length || !text.startsWith(first) || !text.endsWith(last))
    return false;
  const end = text.length - last.length;
  let at = first.length;
  for (let i = 1; i < parts.length - 1; i++) {
    const found = text.indexOf(parts[i]!, at);
    if (found < 0) return false;
    at = found + parts[i]!.length;
  }
  return at <= end;
}
