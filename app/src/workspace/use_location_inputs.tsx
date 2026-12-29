// The weather file and the site's location, as Inputs, the setup window and the
// criterion panel show them.
//
// Inputs and the setup window draw the same Location group. The city list and
// the world map come with the app and are read when they are first used.
import { useEffect, useEffectEvent, useRef, useState, type ReactNode } from "react";
import type { ModeInfo } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { InputBox, type InputRole } from "../common/InputBox";
import { WorldMapDialog } from "../common/WorldMapDialog";
import { listedWithAnd, messages } from "../messages";
import { plainModeName } from "../modes";
import type { FormState } from "../settings_form/form_state";
import { useLocationGroup } from "../settings_form/LocationLead";
import { SettingsStep } from "../settings_form/SettingsStep";
import { isLocationSetting, LOCATION_SETTINGS } from "../settings_form/site_location";
import { WEATHER_SETTING } from "./RunBlockerAction";
import type { InputFiles } from "./use_input_files";
import { useLocationPlaces } from "./use_location_places";

const NO_STEP_ERRORS: readonly string[] = [];
const isInLocationGroup = (name: string) => name === "north_deg" || isLocationSetting(name);

interface LocationInputsOptions {
  inputFiles: InputFiles;
  modes: ModeInfo[];
  form: FormState;
  /** Messages of the last save of the shared settings that name no setting. */
  sharedStepErrors: readonly string[];
  onChange: (values: Record<string, unknown>) => void;
  /** Why the inputs cannot change. Null if they can. */
  disabledReason: string | null;
  inputRoles: readonly InputRole[];
}

export interface LocationInputs {
  /** Weather file box for a criterion whose mode lacks its weather file. */
  weatherBoxOfCriterion: ReactNode;
  /** The Location section of Inputs. */
  section: ReactNode;
  /** The Location group of the setup window. */
  inSetup: ReactNode;
  /** The world map. False while it is closed. */
  worldMapDialog: ReactNode;
}

export function useLocationInputs({ inputFiles, modes, form, sharedStepErrors, onChange, disabledReason, inputRoles }: LocationInputsOptions): LocationInputs {
  const { token } = useProjectSession();
  const { files, weather, addFiles, removeFile } = inputFiles;
  const hasLocation = weather.site.location !== null;
  // A mode that reads only the position of the sun can use the location alone.
  const modesNeedingWeatherFile = modes.filter((mode) => mode.needs_epw && !(mode.sun_position_only && hasLocation));
  const weatherHint = messages.weatherNeededFor(listedWithAnd(modesNeedingWeatherFile.map((mode) => plainModeName(mode.name))));
  const weatherBox = (isNeeded: boolean) => (
    <InputBox role="weather" files={files.weather} weatherLocation={weather.location} weatherHint={weatherHint} onAddFiles={addFiles}
              onRemoveFile={removeFile} disabledReason={disabledReason} weatherNeeded={isNeeded} showsDisabledReason={false} />
  );

  const places = useLocationPlaces(token);
  const [worldMapOpen, setWorldMapOpen] = useState(false);
  const worldMapOpenedFrom = useRef<HTMLElement | null>(null);
  const openWorldMap = () => {
    worldMapOpenedFrom.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    places.askForCities();
    places.askForOutline();
    setWorldMapOpen(true);
  };
  const closeWorldMap = () => {
    setWorldMapOpen(false);
    worldMapOpenedFrom.current?.focus();
  };
  const group = useLocationGroup({
    form, site: weather.site, weatherPlace: weather.location, hasWeatherFile: files.weather.length > 0, weatherBox: weatherBox(false),
    disabled: disabledReason !== null, onChange,
    finder: { cities: places.cities, citiesFailed: places.citiesFailed, askForCities: places.askForCities, openMap: openWorldMap },
  });

  // The service derives the source of the location and the distance to the
  // weather file from the stored location.
  const storedLocation = JSON.stringify(LOCATION_SETTINGS.map((name) => form.stored.values[name] ?? null));
  const storedLocationBefore = useRef(storedLocation);
  const refreshSite = useEffectEvent(() => weather.refreshSite());
  useEffect(() => {
    if (storedLocationBefore.current === storedLocation) return;
    storedLocationBefore.current = storedLocation;
    refreshSite();
  }, [storedLocation]);

  return {
    weatherBoxOfCriterion: weatherBox(true),
    section: (
      <SettingsStep form={form} stepErrors={sharedStepErrors} onChange={group.onChange} disabledReason={disabledReason} inputRoles={inputRoles}
                    withoutInputs="disabled" settingShown={isInLocationGroup}
                    groupLeads={{ Location: <><div data-setting={WEATHER_SETTING}>{group.lead}</div>{group.citySearch}</> }} fieldExtras={group.fieldExtras} />
    ),
    inSetup: (
      <SettingsStep form={form} stepErrors={NO_STEP_ERRORS} onChange={group.onChange} disabledReason={disabledReason}
                    settingShown={isInLocationGroup} groupLeads={{ Location: <>{group.lead}{group.citySearch}</> }} fieldExtras={group.fieldExtras} />
    ),
    worldMapDialog: worldMapOpen && (
      <WorldMapDialog outline={places.outline} outlineFailed={places.outlineFailed} cities={places.cities} current={weather.site.location}
                      onUse={(point) => {
                        group.takeMapPoint(point);
                        closeWorldMap();
                      }} onClose={closeWorldMap} />
    ),
  };
}
