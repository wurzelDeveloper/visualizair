import type { DatasetDetail } from '@visualizair/sdk';

/** "Data: adsb.lol (ODbL-1.0)" */
export function dataText({ sources }: Pick<DatasetDetail, 'sources'>): string {
  const summary = sources.map(
    ({ name, licence }) => `${name ?? 'unnamed source'} (${licence ?? 'licence not stated'})`,
  );
  return `Data: ${summary.length > 0 ? summary.join(', ') : 'source not stated'}`;
}
