import { Entries, Entry, Ramp } from '../colour/Legend';
import { useViewer } from '../hooks';
import { Icon } from '../ui/Icon';
import { useAnalyses, useCanRun } from './hooks';
import { resultLegends, staleText } from './legends';

/** What the colours of the results mean, above the legend of the tracks. */
export function ResultLegends() {
  const { analyses } = useViewer();
  const canRun = useCanRun();
  return resultLegends(useAnalyses()).map(({ shown, layer, legend }, i, all) => {
    const { by, title, unit, entries, ramp, missing } = legend;
    // Below the last legend of a result, once for all its layers.
    const isOutdated = shown.stale && !shown.follow && all[i + 1]?.shown !== shown;
    return (
      <section
        key={`${shown.analysis} ${layer.spec.id}`}
        className="legend"
        aria-label={`Colours of ${title}`}
      >
        {by !== null && (
          <header>
            <h2 title={title}>
              {title}
              {unit && <span className="unit"> {unit}</span>}
            </h2>
          </header>
        )}
        {ramp && <Ramp ramp={ramp} />}
        <Entries entries={entries} label={(text) => text} />
        {missing && (
          <ul className="entries">
            <Entry entry={missing} />
          </ul>
        )}
        {isOutdated && (
          <p className="outdated" role="status">
            <Icon name="warning" />
            <span>{staleText(shown)}</span>
            {canRun(shown) && (
              <button
                type="button"
                className="quiet"
                disabled={shown.job !== null}
                aria-label={`Run ${shown.title} again`}
                onClick={() => analyses.again(shown.analysis)}
              >
                {shown.job ? 'Calculating…' : 'Run again'}
              </button>
            )}
          </p>
        )}
      </section>
    );
  });
}
