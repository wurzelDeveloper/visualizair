import { useContext, useMemo } from 'react';
import { labelColors, type LabelColumnInfo } from '@visualizair/sdk';
import { LookContext, useViewer } from '../hooks';

/** The colours of the values, the same as on the map. */
export function useLabelColors(
  column: Pick<LabelColumnInfo, 'kind' | 'values'>,
): Map<string | boolean, string> {
  const viewer = useViewer();
  const look = useContext(LookContext);
  const { kind, values } = column;
  return useMemo(
    () => (viewer.style ? labelColors(viewer.style[viewer.mode], { kind, values }) : new Map()),
    // `look` stands for style and mode.
    [viewer, look, kind, values],
  );
}
