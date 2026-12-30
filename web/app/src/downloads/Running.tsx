import { useState } from 'react';
import type { Job } from '@visualizair/sdk';
import { safeAddress } from './request';
import { Outside } from './Text';

/** The downloads that run or wait. */
export function Running({ jobs, onCancel }: { jobs: readonly Job[]; onCancel: (job: string) => void }) {
  return jobs.map((job) => <OneDownload key={job.id} job={job} onCancel={() => onCancel(job.id)} />);
}

function OneDownload({ job, onCancel }: { job: Job; onCancel: () => void }) {
  const [stops, setStops] = useState(false);
  const { title, source, state, progress, text, signIn } = job;
  return (
    <section className="importing" aria-label={title}>
      <h3>
        {title} <span className="hint">{source}</span>
      </h3>
      {signIn && (
        <div className="sign-in" role="alert">
          <SignIn {...signIn} />
          <p className="hint">
            It opens in a new tab. Come back to this one afterwards: the download goes on by itself. The next
            download may ask you again.
          </p>
        </div>
      )}
      <progress max={1} value={progress > 0 ? progress : undefined} aria-label="Progress of the download" />
      <p role="status">{text || (state === 'waiting' ? 'Waiting for its turn…' : 'Downloading…')}</p>
      <div>
        <button
          type="button"
          disabled={stops}
          onClick={() => {
            setStops(true);
            onCancel();
          }}
        >
          {stops ? 'Stopping…' : 'Cancel the download'}
        </button>
      </div>
    </section>
  );
}

/** What the source says, and the way to where the user signs in. The address is only for the link. */
export function SignIn({ url, text }: { url: string; text: string }) {
  const address = safeAddress(url);
  return (
    <>
      <p>{text}</p>
      {address ? (
        <Outside href={url} className="button primary">
          Sign in at {address.host}
        </Outside>
      ) : (
        <p className="mistake">
          The address for it is not safe, so this page does not open it. Cancel the download.
        </p>
      )}
    </>
  );
}
