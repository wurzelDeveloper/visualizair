import { useId, useMemo, useState } from 'react';
import type { AeroInspection, AeroSetFields, AeroSetInfo } from '@visualizair/sdk';
import { FieldRow } from '../analyses/ParamForm';
import { draftOf, fieldsOf, readDraft, type Draft, type Field } from '../analyses/schema';
import { count } from '../format';
import { NumberField } from '../ui/NumberField';
import { isoDate, parseTime } from '../time';
import { olderVersion, withFieldsOf } from './replace';
import { dateOf, dateText } from './sets';
import { useAero } from './useAero';
import { withWords } from './words';

interface AddFormProps {
  found: AeroInspection;
  busy: boolean;
  /** The set in whose place the files come, if that was chosen before them. */
  old: AeroSetInfo | null;
  /** What the server said to the last attempt. */
  mistake: string | null;
  onBack: () => void;
  /** Whether the files shall replace a stored set. What was chosen for that one is proposed again. */
  onReplace: (id: string | null) => void;
  onAdd: (options: Record<string, unknown>, set: AeroSetFields, replace: string | null) => void;
}

/** What is in the files, what the user has to check, and from whom the data is. */
export function AddForm({ found, busy, old, mistake, onBack, onReplace, onAdd }: AddFormProps) {
  const id = useId();
  const fields = useMemo(() => withWords(fieldsOf(found.options)), [found.options]);
  /** What somebody has changed. The proposals for the rest can become others. */
  const [values, setValues] = useState<Record<string, Draft>>({});
  const [set, setSet] = useState<AeroSetFields>(() =>
    old ? { ...withFieldsOf(found.proposed, old), title: old.title } : found.proposed,
  );
  /** The set for which the box was ticked. Another title can bring up another set, and nobody has agreed to that one. */
  const [replaced, setReplaced] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const { answer } = useAero();
  const countries = answer?.countries ?? [];
  const older = old ?? olderVersion(answer?.sets ?? [], [set.title, found.proposed.title]);
  const replaces = older !== null && (old !== null || replaced === older.id);
  const draft = (field: Field) => values[field.name] ?? draftOf(field, field.initial);
  const mistakeOf = (field: Field) => {
    const reading = readDraft(field, draft(field));
    if ('mistake' in reading) return reading.mistake;
    const isOpen = found.confirm.includes(field.name) && !field.optional && reading.value === null;
    return isOpen ? 'Choose one.' : null;
  };
  const toCheck = fields.filter(({ name }) => found.confirm.includes(name));
  const others = fields.filter(({ name }) => !found.confirm.includes(name));
  const row = (field: Field) => (
    <FieldRow
      key={field.name}
      field={field}
      draft={draft(field)}
      mistake={tried ? mistakeOf(field) : null}
      onChange={(next) => setValues({ ...values, [field.name]: next })}
      onLeave={() => undefined}
    />
  );
  const text = (key: 'publisher' | 'licence' | 'attribution', label: string, placeholder: string) => (
    <div className="line">
      <label htmlFor={`${id}${key}`}>{label}</label>
      <input
        id={`${id}${key}`}
        type="text"
        placeholder={placeholder}
        value={set[key] ?? ''}
        onChange={(event) => setSet({ ...set, [key]: event.target.value || null })}
      />
    </div>
  );
  const known = countries.some(({ code }) => code === set.country);
  return (
    <form
      className="import-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (set.title.trim() === '' || fields.some((field) => mistakeOf(field) !== null)) return;
        const options = Object.fromEntries(
          fields.flatMap((field) => {
            const reading = readDraft(field, draft(field));
            return field.kind === 'unsupported' || 'mistake' in reading ? [] : [[field.name, reading.value]];
          }),
        );
        onAdd(options, { ...set, title: set.title.trim() }, replaces ? older.id : null);
      }}
    >
      <div className="scroll">
        <section aria-label="What was found">
          <p className="found">{found.title}</p>
          <table className="contents">
            <tbody>
              {found.contents.map(({ label, count: amount }) => (
                <tr key={label}>
                  <td>{label}</td>
                  <td className="amount">{count(amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {found.notes.map((note) => (
            <p key={note} className="hint">
              {note}
            </p>
          ))}
        </section>
        {toCheck.length > 0 && (
          <section aria-label="To check">
            <h3>Please check: the file does not say this clearly</h3>
            <div className="question param-form">{toCheck.map(row)}</div>
          </section>
        )}
        <section aria-label="About the data">
          <h3>About the data</h3>
          <div className="line">
            <label htmlFor={`${id}title`}>Title</label>
            <input
              id={`${id}title`}
              type="text"
              aria-invalid={tried && set.title.trim() === ''}
              value={set.title}
              onChange={(event) => setSet({ ...set, title: event.target.value })}
            />
          </div>
          {tried && set.title.trim() === '' && <p className="mistake">Give the data a title.</p>}
          {older && !old && (
            <label className="check">
              <input
                type="checkbox"
                checked={replaces}
                onChange={({ target }) => {
                  setReplaced(target.checked ? older.id : null);
                  if (target.checked) setSet(withFieldsOf(set, older));
                  onReplace(target.checked ? older.id : null);
                }}
              />
              Replace the stored “{older.title}”{dateOf(older) && ` of ${dateText(dateOf(older)!)}`}
            </label>
          )}
          <div className="line">
            <label htmlFor={`${id}country`}>Country</label>
            <select
              id={`${id}country`}
              value={set.country ?? ''}
              onChange={(event) => setSet({ ...set, country: event.target.value || null })}
            >
              <option value="">none, or several</option>
              {set.country && !known && <option value={set.country}>{set.country}</option>}
              {countries.map(({ code, name }) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          <div className="line">
            <span>Valid from</span>
            {/* Enter ends the typing here. It must not import before the date is taken over. */}
            <span className="date" onKeyDown={(event) => event.key === 'Enter' && event.preventDefault()}>
              <NumberField
                label="Valid from, date"
                placeholder="2026-12-24"
                value={set.effectiveFrom ? Date.parse(set.effectiveFrom) / 1000 : null}
                show={isoDate}
                read={(typed) => parseTime(typed, Date.now() / 1000)}
                onChange={(time) => setSet({ ...set, effectiveFrom: time === null ? null : isoDate(time) })}
              />
            </span>
          </div>
          {text('publisher', 'Publisher', 'Who made it')}
          {text('licence', 'Licence', 'Leave empty if you do not know it')}
          {text('attribution', 'Attribution', 'What has to be named with it')}
        </section>
        {others.length > 0 && (
          <details>
            <summary>More options for this file</summary>
            <div className="param-form">{others.map(row)}</div>
          </details>
        )}
      </div>
      {mistake && (
        <p className="mistake" role="alert">
          {mistake}
        </p>
      )}
      <footer>
        <button type="button" onClick={onBack} disabled={busy}>
          Other files
        </button>
        <span className="spacer" />
        <button type="submit" className="primary" disabled={busy}>
          {busy ? 'One moment…' : replaces ? 'Replace' : 'Add'}
        </button>
      </footer>
    </form>
  );
}
