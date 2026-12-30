import { IconButton } from '../ui/controls';

/** The head of a form in this panel. */
export function FormHead({ title, onBack }: { title: string; onBack: (() => void) | null }) {
  return (
    <header className="form-head">
      {onBack && <IconButton icon="left" label="Back" onClick={onBack} />}
      <h3>{title}</h3>
    </header>
  );
}
