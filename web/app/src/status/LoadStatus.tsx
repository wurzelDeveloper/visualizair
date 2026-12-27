import { useState } from 'react';
import type { LoadProgress, OpenDataset } from '@visualizair/sdk';
import { short } from '../format';
import { useViewer } from '../hooks';
import { Popover } from '../ui/Popover';
import { Segments } from '../ui/controls';

const BUDGETS = [5e6, 10e6, 20e6, 40e6];

/** How much of the data is on the map. Opens the limit for it. */
export function LoadStatus({ current, progress }: { current: OpenDataset; progress: LoadProgress | null }) {
  const viewer = useViewer();
  const [budget, setBudget] = useState(viewer.budget);
  if (!progress) return <div className="load-status">Loading the flights…</div>;
  const { fraction, limited, points, loaded } = progress;
  const loading = fraction < 1 && progress.error === null;
  const options = [...new Set([...BUDGETS, budget])].sort((a, b) => a - b);
  return (
    <div className="load-status" data-loading={loading}>
      {loading && (
        <progress value={fraction} max={1} aria-label="Loading the tracks">
          {Math.round(fraction * 100)} %
        </progress>
      )}
      <Popover
        label="How much of the data is shown"
        buttonClass="quiet"
        side="above"
        className="budget"
        button={
          loading ? (
            `Loading ${Math.floor(fraction * 100)} %`
          ) : (
            <>
              {limited && <span className="limited">Limited: </span>}
              {short(points)} points, {detailText(loaded)}
            </>
          )
        }
      >
        {() => (
          <>
            <h3>Points on the map</h3>
            <p>
              {limited
                ? 'The recording has more points than the limit allows. A shorter time window shows more detail, a higher limit needs more graphics memory.'
                : `All ${short(current.detail.points.raw)} recorded points fit within the limit, or are drawn as fine as the map needs.`}
            </p>
            <Segments
              label="Most points on the graphics card"
              value={String(budget)}
              options={options.map((value) => ({
                value: String(value),
                label: short(value).replace('.0', ''),
                title: `About ${Math.round((value * 24) / 1e6)} MB of graphics memory`,
              }))}
              onChange={(value) => {
                viewer.budget = Number(value);
                setBudget(Number(value));
              }}
            />
          </>
        )}
      </Popover>
      {progress.error && <span className="mistake">{progress.error}</span>}
    </div>
  );
}

function detailText(loaded: LoadProgress['loaded']): string {
  const levels = [
    loaded.raw > 0 && 'every position',
    loaded['5s'] > 0 && 'every 5 s',
    loaded['30s'] > 0 && 'every 30 s',
  ].filter((text) => text !== false);
  if (levels.length < 2) return levels[0] ?? 'none in this window';
  // The finest and the coarsest one: more is not of interest here.
  return `${levels[0]} to ${levels.at(-1)!.replace('every ', '')}`;
}
