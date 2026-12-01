// The Location group of Settings (design/place-on-planet.md, 4.5): what it draws first (the weather file, how far it is from the
// site, and the switch that takes the location from it) and what it adds to the three fields. The fields themselves are the
// form's (setting_presentation.json); the location is saved through the same saver as every shared setting, as three values or as
// three nulls (the service derives the source: typed when it holds the three, the weather file's when it holds none).
import type { ReactNode } from "react";
import type { SiteLocationReply } from "../api_client/client";
import { messages } from "../messages";
import { shownValue, type FormState } from "./form_state";
import { WarningIcon, type SettingFieldExtras } from "./SettingField";
import {
  estimatedTimeZone, isFarWeatherFile, isTimeZoneFarFromLongitude, LOCATION_SETTINGS, parsedLatitudeLongitude, timeZoneInQuarterHours, utcOffsetText,
  weatherFileLine,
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
}

/** What SettingsStep gets for the Location group: its lead, the change handler for its fields and what it adds to them. */
export interface LocationGroup {
  lead: ReactNode;
  onChange: (values: Record<string, unknown>) => void;
  fieldExtras: Record<string, SettingFieldExtras>;
}

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

export function locationGroupOf({ form, site, weatherPlace, hasWeatherFile, weatherBox, disabled, onChange }: LocationGroupInput): LocationGroup {
  const valueOf = (name: LocationSetting) => numberOrNull(shownValue(form, name));
  const timeZone = valueOf("time_zone");
  const longitude = valueOf("longitude");
  // The location comes from the weather file while none of the three is typed; one or two of them is a location being typed.
  const typedCount = LOCATION_SETTINGS.filter((name) => valueOf(name) !== null).length;
  const usesWeatherFile = hasWeatherFile && typedCount === 0;
  const isPartlyTyped = typedCount > 0 && typedCount < LOCATION_SETTINGS.length;
  const fileLocation = site.location?.source === "weather_file" ? site.location : null;
  // The mark of a time zone not checked yet: the form's, once it has been changed here, else the one the service stored.
  const markedByForm = form.userValues.time_zone_estimated;
  const timeZoneEstimated = typeof markedByForm === "boolean" ? markedByForm : site.location?.source === "typed" && site.location.time_zone_estimated;

  // Whether a new longitude replaces the time zone with the new longitude's estimate. Always while the time zone is empty or an
  // estimate not checked yet. Also when the time zone is just the one the longitude before suggests, as the switch copies a weather
  // file's (UTC-7 with Golden's longitude): it says nothing the longitude does not, so it follows it once the new longitude suggests
  // another. A time zone unlike that estimate was set on purpose (Spain's UTC+1) and stays.
  const timeZoneFollows = (newLongitude: number) => {
    if (timeZone === null || timeZoneEstimated) return true;
    const suggestedBefore = longitude === null ? null : estimatedTimeZone(longitude);
    return timeZone === suggestedBefore && estimatedTimeZone(newLongitude) !== timeZone;
  };
  // Typing a longitude fills the time zone with its estimate (timeZoneFollows); the user's own time zone ends the estimate.
  const changeLocation = (values: Record<string, unknown>) => {
    const newLongitude = numberOrNull(values.longitude);
    const timeZoneTyped = numberOrNull(values.time_zone);
    if (newLongitude !== null && !("time_zone" in values) && timeZoneFollows(newLongitude)) {
      onChange({ ...values, time_zone: estimatedTimeZone(newLongitude), time_zone_estimated: true });
    } else if (timeZoneTyped !== null) {
      onChange({ ...values, time_zone_estimated: false });
    } else {
      onChange(values);
    }
  };
  const pasteCoordinates = (text: string) => {
    const pair = parsedLatitudeLongitude(text);
    if (pair === null) return false;
    changeLocation(pair);
    return true;
  };

  const fieldExtras: Record<string, SettingFieldExtras> = {};
  if (usesWeatherFile) {
    for (const name of LOCATION_SETTINGS) fieldExtras[name] = { disabled: true, shownValue: fileLocation?.[name] ?? null };
  } else {
    // One or two of the three typed: the engine refuses the location. The fields draw no error for that refusal (engine_errors.ts
    // puts it under the three); one muted note under the last of them says it, from the form's values, before any save.
    const errorSaidByNote = messages.locationPartlyTyped;
    fieldExtras.latitude = { onPasteText: pasteCoordinates, errorSaidByNote };
    fieldExtras.longitude = { errorSaidByNote };
    const weatherTimeZone = site.weatherTimeZone;
    const notes: string[] = [];
    if (timeZone !== null && timeZoneEstimated) notes.push(messages.timeZoneEstimated);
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

  const switchOn = () => onChange({ latitude: null, longitude: null, time_zone: null, time_zone_estimated: false });
  // The file's values become the typed location; its time zone in quarter hours, which a typed one must be.
  const switchOff = () => {
    if (fileLocation !== null) {
      onChange({ latitude: fileLocation.latitude, longitude: fileLocation.longitude, time_zone: timeZoneInQuarterHours(fileLocation.time_zone),
                 time_zone_estimated: false });
    }
  };
  const lead = (
    <LocationLead weatherBox={weatherBox} weatherLine={hasWeatherFile && weatherPlace !== null && site.weatherDistanceKm !== null
                                                         ? weatherFileLine(weatherPlace, site.weatherDistanceKm) : null}
                  weatherIsFar={isFarWeatherFile(site.weatherDistanceKm)} switchShown={hasWeatherFile} switchOn={usesWeatherFile}
                  switchDisabled={disabled || (usesWeatherFile && fileLocation === null)} onSwitch={usesWeatherFile ? switchOff : switchOn} />
  );
  return { lead, onChange: changeLocation, fieldExtras };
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
