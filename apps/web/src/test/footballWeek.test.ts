import { afterEach, describe, expect, it } from 'vitest';
import {
  addDays,
  londonToday,
  openingSaturday,
  parseWeekParam,
  weekLong,
  weekRange,
  weekShort,
} from '@/lib/footballWeek';

// Every instant below is written in UTC on purpose. London is UTC in winter (GMT) and an
// hour ahead in summer (BST), so a rule that reads UTC — or the machine's own zone —
// passes the winter cases and fails the summer ones, or the other way round.

describe('openingSaturday — the owner’s rule of 23 Dec 2026', () => {
  it.each([
    ['Monday', '2026-12-21T12:00:00Z', '2026-12-19'],
    ['Tuesday', '2026-12-22T12:00:00Z', '2026-12-19'],
    ['Wednesday', '2026-12-23T12:00:00Z', '2026-12-19'],
    ['Thursday', '2026-12-24T12:00:00Z', '2026-12-19'],
    ['Friday', '2026-12-25T12:00:00Z', '2026-12-19'],
  ])('opens on the Saturday just gone on a %s', (_day, instant, saturday) => {
    expect(openingSaturday(new Date(instant))).toBe(saturday);
  });

  it.each([
    ['Saturday', '2026-12-26T12:00:00Z', '2026-12-26'],
    ['Sunday', '2026-12-27T12:00:00Z', '2026-12-26'],
  ])('opens on this weekend’s Saturday on a %s', (_day, instant, saturday) => {
    expect(openingSaturday(new Date(instant))).toBe(saturday);
  });

  it.each([
    ['the first minute of Saturday', '2026-12-26T00:00:00Z', '2026-12-26'],
    ['the last minute of Friday', '2026-12-25T23:59:00Z', '2026-12-19'],
    ['the last minute of Sunday', '2026-12-27T23:59:00Z', '2026-12-26'],
    ['the first minute of Monday', '2026-12-28T00:00:00Z', '2026-12-26'],
  ])('cuts over at London midnight in winter (GMT): %s', (_moment, instant, saturday) => {
    expect(openingSaturday(new Date(instant))).toBe(saturday);
  });

  it.each([
    // 23:30 UTC on Friday 23 Oct 2026 is 00:30 on Saturday 24 Oct in London.
    ['Saturday 00:30 in London, Friday 23:30 in UTC', '2026-10-23T23:30:00Z', '2026-10-24'],
    // 22:59 UTC on Friday is 23:59 on Friday in London: still last weekend's.
    ['Friday 23:59 in London', '2026-10-23T22:59:00Z', '2026-10-17'],
    // 23:00 UTC on Sunday 18 Oct is 00:00 on Monday 19 Oct in London.
    ['Monday 00:00 in London, Sunday 23:00 in UTC', '2026-10-18T23:00:00Z', '2026-10-17'],
  ])('cuts over at London midnight in summer (BST): %s', (_moment, instant, saturday) => {
    expect(openingSaturday(new Date(instant))).toBe(saturday);
  });

  it.each([
    // The clocks go back at 01:00 UTC on Sunday 25 Oct 2026.
    ['the Saturday before the clocks go back, 00:30 BST', '2026-10-23T23:30:00Z', '2026-10-24'],
    ['the Friday after, 23:30 GMT', '2026-10-30T23:30:00Z', '2026-10-24'],
    ['the Saturday after, 00:30 GMT', '2026-10-31T00:30:00Z', '2026-10-31'],
    // The clocks go forward at 01:00 UTC on Sunday 28 Mar 2027.
    ['the Friday before the clocks go forward, 23:30 GMT', '2027-03-26T23:30:00Z', '2027-03-20'],
    ['the Sunday they go forward, 00:30 GMT', '2027-03-28T00:30:00Z', '2027-03-27'],
    ['the Sunday they go forward, 23:30 BST', '2027-03-28T22:30:00Z', '2027-03-27'],
    ['the Friday after, 23:30 BST is Saturday', '2027-04-02T23:30:00Z', '2027-04-03'],
  ])('holds across the clock change: %s', (_moment, instant, saturday) => {
    expect(openingSaturday(new Date(instant))).toBe(saturday);
  });

  it('opens on the previous season’s last Saturday on the first days of July', () => {
    // Wednesday 1 July 2026: the Saturday just gone is 27 June, in 2025/26.
    expect(openingSaturday(new Date('2026-07-01T09:00:00Z'))).toBe('2026-06-27');
  });

  it('opens across New Year without losing the year', () => {
    // Friday 1 January 2027: the Saturday just gone is 26 December 2026.
    expect(openingSaturday(new Date('2027-01-01T12:00:00Z'))).toBe('2026-12-26');
  });
});

describe('the London clock, whatever zone the browser is in', () => {
  const original = process.env.TZ;
  afterEach(() => {
    if (original === undefined) delete process.env.TZ;
    else process.env.TZ = original;
  });

  it.each(['America/Los_Angeles', 'Pacific/Auckland', 'Asia/Kolkata', 'UTC'])(
    'reads Saturday 00:30 in London as Saturday from %s',
    (zone) => {
      process.env.TZ = zone;
      expect(openingSaturday(new Date('2026-10-23T23:30:00Z'))).toBe('2026-10-24');
      expect(londonToday(new Date('2026-10-23T23:30:00Z'))).toBe('2026-10-24');
      // And Friday 23:59 in London stays Friday, though it is Saturday in Auckland.
      expect(openingSaturday(new Date('2026-10-23T22:59:00Z'))).toBe('2026-10-17');
    },
  );
});

describe('parseWeekParam', () => {
  it('passes a real calendar date', () => {
    expect(parseWeekParam('2026-12-19')).toBe('2026-12-19');
    expect(parseWeekParam('2028-02-29')).toBe('2028-02-29');
  });

  it.each([null, undefined, '', 'banana', '2026-5-2', '2026-02-30', '2027-02-29', '2026-13-01', '2026-12-19T00:00'])(
    'refuses %s',
    (value) => {
      expect(parseWeekParam(value)).toBeUndefined();
    },
  );

  it('refuses a year the API would answer with a 422', () => {
    expect(parseWeekParam('1899-12-31')).toBeUndefined();
    expect(parseWeekParam('3000-01-01')).toBeUndefined();
    expect(parseWeekParam('1900-01-01')).toBe('1900-01-01');
    expect(parseWeekParam('2999-12-31')).toBe('2999-12-31');
  });
});

describe('week labels', () => {
  it('writes a chip, a whole name and a range', () => {
    expect(weekShort('2026-12-19')).toBe('Sat 19 Dec');
    expect(weekLong('2026-12-19')).toBe('Saturday 19 December 2026');
    expect(weekRange('2026-12-14', '2026-12-20')).toBe('Mon 14 – Sun 20 Dec 2026');
    expect(weekRange('2026-10-26', '2026-11-01')).toBe('Mon 26 Oct – Sun 1 Nov 2026');
    expect(weekRange('2026-12-28', '2027-01-03')).toBe('Mon 28 Dec 2026 – Sun 3 Jan 2027');
  });

  it('adds days across a month and a year', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28');
  });
});
