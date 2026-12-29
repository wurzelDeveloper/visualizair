import type { AeroSetFields, AeroSetInfo } from '@visualizair/sdk';

/** "Study (2)" is the second set with the title "Study". */
const plain = (title: string) =>
  title
    .trim()
    .toLowerCase()
    .replace(/ \(\d+\)$/, '');

/**
 * The own set that new files are probably a newer version of: it has one of these titles. One of them is the name of the
 * file, which a set keeps as its title unless somebody has changed it. The newest one comes first in the list.
 */
export function olderVersion(sets: readonly AeroSetInfo[], titles: readonly string[]): AeroSetInfo | null {
  const wanted = titles.map(plain).filter(Boolean);
  return sets.find(({ added, title }) => added && wanted.includes(plain(title))) ?? null;
}

/** What the old set says about itself, where the new file or the user says nothing. The date is always that of the file. */
export function withFieldsOf(fields: AeroSetFields, old: AeroSetInfo): AeroSetFields {
  return {
    ...fields,
    country: fields.country ?? old.country,
    publisher: fields.publisher ?? old.publisher,
    licence: fields.licence ?? old.licence,
    attribution: fields.attribution ?? old.attribution,
  };
}
