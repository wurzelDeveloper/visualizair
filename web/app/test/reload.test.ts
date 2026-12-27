import { expect, it } from 'vitest';
import { datasetInAddress } from '../src/reload';

it('reads the dataset from the address, and nothing from a damaged one', () => {
  expect(datasetInAddress('#germany%20day')).toBe('germany day');
  expect(datasetInAddress('#%E0%A4%A')).toBeNull();
  expect(datasetInAddress('')).toBeNull();
});
