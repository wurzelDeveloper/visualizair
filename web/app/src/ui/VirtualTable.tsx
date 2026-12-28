import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from 'react';
import { useSize } from '../hooks';
import { Icon } from './Icon';
import './table.css';

const ROW = 26;
const HEAD = 28;
/** Rows drawn above and below the visible part, so that fast scrolling shows no holes. */
const EXTRA = 8;
/** With much room, columns get this many times their width. Any wider, and a row is hard to follow. */
const WIDEST = 2;
/** Browsers end elements at some height. Longer tables scroll faster than their rows. */
const TALLEST = 12_000_000;

export interface VirtualColumn {
  key: string;
  /** In pixels at least; wider tables share the rest in the same proportion. */
  width: number;
  numeric: boolean;
  /** What the first click on the head sorts to the top. For amounts that is the largest. */
  largestFirst?: boolean;
  /** The full name, for the tooltip and to be read aloud. */
  label: string;
  /** What stands in the head, if the full name does not fit. */
  head?: ReactNode;
}

export interface SortOrder {
  column: string;
  descending: boolean;
}

interface VirtualTableProps {
  label: string;
  columns: VirtualColumn[];
  /** Number of rows. A row is known by its position in the order that is shown. */
  rows: number;
  cell: (column: string, position: number) => string;
  order: SortOrder | null;
  onOrder: (order: SortOrder) => void;
  isSelected?: (position: number) => boolean;
  /** `add`: together with the ones before. Rows cannot be chosen without it. */
  onChoose?: (position: number, add: boolean) => void;
  onOpen?: (position: number) => void;
  onHover?: (position: number | null) => void;
  /** Brings a row into view; a new object does it again. */
  reveal?: { position: number } | null;
  /** Shown instead of rows. */
  empty?: string;
}

/** A sortable table that only draws the rows in view, so that its length does not matter. */
export function VirtualTable(props: VirtualTableProps) {
  const { label, columns, rows, cell, order, onOrder, isSelected, onChoose, onOpen, reveal, empty } = props;
  const id = useId();
  const scroller = useRef<HTMLDivElement>(null);
  const [, height] = useSize(scroller);
  const [scrollTop, setScrollTop] = useState(0);
  /** The row that the keyboard is at. */
  const [active, setActive] = useState(-1);

  const room = Math.max(0, height - HEAD);
  const tall = rows * ROW;
  const sheet = Math.min(tall, TALLEST);
  /** Pixels of rows per pixel of scrolling; 1 unless the table is too tall. */
  const ratio = sheet > room ? (tall - room) / (sheet - room) : 1;
  const top = scrollTop * ratio;
  const first = Math.max(0, Math.floor(top / ROW) - EXTRA);
  const last = Math.min(rows, Math.ceil((top + room) / ROW) + EXTRA);

  const scrollTo = (rowTop: number) => (scroller.current!.scrollTop = rowTop / ratio);
  const bringIntoView = (position: number) => {
    const now = scroller.current!.scrollTop * ratio;
    const rowTop = position * ROW;
    if (rowTop < now) scrollTo(rowTop);
    else if (rowTop + ROW > now + room) scrollTo(rowTop + ROW - room);
  };
  useEffect(() => {
    if (!reveal) return;
    setActive(reveal.position);
    const now = scroller.current!.scrollTop * ratio;
    const rowTop = reveal.position * ROW;
    if (rowTop < now || rowTop + ROW > now + room) scrollTo(rowTop - scroller.current!.clientHeight / 2);
    // Only a new wish moves the table, not a new size.
  }, [reveal]);

  const hovered = useRef<number | null>(null);
  const hover = (position: number | null) => {
    if (position === hovered.current) return;
    hovered.current = position;
    props.onHover?.(position);
  };
  const rowUnder = (event: MouseEvent) => {
    const row = (event.target as Element).closest<HTMLElement>('[data-position]');
    return row ? Number(row.dataset.position) : null;
  };
  const key = (event: KeyboardEvent) => {
    if (event.target !== event.currentTarget) return;
    const page = Math.max(1, Math.floor(room / ROW) - 1);
    const by = { ArrowDown: 1, ArrowUp: -1, PageDown: page, PageUp: -page }[event.key];
    let next: number;
    if (by) next = active + by;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = rows - 1;
    else if (onChoose && (event.key === 'Enter' || event.key === ' ') && active >= 0 && active < rows) {
      event.preventDefault();
      return onChoose(active, event.ctrlKey || event.metaKey);
    } else return;
    event.preventDefault();
    next = Math.min(rows - 1, Math.max(0, next));
    if (next < 0) return;
    setActive(next);
    bringIntoView(next);
    hover(next);
  };

  const width = columns.reduce((sum, column) => sum + column.width, 0);
  const template = columns.map((column) => `minmax(${column.width}px, ${column.width}fr)`).join(' ');
  const line = {
    gridTemplateColumns: template,
    paddingRight: `max(6px, calc(100% - ${width * WIDEST}px))`,
  };
  return (
    <div
      ref={scroller}
      className={onChoose ? 'grid choosable' : 'grid'}
      role="grid"
      tabIndex={0}
      aria-label={label}
      aria-rowcount={rows + 1}
      aria-activedescendant={active >= first && active < last ? `${id}${active}` : undefined}
      onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
      onKeyDown={key}
      onBlur={() => hover(null)}
      onPointerMove={(event) => hover(rowUnder(event))}
      onPointerLeave={() => hover(null)}
      onClick={(event) => {
        const position = rowUnder(event);
        if (position === null) return;
        setActive(position);
        onChoose?.(position, event.ctrlKey || event.metaKey || event.shiftKey);
      }}
      onDoubleClick={(event) => {
        const position = rowUnder(event);
        if (position !== null) onOpen?.(position);
      }}
    >
      <div className="sheet" style={{ minWidth: width, height: sheet + HEAD }}>
        <div className="head" role="row" aria-rowindex={1} style={line}>
          {columns.map((column) => {
            const isOrder = order?.column === column.key;
            return (
              <div
                key={column.key}
                role="columnheader"
                className={column.numeric ? 'numeric' : undefined}
                aria-sort={isOrder ? (order.descending ? 'descending' : 'ascending') : 'none'}
              >
                <button
                  type="button"
                  title={`Sort by ${column.label}`}
                  aria-label={column.label}
                  onClick={() =>
                    onOrder({
                      column: column.key,
                      descending: isOrder ? !order.descending : (column.largestFirst ?? false),
                    })
                  }
                >
                  <span>{column.head ?? column.label}</span>
                  {isOrder && <Icon name={order.descending ? 'down' : 'up'} />}
                </button>
              </div>
            );
          })}
        </div>
        {Array.from({ length: Math.max(0, last - first) }, (_, i) => {
          const position = first + i;
          return (
            <div
              key={position}
              id={`${id}${position}`}
              role="row"
              aria-rowindex={position + 2}
              aria-selected={isSelected?.(position)}
              className={position === active ? 'row active' : 'row'}
              data-position={position}
              style={{
                ...line,
                transform: `translateY(${HEAD + position * ROW - top + scrollTop}px)`,
              }}
            >
              {columns.map((column) => (
                <span key={column.key} role="gridcell" className={column.numeric ? 'numeric' : undefined}>
                  {cell(column.key, position)}
                </span>
              ))}
            </div>
          );
        })}
      </div>
      {rows === 0 && empty && <p className="nothing">{empty}</p>}
    </div>
  );
}
