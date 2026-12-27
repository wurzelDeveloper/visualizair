import { useState, type ReactNode } from 'react';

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

export function NoDatasets() {
  return (
    <Welcome title="No recording here yet">
      <p>Import your files once. They are cleaned, split into flights and stored in a folder.</p>
      <h3>1. Look at the files</h3>
      <Command text="visualizair inspect recordings/" />
      <p>This shows what was recognised, and asks if something is unclear, such as feet or metres.</p>
      <h3>2. Import them</h3>
      <Command text="visualizair import recordings/ --out my-area" />
      <p>
        OpenSky tables (CSV, Parquet) and adsb.lol archives work directly. For a worldwide archive, cut out
        your area with <code>--area west,south,east,north</code>.
      </p>
      <h3>3. Open it here</h3>
      <p>
        A dataset in the folder you started with appears on this page by itself. For another folder, use{' '}
        <code>visualizair serve FOLDER</code>.
      </p>
    </Welcome>
  );
}

export function NoAccess() {
  return (
    <Welcome title="This page needs its key">
      <p>
        Every start of the server creates a new address with a key in it, so that no other website can read
        your data. Open the address that <code>visualizair serve</code> printed in the terminal. It looks like
        this:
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
