import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react';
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
  /** For what it can be taken back with `dismiss`. One notice of a topic replaces another. */
  topic?: string;
  /** Until somebody closes it. Without this, news without an action goes after a few seconds. */
  stays?: boolean;
}

export interface Notices {
  list: readonly Notice[];
  notify(notice: Omit<Notice, 'id'>): void;
  /** Only a text, which goes by itself. */
  inform(text: string): void;
  close(id: number): void;
  dismiss(topic: string): void;
}

const MOST = 3;
const SHORT_MS = 4000;

export function useNotices(): Notices {
  const [list, setList] = useState<Notice[]>([]);
  const nextId = useRef(0);
  const close = useCallback((id: number) => setList((old) => old.filter((entry) => entry.id !== id)), []);
  const notify = useCallback(
    (notice: Omit<Notice, 'id'>) => {
      const id = nextId.current++;
      // The same message again replaces the old one, and three are enough to read.
      const isSame = ({ text, topic }: Notice) =>
        text === notice.text || (topic !== undefined && topic === notice.topic);
      setList((old) => [...old.filter((entry) => !isSame(entry)), { ...notice, id }].slice(-MOST));
      if (notice.kind === 'info' && !notice.action && !notice.stays) setTimeout(() => close(id), SHORT_MS);
    },
    [close],
  );
  const inform = useCallback((text: string) => notify({ kind: 'info', text }), [notify]);
  const dismiss = useCallback(
    // Mostly there is nothing to take back, and then nothing has to be drawn again.
    (topic: string) =>
      setList((old) =>
        old.some((entry) => entry.topic === topic) ? old.filter((entry) => entry.topic !== topic) : old,
      ),
    [],
  );
  return useMemo(() => ({ list, notify, inform, close, dismiss }), [list, notify, inform, close, dismiss]);
}

export function NoticeList({ notices: { list, close } }: { notices: Notices }) {
  return list.map(({ id, kind, text, detail, action }) => (
    <NoticeBox key={id} kind={kind} onClose={() => close(id)}>
      {text}
      {detail && <span className="hint"> {detail}</span>}
      {action && (
        <button
          type="button"
          className="quiet"
          onClick={() => {
            action.run();
            close(id);
          }}
        >
          {action.label}
        </button>
      )}
    </NoticeBox>
  ));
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
