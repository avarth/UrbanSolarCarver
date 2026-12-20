// The Location group of Settings (design/place-on-planet.md, 4.5): what it draws first (the weather file, how far it is from the
// site, and the switch that takes the location from it) and what it adds to the three fields. The fields themselves are the
// form's (setting_presentation.json); the location is saved through the same saver as every shared setting, as three values or as
// three nulls (the service derives the source: typed when it holds the three, the weather file's when it holds none), with
// time_zone_origin, which says where the time zone came from (site_location.ts, TimeZoneOrigin). Under the switch, "Find a city"
// and "Pick on map" (CitySearch.tsx, city_search.ts) fill the three fields from a city of the list that comes with the app, or from
// a point taken on the world map.
import { useRef, type ReactNode } from "react";
import type { SiteLocationReply } from "../api_client/client";
import { messages } from "../messages";
import { nearestCity, TIME_ZONE_FROM_CITY_WITHIN_KM, timeZoneOfMapPoint, type City } from "./city_search";
import { CitySearch } from "./CitySearch";
import { shownValue, type FormState } from "./form_state";
import { WarningIcon, type SettingFieldExtras } from "./SettingField";
import {
  isFarWeatherFile, isTimeZoneFarFromLongitude, LOCATION_SETTINGS, parsedLatitudeLongitude, TIME_ZONE_ORIGINS, timeZoneForLongitude,
  timeZoneInQuarterHours, utcOffsetText, weatherFileLine, type LongitudeEditStart, type TimeZoneOrigin,
} from "./site_location";

/** What the service says about the site (the project and input-files replies), as the page last heard it. */
export interface SiteState {
  location: SiteLocationReply | null;
  /** The distance from the typed site to the weather file's place (km); null without both. */
  weatherDistanceKm: number | null;
  /** The weather file's own time zone; null without a file. */
  weatherTimeZone: number | null;
}

type LocationSetting = typeof LOCATION_SETTINGS[number];

/** What "Find a city" and "Pick on map" need from the page: the city list that comes with the app, and the map window. */
export interface LocationFinder {
  /** The city list; null until it has been asked for and has come. */
  cities: readonly City[] | null;
  citiesFailed: boolean;
  /** Asks the service for the list, once. */
  askForCities: () => void;
  /** Opens the world map; the point taken there comes back through LocationGroup.takeMapPoint. */
  openMap: () => void;
}

interface LocationGroupInput {
  form: FormState;
  site: SiteState;
  /** The weather file's place ("Thessaloniki, GRC"); null without one or when its place is not known. */
  weatherPlace: string | null;
  hasWeatherFile: boolean;
  /** The weather file's box, drawn first. */
  weatherBox: ReactNode;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
  /** Without it the group has no city search and no map button. */
  finder?: LocationFinder;
}

/** What SettingsStep gets for the Location group: its lead, the change handler for its fields and what it adds to them. */
export interface LocationGroup {
  lead: ReactNode;
  /** "Find a city" and "Pick on map", drawn after the lead; null where the group has no finder. Apart from the lead, which a page
   * may wrap to send the focus to the weather file's box. */
  citySearch: ReactNode;
  onChange: (values: Record<string, unknown>) => void;
  fieldExtras: Record<string, SettingFieldExtras>;
  /** Fills the location from a point taken on the world map: its coordinates, and the time zone of the nearest listed city or of
   * its longitude (city_search.ts, timeZoneOfMapPoint). */
  takeMapPoint: (point: { latitude: number; longitude: number }) => void;
}

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

/** Where the time zone shown came from: the form's, once it has been changed here, else the one the service stored. */
function timeZoneOriginOf(form: FormState, site: SiteState): TimeZoneOrigin {
  const setByForm = TIME_ZONE_ORIGINS.find((origin) => origin === form.userValues.time_zone_origin);
  return setByForm ?? site.location?.time_zone_origin ?? "typed";
}

export function useLocationGroup({ form, site, weatherPlace, hasWeatherFile, weatherBox, disabled, onChange, finder }: LocationGroupInput): LocationGroup {
  const valueOf = (name: LocationSetting) => numberOrNull(shownValue(form, name));
  const timeZone = valueOf("time_zone");
  const longitude = valueOf("longitude");
  const latitude = valueOf("latitude");
  const cities = finder?.cities ?? null;
  // The location comes from the weather file while none of the three is typed; one or two of them is a location being typed.
  const typedCount = LOCATION_SETTINGS.filter((name) => valueOf(name) !== null).length;
  const usesWeatherFile = hasWeatherFile && typedCount === 0;
  const isPartlyTyped = typedCount > 0 && typedCount < LOCATION_SETTINGS.length;
  const fileLocation = site.location?.source === "weather_file" ? site.location : null;
  const timeZoneOrigin = timeZoneOriginOf(form, site);

  // The longitude field passes on every keystroke ("3" on the way to "30"), so whether the time zone follows is decided from the
  // values the longitude edit began with, kept here from its first change until the field is left or goes away (the Settings
  // window closed with Escape: no blur), or another field changes.
  const longitudeEditStart = useRef<LongitudeEditStart | null>(null);
  const valuesNow = (): LongitudeEditStart => ({ longitude, timeZone, timeZoneOrigin });
  // *values* with the time zone the new longitude gives (timeZoneForLongitude), when that is not the one shown.
  const withTimeZoneOfLongitude = (values: Record<string, unknown>, start: LongitudeEditStart) => {
    const next = timeZoneForLongitude(start, numberOrNull(values.longitude));
    if (next.timeZone === timeZone && next.timeZoneOrigin === timeZoneOrigin) return values;
    return { ...values, time_zone: next.timeZone, time_zone_origin: next.timeZoneOrigin };
  };
  // Typing a longitude may fill the time zone with its estimate; the user's own time zone ends the estimate.
  const changeLocation = (values: Record<string, unknown>) => {
    if ("longitude" in values && !("time_zone" in values)) {
      longitudeEditStart.current ??= valuesNow();
      onChange(withTimeZoneOfLongitude(values, longitudeEditStart.current));
      return;
    }
    longitudeEditStart.current = null;
    onChange(numberOrNull(values.time_zone) !== null ? { ...values, time_zone_origin: "typed" } : values);
  };
  // A pasted pair is a whole new longitude at once: decided from the values shown.
  const pasteCoordinates = (text: string) => {
    const pair = parsedLatitudeLongitude(text);
    if (pair === null) return false;
    longitudeEditStart.current = null;
    onChange(withTimeZoneOfLongitude(pair, valuesNow()));
    return true;
  };
  const endLongitudeEdit = () => {
    longitudeEditStart.current = null;
  };

  const fieldExtras: Record<string, SettingFieldExtras> = {};
  if (usesWeatherFile) {
    for (const name of LOCATION_SETTINGS) fieldExtras[name] = { disabled: true, shownValue: fileLocation?.[name] ?? null };
  } else {
    // One or two of the three typed: the engine refuses the location. The fields draw no error for that refusal (engine_errors.ts
    // puts it under the three); one muted note under the last of them says it, from the form's values, before any save.
    const errorSaidByNote = messages.locationPartlyTyped;
    fieldExtras.latitude = { onPasteText: pasteCoordinates, errorSaidByNote };
    fieldExtras.longitude = { errorSaidByNote, onLeave: endLongitudeEdit };
    const weatherTimeZone = site.weatherTimeZone;
    const notes: string[] = [];
    if (timeZone !== null && timeZoneOrigin === "estimated") notes.push(messages.timeZoneEstimated);
    if (timeZone !== null && timeZoneOrigin === "weather_file_unchecked") notes.push(messages.timeZoneFromWeatherFileUnchecked);
    if (timeZone !== null && timeZoneOrigin === "nearest_city") {
      // The city is named when the list is here (it is, right after the map); a project opened later says it without the name.
      const near = cities === null || latitude === null || longitude === null ? null
        : nearestCity(cities, latitude, longitude, TIME_ZONE_FROM_CITY_WITHIN_KM);
      notes.push(near === null ? messages.timeZoneFromNearestCityUnnamed
                               : messages.timeZoneFromNearestCity(near.city.name, Math.round(near.distanceKm)));
    }
    if (isPartlyTyped) notes.push(messages.locationPartlyTyped);
    const warnings: string[] = [];
    if (timeZone !== null && weatherTimeZone !== null && timeZone !== weatherTimeZone) {
      warnings.push(messages.timeZonesDiffer(utcOffsetText(weatherTimeZone), utcOffsetText(timeZone)));
    }
    if (timeZone !== null && longitude !== null && isTimeZoneFarFromLongitude(timeZone, longitude)) {
      warnings.push(messages.timeZoneFarFromLongitude(utcOffsetText(timeZone)));
    }
    fieldExtras.time_zone = { notes, warnings, errorSaidByNote };
  }

  const switchOn = () => {
    longitudeEditStart.current = null;
    onChange({ latitude: null, longitude: null, time_zone: null, time_zone_origin: "typed" });
  };
  // The file's values become the typed location; its time zone in quarter hours, which a typed one must be, and marked as the
  // file's: it follows a new longitude, and is not an estimate to check.
  const switchOff = () => {
    if (fileLocation !== null) {
      longitudeEditStart.current = null;
      onChange({ latitude: fileLocation.latitude, longitude: fileLocation.longitude, time_zone: timeZoneInQuarterHours(fileLocation.time_zone),
                 time_zone_origin: "weather_file" });
    }
  };
  // A city's time zone is known: it is the user's choice, like a typed one, and needs no checking.
  const pickCity = (city: City) => {
    longitudeEditStart.current = null;
    onChange({ latitude: city.latitude, longitude: city.longitude, time_zone: city.timeZone, time_zone_origin: "typed" });
  };
  // A point of the map has no time zone of its own: the nearest city's or the longitude's, marked to check. A zone the user typed
  // stays "typed" when the point gives the same one.
  const takeMapPoint = (point: { latitude: number; longitude: number }) => {
    longitudeEditStart.current = null;
    const zone = timeZoneOfMapPoint(cities, point.latitude, point.longitude);
    const alreadyTyped = !usesWeatherFile && timeZoneOrigin === "typed" && timeZone === zone.timeZone;
    onChange({ latitude: point.latitude, longitude: point.longitude, time_zone: zone.timeZone,
               time_zone_origin: alreadyTyped ? "typed" : zone.timeZoneOrigin });
  };
  const citySearch = finder === undefined ? null : (
    <CitySearch cities={cities} citiesFailed={finder.citiesFailed} onNeedCities={finder.askForCities} onPick={pickCity} onOpenMap={finder.openMap}
                disabled={disabled} />
  );
  const lead = (
    <LocationLead weatherBox={weatherBox} weatherLine={hasWeatherFile && weatherPlace !== null && site.weatherDistanceKm !== null
                                                         ? weatherFileLine(weatherPlace, site.weatherDistanceKm) : null}
                  weatherIsFar={isFarWeatherFile(site.weatherDistanceKm)} switchShown={hasWeatherFile} switchOn={usesWeatherFile}
                  switchDisabled={disabled || (usesWeatherFile && fileLocation === null)} onSwitch={usesWeatherFile ? switchOff : switchOn} />
  );
  return { lead, citySearch, onChange: changeLocation, fieldExtras, takeMapPoint };
}

interface LocationLeadProps {
  weatherBox: ReactNode;
  /** "Thessaloniki, GRC, 14 km from the site"; null when the distance is not known. */
  weatherLine: string | null;
  weatherIsFar: boolean;
  /** The switch is shown only with a weather file. */
  switchShown: boolean;
  switchOn: boolean;
  switchDisabled: boolean;
  onSwitch: () => void;
}

/** The weather file, the line about its distance from the site (a warning when far), and "Use the weather file's location". */
export function LocationLead({ weatherBox, weatherLine, weatherIsFar, switchShown, switchOn, switchDisabled, onSwitch }: LocationLeadProps) {
  return (
    <div className="location-lead">
      {weatherBox}
      {weatherLine !== null && (weatherIsFar ? <p className="setting-error"><WarningIcon /><span>{weatherLine}</span></p>
                                             : <p className="setting-note">{weatherLine}</p>)}
      {switchShown && (
        <label className="location-switch">
          <input type="checkbox" role="switch" className="setting-switch" aria-label={messages.useWeatherFileLocation} checked={switchOn}
                 disabled={switchDisabled} onChange={onSwitch} />
          <span>{messages.useWeatherFileLocation}</span>
        </label>
      )}
    </div>
  );
}
