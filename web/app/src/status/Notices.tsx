import { useState, type ReactNode } from 'react';
import { relevantProblems, type FlightTable, type StyleAnswer } from '@visualizair/sdk';
import { plural } from '../format';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import './status.css';

export interface Notice {
  id: number;
  kind: 'error' | 'info';
  text: string;
  detail?: string;
  action?: { label: string; run: () => void };
}

interface NoticeBoxProps {
  kind: 'error' | 'note' | 'info';
  children: ReactNode;
  onClose?: () => void;
}

export function NoticeBox({ kind, children, onClose }: NoticeBoxProps) {
  return (
    <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      {kind !== 'info' && <Icon name="warning" />}
      <div>{children}</div>
      {onClose && <IconButton icon="close" label="Close this message" onClick={onClose} />}
    </div>
  );
}

/** Mistakes in the style file. The message is back when the file changed and still has some. */
export function StyleProblems({ answer, flights }: { answer: StyleAnswer; flights: FlightTable | null }) {
  const [closed, setClosed] = useState<string | null>(null);
  const problems = relevantProblems(answer.problems, flights);
  if (problems.length === 0 || closed === answer.version) return null;
  const errors = problems.filter((problem) => problem.severity === 'error').length;
  return (
    <NoticeBox kind={errors > 0 ? 'error' : 'note'} onClose={() => setClosed(answer.version)}>
      <strong>
        {errors > 0
          ? `${plural(errors, 'mistake')} in the style file. The last working style stays.`
          : `${plural(problems.length, 'note')} on the style file`}
      </strong>
      {answer.file && <span className="path">{answer.file}</span>}
      <ul className="problems">
        {problems.map((problem, i) => (
          <li key={i}>
            <span className="line">{problem.line === null ? '' : `Line ${problem.line}`}</span>
            <span>
              {errors > 0 && problem.severity === 'note' && 'Only a note: '}
              {problem.path && <code>{problem.path}</code>} {problem.message}
            </span>
          </li>
        ))}
      </ul>
    </NoticeBox>
  );
}
