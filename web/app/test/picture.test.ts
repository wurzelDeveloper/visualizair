import { expect, it } from 'vitest';
import { shorten, wrap } from '../src/picture/picture';

const measure = (text: string) => text.length;

it('breaks long texts into lines', () => {
  expect(wrap('one two three four', 9, measure)).toEqual(['one two', 'three', 'four']);
  expect(wrap('incomprehensibilities no', 9, measure)).toEqual(['incomprehensibilities', 'no']);
});

it('shortens a name and never its number', () => {
  expect(shorten('A320', ' (12)', 20, measure)).toBe('A320 (12)');
  expect(shorten('a very long name', ' (1,234)', 14, measure)).toBe('a ver… (1,234)');
});
