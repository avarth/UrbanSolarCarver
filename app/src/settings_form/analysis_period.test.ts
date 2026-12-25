// @vitest-environment node
import { expect, test } from "vitest";
import { periodCounts,
  changedPeriodSettings, dateHandleValueAfterKey, dayOfYear, dayOfYearAt, daysInMonth, hemisphereOfLatitude, hourAt, hourHandleValueAfterKey,
  monthDayOf, periodFromSettings, periodInWords, periodShiftedBySixMonths, periodWithHandleAt, presetPeriod, presetMatches, seasonsOfLatitude, coverTheSameDays,
  runsEveryNightOfTheYear, withOvernightHoursOnOneDateAsOneNight, dateRangeSegments, hourRangeSegments, typedDayOfYear, typedHour, type Period,
} from "./analysis_period";
import { messages } from "../messages";

const period = (startMonth: number, startDay: number, startHour: number, endMonth: number, endDay: number, endHour: number): Period =>
  ({ startMonth, startDay, startHour, endMonth, endDay, endHour });

test("day of the year and back, in a year that is not a leap year", () => {
  expect(dayOfYear(1, 1)).toBe(1);
  expect(dayOfYear(3, 1)).toBe(60);
  expect(dayOfYear(12, 21)).toBe(355);
  expect(dayOfYear(12, 31)).toBe(365);
  expect(monthDayOf(1)).toEqual({ month: 1, day: 1 });
  expect(monthDayOf(59)).toEqual({ month: 2, day: 28 });
  expect(monthDayOf(60)).toEqual({ month: 3, day: 1 });
  expect(monthDayOf(365)).toEqual({ month: 12, day: 31 });
  for (let day = 1; day <= 365; day += 1) expect(dayOfYear(monthDayOf(day).month, monthDayOf(day).day)).toBe(day);
  expect(daysInMonth(2)).toBe(28);
});

test("the period in words: one date, a range, across the new year, across midnight", () => {
  expect(periodInWords(period(12, 21, 10, 12, 21, 14))).toBe("21 Dec, 10 to 14\u00a0h");
  expect(periodInWords(period(10, 1, 0, 4, 30, 23))).toBe("1 Oct to 30 Apr, 0 to 23\u00a0h");
  expect(periodInWords(period(12, 21, 22, 12, 22, 2))).toBe("21 to 22 Dec, 22 to 2\u00a0h");
  expect(periodInWords(period(12, 31, 22, 1, 1, 2))).toBe("31 Dec to 1 Jan, 22 to 2\u00a0h");
  // Across the new year within one month: both months written, never "22 to 21 Dec".
  expect(periodInWords(period(12, 22, 10, 12, 21, 14))).toBe("22 Dec to 21 Dec, 10 to 14\u00a0h");
});

test("one date with hours across midnight, stored so: the engine runs every night of the year, and the words and the year strip say so", () => {
  const storedOvernight = period(12, 21, 22, 12, 21, 2);
  expect(runsEveryNightOfTheYear(storedOvernight)).toBe(true);
  expect(periodInWords(storedOvernight)).toBe("Every day, 22 to 2\u00a0h");
  expect(dateRangeSegments(storedOvernight)).toEqual([{ start: 0, end: 1 }]);
  for (const otherPeriod of [period(12, 21, 22, 12, 22, 2), period(12, 21, 10, 12, 21, 10), period(12, 21, 10, 12, 21, 14)]) {
    expect(runsEveryNightOfTheYear(otherPeriod)).toBe(false);
  }
});

test("hours across midnight on one date: the end date becomes the next day, 31 December gives 1 January", () => {
  expect(withOvernightHoursOnOneDateAsOneNight(period(12, 21, 22, 12, 21, 2))).toEqual(period(12, 21, 22, 12, 22, 2));
  expect(withOvernightHoursOnOneDateAsOneNight(period(12, 31, 22, 12, 31, 2))).toEqual(period(12, 31, 22, 1, 1, 2));
  expect(withOvernightHoursOnOneDateAsOneNight(period(2, 28, 23, 2, 28, 0))).toEqual(period(2, 28, 23, 3, 1, 0));
  // Left as they are: one hour on one date, hours not across midnight, two dates, and dates across the new year.
  for (const unchanged of [period(12, 21, 10, 12, 21, 10), period(12, 21, 10, 12, 21, 14), period(12, 21, 22, 12, 22, 2), period(10, 1, 22, 4, 30, 2)]) {
    expect(withOvernightHoursOnOneDateAsOneNight(unchanged)).toEqual(unchanged);
  }
});

test("the presets set the dates and keep the hours", () => {
  const current = period(3, 5, 9, 3, 9, 17);
  expect(presetPeriod("winter_solstice", current)).toEqual(period(12, 21, 9, 12, 21, 17));
  expect(presetPeriod("summer_solstice", current)).toEqual(period(6, 21, 9, 6, 21, 17));
  expect(presetPeriod("heating_season", current)).toEqual(period(10, 1, 9, 4, 30, 17));
  expect(presetPeriod("whole_year", current)).toEqual(period(1, 1, 9, 12, 31, 17));
});

test("a preset of one date with hours across midnight gives one night, and still shows as chosen", () => {
  const acrossMidnight = period(3, 5, 22, 3, 9, 2);
  expect(presetPeriod("winter_solstice", acrossMidnight)).toEqual(period(12, 21, 22, 12, 22, 2));
  expect(presetMatches("winter_solstice", period(12, 21, 22, 12, 22, 2))).toBe(true);
  expect(presetMatches("winter_solstice", period(12, 21, 10, 12, 21, 14))).toBe(true);
  expect(presetMatches("winter_solstice", period(12, 21, 10, 12, 22, 14))).toBe(false);
  expect(presetMatches("heating_season", period(10, 1, 0, 4, 30, 23))).toBe(true);
});

test("the heating season preset follows the hemisphere: October to April in the north, April to October in the south", () => {
  const current = period(3, 5, 9, 3, 9, 17);
  expect(presetPeriod("heating_season", current, "northern")).toEqual(period(10, 1, 9, 4, 30, 17));
  expect(presetPeriod("heating_season", current, "southern")).toEqual(period(4, 1, 9, 10, 31, 17));
  expect(presetPeriod("winter_solstice", current, "southern")).toEqual(period(12, 21, 9, 12, 21, 17));     // the other presets name dates
  expect(presetMatches("heating_season", period(4, 1, 0, 10, 31, 23), "southern")).toBe(true);
  expect(presetMatches("heating_season", period(4, 1, 0, 10, 31, 23), "northern")).toBe(false);
  expect(presetMatches("heating_season", period(10, 1, 0, 4, 30, 23))).toBe(true);                       // northern without a hemisphere
});

test("the hemisphere of a latitude: south beyond the Tropic of Capricorn, north elsewhere, in the tropics and without a weather file", () => {
  expect(hemisphereOfLatitude(-27.38)).toBe("southern");
  expect(hemisphereOfLatitude(-23.44)).toBe("southern");
  expect(hemisphereOfLatitude(-12.46)).toBe("northern");             // Darwin: in the tropics, the northern heating season preset
  expect(hemisphereOfLatitude(0)).toBe("northern");
  expect(hemisphereOfLatitude(39.74)).toBe("northern");
  expect(hemisphereOfLatitude(null)).toBe("northern");
});

test("the seasons of a latitude: a hemisphere beyond the tropics, none within them or without a latitude", () => {
  expect(seasonsOfLatitude(-27.38)).toBe("southern");
  expect(seasonsOfLatitude(39.74)).toBe("northern");
  expect(seasonsOfLatitude(23.44)).toBe("northern");
  expect(seasonsOfLatitude(-12.46)).toBeNull();
  expect(seasonsOfLatitude(1.35)).toBeNull();
  expect(seasonsOfLatitude(null)).toBeNull();
});

test("whether two periods cover the same days of the year: a whole year shifted by six months still covers every day", () => {
  expect(coverTheSameDays(period(1, 1, 0, 12, 31, 23), periodShiftedBySixMonths(period(1, 1, 0, 12, 31, 23)))).toBe(true);
  expect(coverTheSameDays(period(1, 1, 0, 12, 31, 23), period(3, 5, 0, 3, 4, 23))).toBe(true);          // every day, from 5 Mar
  expect(coverTheSameDays(period(12, 21, 10, 12, 21, 14), period(6, 21, 10, 6, 21, 14))).toBe(false);
  expect(coverTheSameDays(period(10, 1, 0, 4, 30, 23), period(10, 1, 9, 4, 30, 17))).toBe(true);         // the hours do not count
  expect(coverTheSameDays(period(10, 1, 0, 4, 30, 23), period(4, 1, 0, 10, 31, 23))).toBe(false);
});

test("six months on: the month plus six, wrapping, the day held to the month, the last day of a month staying the last day", () => {
  expect(periodShiftedBySixMonths(period(12, 21, 10, 12, 21, 14))).toEqual(period(6, 21, 10, 6, 21, 14));
  expect(periodShiftedBySixMonths(period(10, 1, 0, 4, 30, 23))).toEqual(period(4, 1, 0, 10, 31, 23));      // 30 Apr is April's last day
  expect(periodShiftedBySixMonths(period(4, 1, 0, 10, 31, 23))).toEqual(period(10, 1, 0, 4, 30, 23));      // and back
  expect(periodShiftedBySixMonths(period(8, 31, 9, 8, 29, 17))).toEqual(period(2, 28, 9, 2, 28, 17));      // held to February
  expect(periodShiftedBySixMonths(period(2, 28, 9, 2, 28, 17))).toEqual(period(8, 31, 9, 8, 31, 17));      // February's last day
  expect(periodShiftedBySixMonths(period(7, 15, 8, 9, 30, 18))).toEqual(period(1, 15, 8, 3, 31, 18));
});

test("six months on goes through the one-night rule: two dates that become one, with hours across midnight, stay one night", () => {
  expect(periodShiftedBySixMonths(period(8, 29, 22, 8, 30, 2))).toEqual(period(2, 28, 22, 3, 1, 2));
  expect(periodShiftedBySixMonths(period(12, 21, 22, 12, 22, 2))).toEqual(period(6, 21, 22, 6, 22, 2));
});

test("a handle moved to a day or an hour; the start may pass the end, across the new year or midnight", () => {
  const winterDay = period(12, 21, 10, 12, 21, 14);
  expect(periodWithHandleAt(winterDay, "start_date", dayOfYear(10, 1))).toEqual(period(10, 1, 10, 12, 21, 14));
  expect(periodWithHandleAt(period(10, 1, 10, 12, 21, 14), "end_date", dayOfYear(4, 30))).toEqual(period(10, 1, 10, 4, 30, 14));
  expect(periodWithHandleAt(winterDay, "end_hour", 2)).toEqual(period(12, 21, 10, 12, 21, 2));
  expect(periodWithHandleAt(winterDay, "start_hour", 22)).toEqual(period(12, 21, 22, 12, 21, 14));
});

test("the day and the hour under the pointer: the cell it is in, held to the strip", () => {
  expect(dayOfYearAt(0)).toBe(1);
  expect(dayOfYearAt(0.5 / 365)).toBe(1);
  expect(dayOfYearAt(354.5 / 365)).toBe(355);
  expect(dayOfYearAt(1)).toBe(365);
  expect(dayOfYearAt(-0.2)).toBe(1);
  expect(dayOfYearAt(1.3)).toBe(365);
  expect(hourAt(0)).toBe(0);
  expect(hourAt(10.5 / 24)).toBe(10);
  expect(hourAt(1)).toBe(23);
});

test("keys on a date handle: arrows one day, Page Up and Page Down a month, Home and End the ends of the year", () => {
  const day = dayOfYear(12, 21);
  expect(dateHandleValueAfterKey(day, "ArrowRight")).toBe(day + 1);
  expect(dateHandleValueAfterKey(day, "ArrowUp")).toBe(day + 1);
  expect(dateHandleValueAfterKey(day, "ArrowLeft")).toBe(day - 1);
  expect(dateHandleValueAfterKey(day, "ArrowDown")).toBe(day - 1);
  expect(dateHandleValueAfterKey(dayOfYear(1, 31), "PageUp")).toBe(dayOfYear(2, 28));     // never 31 February
  expect(dateHandleValueAfterKey(dayOfYear(3, 31), "PageDown")).toBe(dayOfYear(2, 28));
  expect(dateHandleValueAfterKey(dayOfYear(12, 21), "PageUp")).toBe(365);
  expect(dateHandleValueAfterKey(dayOfYear(1, 21), "PageDown")).toBe(1);
  expect(dateHandleValueAfterKey(365, "ArrowRight")).toBe(365);
  expect(dateHandleValueAfterKey(1, "ArrowLeft")).toBe(1);
  expect(dateHandleValueAfterKey(day, "Home")).toBe(1);
  expect(dateHandleValueAfterKey(day, "End")).toBe(365);
  expect(dateHandleValueAfterKey(day, "a")).toBeNull();
});

test("keys on an hour handle: arrows one hour, Page Up and Page Down six hours, Home and End 0 and 23 h", () => {
  expect(hourHandleValueAfterKey(10, "ArrowRight")).toBe(11);
  expect(hourHandleValueAfterKey(10, "ArrowDown")).toBe(9);
  expect(hourHandleValueAfterKey(10, "PageUp")).toBe(16);
  expect(hourHandleValueAfterKey(20, "PageUp")).toBe(23);
  expect(hourHandleValueAfterKey(3, "PageDown")).toBe(0);
  expect(hourHandleValueAfterKey(23, "ArrowUp")).toBe(23);
  expect(hourHandleValueAfterKey(10, "Home")).toBe(0);
  expect(hourHandleValueAfterKey(10, "End")).toBe(23);
  expect(hourHandleValueAfterKey(10, "Enter")).toBeNull();
});

test("the stored settings as a period, and the settings a new period changes", () => {
  const stored = { start_month: 12, start_day: 21, start_hour: 10, end_month: 12, end_day: 21, end_hour: 14 };
  expect(periodFromSettings(stored)).toEqual(period(12, 21, 10, 12, 21, 14));
  expect(periodFromSettings({ ...stored, end_hour: null })).toBeNull();
  expect(changedPeriodSettings(stored, period(12, 21, 22, 12, 22, 2))).toEqual({ start_hour: 22, end_day: 22, end_hour: 2 });
  expect(changedPeriodSettings(stored, period(12, 21, 10, 12, 21, 14))).toEqual({});
  expect(changedPeriodSettings({ ...stored, end_hour: null }, period(12, 21, 10, 12, 21, 14))).toEqual({ end_hour: 14 });
});

test("the drawn ranges: one piece, or two wrapped pieces across the new year or midnight; the end hour is drawn to the end of its mark", () => {
  expect(dateRangeSegments(period(12, 21, 10, 12, 21, 14))).toEqual([{ start: 354 / 365, end: 355 / 365 }]);
  expect(dateRangeSegments(period(10, 1, 10, 4, 30, 14))).toEqual([{ start: 273 / 365, end: 1 }, { start: 0, end: 120 / 365 }]);
  expect(hourRangeSegments(period(12, 21, 10, 12, 21, 14))).toEqual([{ start: 10 / 24, end: 15 / 24 }]);
  expect(hourRangeSegments(period(12, 21, 22, 12, 22, 2))).toEqual([{ start: 22 / 24, end: 1 }, { start: 0, end: 3 / 24 }]);
  expect(hourRangeSegments(period(1, 1, 0, 12, 31, 23))).toEqual([{ start: 0, end: 1 }]);
});

test("a period counts its days and hours, the last of each included, across the new year and midnight", () => {
  const period = (startMonth: number, startDay: number, startHour: number, endMonth: number, endDay: number, endHour: number) => ({ startMonth, startDay, startHour, endMonth, endDay, endHour });
  expect(periodCounts(period(12, 21, 10, 12, 21, 14))).toEqual({ days: 1, hoursPerDay: 5 });
  expect(periodCounts(period(1, 1, 0, 12, 31, 23))).toEqual({ days: 365, hoursPerDay: 24 });
  expect(periodCounts(period(10, 15, 22, 4, 15, 2))).toEqual({ days: 183, hoursPerDay: 5 });
});

test("a typed date: day first as the bubbles show it, in numbers, or the month first; a date the year does not have is refused", () => {
  const typed = (text: string) => typedDayOfYear(text, messages.monthNames);
  for (const text of ["21 Dec", "21 december", "21dec", "21. Dec.", "21/12", "21.12", "21-12", "Dec 21", "decem 21"]) expect(typed(text)).toBe(355);
  expect(typed("1 Jan")).toBe(1);
  expect(typed("28 Feb")).toBe(59);
  for (const text of ["30 Feb", "31/4", "21/13", "0 Jan", "21 de", "21 Dek", "21", "", "Dec"]) expect(typed(text)).toBeNull();
});

test("a typed hour: 0 to 23, with or without h or :00", () => {
  for (const [text, hour] of [["10", 10], ["10 h", 10], ["10h", 10], ["10:00", 10], [" 0 ", 0], ["23", 23]] as const) expect(typedHour(text)).toBe(hour);
  for (const text of ["24", "10:30", "-1", "ten", ""]) expect(typedHour(text)).toBeNull();
});
