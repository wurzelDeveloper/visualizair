import type { OpenDataset } from '@visualizair/sdk';
import { useStateKey } from '../hooks';
import { chips, type Chip } from './filterState';
import { useAttributes } from './useAttributes';

/** Every active filter in words. */
export function useChips(current: OpenDataset): Chip[] {
  const filter = useStateKey('filter');
  const altitude = useStateKey('altitude');
  const recurring = useStateKey('recurring');
  return chips({ filter, altitude, recurring }, current, useAttributes());
}
