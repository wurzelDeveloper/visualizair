import { ApiError, type ImportSettings } from '@visualizair/sdk';
import { useMediaQuery, useSetting } from '../hooks';
import type { Places } from '../remember/usePlaces';
import { SIDEBAR_WIDTH } from '../Sidebar';
import { ROOMY } from '../styles/sizes';
import { NoAccess, NoDatasets, Welcome } from './Welcome';

interface StartProps {
  places: Places;
  settings: ImportSettings;
  onImport: () => void;
  /** Null where there is nobody to download from. */
  onDownload: (() => void) | null;
}

/** What stands in the place of the map while nothing is open. */
export function Start({ places, settings, onImport, onDownload }: StartProps) {
  const { datasets, problem, opening, retry, explore } = places;
  if (datasets.state === 'failed') return <Failure error={datasets.error} onRetry={retry} />;
  if (problem !== null)
    return (
      <Welcome title="The recording could not be opened">
        <p>{problem}</p>
        <p>The menu in the bar at the top has all recordings of this server.</p>
        <button type="button" onClick={retry}>
          Try again
        </button>
      </Welcome>
    );
  if (datasets.state === 'ready' && datasets.list.length === 0 && opening === null)
    return <NoDatasets {...{ settings, onImport, onDownload }} onExplore={explore} />;
  return (
    <p className="opening" role="status">
      {opening === 'airspace' ? 'Opening the airspaces…' : 'Opening the recording…'}
    </p>
  );
}

/** Takes the room of the panels while something is opened, so that the first view fits what stays of the map. */
export function Reserved({ opening }: { opening: 'recording' | 'airspace' }) {
  const [width] = useSetting('sidebarWidth', SIDEBAR_WIDTH);
  const roomy = useMediaQuery(ROOMY);
  return (
    <>
      {roomy && <div className="sidebar" style={{ width }} />}
      {opening === 'recording' && (
        <div className="timeline">
          <div className="timeline-bar" />
          <div className="timeline-plot" />
        </div>
      )}
    </>
  );
}

/** Why there is no page to show, and what to do. */
export function Failure({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (!(error instanceof ApiError))
    return (
      <Welcome title="The map could not start">
        <p>{error instanceof Error ? error.message : String(error)}</p>
        <p>It needs a browser with WebGL 2 and graphics acceleration switched on.</p>
      </Welcome>
    );
  if (error.status === 401 || error.status === 403) return <NoAccess />;
  return (
    <Welcome title={error.status === 0 ? 'No connection to the server' : 'The server has a problem'}>
      <p>{error.message}</p>
      <button type="button" onClick={onRetry}>
        Try again
      </button>
    </Welcome>
  );
}
