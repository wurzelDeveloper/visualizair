import type { AeroIssue } from '@visualizair/sdk';

/** Of one reason, more than these help nobody. */
const LONGEST = 100;
const ORDER: AeroIssue['severity'][] = ['rejected', 'warning', 'info'];

export interface IssueGroup {
  key: string;
  severity: AeroIssue['severity'];
  title: string;
  entries: AeroIssue[];
  /** Beyond the entries. */
  more: number;
}

/** By reason, what is missing on the map first and then the most frequent. */
export function issueGroups(issues: AeroIssue[]): IssueGroup[] {
  const groups = new Map<string, AeroIssue[]>();
  for (const issue of issues) {
    const key = `${issue.severity} ${issue.code}`;
    const group = groups.get(key);
    if (group) group.push(issue);
    else groups.set(key, [issue]);
  }
  return [...groups]
    .map(([key, entries]) => ({
      key,
      severity: entries[0]!.severity,
      title: titleOf(entries[0]!.code),
      entries: entries.slice(0, LONGEST),
      more: Math.max(0, entries.length - LONGEST),
    }))
    .sort(
      (a, b) =>
        ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity) ||
        b.entries.length + b.more - (a.entries.length + a.more),
    );
}

/** Where the short name alone would not be understood. */
const TITLES: Record<string, string> = {
  no_shape: 'Without a shape',
  no_area: 'Not an area',
  no_path: 'Without coordinates of the way',
  no_position: 'Without a position',
  no_state: 'Without a state that can be used',
  double: 'In the files more than once',
  element_not_read: 'Details that are not read',
  upper_not_above_lower: 'Upper limit is not above the lower one',
};

/** "unknown_unit" → "Unknown unit" */
function titleOf(code: string): string {
  if (TITLES[code]) return TITLES[code];
  const text = code.replaceAll(/[_-]/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}
