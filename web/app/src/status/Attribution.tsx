import type { DatasetDetail, SourceInfo } from '@visualizair/sdk';
import { aeroSourceText, shownSets, titleWithSource } from '../airspace/sets';
import { useAero } from '../airspace/useAero';
import { useStateKey, useViewer } from '../hooks';
import { Popover } from '../ui/Popover';

/** Source and licence of the data, always in sight. Some licences are whole sentences: a click shows all of them. */
export function Attribution({ detail }: { detail: DatasetDetail }) {
  const hasBundledMap = useViewer().foreignMap === null;
  const { answer } = useAero();
  const view = useStateKey('aero');
  const { sources } = detail;
  const aeroText = aeroSourceText(answer, view);
  return (
    <div className="attribution">
      <Popover
        label="Source and licence of the data"
        buttonClass="quiet"
        className="sources"
        align="end"
        side="above"
        button={<span>{[dataText(detail), aeroText].filter(Boolean).join('. ')}</span>}
      >
        {() => (
          <>
            {sources.map((source, i) => (
              <Source key={i} source={source} />
            ))}
            {sources.length === 0 && <p>The import did not state where the data comes from.</p>}
            {shownSets(answer, view).map((set) => (
              <Source
                key={set.id}
                terms={set.terms}
                source={{
                  name: `Airspaces: ${titleWithSource(set, answer!)}`,
                  licence: set.licence,
                  attribution: set.attribution,
                  url: answer!.sources.find(({ id }) => id === set.source)?.url ?? null,
                }}
              />
            ))}
            {(view.airports || view.runways) && (
              <>
                <h3>Airports and runways</h3>
                <p>OurAirports, public domain</p>
              </>
            )}
            <h3>Background map</h3>
            <p>
              {hasBundledMap ? 'Natural Earth, public domain' : 'Named in the upper left corner of the map.'}
            </p>
          </>
        )}
      </Popover>
      {hasBundledMap && <span className="map-source">Map: Natural Earth</span>}
    </div>
  );
}

/** "Data: adsb.lol (ODbL-1.0)" */
function dataText({ sources }: DatasetDetail): string {
  const summary = sources.map(
    ({ name, licence }) => `${name ?? 'unnamed source'} (${licence ?? 'licence not stated'})`,
  );
  return `Data: ${summary.length > 0 ? summary.join(', ') : 'source not stated'}`;
}

/** Everything that has to be named, for a picture that leaves the page. */
export function sourceText(detail: DatasetDetail, aero: string, foreignMap: string | null): string {
  return `${[dataText(detail), aero].filter(Boolean).join('. ')}. Map: ${foreignMap === null ? 'Natural Earth' : foreignMap || 'source not stated'}`;
}

function Source({ source, terms = null }: { source: SourceInfo; terms?: string | null }) {
  const { name, licence, attribution, url } = source;
  return (
    <>
      <h3>{name ?? 'Unnamed source'}</h3>
      <p>
        {licence ??
          (terms ? `Terms of use: ${terms}` : 'The licence is not stated. Ask before you pass anything on.')}
      </p>
      {attribution && <p className="hint">{attribution}</p>}
      {url && /^https?:\/\//.test(url) && (
        <p>
          <a href={url} target="_blank" rel="noreferrer">
            {url}
          </a>
        </p>
      )}
    </>
  );
}
