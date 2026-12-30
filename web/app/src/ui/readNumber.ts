const PLAIN = /^[+-]?(\d+([.,]\d*)?|[.,]\d+)$/;
/** "1,234,567.8", as the page writes it. */
const GROUPED = /^[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d+)?$/;
/** 1234 for some people and 1.234 for others. */
const TWO_READINGS = /^[+-]?[1-9]\d{0,2},\d{3}$/;

/** A number with a point or a comma before its decimals. Null for everything else, and for what can be read in two ways. */
export const readNumber = (text: string): number | null =>
  TWO_READINGS.test(text) ? null : readGrouped(text);

/** The same for the limits of filters, such as "10,000" ft: there, such a comma stands between the thousands. */
export function readGrouped(text: string): number | null {
  if (!GROUPED.test(text) && !PLAIN.test(text)) return null;
  const number = Number(GROUPED.test(text) ? text.replaceAll(',', '') : text.replace(',', '.'));
  return Number.isFinite(number) ? number : null;
}
