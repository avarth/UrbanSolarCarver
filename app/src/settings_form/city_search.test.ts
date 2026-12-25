// @vitest-environment node
import { expect, test } from "vitest";
import type { CityRow } from "../api_client/client";
import { citiesFromRows, distanceKm, findCities, foldedText, nearestCity, timeZoneOfMapPoint } from "./city_search";

// A few rows as /api/cities gives them: the largest city first.
const ROWS: CityRow[] = [
  ["São Paulo", "Brazil", -23.56, -46.63, -3, 18845000, ["Sao Paulo"]],
  ["Madrid", "Spain", 40.4, -3.69, 1, 5567000, []],
  ["Athens", "Greece", 37.99, 23.73, 2, 3242000, ["Athinai"]],
  ["Thessaloniki", "Greece", 40.7, 22.88, 2, 828000, []],
  ["Patra", "Greece", 38.23, 21.73, 2, 163360, ["Patras"]],
  ["Athens", "United States of America", 33.96, -83.38, -5, 110301, []],
  ["Seres", "Greece", 41.09, 23.55, 2, 55886, ["Serres"]],
  ["Kalamata", "Greece", 37.04, 22.11, 2, 71823, []],
  ["West Athens", "Nowhere", 0, 0, 0, 10, []],
];
const CITIES = citiesFromRows(ROWS);
const namesOf = (text: string) => findCities(CITIES, text).map(({ city }) => `${city.name}, ${city.country}`);

test("the search compares without case and accents", () => {
  expect(foldedText("  São Paulo ")).toBe("sao paulo");
  expect(namesOf("SAO")).toEqual(["São Paulo, Brazil"]);
  expect(namesOf("são p")).toEqual(["São Paulo, Brazil"]);
});

test("names that start with the text come before names that contain it, the largest city first", () => {
  expect(namesOf("ath")).toEqual(["Athens, Greece", "Athens, United States of America", "West Athens, Nowhere"]);
  expect(namesOf("at")).toEqual(["Athens, Greece", "Athens, United States of America", "Patra, Greece", "Kalamata, Greece", "West Athens, Nowhere"]);
});

test("fewer than two letters find nothing", () => {
  expect(namesOf("a")).toEqual([]);
  expect(namesOf("")).toEqual([]);
});

test("a city is found by its other names, and the result says which", () => {
  const [found] = findCities(CITIES, "serr");
  expect(found.city.name).toBe("Seres");
  expect(found.matchedOtherName).toBe("Serres");
  expect(findCities(CITIES, "ser")[0].matchedOtherName).toBeNull();     // its own name matches first
});

test("text after a comma narrows by country", () => {
  expect(namesOf("athens, united")).toEqual(["Athens, United States of America"]);
  expect(namesOf("athens,gr")).toEqual(["Athens, Greece"]);
});

test("no more results than asked for", () => {
  expect(findCities(CITIES, "a", 2)).toEqual([]);
  expect(findCities(CITIES, "at", 2).map(({ city }) => city.country)).toEqual(["Greece", "United States of America"]);
});

test("the distance is the great-circle one", () => {
  expect(distanceKm(37.98, 23.73, 40.64, 22.94)).toBeGreaterThan(295);
  expect(distanceKm(37.98, 23.73, 40.64, 22.94)).toBeLessThan(310);
  expect(distanceKm(10, 20, 10, 20)).toBe(0);
});

test("the nearest city of a point, when one is near enough", () => {
  expect(nearestCity(CITIES, 38.25, 21.75, 100)?.city.name).toBe("Patra");
  expect(nearestCity(CITIES, 38.25, 21.75, 100)!.distanceKm).toBeLessThan(5);
  expect(nearestCity(CITIES, 35, 30, 100)).toBeNull();
});

test("a map point takes the time zone of a city within 100 km, else its longitude's", () => {
  // Near Madrid the longitude says UTC+0, the city UTC+1
  expect(timeZoneOfMapPoint(CITIES, 40.6, -3.9)).toEqual({ timeZone: 1, timeZoneOrigin: "nearest_city" });
  // The open Atlantic: no city, 30 degrees west is UTC−2
  expect(timeZoneOfMapPoint(CITIES, 40, -30)).toEqual({ timeZone: -2, timeZoneOrigin: "estimated" });
  // The list not loaded
  expect(timeZoneOfMapPoint(null, 40.6, -3.9)).toEqual({ timeZone: 0, timeZoneOrigin: "estimated" });
});
