import { useEffect, useState } from 'react';
import type { AnalysisResult, ResultTable } from '@visualizair/sdk';

interface Loaded {
  table: ResultTable | null;
  problem: string | null;
}

/** A table of a result. The one from before stays until the new one has arrived. */
export function useResultTable(result: AnalysisResult, name: string): Loaded {
  const [loaded, setLoaded] = useState<Loaded>({ table: null, problem: null });
  useEffect(() => {
    let left = false;
    result.table(name).then(
      (table) => !left && setLoaded({ table, problem: null }),
      (error: unknown) =>
        !left && setLoaded({ table: null, problem: error instanceof Error ? error.message : String(error) }),
    );
    return () => {
      left = true;
    };
  }, [result, name]);
  return loaded;
}
