import type { AeroSetInfo } from '@visualizair/sdk';
import { useSetting, useStateKey } from '../hooks';
import { Resizer, SIDEBAR_WIDTH } from '../Sidebar';
import { AirspacePanel } from './AirspacePanel';
import { shownSets } from './sets';
import { useAero } from './useAero';
import type { AeroWork } from './useAeroWork';
import '../sidebar.css';

interface AirspaceSidebarProps {
  work: AeroWork;
  onAddFile: ((replace?: AeroSetInfo) => void) | null;
}

/** The side panel without a recording: nothing about flights, so there is nothing to choose between. */
export function AirspaceSidebar({ work, onAddFile }: AirspaceSidebarProps) {
  const [width, setWidth] = useSetting('sidebarWidth', SIDEBAR_WIDTH);
  return (
    <aside className="sidebar" aria-label="Airspaces" style={{ width }}>
      <div className="tab-content">
        <AirspacePanel current={null} work={work} onAddFile={onAddFile} />
      </div>
      <Resizer width={width} onChange={setWidth} />
    </aside>
  );
}

interface NoAirspacesProps {
  work: AeroWork;
  canAddFile: boolean;
  /** Null while the panel is open. */
  onOpenPanel: (() => void) | null;
}

/** On a map without any aeronautical data: what to do. */
export function NoAirspaces({ work, canAddFile, onOpenPanel }: NoAirspacesProps) {
  const { answer } = useAero();
  const view = useStateKey('aero');
  const hasPlaces = view.airports || view.runways;
  if (!answer || work.job || hasPlaces || shownSets(answer, view).length > 0) return null;
  const canDownload = answer.online && answer.sources.length > 0;
  return (
    <div className="empty-map" role="status">
      {answer.sets.length > 0 ? (
        <p>No airspaces are switched on. Tick a country or a file in the side panel.</p>
      ) : canDownload ? (
        <p>
          There are no airspaces on this computer yet. Choose a country in the side panel and download it
          {canAddFile && ', or add a file of your own'}.
        </p>
      ) : (
        <p>
          There are no airspaces on this computer yet.
          {canAddFile && ' Add a file of your own in the side panel.'}
        </p>
      )}
      {onOpenPanel && (
        <button type="button" onClick={onOpenPanel}>
          {answer.sets.length > 0 ? 'Open the side panel' : canDownload ? 'Choose a country' : 'Add a file'}
        </button>
      )}
    </div>
  );
}
