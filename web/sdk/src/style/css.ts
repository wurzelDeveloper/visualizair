import type { ResolvedStyle } from '../types.ts';

/**
 * The CSS variables of the page. Set them with `element.style.setProperty(name, value)`.
 *
 *  - From [page]: --vz-background (behind everything), --vz-panel (panels), --vz-text, --vz-text-muted, --vz-border
 *    (thin lines), --vz-control (edges of buttons and inputs), --vz-hover and --vz-selected (rows), --vz-accent,
 *    --vz-accent-text (text on the accent colour), --vz-warning, --vz-error, --vz-font, --vz-font-size.
 *  - From [palette]: --vz-color-<name>, for example --vz-color-orange. The prefix keeps the two apart.
 */
export function cssVariables(style: ResolvedStyle): Record<string, string> {
  const variables: Record<string, string> = {};
  for (const [name, color] of Object.entries(style.palette)) variables[`--vz-color-${dashed(name)}`] = color;
  for (const [name, value] of Object.entries(style.page)) {
    variables[`--vz-${dashed(name)}`] = typeof value === 'number' ? `${value}px` : value;
  }
  return variables;
}

function dashed(name: string): string {
  return name.replaceAll('_', '-');
}
