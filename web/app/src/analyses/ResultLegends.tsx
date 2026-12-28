import { Entries, Entry, Ramp } from '../colour/Legend';
import { useAnalyses } from './hooks';
import { resultLegends } from './legends';

/** What the colours of the results mean, above the legend of the tracks. */
export function ResultLegends() {
  return resultLegends(useAnalyses()).map(({ shown, layer, legend }) => {
    const { by, title, unit, entries, ramp, missing } = legend;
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
      </section>
    );
  });
}
