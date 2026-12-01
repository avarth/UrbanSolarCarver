import { expect, test } from "vitest";
import {
  estimatedTimeZone, isFarWeatherFile, isTimeZoneFarFromLongitude, parsedLatitudeLongitude, utcOffsetText, weatherFileLine,
} from "./site_location";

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
