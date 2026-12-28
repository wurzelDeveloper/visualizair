import { useEffect, useLayoutEffect, useRef } from 'react';
import type { AnalysisResult, ChartSpec, ShownResult, TableInfo } from '@visualizair/sdk';
import { plural } from '../format';
import { useInset, useSetting } from '../hooks';
import { IconButton } from '../ui/controls';
import { Chart } from './Chart';
import { TableExport } from './Exports';
import { useAnalyses, useLargeView, type LargeView } from './hooks';
import { TableHints } from './ResultCard';
import { ResultGrid } from './ResultGrid';
import { useResultTable } from './useResultTable';

/** In percent of the map, until the user changes it. */
export const DRAWER_HEIGHT = 45;
const LOWEST = 20;
const HIGHEST = 85;

/** A table or chart in full width below the map, so that both can be read together. */
export function Drawer() {
  const { view, open } = useLargeView();
  const shown = useAnalyses().find(({ analysis }) => analysis === view?.analysis);
  // Closed for good when its analysis is closed, not only until the next one.
  useEffect(() => {
    if (view && !shown) open(null);
  }, [view, shown, open]);
  const { result } = shown ?? {};
  if (!view || !shown || !result) return null;
  const item = result.info[view.kind === 'table' ? 'tables' : 'charts'][view.index];
  return item ? <OpenDrawer view={view} shown={shown} result={result} item={item} /> : null;
}

interface OpenDrawerProps {
  view: LargeView;
  shown: ShownResult;
  result: AnalysisResult;
  item: TableInfo | ChartSpec;
}

function OpenDrawer({ view, shown, result, item }: OpenDrawerProps) {
  const { title: analysis } = shown;
  const { open } = useLargeView();
  const panel = useRef<HTMLElement>(null);
  const [height, setHeight] = useSetting('drawerHeight', DRAWER_HEIGHT);
  useInset('bottom', panel, height);
  // Legends and buttons on the map move up with it.
  useEffect(() => {
    const stage = panel.current!.closest<HTMLElement>('.stage')!;
    stage.style.setProperty('--drawer-height', `${height}%`);
    return () => void stage.style.removeProperty('--drawer-height');
  }, [height]);
  // The keyboard goes on in the drawer, and afterwards where it was opened. A later effect would find it gone already.
  useLayoutEffect(() => {
    const opener = document.activeElement;
    const section = panel.current!;
    section.focus();
    return () => {
      if (section.contains(document.activeElement) && opener instanceof HTMLElement) opener.focus();
    };
  }, []);
  const title = item.title || analysis;
  return (
    <section
      ref={panel}
      className="drawer"
      tabIndex={-1}
      aria-label={title}
      style={{ height: `${height}%` }}
      onKeyDown={(event) => {
        // A menu in it comes first, and the browser closes that.
        if (event.key !== 'Escape' || document.querySelector(':popover-open')) return;
        event.stopPropagation();
        open(null);
      }}
    >
      <Grip height={height} onChange={setHeight} />
      <header>
        <h2>{title}</h2>
        <span className="hint">
          {title !== analysis && analysis}
          {'rows' in item && ` · ${plural(item.rows, 'row')}`}
        </span>
        <span className="spacer" />
        {'rows' in item && <TableExport result={result} table={item.name} />}
        <IconButton icon="close" label="Close" onClick={() => open(null)} />
      </header>
      {view.kind === 'table' ? (
        <LargeTable key={view.index} shown={shown} result={result} index={view.index} />
      ) : (
        <Chart key={view.index} result={result} index={view.index} large />
      )}
    </section>
  );
}

function LargeTable({ shown, result, index }: { shown: ShownResult; result: AnalysisResult; index: number }) {
  const info = result.info.tables[index]!;
  const { table, problem } = useResultTable(result, info.name);
  if (problem) return <p className="mistake">{problem}</p>;
  if (!table) return null;
  return (
    <>
      <ResultGrid shown={shown} table={table} />
      <TableHints info={info} layers={shown.layers} shown={table.numRows} />
    </>
  );
}

function Grip({ height, onChange }: { height: number; onChange: (height: number) => void }) {
  const set = (next: number) => onChange(Math.round(Math.min(HIGHEST, Math.max(LOWEST, next))));
  return (
    <div
      className="grip"
      role="separator"
      aria-orientation="horizontal"
      aria-label="Height of the table"
      aria-valuemin={LOWEST}
      aria-valuemax={HIGHEST}
      aria-valuenow={height}
      tabIndex={0}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        event.preventDefault();
      }}
      onPointerMove={(event) => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
        const { top, height } = event.currentTarget.closest('.stage')!.getBoundingClientRect();
        set(100 - ((event.clientY - top) / height) * 100);
      }}
      onKeyDown={(event) => {
        if (event.key === 'ArrowUp') set(height + 5);
        if (event.key === 'ArrowDown') set(height - 5);
      }}
    />
  );
}
