// The notice that a new weather file or location may need another period.
//
// The notice is shown in the editor of the shown criterion, whose period it is
// about. It ends when the user answers it or changes the period.
import { useEffect } from "react";
import type { WeatherChangeNoticeContent } from "../settings_form/SettingsStep";
import { useChangedDuringRender } from "../hooks/use_changed_during_render";
import { useColdPeriod, type ColdPeriodState } from "../settings_form/cold_period_request";
import type { FormState } from "../settings_form/form_state";
import { ANALYSIS_PERIOD_FIELDS, fieldSettingOf } from "../settings_form/presentation";
import { periodChangedSince, weatherChangeSuggestion } from "../settings_form/weather_change_notice";
import { analysisPeriodOf } from "../steps/sun_path_request";
import type { InputFiles } from "./use_input_files";
import type { Navigation } from "./use_navigation";

interface WeatherChangeOptions {
  weather: InputFiles["weather"];
  hasWeatherFile: boolean;
  form: FormState;
  /** Whether the mode of the form reads a period. */
  modeReadsPeriod: boolean;
  /** Whether the shown criterion counts its hours by a typical building. */
  energyWeighted: boolean;
  navigation: Navigation;
}

interface WeatherChange {
  coldPeriod: ColdPeriodState | null;
  /** Null without a notice. */
  notice: WeatherChangeNoticeContent | null;
}

export function useWeatherChangeNotice({ weather, hasWeatherFile, form, modeReadsPeriod, energyWeighted, navigation }: WeatherChangeOptions): WeatherChange {
  const { fileChange, setFileChange } = weather;
  const { coldPeriod, answeredWeatherFileRevision } = useColdPeriod({ form, hasWeatherFile, weatherFileRevision: weather.fileRevision });
  const period = analysisPeriodOf(form, modeReadsPeriod);
  // The cold period belongs to the cold hours rule, which a criterion with a
  // typical building does not use.
  const suggestion = weatherChangeSuggestion(fileChange, {
    mode: form.mode, modeReadsPeriod, period, coldPeriod: energyWeighted ? null : coldPeriod, answeredWeatherFileRevision,
  });

  // A changed period ends the notice for good, even if the user sets the same
  // period again.
  const isOutlived = fileChange !== null && periodChangedSince(fileChange, period);
  useEffect(() => {
    if (isOutlived) setFileChange(null);
  }, [isOutlived, setFileChange]);

  // The Criteria step opens on the editor that holds the notice. The user can
  // go to the list afterwards.
  const needsEditor = navigation.openStep === "criteria" && suggestion !== null;
  useChangedDuringRender(needsEditor, () => {
    if (needsEditor) navigation.showInCriteria("editor");
  }, { before: false });

  // The button that ends the notice goes away with it, so the focus moves to
  // the period.
  const onDismiss = () => {
    setFileChange(null);
    navigation.focusSettingInPanel(fieldSettingOf(ANALYSIS_PERIOD_FIELDS[0]));
  };
  return { coldPeriod, notice: suggestion === null ? null : { suggestion, onDismiss } };
}
