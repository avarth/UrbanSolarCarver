// The cities the Location group finds by name and names a map point after, as plain functions. The list comes with the app (the
// service hands it over as /api/cities, from Natural Earth data): no network and no geocoding. A city gives a latitude, a
// longitude and a time zone in standard time; a point taken on the world map gets its time zone from the nearest listed city, or
// from its longitude when none is near.
import type { CityRow } from "../api_client/client";
import { estimatedTimeZone, type TimeZoneOrigin } from "./site_location";

export interface City {
  name: string;
  country: string;
  /** Degrees, north positive. */
  latitude: number;
  /** Degrees, east positive. */
  longitude: number;
  /** Hours from UTC, standard time. */
  timeZone: number;
  population: number;
  /** The names the city is also found by ("Serres" for Natural Earth's "Seres"). */
  otherNames: readonly string[];
  /** The name, then the other names, as the search compares them (foldedText). */
  searchKeys: readonly string[];
  countryKey: string;
}

/** A found city, and the other name the text matched when it was not the city's own. */
export interface FoundCity {
  city: City;
  matchedOtherName: string | null;
}

/** A search starts at this many letters. */
export const SEARCH_FROM_LETTERS = 2;
export const SEARCH_RESULTS_AT_MOST = 8;
/** A map point takes the time zone of a listed city no farther than this (km). */
export const TIME_ZONE_FROM_CITY_WITHIN_KM = 100;
const EARTH_RADIUS_KM = 6371;
const KM_PER_DEGREE_OF_LATITUDE = 111;

/** *text* as the search compares it: lower case, without accents ("São Paulo" is "sao paulo"), spaces trimmed. */
export function foldedText(text: string): string {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
}

/** The cities of the service's reply, in its order: the largest first. */
export function citiesFromRows(rows: readonly CityRow[]): City[] {
  return rows.map(([name, country, latitude, longitude, timeZone, population, otherNames]) => ({
    name, country, latitude, longitude, timeZone, population, otherNames,
    searchKeys: [name, ...otherNames].map(foldedText), countryKey: foldedText(country),
  }));
}

/**
 * The cities whose name, or one of whose other names, starts with *text*, then those that contain it; within each, in the order
 * of the list (the largest first). Case and accents do not count. Text after a comma narrows by country: "athens, gr". Fewer
 * than SEARCH_FROM_LETTERS letters find nothing.
 */
export function findCities(cities: readonly City[], text: string, atMost = SEARCH_RESULTS_AT_MOST): FoundCity[] {
  const [namePart, countryPart = ""] = text.split(",", 2).map(foldedText);
  if (namePart.length < SEARCH_FROM_LETTERS) return [];
  const starting: FoundCity[] = [], containing: FoundCity[] = [];
  for (const city of cities) {
    if (countryPart !== "" && !city.countryKey.includes(countryPart)) continue;
    let startsAt = city.searchKeys.findIndex((key) => key.startsWith(namePart));
    const starts = startsAt !== -1;
    if (!starts) startsAt = city.searchKeys.findIndex((key) => key.includes(namePart));
    if (startsAt === -1) continue;
    const found = { city, matchedOtherName: startsAt === 0 ? null : city.otherNames[startsAt - 1] };
    if (starts) {
      starting.push(found);
      if (starting.length === atMost) return starting;      // the list is in order: no later city comes before these
    } else if (containing.length < atMost) {
      containing.push(found);
    }
  }
  return [...starting, ...containing].slice(0, atMost);
}

/** The great-circle distance (km) between two points given in degrees, as the service computes it (site_location.py). */
export function distanceKm(latitudeA: number, longitudeA: number, latitudeB: number, longitudeB: number): number {
  const radians = Math.PI / 180;
  const halfDeltaPhi = (latitudeB - latitudeA) * radians / 2, halfDeltaLambda = (longitudeB - longitudeA) * radians / 2;
  const halfChordSquared = Math.sin(halfDeltaPhi) ** 2
    + Math.cos(latitudeA * radians) * Math.cos(latitudeB * radians) * Math.sin(halfDeltaLambda) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(halfChordSquared)));
}

export interface NearCity {
  city: City;
  distanceKm: number;
}

/** The listed city nearest to a point, when one is within *withinKm*. */
export function nearestCity(cities: readonly City[], latitude: number, longitude: number, withinKm: number): NearCity | null {
  const latitudeMargin = withinKm / KM_PER_DEGREE_OF_LATITUDE;
  let nearest: NearCity | null = null;
  for (const city of cities) {
    if (Math.abs(city.latitude - latitude) > latitudeMargin) continue;
    const distance = distanceKm(latitude, longitude, city.latitude, city.longitude);
    if (distance <= withinKm && (nearest === null || distance < nearest.distanceKm)) nearest = { city, distanceKm: distance };
  }
  return nearest;
}

/**
 * The time zone a point taken on the world map gets, and where it came from: that of the nearest listed city within
 * TIME_ZONE_FROM_CITY_WITHIN_KM ("nearest_city": right nearly everywhere, wrong near some borders, so it is marked to check), else
 * the longitude's own ("estimated"). Without the list (*cities* null) the longitude's.
 */
export function timeZoneOfMapPoint(cities: readonly City[] | null, latitude: number, longitude: number): { timeZone: number; timeZoneOrigin: TimeZoneOrigin } {
  const near = cities === null ? null : nearestCity(cities, latitude, longitude, TIME_ZONE_FROM_CITY_WITHIN_KM);
  if (near === null) return { timeZone: estimatedTimeZone(longitude), timeZoneOrigin: "estimated" };
  return { timeZone: near.city.timeZone, timeZoneOrigin: "nearest_city" };
}
