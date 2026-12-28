import { useEffect, useReducer } from 'react';
import type { AttributesApi } from '@visualizair/sdk';
import { useViewer } from '../hooks';

/** The attributes of flights from plugins. Renders again when one is calculated, or a plugin has changed. */
export function useAttributes(): AttributesApi {
  const { attributes } = useViewer();
  const [, changed] = useReducer((count: number) => count + 1, 0);
  useEffect(() => attributes.onChange(changed), [attributes]);
  return attributes;
}
