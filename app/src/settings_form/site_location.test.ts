// @vitest-environment node
import { expect, test } from "vitest";
import {
  estimatedTimeZone, isFarWeatherFile, isTimeZoneFarFromLongitude, parsedLatitudeLongitude, timeZoneForLongitude, utcOffsetText, weatherFileLine,
} from "./site_location";

test("a time zone the user typed stays when the longitude moves, even across a 15 degree band", () => {
  // Thessaloniki with UTC+2 typed, its longitude moved to 21.7, where round(longitude / 15) gives 1: Greece is still UTC+2
  const start = { longitude: 22.95, timeZone: 2, timeZoneOrigin: "typed" } as const;
  expect(timeZoneForLongitude(start, 21.7)).toEqual({ timeZone: 2, timeZoneOrigin: "typed" });
});

test("an estimated time zone follows the longitude, and an empty one becomes its estimate", () => {
  expect(timeZoneForLongitude({ longitude: 22.95, timeZone: 2, timeZoneOrigin: "estimated" }, 21.7)).toEqual({ timeZone: 1, timeZoneOrigin: "estimated" });
  expect(timeZoneForLongitude({ longitude: null, timeZone: null, timeZoneOrigin: "typed" }, 22.95)).toEqual({ timeZone: 2, timeZoneOrigin: "estimated" });
});

test("a time zone copied from the weather file follows a longitude whose estimate is another, if it was the old longitude's estimate", () => {
  const golden = { longitude: -105.18, timeZone: -7, timeZoneOrigin: "weather_file" } as const;
  expect(timeZoneForLongitude(golden, 22.95)).toEqual({ timeZone: 2, timeZoneOrigin: "estimated" });
  expect(timeZoneForLongitude(golden, -104)).toEqual({ timeZone: -7, timeZoneOrigin: "weather_file" });     // the same estimate: left alone
});

test("a file's time zone unlike its longitude's estimate stays, marked as not checked for a new longitude whose estimate is another", () => {
  // Madrid's file keeps UTC+1 where round(longitude / 15) gives 0: set on purpose, it stays
  const madrid = { longitude: -3.7, timeZone: 1, timeZoneOrigin: "weather_file" } as const;
  expect(timeZoneForLongitude(madrid, 23.7)).toEqual({ timeZone: 1, timeZoneOrigin: "weather_file_unchecked" });
  expect(timeZoneForLongitude(madrid, 15)).toEqual({ timeZone: 1, timeZoneOrigin: "weather_file" });      // UTC+1 is 15's estimate too
  // Not checked yet, it stays so at the next longitude, and is the file's again where that longitude's estimate is the zone
  const unchecked = { longitude: 23.7, timeZone: 1, timeZoneOrigin: "weather_file_unchecked" } as const;
  expect(timeZoneForLongitude(unchecked, 24)).toEqual({ timeZone: 1, timeZoneOrigin: "weather_file_unchecked" });
  expect(timeZoneForLongitude(unchecked, 15)).toEqual({ timeZone: 1, timeZoneOrigin: "weather_file" });
});

test("a longitude emptied leaves the time zone as it was", () => {
  expect(timeZoneForLongitude({ longitude: 22.95, timeZone: 2, timeZoneOrigin: "estimated" }, null)).toEqual({ timeZone: 2, timeZoneOrigin: "estimated" });
});

test("the time zone is estimated from the longitude", () => {
  expect(estimatedTimeZone(22.95)).toBe(2);
  expect(estimatedTimeZone(-3.7)).toBe(0);
  expect(estimatedTimeZone(-105.18)).toBe(-7);
});

test("a time zone far from the longitude's is told apart from one across the date line", () => {
  expect(isTimeZoneFarFromLongitude(2, -105)).toBe(true);
  expect(isTimeZoneFarFromLongitude(2, 22.95)).toBe(false);       // Thessaloniki
  // West of the date line by the longitude, east of it by the clock: a day apart, not 24 hours wrong
  expect(isTimeZoneFarFromLongitude(13, -172)).toBe(false);       // Samoa
  expect(isTimeZoneFarFromLongitude(14, -157)).toBe(false);       // Kiritimati
});

test("a pasted pair of decimal numbers fills both fields", () => {
  expect(parsedLatitudeLongitude("40.5965, 22.9519")).toEqual({ latitude: 40.5965, longitude: 22.9519 });
  expect(parsedLatitudeLongitude("-33.87 151.21")).toEqual({ latitude: -33.87, longitude: 151.21 });
  expect(parsedLatitudeLongitude("  40.5965 ,22.9519  ")).toEqual({ latitude: 40.5965, longitude: 22.9519 });
});

test("degrees, minutes and seconds, one number or out of range fill nothing", () => {
  expect(parsedLatitudeLongitude(`40°35'47.4"N 22°57'06.7"E`)).toBeNull();
  expect(parsedLatitudeLongitude("40.5965")).toBeNull();
  expect(parsedLatitudeLongitude("95, 20")).toBeNull();
  expect(parsedLatitudeLongitude("40, 190")).toBeNull();
  expect(parsedLatitudeLongitude("40, 20, 5")).toBeNull();
});

test("the weather file's line gives its distance, as a warning above 50 km", () => {
  expect(weatherFileLine("Thessaloniki, GRC", 14)).toBe("Thessaloniki, GRC, 14 km from the site");
  expect(weatherFileLine("Golden, USA", 9653.4)).toBe("Golden, USA, 9,653 km from the site");
  expect(weatherFileLine("Thessaloniki, GRC", null)).toBe("Thessaloniki, GRC");
  expect(isFarWeatherFile(14)).toBe(false);
  expect(isFarWeatherFile(50)).toBe(false);
  expect(isFarWeatherFile(152)).toBe(true);
  expect(isFarWeatherFile(null)).toBe(false);
});

test("a time zone reads as an offset from UTC", () => {
  expect(utcOffsetText(2)).toBe("UTC+2");
  expect(utcOffsetText(-7)).toBe("UTC−7");
  expect(utcOffsetText(0)).toBe("UTC+0");
  expect(utcOffsetText(5.75)).toBe("UTC+5:45");
  expect(utcOffsetText(-3.5)).toBe("UTC−3:30");
});
