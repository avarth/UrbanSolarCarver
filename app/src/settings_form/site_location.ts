// The site's location in Settings, as plain functions: the time zone a longitude suggests and when it follows a new longitude,
// a pair of coordinates pasted from a web map, and the words about the weather file's distance from the site (LocationLead
// draws them).
import type { SiteLocationReply } from "../api_client/client";
import { messages } from "../messages";

/** The three settings that make the site's location: all three or none. */
export const LOCATION_SETTINGS = ["latitude", "longitude", "time_zone"] as const;

export function isLocationSetting(name: string): boolean {
  return (LOCATION_SETTINGS as readonly string[]).includes(name);
}

/** A weather file farther than this from the site (km) is warned about: its weather is another place's. */
export const FAR_WEATHER_FILE_KM = 50;

/** The standard time zone of a longitude, in whole hours: the 15 degree band it lies in. */
export function estimatedTimeZone(longitude: number): number {
  const hours = Math.round(longitude / 15);
  return hours === 0 ? 0 : hours;       // Math.round(-0.25) is -0
}

/**
 * Where the site's time zone came from (the service keeps it in project.json): "typed" by the user, "estimated" from the longitude
 * and not checked yet, "weather_file", copied from the weather file (the switch turned off, or the file removed) and not changed
 * since, or "weather_file_unchecked", the file's zone kept at a new longitude whose estimate is another, not checked for it, or
 * "nearest_city", the zone of the listed city nearest to a point taken on the world map, not checked yet. It
 * decides whether the zone follows a new longitude (timeZoneForLongitude) and which note the zone has.
 */
export type TimeZoneOrigin = SiteLocationReply["time_zone_origin"];

export const TIME_ZONE_ORIGINS: readonly TimeZoneOrigin[] = ["typed", "estimated", "weather_file", "weather_file_unchecked", "nearest_city"];

const isWeatherFileOrigin = (origin: TimeZoneOrigin) => origin === "weather_file" || origin === "weather_file_unchecked";

/** The longitude and the time zone, and where the zone came from, as they were when the user began to change the longitude. */
export interface LongitudeEditStart {
  longitude: number | null;
  timeZone: number | null;
  timeZoneOrigin: TimeZoneOrigin;
}

/**
 * Whether a longitude changed to *newLongitude* replaces the time zone with the new longitude's estimate, decided from the
 * values the edit began with (*start*), never from those a keystroke on the way left. An empty time zone and an estimate not
 * checked yet always follow, as does one taken from the city nearest to a map point; one the user typed never does. One copied from the weather file (checked for its longitude or
 * not) follows when it is just the one
 * the longitude before suggests and the new longitude suggests another: the Golden file's UTC−7 says nothing its longitude
 * does not. A file's zone unlike that estimate (Madrid's UTC+1, India's UTC+5:30) was set on purpose and stays.
 */
function timeZoneFollows(start: LongitudeEditStart, newLongitude: number): boolean {
  if (start.timeZone === null || start.timeZoneOrigin === "estimated" || start.timeZoneOrigin === "nearest_city") return true;
  if (start.timeZoneOrigin === "typed") return false;
  const suggestedBefore = start.longitude === null ? null : estimatedTimeZone(start.longitude);
  return start.timeZone === suggestedBefore && estimatedTimeZone(newLongitude) !== start.timeZone;
}

/**
 * The time zone, and where it came from, once the longitude edit that began with *start* has reached *newLongitude* (null: the
 * field emptied): the new longitude's estimate when the zone follows it (timeZoneFollows), else the zone the edit began with. A
 * file's zone that stays is marked "weather_file_unchecked" where the new longitude's estimate is another, so it says to check
 * it, and "weather_file" again where the estimate is the zone. A longitude back where the edit began changes nothing.
 */
export function timeZoneForLongitude(start: LongitudeEditStart, newLongitude: number | null): { timeZone: number | null; timeZoneOrigin: TimeZoneOrigin } {
  const unchanged = { timeZone: start.timeZone, timeZoneOrigin: start.timeZoneOrigin };
  if (newLongitude === null || newLongitude === start.longitude) return unchanged;
  if (timeZoneFollows(start, newLongitude)) return { timeZone: estimatedTimeZone(newLongitude), timeZoneOrigin: "estimated" };
  if (isWeatherFileOrigin(start.timeZoneOrigin) && start.timeZone !== null) {
    const checkedByEstimate = estimatedTimeZone(newLongitude) === start.timeZone;
    return { timeZone: start.timeZone, timeZoneOrigin: checkedByEstimate ? "weather_file" : "weather_file_unchecked" };
  }
  return unchanged;
}

/** *timeZone* to the nearest quarter hour, as the engine takes a typed one and the service keeps a removed weather file's
 * (a LOCATION line with 5.8 gives 5.75, which moves the sun by at most about 7 minutes). */
export function timeZoneInQuarterHours(timeZone: number): number {
  return Math.round(timeZone * 4) / 4;
}

/** A time zone farther than this from the longitude's own (longitude / 15, hours) is warned about. */
export const FAR_TIME_ZONE_HOURS = 3;

/** Whether *timeZone* is more than FAR_TIME_ZONE_HOURS from the time the sun keeps at *longitude*: likely a mistake (a time zone
 * left from another place, a sign dropped). Real time zones stray from it by up to about 3 hours (Spain by 1).
 *
 * The difference is taken to the nearest whole day: a clock across the date line from its longitude is a day ahead, not 24 hours
 * off (Samoa keeps UTC+13 at longitude -172, where the sun keeps about UTC−11.5). */
export function isTimeZoneFarFromLongitude(timeZone: number, longitude: number): boolean {
  const difference = timeZone - longitude / 15;
  const differenceWithinADay = difference - 24 * Math.round(difference / 24);
  return Math.abs(differenceWithinADay) > FAR_TIME_ZONE_HOURS;
}

// A decimal number with an optional sign, as a web map copies one.
const DECIMAL = "[+-]?\\d+(?:\\.\\d+)?";
const PAIR = new RegExp(`^(${DECIMAL})(?:\\s*,\\s*|\\s+)(${DECIMAL})$`);

/**
 * The latitude and longitude of a pasted text such as "40.5965, 22.9519": two decimal numbers separated by a comma, a space or
 * both. Degrees, minutes and seconds, one number, or a number out of range give null.
 */
export function parsedLatitudeLongitude(text: string): { latitude: number; longitude: number } | null {
  const match = PAIR.exec(text.trim());
  if (match === null) return null;
  const latitude = Number(match[1]), longitude = Number(match[2]);
  if (Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
  return { latitude, longitude };
}

/** Whether the weather file is far enough from the site to be warned about; false when the distance is not known. */
export function isFarWeatherFile(distanceKm: number | null): boolean {
  return distanceKm !== null && distanceKm > FAR_WEATHER_FILE_KM;
}

/** "Thessaloniki, GRC, 14 km from the site"; just the place when the distance is not known. */
export function weatherFileLine(place: string, distanceKm: number | null): string {
  if (distanceKm === null) return place;
  return `${place}, ${Math.round(distanceKm).toLocaleString("en-US")} km from the site`;
}

/** "40.60° N, 22.95° E": two decimals, N and E for zero and above, S and W below. */
export function coordinatesText(latitude: number, longitude: number): string {
  return messages.locationSummaryCoordinates(Math.abs(latitude).toFixed(2), latitude >= 0, Math.abs(longitude).toFixed(2), longitude >= 0);
}

/** A time zone as the offset from UTC: "UTC+2", "UTC−7", "UTC+5:45". */
export function utcOffsetText(timeZone: number): string {
  const sign = timeZone < 0 ? "−" : "+";
  const minutes = Math.round(Math.abs(timeZone) * 60);
  const hours = Math.floor(minutes / 60), rest = minutes % 60;
  return `UTC${sign}${hours}${rest === 0 ? "" : `:${String(rest).padStart(2, "0")}`}`;
}
