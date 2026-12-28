import { useEffect, useMemo, useRef, useState } from 'react';
import type { OpenDataset } from '@visualizair/sdk';
import { columnLabel, count, formatValue } from '../format';
import { usePlayback, useSetting, useStateKey, useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { VirtualTable, type SortOrder } from '../ui/VirtualTable';
import { availableColumns, defaultColumns, isLong, tableColumn } from './columns';
import { rowsOf, sortedIndices } from './order';
import './flights.css';

export function FlightTablePanel({ current }: { current: OpenDataset }) {
  const { flights, visible, detail } = current;
  const viewer = useViewer();
  const selection = useStateKey('selection');
  const [order, setOrder] = useState<SortOrder>({ column: 'start', descending: false });
  const [duringOnly, setDuringOnly] = useSetting('tableInWindow', false);
  const [chosen, setChosen] = useSetting<string[]>('tableColumns', []);
  const timeWindow = useCalmWindow(duringOnly);

  const available = useMemo(() => availableColumns(flights), [flights]);
  const columns = useMemo(() => {
    const known = chosen.filter((key) => available.includes(key));
    const keys = known.length > 0 ? known : defaultColumns(available);
    return keys.map((key) => tableColumn(flights, key, isLong(detail)));
  }, [flights, available, chosen, detail]);
  const rows = useMemo(() => {
    const during = timeWindow && {
      starts: flights.column('start') as Float64Array,
      ends: flights.column('end') as Float64Array,
      window: timeWindow,
    };
    return rowsOf(sortedIndices(flights, order), visible, during);
  }, [flights, order, visible, timeWindow]);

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

  return (
    <div className="flight-table">
      <VirtualTable
        label="Flights"
        columns={columns}
        rows={rows.length}
        cell={(key, position) =>
          formatValue(key, flights.value(key, rows[position]!), isLong(detail), flights.kind(key))
        }
        order={order}
        onOrder={setOrder}
        isSelected={(position) => selected.has(flights.idOf(rows[position]!))}
        onChoose={select}
        onOpen={(position) => viewer.flyToFlight(flights.idOf(rows[position]!))}
        onHover={(position) => viewer.highlight(position === null ? null : rows[position]!)}
        reveal={reveal}
        empty={
          timeWindow && current.visibleCount > 0
            ? 'None of the filtered flights is in the time window.'
            : 'No flight passes the filters.'
        }
      />
      <footer>
        <label className="check">
          <input
            type="checkbox"
            checked={duringOnly}
            onChange={(event) => setDuringOnly(event.target.checked)}
          />
          Only in the time window
          {duringOnly && <span className="hint">{count(rows.length)}</span>}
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
              <h3>Columns</h3>
              <ul>
                {available.map((key) => {
                  const shown = columns.map((column) => column.key);
                  return (
                    <li key={key}>
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={shown.includes(key)}
                          disabled={shown.length === 1 && shown[0] === key}
                          onChange={(event) =>
                            // In the order of the list, wherever the column was before.
                            setChosen(
                              available.filter((entry) =>
                                entry === key ? event.target.checked : shown.includes(entry),
                              ),
                            )
                          }
                        />
                        {columnLabel(key)}
                      </label>
                    </li>
                  );
                })}
              </ul>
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

/** The time window for the table, once per second during playback instead of with every frame. */
function useCalmWindow(wanted: boolean): [number, number] | null {
  const viewer = useViewer();
  const { playing } = usePlayback();
  const [timeWindow, setTimeWindow] = useState<[number, number] | null>(null);
  useEffect(() => {
    if (!wanted) return setTimeWindow(null);
    const read = () => setTimeWindow(viewer.store.get().timeWindow);
    read();
    if (playing) {
      const timer = setInterval(read, 1000);
      return () => clearInterval(timer);
    }
    return viewer.store.subscribe(['timeWindow'], read);
  }, [viewer, wanted, playing]);
  return timeWindow;
}
