import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react';
import type { OpenDataset } from '@visualizair/sdk';
import { columnLabel, count, formatValue } from '../format';
import { usePlayback, useSetting, useSize, useStateKey, useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { availableColumns, defaultColumns, isLong, tableColumn } from './columns';
import { rowsOf, sortedIndices, type SortOrder } from './order';
import './flights.css';

const ROW = 26;
const HEAD = 28;
/** Rows drawn above and below the visible part, so that fast scrolling shows no holes. */
const EXTRA = 8;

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

  const scroller = useRef<HTMLDivElement>(null);
  const [, height] = useSize(scroller);
  const [scrollTop, setScrollTop] = useState(0);
  /** Position in `rows` that the keyboard is at. */
  const [active, setActive] = useState(-1);
  const first = Math.max(0, Math.floor(scrollTop / ROW) - EXTRA);
  const last = Math.min(rows.length, Math.ceil((scrollTop + height) / ROW) + EXTRA);

  const reveal = (position: number) => {
    const element = scroller.current!;
    const top = position * ROW;
    const room = element.clientHeight - HEAD;
    if (top < element.scrollTop) element.scrollTop = top;
    else if (top + ROW > element.scrollTop + room) element.scrollTop = top + ROW - room;
  };

  // A flight chosen on the map comes into view, unless the choice was made in this table.
  const own = useRef<number | undefined>(undefined);
  const latest = selection.at(-1);
  useEffect(() => {
    if (latest === undefined || latest === own.current) return;
    const position = rows.indexOf(flights.indexOf(latest));
    if (position < 0) return;
    setActive(position);
    const element = scroller.current!;
    const top = position * ROW;
    const outside = top < element.scrollTop || top + ROW + HEAD > element.scrollTop + element.clientHeight;
    if (outside) element.scrollTop = top - element.clientHeight / 2;
    // Only a new selection moves the table, not a new filter.
  }, [latest]);

  useEffect(() => () => viewer.highlight(null), [viewer]);

  const select = (index: number, add: boolean) => {
    const id = flights.idOf(index);
    const { selection } = viewer.store.get();
    own.current = id;
    if (!add) viewer.store.set({ selection: [id] });
    else
      viewer.store.set({
        selection: selection.includes(id) ? selection.filter((entry) => entry !== id) : [...selection, id],
      });
  };
  const rowUnder = (event: MouseEvent) => {
    const row = (event.target as Element).closest<HTMLElement>('[data-position]');
    return row ? Number(row.dataset.position) : null;
  };
  const hovered = useRef<number | null>(null);
  const hover = (index: number | null) => {
    if (index === hovered.current) return;
    hovered.current = index;
    viewer.highlight(index);
  };
  const key = (event: KeyboardEvent) => {
    if (event.target !== event.currentTarget) return;
    const page = Math.max(1, Math.floor((height - HEAD) / ROW) - 1);
    const by = { ArrowDown: 1, ArrowUp: -1, PageDown: page, PageUp: -page }[event.key];
    let next: number;
    if (by) next = active + by;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = rows.length - 1;
    else if ((event.key === 'Enter' || event.key === ' ') && rows[active] !== undefined) {
      event.preventDefault();
      return select(rows[active]!, event.ctrlKey || event.metaKey);
    } else return;
    event.preventDefault();
    next = Math.min(rows.length - 1, Math.max(0, next));
    if (next < 0) return;
    setActive(next);
    reveal(next);
    hover(rows[next]!);
  };

  const selected = new Set(selection);
  const width = columns.reduce((sum, column) => sum + column.width, 0);
  const template = columns.map((column) => `minmax(${column.width}px, ${column.width}fr)`).join(' ');

  return (
    <div className="flight-table">
      <div
        ref={scroller}
        className="grid"
        role="grid"
        tabIndex={0}
        aria-label="Flights"
        aria-rowcount={rows.length + 1}
        aria-activedescendant={active >= first && active < last ? `flight-row-${active}` : undefined}
        onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
        onKeyDown={key}
        onBlur={() => hover(null)}
        onPointerMove={(event) => {
          const position = rowUnder(event);
          hover(position === null ? null : rows[position]!);
        }}
        onPointerLeave={() => hover(null)}
        onClick={(event) => {
          const position = rowUnder(event);
          if (position === null) return;
          setActive(position);
          select(rows[position]!, event.ctrlKey || event.metaKey || event.shiftKey);
        }}
        onDoubleClick={(event) => {
          const position = rowUnder(event);
          if (position !== null) viewer.flyToFlight(flights.idOf(rows[position]!));
        }}
      >
        <div className="sheet" style={{ minWidth: width, height: rows.length * ROW + HEAD }}>
          <div className="head" role="row" aria-rowindex={1} style={{ gridTemplateColumns: template }}>
            {columns.map(({ key, numeric, shortLabel }) => {
              const sortedBy = order.column === key;
              return (
                <div
                  key={key}
                  role="columnheader"
                  className={numeric ? 'numeric' : undefined}
                  aria-sort={sortedBy ? (order.descending ? 'descending' : 'ascending') : 'none'}
                >
                  <button
                    type="button"
                    title={`Sort by ${columnLabel(key)}`}
                    aria-label={columnLabel(key)}
                    onClick={() => setOrder({ column: key, descending: sortedBy && !order.descending })}
                  >
                    <span>{shortLabel ?? columnLabel(key)}</span>
                    {sortedBy && <Icon name={order.descending ? 'down' : 'up'} />}
                  </button>
                </div>
              );
            })}
          </div>
          {Array.from({ length: Math.max(0, last - first) }, (_, i) => {
            const position = first + i;
            const index = rows[position]!;
            return (
              <div
                key={position}
                id={`flight-row-${position}`}
                role="row"
                aria-rowindex={position + 2}
                aria-selected={selected.has(flights.idOf(index))}
                className={position === active ? 'row active' : 'row'}
                data-position={position}
                style={{ gridTemplateColumns: template, transform: `translateY(${HEAD + position * ROW}px)` }}
              >
                {columns.map(({ key, numeric }) => (
                  <span key={key} role="gridcell" className={numeric ? 'numeric' : undefined}>
                    {formatValue(key, flights.value(key, index), isLong(detail), flights.kind(key))}
                  </span>
                ))}
              </div>
            );
          })}
        </div>
        {rows.length === 0 && (
          <p className="nothing">
            {timeWindow && current.visibleCount > 0
              ? 'None of the filtered flights is in the time window.'
              : 'No flight passes the filters.'}
          </p>
        )}
      </div>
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
