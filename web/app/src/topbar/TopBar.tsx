import type { DatasetSummary, Job, OpenDataset } from '@visualizair/sdk';
import { AIRSPACE_ONLY } from '../airspace/words';
import { count } from '../format';
import { usePlace, useSelect, useStateKey, useViewer } from '../hooks';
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
  /** There is something to choose from. */
  hasMenu: boolean;
  sidebar: boolean;
  onSidebar: () => void;
  onOpen: (id: string) => void;
  /** Shows the airspaces without a recording. */
  onExplore: () => void;
  onHelp: () => void;
  onNotice: (text: string) => void;
  /** Null where importing is off. */
  onImport: (() => void) | null;
  /** 0 to 1 while an import runs. */
  importing: number | null;
  /** Null where there is nobody to download from. */
  onDownload: (() => void) | null;
  /** Those that run or wait. */
  downloads: readonly Job[];
  onExport: () => void;
  /** 0 to 1 while an export runs. */
  exporting: number | null;
}

export function TopBar(props: TopBarProps) {
  const { datasets, current, hasMenu, sidebar, onSidebar, onOpen, onExplore, onHelp, onNotice } = props;
  const { onImport, importing, onDownload, downloads, onExport, exporting } = props;
  const viewer = useViewer();
  const place = usePlace();
  return (
    <header className="topbar">
      {place && <IconButton icon="panel" label="Side panel" aria-pressed={sidebar} onClick={onSidebar} />}
      <h1>
        visualiz<span>AIR</span>
      </h1>
      {hasMenu && <DatasetMenu {...{ datasets, current, onOpen, onExplore, onImport, onDownload }} />}
      {importing !== null && (
        <button type="button" className="quiet" onClick={onImport ?? undefined}>
          Importing {Math.floor(importing * 100)} %
        </button>
      )}
      {downloads.length > 0 && <DownloadButton jobs={downloads} onClick={onDownload ?? undefined} />}
      {current && exporting !== null && (
        <button type="button" className="quiet" onClick={onExport}>
          Exporting {Math.floor(exporting * 100)} %
        </button>
      )}
      <span className="spacer" />
      {place && (
        <>
          <Dimensions />
          <div className="group">
            <ViewsMenu dataset={current?.detail.id ?? null} onNotice={onNotice} />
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

/** The first one speaks for all, unless one of them needs the user. A small window has no room for all words. */
function DownloadButton({ jobs, onClick }: { jobs: readonly Job[]; onClick: (() => void) | undefined }) {
  const { state, progress } = jobs.find((job) => job.state === 'running') ?? jobs[0]!;
  const others = jobs.length > 1 ? `, ${jobs.length - 1} more` : '';
  const [before, text, after] = jobs.some(({ signIn }) => signIn !== null)
    ? ['', 'Sign in', ' to download']
    : state === 'waiting' && progress === 0
      ? ['Download ', 'waits', others]
      : ['Downloading ', `${Math.floor(progress * 100)} %`, others];
  return (
    <button
      type="button"
      className="quiet"
      title="Show the download"
      aria-label={before + text + after}
      onClick={onClick}
    >
      <span>
        <span className="wide-only">{before}</span>
        {text}
        <span className="wide-only">{after}</span>
      </span>
    </button>
  );
}

type DatasetMenuProps = Pick<
  TopBarProps,
  'datasets' | 'current' | 'onOpen' | 'onExplore' | 'onImport' | 'onDownload'
>;

/** What is open, and everything else that can be. */
function DatasetMenu(props: DatasetMenuProps) {
  const { datasets, current, onOpen, onExplore, onImport, onDownload } = props;
  const isAlone = usePlace() === 'airspace';
  const { id, title, start, end } = current?.detail ?? {};
  return (
    <Popover
      label={
        title
          ? `Dataset: ${title}. Open another one`
          : `${isAlone ? AIRSPACE_ONLY : 'Nothing is open'}. Open a recording`
      }
      title={
        onDownload
          ? 'Open, import or download a dataset'
          : onImport
            ? 'Open or import a dataset'
            : 'Open another dataset'
      }
      buttonClass="dataset quiet"
      button={
        <>
          <span className="title">{title ?? (isAlone ? AIRSPACE_ONLY : 'Open a recording')}</span>
          {start !== undefined && end !== undefined && <span className="period">{period(start, end)}</span>}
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
            {datasets.length === 0 && <li className="hint nothing">There is no recording here yet.</li>}
            <li className="apart">
              <button
                type="button"
                aria-current={isAlone}
                onClick={() => {
                  close();
                  if (!isAlone) onExplore();
                }}
              >
                <span className="title">{AIRSPACE_ONLY}</span>
                <span className="hint">No flights, only airspaces and procedures</span>
              </button>
            </li>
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
          {onDownload && (
            <button
              type="button"
              className="quiet import-more"
              onClick={() => {
                close();
                onDownload();
              }}
            >
              <Icon name="download" />
              Download flights…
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
