import { useState } from 'react';
import type { AeroIssue, AeroSetInfo } from '@visualizair/sdk';
import { count, plural } from '../format';
import { useViewer } from '../hooks';
import { issueGroups } from './issues';

/** What the import could not use or had to repair. It is asked for only when somebody wants to read it. */
export function Report({ set }: { set: AeroSetInfo }) {
  const { aero } = useViewer();
  const [issues, setIssues] = useState<AeroIssue[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { rejected, warnings } = set.counts;
  const summary = [
    rejected > 0 && `${count(rejected)} could not be used`,
    warnings > 0 && `${plural(warnings, 'note')}`,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <details
      className="aero-report"
      onToggle={(event) => {
        if (!event.currentTarget.open || issues) return;
        aero
          .issues(set.id)
          .then(setIssues, (error: unknown) =>
            setProblem(error instanceof Error ? error.message : String(error)),
          );
      }}
    >
      <summary>Report of the import: {summary}</summary>
      {problem && <p className="mistake">{problem}</p>}
      {issues &&
        issueGroups(issues).map(({ key, severity, title, entries, more }) => (
          <details key={key}>
            <summary>
              {severity === 'rejected' ? 'Not used: ' : ''}
              {title} ({count(entries.length + more)})
            </summary>
            <ul>
              {entries.map(({ name, detail }, i) => (
                <li key={i}>
                  {name && <strong>{name}</strong>} {detail}
                </li>
              ))}
              {more > 0 && <li className="hint">and {count(more)} more</li>}
            </ul>
          </details>
        ))}
    </details>
  );
}
