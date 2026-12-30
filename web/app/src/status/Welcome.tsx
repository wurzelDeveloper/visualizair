import { useState, type ReactNode } from 'react';
import type { ImportSettings } from '@visualizair/sdk';

/** What fills the page while there is nothing to show on the map. */
export function Welcome({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="welcome">
      <div>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}

interface NoDatasetsProps {
  settings: ImportSettings;
  onImport: () => void;
  /** Null where there is nobody to download from. */
  onDownload: (() => void) | null;
  onExplore: () => void;
}

export function NoDatasets({ settings, onImport, onDownload, onExplore }: NoDatasetsProps) {
  const { enabled, reason, container } = settings;
  return (
    <Welcome title="No recording here yet">
      <p>
        Import your files once. They are cleaned, split into flights and stored in a folder. OpenSky tables
        (CSV, Parquet) and adsb.lol archives work directly.
        {onDownload && ' If you have no files yet, download flights of an area and a time that you choose.'}
      </p>
      <div className="ways">
        {enabled && (
          <button type="button" className="primary" onClick={onImport}>
            Choose files…
          </button>
        )}
        {onDownload && (
          <button type="button" className={enabled ? undefined : 'primary'} onClick={onDownload}>
            Download flights…
          </button>
        )}
        <button type="button" onClick={onExplore}>
          Explore airspaces
        </button>
      </div>
      <p className="hint">Airspaces, airports and procedures can be explored without any flights.</p>
      {!enabled && reason && <p>Importing files from this page is off: {reason}</p>}
      {container && (
        <p>
          The page finds them in <code>/import</code>: start the container with the folder of your recordings
          there, for example with <code>{'-v "${HOME}/recordings:/import:ro"'}</code>.
        </p>
      )}
      {(settings.example || !container) && <Example command={settings.example} />}
      {!container && <InTerminal />}
      <p>
        {container ? (
          <>
            A recording in <code>/data</code> appears on this page by itself.
          </>
        ) : (
          <>
            A recording in the folder you started with appears on this page by itself. For another folder, use{' '}
            <code>visualizair serve FOLDER</code>.
          </>
        )}
      </p>
    </Welcome>
  );
}

/** For whoever has no files yet. `command` is null if the package for it is not there. */
function Example({ command }: { command: string | null }) {
  return (
    <>
      <h3>No files at hand?</h3>
      <p>
        {command === null && (
          <>
            Install the package <code>visualizair-testdata</code>.{' '}
          </>
        )}
        This command in a terminal makes a small invented day over northern Germany, without the internet:
      </p>
      <Command text={command ?? 'visualizair testdata example'} />
    </>
  );
}

function InTerminal() {
  return (
    <>
      <h3>Importing in a terminal</h3>
      <Command text="visualizair inspect recordings/" />
      <p>This shows what was recognised, and asks if something is unclear, such as feet or metres.</p>
      <Command text="visualizair import recordings/ --out my-area" />
      <p>
        For a worldwide archive, cut out your area with <code>--area west,south,east,north</code>.
      </p>
    </>
  );
}

export function NoAccess() {
  return (
    <Welcome title="This page needs its key">
      <p>
        Every start of the server creates a new address with a key in it, so that no other website can read
        your data. Open the address that <code>visualizair serve</code> printed in the terminal. For a
        container, <code>docker logs</code> shows it. It looks like this:
      </p>
      <Command text={`${location.origin}/?token=…`} plain />
    </Welcome>
  );
}

function Command({ text, plain = false }: { text: string; plain?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <p className="command">
      <code>{text}</code>
      {!plain && (
        <button
          type="button"
          className="quiet"
          onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      )}
    </p>
  );
}
