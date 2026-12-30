import { useRef, useState, type KeyboardEvent } from 'react';
import type { LabelColumnInfo, LabelContent, LabelValueInfo } from '@visualizair/sdk';
import { Segments } from '../ui/controls';
import { readNumber } from '../ui/readNumber';
import { focusFirst } from './focus';
import { useLabelColors } from './useColors';
import { type Draft, useDraft } from './useDraft';
import { saysSame } from './words';

/** With more values than this, a list to choose from is easier to survey than buttons. */
const MOST_BUTTONS = 16;
/** As the server allows it. */
const LONGEST = 2000;

export interface ValueControlProps {
  column: LabelColumnInfo;
  value: LabelContent;
  onGive: (value: LabelContent) => void;
  disabled: boolean;
  /**
   * For several flights nothing is given before somebody has finished: then this is the text of the button that does it.
   */
  button?: string;
  /** What was typed cannot be read, and the field goes away with it, because the flight changes. */
  onLost?: (text: string) => void;
}

/** What somebody says about flights in one column, by the kind of the column. */
export function ValueControl(props: ValueControlProps) {
  const { column, value, onGive, disabled } = props;
  switch (column.kind) {
    case 'choice':
      return <Choice {...props} />;
    case 'choices':
      return <Choices {...props} />;
    case 'yesno':
      return (
        <fieldset disabled={disabled} className="values">
          <Segments
            label={column.title}
            value={typeof value === 'boolean' ? (value ? 'yes' : 'no') : null}
            options={[
              { value: 'yes', label: 'Yes' },
              { value: 'no', label: 'No' },
            ]}
            onChange={(next) => onGive(next === 'yes')}
          />
        </fieldset>
      );
    default:
      return <Typed {...props} />;
  }
}

/** Those that can be chosen, and what is chosen although it is retired. */
const offered = (values: readonly LabelValueInfo[], chosen: readonly string[]) =>
  values.filter(({ id, retired }) => !retired || chosen.includes(id));

function Choice(props: ValueControlProps) {
  const { column, value, onGive, disabled } = props;
  const colors = useLabelColors(column);
  const chosen = typeof value === 'string' ? value : null;
  const values = offered(column.values, chosen === null ? [] : [chosen]);
  if (values.length === 0) return <p className="hint">This column has no values yet.</p>;
  if (values.length > MOST_BUTTONS) return <LongChoice {...props} {...{ values, chosen }} />;
  return (
    <div className="values" role="group" aria-label={column.title} onKeyDown={moveAlong}>
      {values.map(({ id, title, retired }) => (
        <button
          key={id}
          type="button"
          disabled={disabled}
          aria-pressed={id === chosen}
          title={retired ? `${title}, not offered any more` : title}
          onClick={() => onGive(id)}
        >
          <span className="swatch" style={{ background: colors.get(id) }} />
          <span>{title}</span>
        </button>
      ))}
    </div>
  );
}

interface LongChoiceProps extends ValueControlProps {
  values: readonly LabelValueInfo[];
  chosen: string | null;
}

function LongChoice({ column, values, chosen, onGive, disabled, button }: LongChoiceProps) {
  const give = (id: string): boolean => {
    if (id !== chosen || button) onGive(id);
    return true;
  };
  const state = useDraft({ give, isByButton: button !== undefined });
  const { draft, setDraft, finish, onBlur } = state;
  /** With the arrows, every value on the way to the right one is a change. With the mouse there is only one. */
  const isByMouse = useRef(false);
  return (
    <div
      className="values"
      onBlur={onBlur}
      onPointerDown={() => (isByMouse.current = true)}
      onKeyDown={(event) => {
        isByMouse.current = false;
        endWithKey(event, state);
      }}
    >
      <select
        className="values"
        aria-label={column.title}
        value={draft ?? chosen ?? ''}
        disabled={disabled}
        onChange={({ target }) => (isByMouse.current ? give(target.value) : setDraft(target.value))}
      >
        <option value="" disabled>
          Choose a value
        </option>
        {values.map(({ id, title }) => (
          <option key={id} value={id}>
            {title}
          </option>
        ))}
      </select>
      <SaveButton {...{ button, disabled, finish }} hasDraft={draft !== null} />
    </div>
  );
}

/** Enter saves what was chosen, Escape takes it back. */
function endWithKey<T>(event: KeyboardEvent, { draft, setDraft, finish }: Draft<T>): void {
  if (draft === null) return;
  if (event.key === 'Escape') setDraft(null);
  else if (event.key === 'Enter' && !(event.target instanceof HTMLButtonElement)) finish();
  else return;
  event.preventDefault();
}

interface SaveButtonProps extends Pick<ValueControlProps, 'button' | 'disabled'> {
  hasDraft: boolean;
  finish: () => void;
}

/** For several flights it is always there. For one it says that something is not saved yet. */
function SaveButton({ button, disabled, hasDraft, finish }: SaveButtonProps) {
  if (!button && !hasDraft) return null;
  return (
    <button
      type="button"
      disabled={disabled || !hasDraft}
      onClick={({ currentTarget }) => {
        finish();
        // It goes away now.
        if (!button) focusFirst(currentTarget.parentElement);
      }}
    >
      {button ?? 'Save'}
    </button>
  );
}

/** The arrows go from one value to the next, as Tab does. */
function moveAlong(event: KeyboardEvent<HTMLElement>): void {
  const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!by) return;
  const buttons = [...event.currentTarget.querySelectorAll<HTMLElement>('button, input')];
  const next = buttons[buttons.indexOf(document.activeElement as HTMLElement) + by];
  event.preventDefault();
  next?.focus();
}

function Choices({ column, value, onGive, disabled, button }: ValueControlProps) {
  const colors = useLabelColors(column);
  const given = !button && Array.isArray(value) ? value : [];
  const state = useDraft<string[]>({
    give: (next) => {
      if (button || !saysSame(column.ordered, next, given)) onGive(next.length > 0 ? next : null);
      return true;
    },
    isByButton: button !== undefined,
  });
  const { draft, setDraft, finish, onBlur } = state;
  const chosen = draft ?? given;
  // With an order the newest one comes last. Without, they stand as in the column.
  const add = (id: string) =>
    column.ordered
      ? [...chosen, id]
      : column.values.map((entry) => entry.id).filter((entry) => entry === id || chosen.includes(entry));
  const values = offered(column.values, chosen);
  if (values.length === 0) return <p className="hint">This column has no values yet.</p>;
  return (
    <fieldset
      className="values"
      disabled={disabled}
      aria-label={column.title}
      onBlur={onBlur}
      // Otherwise a click on the name of the next value would take the focus away from the field for a moment.
      onMouseDown={(event) => event.preventDefault()}
      onKeyDown={(event) => endWithKey(event, state)}
    >
      {values.map(({ id, title }) => {
        const place = chosen.indexOf(id);
        return (
          <label key={id} className="check">
            <input
              type="checkbox"
              checked={place >= 0}
              onChange={({ target }) => {
                target.focus();
                const next = place >= 0 ? chosen.filter((entry) => entry !== id) : add(id);
                setDraft(button && next.length === 0 ? null : next);
              }}
            />
            <span className="swatch" style={{ background: colors.get(id) }} />
            <span>{title}</span>
            {column.ordered && place >= 0 && chosen.length > 1 && (
              <span className="hint">
                {place + 1}
                <span className="visually-hidden">. in the order</span>
              </span>
            )}
          </label>
        );
      })}
      <SaveButton {...{ button, disabled, finish }} hasDraft={draft !== null} />
    </fieldset>
  );
}

/** A number or a text. It is given with Enter, or when the field is left, also by choosing another flight. */
function Typed({ column, value, onGive, disabled, button, onLost }: ValueControlProps) {
  const isNumber = column.kind === 'number';
  const [isWrong, setWrong] = useState(false);
  const give = (text: string): boolean => {
    const trimmed = text.trim();
    const next = trimmed === '' ? null : isNumber ? readNumber(trimmed) : trimmed;
    if (next === null && trimmed !== '') {
      setWrong(true);
      return false;
    }
    if (next !== value && !(button && next === null)) onGive(next);
    return true;
  };
  const { draft, setDraft, finish, onBlur } = useDraft({ give, isByButton: button !== undefined, onLost });
  const common = {
    'aria-label': column.title,
    'aria-invalid': isWrong,
    disabled,
    value: draft ?? (value === null ? '' : String(value)),
    onBlur,
    onChange: (event: { target: { value: string } }) => {
      setDraft(event.target.value);
      setWrong(false);
    },
    onKeyDown: (event: KeyboardEvent) => {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        finish();
      }
      if (event.key === 'Escape' && draft !== null) {
        event.preventDefault();
        setDraft(null);
        setWrong(false);
      }
    },
  };
  return (
    <div className="values typed">
      {isNumber ? (
        <input type="text" inputMode="decimal" className="number-field" {...common} />
      ) : (
        <textarea
          rows={2}
          maxLength={LONGEST}
          title="Enter saves, Shift and Enter begins a new line"
          {...common}
        />
      )}
      {column.unit && <span className="unit">{column.unit}</span>}
      {button && (
        <button type="button" disabled={draft === null || draft.trim() === ''} onClick={finish}>
          {button}
        </button>
      )}
      {isWrong && (
        // On a low window it could be below what is in sight.
        <p className="mistake" role="alert" ref={(text) => text?.scrollIntoView?.({ block: 'nearest' })}>
          This is not a number. Write it like 1234.5, with nothing between the thousands.
        </p>
      )}
    </div>
  );
}
