// The notice of a new weather file or a new location over the criterion's settings (Criteria): a weather file added or replaced in this
// session (not one the project opened with), or a site whose latitude moved to the other hemisphere in this session (a location typed, or
// taken from the weather file), may call for another analysis period, and the notice offers it, with Keep beside it.
//
// In Solar heating the offer is the cold period of the new file (settings_form/cold_period_request.ts), once the answer for that file
// is in, where its dates differ from the period's; the hours are kept. In the other modes that read a period it is the period
// six months on, where the new file is in the other hemisphere from the one before (a project without one counts as northern:
// the starting values of the modes are northern), unless that covers the same days (a whole year). The hemisphere is the site's: the
// typed latitude, or the file's when no location is typed. A site within the tropics, or without a latitude, has no hemisphere's
// seasons: it brings no such offer, and the hemisphere of the site before it still counts. A new location brings no cold period offer:
// that is read from the weather file.
// The notice is about the period the form showed when the file came: once that period changes, by the notice's button or by
// hand, the change is forgotten (periodChangedSince), so setting the period back does not bring the notice back.
import {
  coverTheSameDays, datesMatch, periodShiftedBySixMonths, periodWithDates, type ColdPeriodState, type Hemisphere, type Period,
  type PeriodDates,
} from "./analysis_period";
import { MODE_WITH_COLD_PERIOD } from "./cold_period_request";

/** A weather file added or replaced, or a location typed, in this session. */
export interface WeatherFileChange {
  /** What came: a weather file, or a location (typed, or the switch back to the file's) that moved the site to the other hemisphere. */
  cause: "weather_file" | "location";
  /** The weather file revision of the new file: the cold period answer the notice waits for is of this one. */
  weatherFileRevision: number;
  /** "<city>, <country>" of the new file; null without a LOCATION line, and for a location. */
  location: string | null;
  /** The hemisphere of the last site the project had with seasons (seasonsOfLatitude); northern when it had none. */
  previousHemisphere: Hemisphere;
  /** The hemisphere whose seasons the new site has; null within the tropics and when it has no latitude the service reads. */
  newHemisphere: Hemisphere | null;
  /** The analysis period the form showed when the file came; null while one of its parts is not set or the mode reads none. */
  periodBefore: Period | null;
}

/** What the form shows now, as far as the notice reads it. */
export interface WeatherChangeSituation {
  mode: string;
  modeReadsPeriod: boolean;
  /** The analysis period the form shows; null while one of its parts is not set or the mode reads none. */
  period: Period | null;
  /** The cold period the page holds (useColdPeriod), and the weather file revision it is the answer for. */
  coldPeriod: ColdPeriodState | null;
  answeredWeatherFileRevision: number | null;
}

export type WeatherChangeSuggestion =
  | { kind: "cold_period"; location: string | null; coldDates: PeriodDates; current: Period; suggested: Period }
  | { kind: "six_months"; cause: WeatherFileChange["cause"]; location: string | null; hemisphere: Hemisphere; suggested: Period };

const samePeriod = (first: Period, second: Period) =>
  (Object.keys(first) as (keyof Period)[]).every((part) => first[part] === second[part]);

/** Whether the period the form shows (null while not set or not read) is no longer the one it showed when the file of *change* came. */
export function periodChangedSince(change: WeatherFileChange, period: Period | null): boolean {
  if (period === null || change.periodBefore === null) return period !== change.periodBefore;
  return !samePeriod(period, change.periodBefore);
}

/** The period the notice offers after *change*, or null when it shows nothing (yet). */
export function weatherChangeSuggestion(change: WeatherFileChange | null, situation: WeatherChangeSituation): WeatherChangeSuggestion | null {
  const { period, coldPeriod } = situation;
  if (change === null || change.periodBefore === null || period === null || !situation.modeReadsPeriod) return null;
  if (!samePeriod(period, change.periodBefore)) return null;
  if (situation.mode === MODE_WITH_COLD_PERIOD) {
    if (change.cause === "location") return null;
    const answerOfNewFile = situation.answeredWeatherFileRevision === change.weatherFileRevision;
    if (!answerOfNewFile || coldPeriod?.kind !== "found" || datesMatch(period, coldPeriod.dates)) return null;
    return { kind: "cold_period", location: change.location, coldDates: coldPeriod.dates, current: period, suggested: periodWithDates(period, coldPeriod.dates) };
  }
  if (change.newHemisphere === null || change.newHemisphere === change.previousHemisphere) return null;
  const suggested = periodShiftedBySixMonths(period);
  if (coverTheSameDays(period, suggested)) return null;
  return { kind: "six_months", cause: change.cause, location: change.location, hemisphere: change.newHemisphere, suggested };
}
