import { useId, type ReactNode } from 'react';
import { useSetting } from '../hooks';
import { Icon } from './Icon';

interface FoldProps {
  title: string;
  open: boolean;
  onOpen: (open: boolean) => void;
  /** Beside the title. */
  action?: ReactNode;
  /** One line below the title while it is closed. */
  summary?: ReactNode;
  children: ReactNode;
}

/** A section of the side panel that can be closed. */
export function Fold({ title, open, onOpen, action, summary, children }: FoldProps) {
  const id = useId();
  return (
    <section className="section fold" aria-labelledby={id}>
      <header>
        <h3 id={id}>
          <button type="button" className="fold-button" aria-expanded={open} onClick={() => onOpen(!open)}>
            <Icon name={open ? 'down' : 'right'} />
            <span>{title}</span>
          </button>
        </h3>
        {action}
      </header>
      {open ? children : summary && <p className="hint fold-summary">{summary}</p>}
    </section>
  );
}

/** The same, and the browser remembers whether it was open. */
export function KeptFold({ name, initially = true, ...rest }: KeptFoldProps) {
  const [open, setOpen] = useSetting(`open.${name}`, initially);
  return <Fold {...rest} open={open} onOpen={setOpen} />;
}

interface KeptFoldProps extends Omit<FoldProps, 'open' | 'onOpen'> {
  name: string;
  initially?: boolean;
}
