import { useId, useState } from 'react';
import type {
  ChangedLabelColumn,
  LabelColumnInfo,
  LabelKind,
  LabelSetInfo,
  NewLabelColumn,
} from '@visualizair/sdk';
import { useViewer } from '../hooks';
import { IconButton } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { FormHead } from './FormHead';
import { useLabelColors } from './useColors';
import { useLabels, useTask } from './useLabels';
import { WhoAreYou } from './WhoAreYou';
import { KINDS } from './words';

/** A value in the form. One that is new has no id yet. */
export interface ValueDraft {
  id: string | null;
  title: string;
  color: string | null;
  retired: boolean;
  /** Only for React, because titles change and may be equal for a moment. */
  key: number;
}

export interface ColumnDraft {
  title: string;
  description: string;
  kind: LabelKind;
  ordered: boolean;
  unit: string;
  hidden: boolean;
  values: ValueDraft[];
}

/** To begin with something, and to see what a column is. */
const EXAMPLES: { title: string; kind: LabelKind; values: string[] }[] = [
  { title: 'Flight rules', kind: 'choice', values: ['VFR', 'IFR', 'Cannot tell'] },
  { title: 'Operation', kind: 'choice', values: ['Arrival', 'Departure', 'Pattern', 'Transit'] },
];
/** Names of the palette in the style file, so that they fit the map in light and dark. */
const COLORS = ['blue', 'orange', 'green', 'yellow', 'purple'];

let lastKey = 0;
const newValue = (title = ''): ValueDraft => ({
  id: null,
  title,
  color: null,
  retired: false,
  key: ++lastKey,
});
const hasValues = (kind: LabelKind) => kind === 'choice' || kind === 'choices';

const draftOf = (column: LabelColumnInfo | null): ColumnDraft =>
  column
    ? { ...column, values: column.values.map((value) => ({ ...value, key: ++lastKey })) }
    : {
        ...{ title: '', description: '', kind: 'choice', ordered: false, unit: '', hidden: false },
        values: [newValue(), newValue()],
      };

/** What the server gets for a new column. Lines that were left empty are no values. */
export function newColumn(draft: ColumnDraft, by: string): NewLabelColumn {
  const { title, description, kind, ordered, unit, values } = draft;
  return {
    ...{ by, title: title.trim(), kind },
    ...(description.trim() && { description: description.trim() }),
    ...(kind === 'choices' && { ordered }),
    ...(kind === 'number' && unit.trim() && { unit: unit.trim() }),
    ...(hasValues(kind) && {
      values: values
        .filter((value) => value.title.trim() !== '')
        .map((value) => ({ title: value.title.trim(), ...(value.color !== null && { color: value.color }) })),
    }),
  };
}

type Changed = NonNullable<ChangedLabelColumn['values']>[number];

/** Only what differs, so that two people who change different things both keep their change. Null: nothing. */
export function changedColumn(
  column: LabelColumnInfo,
  draft: ColumnDraft,
  by: string,
): ChangedLabelColumn | null {
  const change: ChangedLabelColumn = { by };
  if (draft.title.trim() !== column.title) change.title = draft.title.trim();
  if (draft.description.trim() !== column.description) change.description = draft.description.trim();
  if (draft.unit.trim() !== column.unit) change.unit = draft.unit.trim();
  if (draft.hidden !== column.hidden) change.hidden = draft.hidden;
  const values = draft.values.flatMap(({ id, title, color, retired }): Changed[] => {
    const old = column.values.find((value) => value.id === id);
    if (!old) return title.trim() === '' ? [] : [{ title: title.trim(), ...(color !== null && { color }) }];
    const changed = {
      ...(title.trim() !== old.title && title.trim() !== '' && { title: title.trim() }),
      ...(color !== old.color && { color }),
      ...(retired !== old.retired && { retired }),
    };
    return Object.keys(changed).length > 0 ? [{ id: old.id, ...changed }] : [];
  });
  if (values.length > 0) change.values = values;
  return Object.keys(change).length > 1 ? change : null;
}

interface ColumnFormProps {
  set: LabelSetInfo;
  /** Null for a new one. */
  column: LabelColumnInfo | null;
  /** With a text if something has changed. */
  onDone: (text: string | null) => void;
}

export function ColumnForm({ set, column, onDone }: ColumnFormProps) {
  const { flightLabels } = useViewer();
  const { me } = useLabels();
  const { busy, mistake, run } = useTask();
  const [draft, setDraft] = useState(() => draftOf(column));
  const id = useId();
  const patch = (change: Partial<ColumnDraft>) => setDraft((old) => ({ ...old, ...change }));
  const values = draft.values.filter(({ title }) => title.trim() !== '');
  const isEmpty =
    draft.title.trim() === '' || (column === null && hasValues(draft.kind) && values.length === 0);
  const title = column ? `Change “${column.title}”` : 'New column';
  const isUntouched = column === null && draft.title === '' && values.length === 0;
  return (
    <section className="section" aria-label={title}>
      <FormHead title={title} onBack={() => onDone(null)} />
      {me === '' ? (
        <WhoAreYou />
      ) : (
        <form
          className="label-form"
          onSubmit={(event) => {
            event.preventDefault();
            run(async () => {
              if (!column) {
                await flightLabels.addColumn(set.name, newColumn(draft, me));
                return onDone(`“${draft.title.trim()}” can be used now. Select a flight to label it.`);
              }
              const change = changedColumn(column, draft, me);
              if (change) await flightLabels.changeColumn(set.name, column.id, change);
              onDone(change ? `“${draft.title.trim()}” is changed.` : null);
            });
          }}
        >
          <label htmlFor={`${id}-title`}>Name of the column</label>
          <input
            id={`${id}-title`}
            type="text"
            value={draft.title}
            maxLength={100}
            placeholder="Flight rules, for example"
            onChange={(event) => patch({ title: event.target.value })}
          />
          {isUntouched && (
            <p className="examples">
              <span className="hint">Begin with</span>
              {EXAMPLES.map((example) => (
                <button
                  key={example.title}
                  type="button"
                  className="quiet"
                  onClick={() => patch({ ...example, values: example.values.map(newValue) })}
                >
                  {example.title}
                </button>
              ))}
            </p>
          )}
          {column ? (
            <p className="hint">{KINDS[column.kind]}. That stays, because labels were made for it.</p>
          ) : (
            <>
              <label htmlFor={`${id}-kind`}>What can be said</label>
              <select
                id={`${id}-kind`}
                value={draft.kind}
                onChange={(event) => patch({ kind: event.target.value as LabelKind })}
              >
                {Object.entries(KINDS).map(([kind, text]) => (
                  <option key={kind} value={kind}>
                    {text}
                  </option>
                ))}
              </select>
            </>
          )}
          {!column && draft.kind === 'choices' && (
            <label className="check">
              <input
                type="checkbox"
                checked={draft.ordered}
                onChange={(event) => patch({ ordered: event.target.checked })}
              />
              Their order counts, as for runways one after the other
            </label>
          )}
          {draft.kind === 'number' && (
            <>
              <label htmlFor={`${id}-unit`}>Unit, if it has one</label>
              <input
                id={`${id}-unit`}
                type="text"
                value={draft.unit}
                maxLength={30}
                onChange={(event) => patch({ unit: event.target.value })}
              />
            </>
          )}
          {hasValues(draft.kind) && (
            <Values kind={draft.kind} values={draft.values} onChange={(next) => patch({ values: next })} />
          )}
          <label htmlFor={`${id}-description`}>When to choose what, for those who label with you</label>
          <textarea
            id={`${id}-description`}
            rows={2}
            maxLength={500}
            value={draft.description}
            onChange={(event) => patch({ description: event.target.value })}
          />
          {column && (
            <label className="check">
              <input
                type="checkbox"
                checked={draft.hidden}
                onChange={(event) => patch({ hidden: event.target.checked })}
              />
              Hide this column. Its labels stay in the files
            </label>
          )}
          {mistake && (
            <p className="mistake" role="alert">
              {mistake}
            </p>
          )}
          <div className="form-actions">
            <button type="submit" className="primary" disabled={busy || isEmpty}>
              {busy ? 'One moment…' : column ? 'Save the changes' : 'Add the column'}
            </button>
            <button type="button" className="quiet" onClick={() => onDone(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

interface ValuesProps {
  kind: LabelKind;
  values: ValueDraft[];
  onChange: (values: ValueDraft[]) => void;
}

function Values({ kind, values, onChange }: ValuesProps) {
  // The colours as they will be, also those that nobody has chosen.
  const colors = useLabelColors({
    kind,
    values: values.map((value) => ({ ...value, id: String(value.key), key: null })),
  });
  const patch = (key: number, change: Partial<ValueDraft>) =>
    onChange(values.map((value) => (value.key === key ? { ...value, ...change } : value)));
  const add = (list: HTMLElement | null) => {
    onChange([...values, newValue()]);
    // The field is there after the next picture.
    requestAnimationFrame(() => list?.querySelector<HTMLElement>('li:last-child input')?.focus());
  };
  return (
    <fieldset className="value-editor">
      <legend>Values</legend>
      <ul>
        {values.map((value, i) => (
          <li key={value.key} className={value.retired ? 'retired' : undefined}>
            <ColorChoice
              title={value.title || `value ${i + 1}`}
              color={value.color}
              shown={colors.get(String(value.key))}
              onChange={(color) => patch(value.key, { color })}
            />
            <input
              type="text"
              aria-label={`Value ${i + 1}`}
              value={value.title}
              maxLength={100}
              onChange={(event) => patch(value.key, { title: event.target.value })}
              onKeyDown={(event) => {
                if (event.key !== 'Enter' || i < values.length - 1 || value.title.trim() === '') return;
                // At the end of the list, Enter means one more value and not the end of the form.
                event.preventDefault();
                add(event.currentTarget.closest('ul'));
              }}
            />
            {value.id === null ? (
              <IconButton
                icon="close"
                label={`Remove ${value.title || `value ${i + 1}`}`}
                onClick={() => onChange(values.filter((other) => other !== value))}
              />
            ) : (
              <IconButton
                icon={value.retired ? 'eyeOff' : 'eye'}
                label={value.retired ? `Offer ${value.title} again` : `Do not offer ${value.title} any more`}
                aria-pressed={value.retired}
                onClick={() => patch(value.key, { retired: !value.retired })}
              />
            )}
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="quiet"
        onClick={(event) => add(event.currentTarget.parentElement!.querySelector('ul'))}
      >
        <Icon name="plus" />
        Another value
      </button>
    </fieldset>
  );
}

interface ColorChoiceProps {
  title: string;
  /** Null: chosen by the page. */
  color: string | null;
  /** What the map shows now. */
  shown: string | undefined;
  onChange: (color: string | null) => void;
}

function ColorChoice({ title, color, shown, onChange }: ColorChoiceProps) {
  const viewer = useViewer();
  const palette = viewer.style?.[viewer.mode].palette ?? {};
  return (
    <Popover
      label={`Colour of ${title}`}
      button={<span className="swatch" style={{ background: shown }} />}
      buttonClass="icon-button"
      className="color-choice"
      side="roomier"
    >
      {(close) => (
        <>
          <ul>
            {[null, ...COLORS.filter((name) => Object.hasOwn(palette, name))].map((name) => (
              <li key={name}>
                <button
                  type="button"
                  aria-pressed={color === name}
                  onClick={() => {
                    onChange(name);
                    close();
                  }}
                >
                  {name === null ? 'Automatic' : name[0]!.toUpperCase() + name.slice(1)}
                  {name !== null && <span className="swatch" style={{ background: palette[name] }} />}
                </button>
              </li>
            ))}
          </ul>
          <label className="check">
            <input
              type="color"
              value={shown ?? '#888888'}
              onChange={(event) => onChange(event.target.value)}
            />
            Another one
          </label>
        </>
      )}
    </Popover>
  );
}
