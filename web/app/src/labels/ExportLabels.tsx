import type { ExportedLabels, ExportPreview } from '@visualizair/sdk';
import { CARRIED, reasonTexts, withoutText } from '../exports/request';
import { useLabels } from './useLabels';
import './labels.css';

interface ExportLabelsProps {
  value: ExportedLabels | null;
  /** What the export would contain with these. */
  preview: ExportPreview | null;
  onChange: (labels: ExportedLabels | null) => void;
}

/** In the export: only flights with labels, and the labels as columns. */
export function ExportLabels({ value, preview, onChange }: ExportLabelsProps) {
  const { sets, set } = useLabels();
  const usable = sets.filter(({ columns }) => columns.some(({ hidden }) => !hidden));
  const chosen = usable.find(({ name }) => name === value?.set) ?? null;
  const columnsOf = (name: string) =>
    usable.find((other) => other.name === name)!.columns.filter(({ hidden }) => !hidden);
  if (usable.length === 0) return null;
  // With all of them, a set with many columns would hardly ever leave a flight.
  const begin = (name: string): ExportedLabels => ({
    ...{ checked: false, carried: false, anonymous: false, ...value },
    ...{ set: name, columns: [columnsOf(name)[0]!.id] },
  });
  const patch = (change: Partial<ExportedLabels>) => value && onChange({ ...value, ...change });
  const ids = value?.columns ?? [];
  return (
    <section aria-label="Labels">
      <h3>Labels</h3>
      <label className="check">
        <input
          type="checkbox"
          checked={chosen !== null}
          onChange={() =>
            onChange(chosen ? null : begin(set && usable.includes(set) ? set.name : usable[0]!.name))
          }
        />
        Only flights with a label, and what the labels say as columns
      </label>
      {value && chosen && (
        <div className="export-labels">
          {usable.length > 1 && (
            <label className="line">
              <span>Label set</span>
              <select value={chosen.name} onChange={(event) => onChange(begin(event.target.value))}>
                {usable.map(({ name, title }) => (
                  <option key={name} value={name}>
                    {title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {columnsOf(chosen.name).length > 1 && (
            <fieldset>
              <legend>These columns. A flight needs a value in each of them</legend>
              {columnsOf(chosen.name).map(({ id, title }) => (
                <label key={id} className="check">
                  <input
                    type="checkbox"
                    checked={ids.includes(id)}
                    // Without any column there are no labels to export.
                    disabled={ids.length === 1 && ids[0] === id}
                    onChange={() =>
                      patch({
                        columns: columnsOf(chosen.name)
                          .map((column) => column.id)
                          .filter((other) => (other === id ? !ids.includes(id) : ids.includes(other))),
                      })
                    }
                  />
                  {title}
                </label>
              ))}
            </fieldset>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={value.checked}
              onChange={() => patch({ checked: !value.checked })}
            />
            Only what two people or a decision agree on
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={value.carried}
              onChange={() => patch({ carried: !value.carried })}
            />
            {CARRIED}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={value.anonymous}
              onChange={() => patch({ anonymous: !value.anonymous })}
            />
            Without the names of the people
          </label>
          {!!preview?.withoutLabels && (
            <div className="left-out">
              <p>{withoutText(preview.withoutLabels)}</p>
              <ul>
                {preview.labelColumns?.map((column) => (
                  <li key={column.column}>
                    {ids.length > 1 &&
                      `${chosen.columns.find(({ id }) => id === column.column)?.title ?? column.column}: `}
                    {reasonTexts(column).join('; ')}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="hint">
            {value.anonymous
              ? 'The export then has no short names, notes and names of imported files. The name of the set stays, and so do labels that are texts. Look whether they name somebody before you give it to others.'
              : 'Besides the values, the export has everything that people have said about these flights: short names, notes, texts, and the names of files from which labels were imported. Look at it before you give it to others.'}
          </p>
        </div>
      )}
    </section>
  );
}
