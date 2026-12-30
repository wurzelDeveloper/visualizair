import { useEffect, useMemo } from 'react';
import {
  LABEL_EMPTY,
  labelsName,
  labelsPart,
  type AttributeTable,
  type LabelColumnInfo,
  type LabelColumnRef,
  type OpenDataset,
} from '@visualizair/sdk';
import { Failure } from '../analyses/ResultCard';
import { Values } from '../filters/AttributeFilter';
import { toggleValue } from '../filters/columnIndex';
import {
  attributeColumns,
  attributesText,
  passingWithoutAttributes,
  setAttribute,
  setAttributes,
} from '../filters/filterState';
import { RangeFields } from '../filters/RangeFields';
import { useAttributes } from '../filters/useAttributes';
import { ValueLine } from '../filters/ValueLine';
import { valueText } from '../filters/values';
import type { Value } from '../format';
import { useSetting, useStateKey, useViewer } from '../hooks';
import { Fold } from '../ui/Fold';
import { useLabelColors } from './useColors';
import { useLabels } from './useLabels';
import './labels.css';

/** Filters by the labels of the chosen set, and by those of others that the filter uses already. */
export function LabelFilters({ current }: { current: OpenDataset }) {
  const { sets, set } = useLabels();
  const { attributes } = useStateKey('filter');
  const used = Object.keys(attributes).filter((name) => labelsPart(name) !== null);
  const shown = sets.flatMap((other) =>
    other.columns
      .filter(
        ({ id, hidden }) =>
          (other === set && !hidden) || used.includes(labelsName({ set: other.name, column: id })),
      )
      .map((column) => ({ of: other, column })),
  );
  if (shown.length === 0) return null;
  return (
    <>
      <header className="columns-head">
        <h3>Labels</h3>
        {set && <span className="hint">{set.title}</span>}
      </header>
      {shown.map(({ of, column }) => (
        <LabelFilter
          key={`${current.detail.id} ${of.name} ${column.id}`}
          {...{ current, column }}
          part={{ set: of.name, column: column.id }}
          title={of === set ? column.title : `${column.title} (${of.title})`}
        />
      ))}
    </>
  );
}

interface LabelFilterProps {
  current: OpenDataset;
  column: LabelColumnInfo;
  part: LabelColumnRef;
  title: string;
}

function LabelFilter({ current, column, part, title }: LabelFilterProps) {
  const viewer = useViewer();
  const attributes = useAttributes();
  const name = labelsName(part);
  const conditions = useStateKey('filter').attributes[name];
  // A label is read and not calculated, so it can be open from the start the next time too.
  const [open, setOpen] = useSetting(`open.${name}`, true);
  const { status, error, table } = attributes.state(name);
  const load = () => void attributes.load(name).catch(() => undefined);
  useEffect(() => {
    if (open && status === 'off') load();
    // `load` needs only the name.
  }, [open, status, name]);
  return (
    <Fold
      title={title}
      open={open}
      onOpen={setOpen}
      summary={conditions && attributesText(name, conditions, attributes)}
      action={
        conditions && (
          <button type="button" className="quiet" onClick={() => setAttributes(viewer, name, null)}>
            Clear<span className="visually-hidden"> {title}</span>
          </button>
        )
      }
    >
      {status === 'failed' && error && <Failure error={error} hasResult={false} onAgain={load} />}
      {!table && status === 'loading' && (
        <p className="hint" role="status">
          Reading the labels…
        </p>
      )}
      {table && <Lines {...{ current, column, name, title, table }} />}
    </Fold>
  );
}

interface LinesProps {
  current: OpenDataset;
  column: LabelColumnInfo;
  name: string;
  title: string;
  table: AttributeTable;
}

/** Three things that are all flights together: the values, people who do not agree, and no label at all. */
function Lines({ current, column, name, title, table }: LinesProps) {
  const viewer = useViewer();
  const filter = useStateKey('filter');
  const altitude = useStateKey('altitude');
  const colors = useLabelColors(column);
  const conditions = filter.attributes[name];
  const passing = useMemo(
    () => passingWithoutAttributes(current, filter, altitude, viewer, name),
    [current, filter, altitude, viewer, name],
  );
  const own = attributeColumns(filter, name);
  const { value: condition, ...others } = own;
  const { values, possible, now } = useMemo(
    () => ({
      values: table.coded('value').values,
      possible: table.counts('value', {}, null),
      now: table.counts('value', others, passing),
    }),
    // `others` is new at each drawing, but stands in the filter.
    [table, passing, filter],
  );
  const without = useMemo(() => {
    const has = table.flightsWithRow();
    let [amount, total] = [0, 0];
    has.forEach((flag, i) => {
      if (flag === 1) return;
      total += 1;
      amount += passing[i]!;
    });
    return { amount, total };
  }, [table, passing]);

  const info = table.columns.find((entry) => entry.name === 'value')!;
  const ticked = condition && 'in' in condition ? condition.in : [];
  const line = (value: Value) => {
    const code = values.indexOf(value);
    return { value, amount: now[code] ?? 0, total: possible[code] ?? 0 };
  };
  const isListed = column.kind !== 'number' && column.kind !== 'text';
  // Those of the column in its order, so that a line stays where it is while the numbers grow.
  const defined: Value[] =
    column.kind === 'yesno'
      ? [true, false]
      : column.values
          .filter(({ id, retired }) => !retired || values.includes(id) || ticked.includes(id))
          .map(({ id }) => id);
  const strange = values.filter((value) => value !== null && !defined.includes(value));
  const lines = isListed ? [...defined, ...strange].map(line) : [];
  const open = line(null);
  const isNone = conditions !== undefined && 'none' in conditions;
  const most = Math.max(1, open.total, without.total, ...lines.map(({ total }) => total));
  const toggle = (value: Value) => setAttribute(viewer, name, 'value', toggleValue(condition, value));
  const isCarried = table.coded('carried').values.includes(true);
  const plain = { name, title, table, passing, moments: null };
  return (
    <>
      {column.kind === 'text' && table.rows > 0 && <Values {...plain} column={info} />}
      {column.kind === 'number' && (
        <div className="number-ranges">
          <RangeFields
            label="From"
            unit={column.unit}
            kind={null}
            condition={condition}
            day={current.detail.start}
            onChange={(next) => setAttribute(viewer, name, 'value', next)}
          />
        </div>
      )}
      <ul className="facet" aria-label={title}>
        {lines.map(({ value, amount, total }) => (
          <ValueLine
            key={String(value)}
            name={
              <>
                {colors.has(value as string) && (
                  <span className="swatch" style={{ background: colors.get(value as string) }} />
                )}
                {valueText(info, value)}
              </>
            }
            ticked={ticked.includes(value)}
            onToggle={() => toggle(value)}
            {...{ amount, total, most }}
          />
        ))}
        {column.kind !== 'text' && (open.total > 0 || ticked.includes(null)) && (
          <ValueLine
            name={LABEL_EMPTY}
            ticked={ticked.includes(null)}
            onToggle={() => toggle(null)}
            {...{ amount: open.amount, total: open.total, most }}
          />
        )}
        {table.rows > 0 && <li className="hint instead">Or instead:</li>}
        <ValueLine
          isInstead
          name="Without a label"
          ticked={isNone}
          onToggle={() => setAttributes(viewer, name, isNone ? null : { none: true })}
          {...{ ...without, most }}
        />
      </ul>
      {table.rows > 0 && (
        <>
          <Values {...plain} column={table.columns.find((entry) => entry.name === 'agreement')!} />
          {isCarried && (
            <Values {...plain} column={table.columns.find((entry) => entry.name === 'carried')!} />
          )}
        </>
      )}
    </>
  );
}
