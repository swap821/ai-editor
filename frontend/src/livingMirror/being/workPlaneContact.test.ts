import { beforeEach, describe, expect, it } from 'vitest';
import {
  clearWorkPlaneContact,
  publishWorkPlaneContact,
  readWorkPlaneContact,
} from './workPlaneContact';

describe('workPlaneContact', () => {
  beforeEach(() => {
    clearWorkPlaneContact();
  });

  it('returns the published point, rounded to whole px, only for its own id', () => {
    publishWorkPlaneContact('plane-a', 10.4, 20.6);

    expect(readWorkPlaneContact('plane-a')).toEqual({ x: 10, y: 21 });
    expect(readWorkPlaneContact('plane-b')).toBeNull();
    expect(readWorkPlaneContact(null)).toBeNull();
    expect(readWorkPlaneContact(undefined)).toBeNull();
    expect(readWorkPlaneContact('')).toBeNull();
  });

  it('keeps only the latest contact', () => {
    publishWorkPlaneContact('plane-a', 1, 2);
    publishWorkPlaneContact('plane-b', 3, 4);

    expect(readWorkPlaneContact('plane-a')).toBeNull();
    expect(readWorkPlaneContact('plane-b')).toEqual({ x: 3, y: 4 });
  });

  it('ignores an empty id or a non-finite coordinate, keeping the previous contact', () => {
    publishWorkPlaneContact('plane-a', 5, 6);

    publishWorkPlaneContact('', 7, 8);
    publishWorkPlaneContact('plane-a', Number.NaN, 8);
    publishWorkPlaneContact('plane-a', 7, Number.POSITIVE_INFINITY);
    publishWorkPlaneContact('plane-b', Number.NEGATIVE_INFINITY, 8);

    expect(readWorkPlaneContact('plane-a')).toEqual({ x: 5, y: 6 });
    expect(readWorkPlaneContact('plane-b')).toBeNull();
  });

  it('hands out a copy, so a reader cannot move the stored contact', () => {
    publishWorkPlaneContact('plane-a', 5, 6);
    const first = readWorkPlaneContact('plane-a');
    if (first) first.x = 999;

    expect(readWorkPlaneContact('plane-a')).toEqual({ x: 5, y: 6 });
  });

  it('forgets the contact once cleared, and accepts a new one afterwards', () => {
    publishWorkPlaneContact('plane-a', 5, 6);
    clearWorkPlaneContact();

    expect(readWorkPlaneContact('plane-a')).toBeNull();

    publishWorkPlaneContact('plane-a', 9, 11);
    expect(readWorkPlaneContact('plane-a')).toEqual({ x: 9, y: 11 });
  });
});
