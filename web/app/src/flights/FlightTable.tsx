import { useEffect, useMemo, useRef, useState } from 'react';
import { labelsName, type OpenDataset } from '@visualizair/sdk';
import { useShown } from '../filters/FlightCount';
import { useAttributes } from '../filters/useAttributes';
import { columnLabel, count, formatValue } from '../format';
import { useSetting, useStateKey, useViewer } from '../hooks';
import { isLabelColumn, labelCells, orderOf } from '../labels/cells';
import { useLabels } from '../labels/useLabels';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { VirtualTable, type SortOrder } from '../ui/VirtualTable';
import { availableColumns, defaultColumns, isLong, labelColumn, tableColumn, withLabels } from './columns';
import { rowsOf, sortedIndices } from './order';
import './flights.css';

export function FlightTablePanel({ current }: { current: OpenDataset }) {
  const { flights, visible, detail } = current;
  const viewer = useViewer();
  const selection = useStateKey('selection');
  const [order, setOrder] = useState<SortOrder>({ column: 'start', descending: false });
  const [onMapOnly, setOnMapOnly] = useSetting('tableOnMap', false);
  const [chosen, setChosen] = useSetting<string[]>('tableColumns', []);
  const passing = useShown(onMapOnly) ?? visible;

  // Labels change while the page is open, so they are no part of the table of flights.
  const { set } = useLabels();
  const attributes = useAttributes();
  const labels = useMemo(
    () =>
      new Map(
        (set?.columns ?? [])
          .filter(({ hidden }) => !hidden)
          .map(({ id, title, kind }) => [labelsName({ set: set!.name, column: id }), { title, kind }]),
      ),
    [set],
  );
  const available = useMemo(
    () => withLabels(availableColumns(flights), [...labels.keys()]),
    [flights, labels],
  );
  const columns = useMemo(() => {
    const known = chosen.filter((key) => available.includes(key));
    const keys = known.length > 0 ? known : defaultColumns(available);
    return keys.map((key) => {
      const label = labels.get(key);
      return label ? labelColumn(key, label) : tableColumn(flights, key, isLong(detail));
    });
  }, [flights, available, labels, chosen, detail]);
  const shownLabels = columns
    .map(({ key }) => key)
    .filter(isLabelColumn)
    .join(' ');
  useEffect(() => {
    for (const name of shownLabels.split(' ').filter(Boolean)) {
      if (attributes.state(name).status === 'off') attributes.load(name).catch(() => undefined);
      // Whoever labels now has what others said in view.
      viewer.flightLabels.saw(name);
    }
  }, [viewer, attributes, shownLabels, detail]);
  const cellsOf = (name: string) => {
    const { table } = attributes.state(name);
    return table && labelCells(table, flights.length);
  };
  const orderCells = isLabelColumn(order.column) ? cellsOf(order.column) : null;
  const rows = useMemo(
    () =>
      rowsOf(
        isLabelColumn(order.column)
          ? orderOf(orderCells, order, flights.length)
          : sortedIndices(flights, order),
        passing,
      ),
    [flights, order, orderCells, passing],
  );

  // A flight chosen on the map comes into view, unless the choice was made in this table.
  const own = useRef<number | undefined>(undefined);
  const latest = selection.at(-1);
  const [reveal, setReveal] = useState<{ position: number } | null>(null);
  useEffect(() => {
    if (latest === undefined || latest === own.current) return;
    const position = rows.indexOf(flights.indexOf(latest));
    if (position >= 0) setReveal({ position });
    // Only a new selection moves the table, not a new filter.
  }, [latest]);

  useEffect(() => () => viewer.highlight(null), [viewer]);

  const select = (position: number, add: boolean) => {
    const id = flights.idOf(rows[position]!);
    const { selection } = viewer.store.get();
    own.current = id;
    if (!add) viewer.store.set({ selection: [id] });
    else
      viewer.store.set({
        selection: selection.includes(id) ? selection.filter((entry) => entry !== id) : [...selection, id],
      });
  };
  const selected = new Set(selection);

  const shown = columns.map(({ key }) => key);
  const choice = (key: string) => (
    <li key={key}>
      <label className="check">
        <input
          type="checkbox"
          checked={shown.includes(key)}
          disabled={shown.length === 1 && shown[0] === key}
          onChange={(event) =>
            // In the order of the list, wherever the column was before.
            setChosen(
              available.filter((entry) => (entry === key ? event.target.checked : shown.includes(entry))),
            )
          }
        />
        {labels.get(key)?.title ?? columnLabel(key)}
      </label>
    </li>
  );

  return (
    <div className="flight-table">
      <VirtualTable
        label="Flights"
        columns={columns}
        rows={rows.length}
        ids={rows}
        cell={(key, position) =>
          isLabelColumn(key)
            ? (cellsOf(key)?.text(rows[position]!) ?? '…')
            : formatValue(key, flights.value(key, rows[position]!), isLong(detail), flights.kind(key))
        }
        order={order}
        onOrder={setOrder}
        isSelected={(position) => selected.has(flights.idOf(rows[position]!))}
        onChoose={select}
        onOpen={(position) => viewer.flyToFlight(flights.idOf(rows[position]!))}
        onHover={(position) => viewer.highlight(position === null ? null : rows[position]!)}
        reveal={reveal}
        empty={
          onMapOnly && current.visibleCount > 0
            ? 'None of the filtered flights is on the map.'
            : 'No flight passes the filters.'
        }
      />
      <footer>
        <label className="check">
          <input
            type="checkbox"
            checked={onMapOnly}
            onChange={(event) => setOnMapOnly(event.target.checked)}
          />
          Only those on the map
          {onMapOnly && <span className="hint">{count(rows.length)}</span>}
        </label>
        <Popover
          button={<Icon name="columns" />}
          buttonClass="icon-button"
          label="Choose columns"
          align="end"
          side="above"
          className="column-choice"
        >
          {() => (
            <>
              {labels.size > 0 && (
                <>
                  <h3>Labels</h3>
                  <ul aria-label="Labels">{available.filter(isLabelColumn).map(choice)}</ul>
                </>
              )}
              <h3>Columns</h3>
              <ul aria-label="Columns">{available.filter((key) => !isLabelColumn(key)).map(choice)}</ul>
              <button type="button" className="quiet" onClick={() => setChosen([])}>
                Back to the usual columns
              </button>
            </>
          )}
        </Popover>
      </footer>
    </div>
  );
}
