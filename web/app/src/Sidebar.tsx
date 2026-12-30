import { useEffect, useRef, useState, type RefObject } from 'react';
import { visibleFlights, type AeroSetInfo, type OpenDataset } from '@visualizair/sdk';
import { AirspacePanel } from './airspace/AirspacePanel';
import type { AeroWork } from './airspace/useAeroWork';
import { AnalysesPanel } from './analyses/AnalysesPanel';
import { FilterPanel } from './filters/FilterPanel';
import { NO_FILTER, setFilter } from './filters/filterState';
import { FlightCount } from './filters/FlightCount';
import { useChips } from './filters/useChips';
import { FlightTablePanel } from './flights/FlightTable';
import { useCurrent, useSetting, useStateKey, useViewer } from './hooks';
import { LabelsPanel } from './labels/LabelsPanel';
import { Icon } from './ui/Icon';
import './sidebar.css';

/** In pixels, until the user changes it. */
export const SIDEBAR_WIDTH = 360;
const NARROWEST = 280;
const WIDEST = 760;

const TABS = ['filters', 'flights', 'labels', 'airspace', 'analyses'] as const;
export type Tab = (typeof TABS)[number];

interface SidebarProps {
  current: OpenDataset;
  tab: Tab;
  onTab: (tab: Tab) => void;
  search: RefObject<HTMLInputElement | null>;
  onDraw: () => void;
  onExport: () => void;
  onNotice: (text: string) => void;
  aeroWork: AeroWork;
  /** Null if no files can be chosen on this server. */
  onAddAero: ((replace?: AeroSetInfo) => void) | null;
}

/** What is looked for (always visible) and below it either more filters or the flights found. */
export function Sidebar(props: SidebarProps) {
  const { current, tab, onTab, search, onDraw, onExport, onNotice, aeroWork, onAddAero } = props;
  const [width, setWidth] = useSetting('sidebarWidth', SIDEBAR_WIDTH);
  const [visited, setVisited] = useState(false);
  useEffect(() => {
    if (tab === 'analyses') setVisited(true);
  }, [tab]);
  return (
    <aside
      className="sidebar"
      aria-label="Flights, filters, labels, airspaces and analyses"
      style={{ width }}
    >
      <div className="search-area">
        <Search input={search} />
        <Chips current={current} />
        <FlightCount current={current} onExport={onExport} />
      </div>
      <div className="tabs" role="tablist" aria-label="Side panel">
        <TabButton tab="filters" active={tab} onChange={onTab}>
          Filters
        </TabButton>
        <TabButton tab="flights" active={tab} onChange={onTab}>
          Flights
        </TabButton>
        <TabButton tab="labels" active={tab} onChange={onTab}>
          Labels
        </TabButton>
        <TabButton tab="airspace" active={tab} onChange={onTab}>
          Airspace
        </TabButton>
        <TabButton tab="analyses" active={tab} onChange={onTab}>
          Analyses
        </TabButton>
      </div>
      <div className="tab-content" role="tabpanel" id="sidebar-content" aria-labelledby={`tab-${tab}`}>
        {tab === 'filters' && <FilterPanel current={current} onDraw={onDraw} />}
        {/* A new table for a new dataset: scroll position and sorting belong to the old one. */}
        {tab === 'flights' && <FlightTablePanel key={current.detail.id} current={current} />}
        {tab === 'labels' && <LabelsPanel current={current} onNotice={onNotice} />}
        {tab === 'airspace' && <AirspacePanel current={current} work={aeroWork} onAddFile={onAddAero} />}
        {/* Stays once it was open: a panel of a plugin would lose what was done in it. */}
        {(tab === 'analyses' || visited) && (
          <div className="kept" hidden={tab !== 'analyses'}>
            <AnalysesPanel />
          </div>
        )}
      </div>
      <Resizer width={width} onChange={setWidth} />
    </aside>
  );
}

function TabButton(props: { tab: Tab; active: Tab; onChange: (tab: Tab) => void; children: string }) {
  const { tab, active, onChange, children } = props;
  return (
    <button
      type="button"
      role="tab"
      id={`tab-${tab}`}
      aria-selected={tab === active}
      aria-controls="sidebar-content"
      tabIndex={tab === active ? 0 : -1}
      onClick={() => onChange(tab)}
      onKeyDown={(event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        const by = event.key === 'ArrowLeft' ? -1 : 1;
        const other = TABS[(TABS.indexOf(tab) + by + TABS.length) % TABS.length]!;
        onChange(other);
        document.getElementById(`tab-${other}`)?.focus();
      }}
    >
      {children}
    </button>
  );
}

function Search({ input }: { input: RefObject<HTMLInputElement | null> }) {
  const viewer = useViewer();
  const { text } = useStateKey('filter');
  const flights = useCurrent()?.flights;
  // The first search prepares the texts of all flights. Done now, while nobody waits for it, so that the first key
  // is as fast as the others.
  useEffect(() => {
    if (!flights) return;
    const timer = setTimeout(() => visibleFlights(flights, { ...NO_FILTER, text: ' x' }, null), 300);
    return () => clearTimeout(timer);
  }, [flights]);
  return (
    <input
      ref={input}
      type="search"
      className="search"
      aria-label="Search flights"
      aria-keyshortcuts="/"
      placeholder="Callsign, address, registration, type"
      title="Several words have to match together. * stands for any text: DLH*"
      spellCheck={false}
      autoComplete="off"
      value={text}
      onChange={(event) => setFilter(viewer, { text: event.target.value })}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && text === '') event.currentTarget.blur();
      }}
    />
  );
}

function Chips({ current }: { current: OpenDataset }) {
  const viewer = useViewer();
  const list = useChips(current);
  if (list.length === 0) return null;
  return (
    <ul className="chips" aria-label="Active filters">
      {list.map((chip) => (
        <li key={chip.key}>
          <button
            type="button"
            className={chip.idle ? 'idle' : undefined}
            title={`Remove: ${chip.text}${chip.idle ? `. ${chip.idle}` : ''}`}
            onClick={() => chip.remove(viewer)}
          >
            {chip.idle && <Icon name="warning" />}
            <span>{chip.text}</span>
            <Icon name="close" />
            <span className="visually-hidden">, remove</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function Resizer({ width, onChange }: { width: number; onChange: (width: number) => void }) {
  const grabbed = useRef(0);
  const [dragging, setDragging] = useState(false);
  const set = (next: number) => onChange(Math.min(WIDEST, Math.max(NARROWEST, Math.round(next))));
  return (
    <div
      className={dragging ? 'resizer dragging' : 'resizer'}
      role="separator"
      aria-orientation="vertical"
      aria-label="Width of the side panel"
      aria-valuemin={NARROWEST}
      aria-valuemax={WIDEST}
      aria-valuenow={width}
      tabIndex={0}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        grabbed.current = event.clientX - width;
        setDragging(true);
        event.preventDefault();
      }}
      onPointerMove={(event) => dragging && set(event.clientX - grabbed.current)}
      onPointerUp={() => setDragging(false)}
      onPointerCancel={() => setDragging(false)}
      onKeyDown={(event) => {
        if (event.key === 'ArrowLeft') set(width - 20);
        if (event.key === 'ArrowRight') set(width + 20);
      }}
    />
  );
}
