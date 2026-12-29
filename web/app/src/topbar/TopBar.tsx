import type { DatasetSummary, OpenDataset } from '@visualizair/sdk';
import { count } from '../format';
import { useSelect, useStateKey, useViewer } from '../hooks';
import { PictureMenu } from '../picture/PictureMenu';
import { period } from '../time';
import { IconButton, Segments } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { Popover } from '../ui/Popover';
import { ViewsMenu } from './ViewsMenu';
import './topbar.css';

interface TopBarProps {
  datasets: DatasetSummary[];
  current: OpenDataset | null;
  sidebar: boolean;
  onSidebar: () => void;
  onOpen: (id: string) => void;
  onHelp: () => void;
  onNotice: (text: string) => void;
  /** Null where importing is off. */
  onImport: (() => void) | null;
  /** 0 to 1 while an import runs. */
  importing: number | null;
  onExport: () => void;
  /** 0 to 1 while an export runs. */
  exporting: number | null;
}

export function TopBar(props: TopBarProps) {
  const { datasets, current, sidebar, onSidebar, onOpen, onHelp, onNotice } = props;
  const { onImport, importing, onExport, exporting } = props;
  const viewer = useViewer();
  return (
    <header className="topbar">
      {current && <IconButton icon="panel" label="Side panel" aria-pressed={sidebar} onClick={onSidebar} />}
      <h1>
        visualiz<span>AIR</span>
      </h1>
      {current && <DatasetMenu datasets={datasets} current={current} onOpen={onOpen} onImport={onImport} />}
      {importing !== null && (
        <button type="button" className="quiet" onClick={onImport ?? undefined}>
          Importing {Math.floor(importing * 100)} %
        </button>
      )}
      {current && exporting !== null && (
        <button type="button" className="quiet" onClick={onExport}>
          Exporting {Math.floor(exporting * 100)} %
        </button>
      )}
      <span className="spacer" />
      {current && (
        <>
          <Dimensions />
          <div className="group">
            <ViewsMenu dataset={current.detail.id} onNotice={onNotice} />
            <IconButton
              icon="fit"
              label="Show the whole area"
              shortcut="F"
              onClick={() => viewer.fitDataset()}
            />
            <PictureMenu current={current} onNotice={onNotice} />
          </div>
        </>
      )}
      <div className="group">
        <ThemeMenu />
        <IconButton icon="help" label="Help and keys" shortcut="?" onClick={onHelp} />
      </div>
    </header>
  );
}

function DatasetMenu(
  props: Pick<TopBarProps, 'datasets' | 'onOpen' | 'onImport'> & { current: OpenDataset },
) {
  const { datasets, current, onOpen, onImport } = props;
  const { title, start, end, id } = current.detail;
  const times = <span className="period">{period(start, end)}</span>;
  if (datasets.length < 2 && !onImport)
    return (
      <p className="dataset">
        <span className="title">{title}</span>
        {times}
      </p>
    );
  return (
    <Popover
      label={`Dataset: ${title}. Open another one`}
      title="Open or import a dataset"
      buttonClass="dataset quiet"
      button={
        <>
          <span className="title">{title}</span>
          {times}
          <Icon name="down" />
        </>
      }
      className="dataset-menu"
    >
      {(close) => (
        <>
          <ul>
            {datasets.map((entry) => (
              <li key={entry.id}>
                <button
                  type="button"
                  aria-current={entry.id === id}
                  onClick={() => {
                    close();
                    if (entry.id !== id) onOpen(entry.id);
                  }}
                >
                  <span className="title">{entry.title}</span>
                  <span className="hint">
                    {period(entry.start, entry.end)}, {count(entry.flights)} flights
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {onImport && (
            <button
              type="button"
              className="quiet import-more"
              onClick={() => {
                close();
                onImport();
              }}
            >
              <Icon name="plus" />
              Import files…
            </button>
          )}
        </>
      )}
    </Popover>
  );
}

const MOST_EXAGGERATED = 50;

function Dimensions() {
  const viewer = useViewer();
  const view = useStateKey('view');
  return (
    <div className="group">
      {view.mode === '3d' && (
        <label className="exaggeration" title="How much altitudes are stretched">
          <span>Altitude</span>
          <input
            type="range"
            min={1}
            max={MOST_EXAGGERATED}
            value={view.exaggeration}
            aria-label="Exaggeration of the altitude"
            aria-valuetext={`${view.exaggeration} times`}
            onChange={(event) =>
              viewer.store.set({ view: { ...view, exaggeration: event.target.valueAsNumber } })
            }
          />
          <output>×{view.exaggeration}</output>
        </label>
      )}
      <Segments
        label="Map view"
        value={view.mode}
        options={[
          { value: '2d', label: '2D', title: 'From above (2)' },
          { value: '3d', label: '3D', title: 'Tilted, with altitude (3)' },
        ]}
        onChange={(mode) => viewer.store.set({ view: { ...view, mode } })}
      />
    </div>
  );
}

const THEMES = [
  { value: 'auto', label: 'Like the system' },
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
] as const;

function ThemeMenu() {
  const viewer = useViewer();
  const theme = useSelect('theme', (state) => state.theme);
  return (
    <Popover
      label="Dark or light"
      buttonClass="icon-button"
      button={<Icon name="sun" />}
      align="end"
      className="menu"
    >
      {(close) => (
        <ul>
          {THEMES.map(({ value, label }) => (
            <li key={value}>
              <button
                type="button"
                aria-current={value === theme}
                onClick={() => {
                  viewer.store.set({ theme: value });
                  close();
                }}
              >
                {label}
                {value === theme && <Icon name="check" />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Popover>
  );
}
