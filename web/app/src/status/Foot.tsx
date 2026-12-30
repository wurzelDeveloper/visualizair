import { useMemo, useRef, useState } from 'react';
import { legend, type LoadProgress, type OpenDataset, type StyleAnswer } from '@visualizair/sdk';
import { AirspaceLegend, PointLegend, ProcedureLegend } from '../airspace/AirspaceLegend';
import { ResultLegends } from '../analyses/ResultLegends';
import { Legend } from '../colour/Legend';
import type { Look } from '../colour/useLook';
import { useShown } from '../filters/FlightCount';
import { useAttributes } from '../filters/useAttributes';
import { useCorner, usePlace, useServices, useStateKey, useViewerEvent } from '../hooks';
import { Attribution } from './Attribution';
import { EmptyMap } from './EmptyMap';
import { LoadStatus } from './LoadStatus';

interface FootProps {
  /** Null: the airspaces alone. */
  current: OpenDataset | null;
  bare: boolean;
  drawing: boolean;
  look: Look;
  hasCard: boolean;
}

/** What lies on the lower edge of the map, and in its middle if it has no flights. */
export function Foot({ current, bare, drawing, look, hasCard }: FootProps) {
  const place = usePlace();
  const foot = useRef<HTMLDivElement>(null);
  useCorner(foot, hasCard);
  // Here and not in LoadStatus: the first message comes before there is anything to show.
  const [progress, setProgress] = useState<LoadProgress | null>(null);
  // During playback it comes with every step of the clock and mostly says the same again.
  useViewerEvent('progress', (next) => setProgress((old) => (isSame(old, next) ? old : next)));
  if (!place) return null;
  const loading = !progress || (progress.fraction < 1 && progress.error === null);
  return (
    <>
      {current && !bare && !drawing && <EmptyMap current={current} loading={loading} />}
      <div className="stage-foot" ref={foot}>
        {!bare && (
          <div className="legends">
            {current && <ResultLegends />}
            <ProcedureLegend />
            <PointLegend />
            <AirspaceLegend />
            {current && <LegendOnMap answer={look.answer} look={look.count} current={current} />}
          </div>
        )}
        <div>
          {current && !bare && <LoadStatus current={current} progress={progress} />}
          <Attribution detail={current?.detail ?? null} />
        </div>
      </div>
    </>
  );
}

const isSame = (a: LoadProgress | null, b: LoadProgress) => JSON.stringify(a) === JSON.stringify(b);

interface LegendOnMapProps {
  answer: StyleAnswer | null;
  look: number;
  current: OpenDataset;
}

function LegendOnMap({ answer, look, current }: LegendOnMapProps) {
  const { viewer } = useServices();
  const overrides = useStateKey('style');
  const { flights } = current;
  const shown = useShown();
  // Labels come and change without any change of the look.
  useAttributes();
  const { paint } = viewer;
  const model = useMemo(
    () => answer && legend(answer[viewer.mode], overrides, flights, shown, paint),
    // `look` stands for the mode.
    [answer, viewer, look, overrides, flights, shown, paint],
  );
  return model && <Legend model={model} current={current} />;
}
