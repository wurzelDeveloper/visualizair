import {
  useCallback,
  useId,
  useMemo,
  useState,
  useSyncExternalStore,
  type FocusEvent,
  type ReactNode,
} from 'react';
import type { AnalysisInfo, PageScope, ViewerApi } from '@visualizair/sdk';
import { useCurrent, useViewer } from '../hooks';
import { draftOf, fieldsOf, limitsText, readDraft, sameJson, type Draft, type Field } from './schema';
import { pageScopeText } from './scope';

interface ParamFormProps {
  info: AnalysisInfo;
  /** "density.map" */
  name: string;
  /** Of the result that is shown; the defaults without one. */
  params: Record<string, unknown>;
  onRun: (params: Record<string, unknown>) => void;
}

/** The parameters of an analysis as a form, made from their JSON schema. */
export function ParamForm({ info, name, params, onRun }: ParamFormProps) {
  const fields = useMemo(() => fieldsOf(info.parameters), [info.parameters]);
  const defaults = useMemo(() => drafts(fields, {}), [fields]);
  const [values, setValues] = useState(() => drafts(fields, params));
  /** Mistakes appear when a field is left or on "Run", not while somebody types. */
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());
  const mistakes = new Map(
    fields.flatMap((field) => {
      const reading = readDraft(field, values[field.name] ?? draftOf(field, field.initial));
      return 'mistake' in reading ? [[field.name, reading.mistake] as const] : [];
    }),
  );
  const run = (form: HTMLFormElement) => {
    setChecked(new Set(fields.map((field) => field.name)));
    if (mistakes.size > 0) {
      const wrong = [...form.querySelectorAll<HTMLElement>('[data-field]')].find((row) =>
        mistakes.has(row.dataset.field!),
      );
      return reveal(wrong?.querySelector('input'));
    }
    onRun(
      Object.fromEntries(
        fields
          // What cannot be set here keeps the default of the plugin.
          .filter((field) => field.kind !== 'unsupported')
          .map((field) => {
            const reading = readDraft(field, values[field.name] ?? draftOf(field, field.initial));
            return [field.name, 'value' in reading ? reading.value : field.initial];
          }),
      ),
    );
  };
  const row = (field: Field) => (
    <FieldRow
      key={field.name}
      field={field}
      draft={values[field.name] ?? draftOf(field, field.initial)}
      mistake={checked.has(field.name) ? (mistakes.get(field.name) ?? null) : null}
      onChange={(draft) => setValues({ ...values, [field.name]: draft })}
      onLeave={() => setChecked(new Set([...checked, field.name]))}
    />
  );
  return (
    <form
      className="param-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        run(event.currentTarget);
      }}
    >
      {fields.filter(({ advanced }) => !advanced).map(row)}
      <MoreOptions fields={fields} values={values}>
        {fields.filter(({ advanced }) => advanced).map(row)}
      </MoreOptions>
      <ScopeLine name={name} />
      <div className="form-actions">
        {/* Safari gives a clicked button no focus, so `leave` below would not see that it was this one. */}
        <button type="submit" className="primary" onMouseDown={(event) => event.preventDefault()}>
          Run
        </button>
        {fields.length > 0 && (
          <button
            type="button"
            className="quiet"
            disabled={sameJson(values, defaults)}
            onClick={() => {
              setValues(defaults);
              setChecked(new Set());
            }}
          >
            Reset
          </button>
        )}
      </div>
    </form>
  );
}

interface MoreOptionsProps {
  /** All of the form. */
  fields: Field[];
  values: Record<string, Draft>;
  /** The rows of the advanced ones. */
  children: ReactNode;
}

/** The fields that few people need. Whoever has set one sees at once that it holds. */
export function MoreOptions({ fields, values, children }: MoreOptionsProps) {
  const advanced = fields.filter((field) => field.advanced);
  const changed = advanced.filter((field) => {
    const initial = draftOf(field, field.initial);
    return (values[field.name] ?? initial) !== initial;
  }).length;
  // Only the beginning. From then on it is up to the user, and to `reveal`.
  const [open] = useState(changed > 0);
  if (advanced.length === 0) return null;
  return (
    <details className="more-options" open={open}>
      <summary>More options{changed > 0 && ` (${changed} set)`}</summary>
      <div className="param-form">{children}</div>
    </details>
  );
}

/** Goes to a field, also if it is folded away. */
export function reveal(field: HTMLElement | null | undefined): void {
  const fold = field?.closest('details');
  if (fold) fold.open = true;
  field?.focus();
}

export const drafts = (fields: Field[], params: Record<string, unknown>): Record<string, Draft> =>
  Object.fromEntries(
    fields.map((field) => [
      field.name,
      draftOf(field, field.name in params ? params[field.name] : field.initial),
    ]),
  );

/** "Uses the current filters: 1,204 flights, 06:00 to 09:00, up to 10,000 ft." */
function ScopeLine({ name }: { name: string }) {
  const viewer = useViewer();
  const current = useCurrent();
  const subscribe = useCallback(
    (changed: () => void) => {
      const ends = [
        viewer.store.subscribe(['timeWindow', 'playback', 'altitude', 'recurring'], changed),
        viewer.on('onMap', changed),
      ];
      return () => ends.forEach((end) => end());
    },
    [viewer],
  );
  // As text: during playback the state changes with every frame, and the words do not.
  const text = useSyncExternalStore(subscribe, () => {
    // Then nothing can run, and any number of flights would be wrong.
    if (current && current.areaProblem !== null)
      return 'The flights in the area of the filter are not known. Remove that filter first.';
    const scope = current && viewer.analyses.scope(name);
    return scope ? pageScopeText(scope, flightsIn(scope, name, viewer), current.detail) : '';
  });
  return <p className="hint scope-line">{text}</p>;
}

/** How many flights an analysis would count now, or null if the map shows others. */
function flightsIn(scope: PageScope, name: string, { store, onMap }: ViewerApi): number | null {
  const { start, end, altitudeMin, altitudeMax, recurring, flights } = scope;
  if ([start, end, altitudeMin, altitudeMax, recurring].every((limit) => limit === null)) return flights;
  // In playback the window from before counts, and a choice of flights does not count for the analysis it comes from.
  const { playback, filter } = store.get();
  return playback.window || filter.flights?.from === name ? null : onMap;
}

interface FieldRowProps {
  field: Field;
  draft: Draft;
  mistake: string | null;
  onChange: (draft: Draft) => void;
  onLeave: () => void;
  /** What to do for a value that this page has no field for. */
  elsewhere?: string;
}

/** Longer than this, the words of a choice need the whole width. */
const SHORT_CHOICE = 18;
/** A field for more letters than this, a list for example, is as wide as it can be. */
const LONG_TEXT = 60;

/** One field with its label, limits and mistake. */
export function FieldRow(props: FieldRowProps) {
  const { field, draft, mistake, onChange, onLeave } = props;
  const { elsewhere = 'run the analysis from Python or a shell' } = props;
  const id = useId();
  const { label, unit, description } = field;
  const hint = [description, field.kind === 'number' && limitsText(field)].filter(Boolean).join(' · ');
  const described = [hint && `${id}hint`, mistake && `${id}mistake`].filter(Boolean).join(' ') || undefined;
  const leave = ({ relatedTarget }: FocusEvent) => {
    // "Run" checks everything itself. A message that appears now would move the button away from under the pointer.
    if (!(relatedTarget instanceof HTMLButtonElement && relatedTarget.type === 'submit')) onLeave();
  };
  const common = { id, 'aria-describedby': described, onBlur: leave };
  const wide =
    (field.kind === 'choice' && field.choices.some((choice) => choice.label.length > SHORT_CHOICE)) ||
    (field.kind === 'text' && !field.unit && !field.isDate);
  const long = field.kind === 'text' && (field.longest ?? 0) > LONG_TEXT;
  return (
    <div
      className={['param', wide && 'wide', long && 'long'].filter(Boolean).join(' ')}
      data-field={field.name}
    >
      {field.kind === 'switch' ? (
        <label className="check">
          <input
            {...common}
            type="checkbox"
            checked={draft === true}
            onChange={(event) => onChange(event.target.checked)}
          />
          {label}
        </label>
      ) : field.kind === 'unsupported' ? (
        <>
          <span className="name">{label}</span>
          <p className="hint" id={id}>
            This page has no field for {field.what}. The default is used: {defaultText(field.initial)}. To
            choose another value, {elsewhere}.
          </p>
        </>
      ) : (
        <>
          <label className="name" htmlFor={id}>
            {label}
          </label>
          {field.kind === 'choice' ? (
            <select
              {...common}
              value={Number(draft)}
              onChange={(event) => onChange(Number(event.target.value))}
            >
              {field.optional && !field.choices.some((choice) => choice.value === null) && (
                <option value={-1}>None</option>
              )}
              {field.choices.map((choice, i) => (
                <option key={i} value={i}>
                  {choice.label}
                </option>
              ))}
            </select>
          ) : (
            <span className="value">
              <input
                {...common}
                type={field.kind === 'text' && field.isDate ? 'date' : 'text'}
                inputMode={field.kind === 'number' ? 'decimal' : undefined}
                className={field.kind === 'number' ? 'number-field' : undefined}
                spellCheck={false}
                autoComplete="off"
                aria-invalid={mistake !== null}
                placeholder={field.kind === 'text' ? field.example : field.optional ? 'none' : undefined}
                value={String(draft)}
                onChange={(event) => onChange(event.target.value)}
              />
              {unit && <span className="unit">{unit}</span>}
            </span>
          )}
        </>
      )}
      {hint && field.kind !== 'unsupported' && (
        <p className="hint" id={`${id}hint`}>
          {hint}
        </p>
      )}
      {mistake && (
        <p className="mistake" id={`${id}mistake`} role="alert">
          {mistake}
        </p>
      )}
    </div>
  );
}

const LONGEST_DEFAULT = 80;

function defaultText(value: unknown): string {
  if (value === null || value === undefined) return 'nothing';
  const text = JSON.stringify(value);
  return text.length > LONGEST_DEFAULT ? `${text.slice(0, LONGEST_DEFAULT)}…` : text;
}
