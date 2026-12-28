// What Simulate shows of the selected study on the 3D view: its values (GET studies/{id}/values, read while Simulate is open, again
// after each run) with the geometry the study stands on the plot (its setting "geometry"), the colouring (kept across studies), the
// colour range and palette, and what the view, the legend and the result card draw from them. One study at a time: the values of
// another study are not drawn once one is selected. The statistics are computed once per set of values; the shares at the target once
// per target. The result card has the points on the study's geometry (the service puts them last) apart from the others, and those
// by the way they face.
//
// The colour range (decided 2026-10-28): a low and a high end; the palette runs between them and values beyond either end take that
// end's colour. By value the ends are the study's target (the low end, which the result card's "at target" reads) and target_max,
// saved with the study, by default 0 and the 99th percentile of the values shown (a few high values, a roof turned to the sun, would
// otherwise leave the rest in the middle of the palette; the bar still runs to the highest). By share they are percentages of the no-build value, 0 and 100 by
// default, kept for each study while the app is open. The palettes are pinned (decided 2026-10-28): magma by value (sky for a view
// study), viridis by share.
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { ApiError, getStudySkyPatches, getStudyValues, reportServiceProblem, type SkyDome, type StudyChange } from "../api_client/client";
import { useProjectSession } from "../api_client/project_session";
import { useLatest } from "../hooks/use_latest";
import { messages } from "../messages";
import type { RunLoop } from "../common/run_state";
import { valuePaletteOf, type StudyPalette } from "../viewer/study_palettes";
import { columnOf, countedPoints, highestOf, largeLossMarks, OPEN_COLUMN, percentile, SMALLEST_NAMED_SHARE, valuesAt, type ColourBy, type StudyStand, type StudyView, STUDY_STANDS } from "../viewer/study_values";
import { decodeStudyValues, MissingPatchesError, type HeldPatches, type StudyValues } from "../viewer/study_values_decoder";
import { seenWith } from "../viewer/viewpoint";

import type { StudiesHook } from "./use_studies";
import { studyCardFromParts, studyCardPartsOf, type StudyCard } from "./study_card";
import { viewStudyCardFromParts, viewStudyCardPartsOf, withFeatureNames, type ViewStudyCard } from "./view_study_card";
import { featuresPickedBy, namesOfPicked, type StudyFeature } from "./study_features";

const NOT_FOUND = 404;
/** How many studies keep their patches for the next read. */
const HELD_PATCH_STUDIES = 3;
const FULL_SHARE: [number, number] = [0, 100];
const NO_FEATURES: readonly StudyFeature[] = [];

interface StudyViewSource {
  studies: StudiesHook;
  /** Simulate is open: the values are read only then. */
  active: boolean;
  runs: RunLoop;
  /** The studies cannot be changed now (a run of the project): the saved ends wait. */
  editDisabled: boolean;
  /** The project's north (degrees clockwise from +y): the facades of the study's geometry are grouped by the compass point they face. */
  northDegrees: number;
  /** The project's distant features: the card of a study that looks for several names them as they are called now. */
  viewFeatures?: readonly StudyFeature[];
}

/** The legend's content: the scale the bar spans, the two ends of the colour range on it, and what it is coloured by. */
export interface StudyLegend {
  label: string;
  unit: string;
  mode: ColourBy;
  /** The extent of the bar: 0 to 100 (%) by share, 0 to the highest value otherwise. */
  scale: [number, number];
  /** The two ends of the colour range. */
  low: number;
  high: number;
  palette: StudyPalette;
  /** The ends cannot be moved now (a run of the project); by value they are saved with the study. */
  disabled: boolean;
}

export type { StudyCard } from "./study_card";

export interface StudyViewHook {
  /** What the selected study stands on the plot (max_volume without a selected study). */
  geometry: StudyStand;
  /** How the values are coloured (kept across studies): share of the no-build value, or the value. */
  colourBy: ColourBy;
  setColourBy: (colourBy: ColourBy) => void;
  /** The points that lose a large part of what the empty site gives keep their colour and the others are grey (kept across studies). */
  largeLossShown: boolean;
  setLargeLossShown: (shown: boolean) => void;
  /** The selected study is shown on the view (its values, legend and result card); off, nothing of it is drawn. */
  shownOnView: boolean;
  setShownOnView: (shown: boolean) => void;
  /** The selected study is out of date: the view's stamp says so. */
  studyOutOfDate: boolean;
  /** The selected study has a result whose values are not read during a run: the view says they are shown when it ends. */
  waitingForRun: boolean;
  /** What the 3D view draws; null without a selected study whose values have its geometry's column. */
  view: StudyView | null;
  /** The selected study's sky dome (the value each patch carried) and its legend title; null while nothing is drawn, for a sun
   * hours study, or for a result from before the patch values were kept. Design's dome is not shown in Simulate. */
  skyDome: SkyDome | null;
  skyDomeTitle: string;
  /** The selected study measures the sky but its result has no sky patches (run before they were kept): its dome needs a run. */
  skyDomeMissing: boolean;
  /** The legend and the result card; null when the view draws nothing. A study of sun and sky has *card*, a view study *viewCard*. */
  legend: StudyLegend | null;
  card: StudyCard | null;
  viewCard: ViewStudyCard | null;
  /** The selected study has no result to draw: the view says so, with why it cannot run (null: it only has to be run). Null when it has. */
  withoutResult: { reason: string | null } | null;
  /** The colouring can be switched to the share of the empty site: not for a view study of the new building, which has no empty site. */
  shareOffered: boolean;
  /** Moves the low or the high end of the colour range (null: back to its default); by value it is saved with the selected study once
   * the gesture ends. */
  setRangeEnd: (end: "low" | "high", value: number | null) => void;
}

/** How long after the last change of a saved end it is saved: a held arrow key is one save, of the value it ended on. */
export const TARGET_SAVE_DELAY_MILLISECONDS = 300;

/** What a study stands on the plot, from its settings: the maximum volume until one is chosen. */
export function standOf(settings: Record<string, unknown> | undefined): StudyStand {
  const stand = settings?.geometry;
  return STUDY_STANDS.find((each) => each === stand) ?? "max_volume";
}

/** The values of a view study's *result* as its *settings* show them, made again only when one of the two changes. */
function useSeenValues(result: StudyValues | null, settings: Record<string, unknown> | undefined) {
  return useMemo(() => (result === null ? null : seenWith(result, settings)), [result, settings]);
}

export function useStudyView({ studies, active, runs, editDisabled, northDegrees, viewFeatures = NO_FEATURES }: StudyViewSource): StudyViewHook {
  const { token, project, onServiceProblem } = useProjectSession();
  const [chosenColourBy, setColourBy] = useState<ColourBy>("value");
  const [largeLossShown, setLargeLossShown] = useState(false);
  const [shownOnView, setShownOnView] = useState(true);
  // By share: each study's range, while the app is open.
  const [shareRanges, setShareRanges] = useState<Record<string, [number, number]>>({});
  const [loaded, setLoaded] = useState<{ id: string; values: StudyValues } | null>(null);
  const [loadedSky, setLoadedSky] = useState<{ id: string; dome: SkyDome | null } | null>(null);
  // The saved ends being saved, shown until the study's entry has them.
  const [saving, setSaving] = useState<{ id: string; change: StudyChange } | null>(null);

  const selected = studies.studies.find((study) => study.entry.id === studies.selectedId) ?? null;
  const selectedId = selected?.entry.id ?? null;
  const viewFrom = selected?.entry.view_from ?? null;
  const shareOffered = viewFrom !== "building";
  const colourBy = shareOffered ? chosenColourBy : "value";
  const palette = colourBy === "share" ? "viridis" : valuePaletteOf(viewFrom);
  // Made before the memos that read the study: the React Compiler takes a call given part of the study as one that may change it.
  const skyDomeTitle = messages.studySkyDomeLegend(selected?.entry.metric);
  const geometry = standOf(selected?.entry.settings);
  const hasResult = selected !== null && (selected.state === "current" || selected.state === "out_of_date");
  const running = runs.activeRun !== null;
  const reportReadProblem = useEffectEvent((error: unknown) => {
    if (!(error instanceof ApiError && error.status === NOT_FOUND)) reportServiceProblem(error, onServiceProblem);
  });
  // Read when a study with a result is selected, and again when a run ends (a simulation writes new values); not during a run. They
  // are let go when Simulate closes (tens of megabytes on a district) and read again when it opens.
  if (!active && (loaded !== null || loadedSky !== null)) {
    setLoaded(null);
    setLoadedSky(null);
  }
  // The patches of the studies read last, with their points key: a study keeps its points between runs, so after a run the service
  // sends only the values (the patches are 48 bytes a point, a value 4). Let go with the values when Simulate closes.
  const heldPatches = useRef(new Map<string, HeldPatches>());
  useEffect(() => {
    if (!active) heldPatches.current.clear();
  }, [active]);
  useEffect(() => {
    if (!active || !hasResult || running || selectedId === null) return;
    let wanted = true;
    const read = async (): Promise<StudyValues> => {
      const held = heldPatches.current.get(selectedId);
      try {
        return decodeStudyValues(await getStudyValues(token, project, selectedId, held?.pointsKey), held);
      } catch (error) {
        if (!(error instanceof MissingPatchesError)) throw error;
        return decodeStudyValues(await getStudyValues(token, project, selectedId));
      }
    };
    read().then((studyValues) => {
      if (!wanted) return;
      const key = studyValues.header.points_key;
      const patches = heldPatches.current;
      patches.delete(selectedId);
      if (typeof key === "string") patches.set(selectedId, { pointsKey: key, quads: studyValues.quads });
      while (patches.size > HELD_PATCH_STUDIES) patches.delete(patches.keys().next().value!);       // the oldest first
      setLoaded({ id: selectedId, values: studyValues });
    }).catch((error: unknown) => {
      if (!wanted) return;
      setLoaded(null);
      reportReadProblem(error);
    });
    // The sky dome is read beside the values; a result without one answers null (a sun hours study, or one from before it was kept).
    getStudySkyPatches(token, project, selectedId).then((dome) => {
      if (wanted) setLoadedSky({ id: selectedId, dome });
    }).catch((error: unknown) => {
      if (!wanted) return;
      setLoadedSky({ id: selectedId, dome: null });
      reportReadProblem(error);
    });
    return () => { wanted = false; };
  }, [active, token, project, selectedId, hasResult, running]);

  const result = hasResult && loaded !== null && loaded.id === selectedId ? loaded.values : null;
  // A view study's values are those from its viewpoint, which switches without a run; nothing is drawn until one is chosen
  const seen = useSeenValues(viewFrom === null ? null : result, selected?.entry.settings);
  const values = viewFrom === null ? result : seen;
  const column = columnOf(geometry);
  // A result of another geometry than the study accounts for now (run before the study changed) is not drawn, even when it has the
  // column (every result has "open"): nothing is drawn until the study runs again, and the stamp says it is out of date.
  const resultGeometry = values?.header.geometry ?? geometry;
  const shown = resultGeometry === geometry ? values?.values[column] ?? null : null;
  const savedEnd = (key: "target" | "target_max"): number | null => {
    if (selected === null) return null;
    if (saving?.id === selectedId && key in saving.change) return saving.change[key] ?? null;
    return selected.entry[key] ?? null;
  };
  const target = savedEnd("target");
  const targetMax = savedEnd("target_max");

  // The points on the study's geometry are the last ones; the card has them apart, and by the way they face.
  const parts = useMemo(() => (shown === null || values === null || viewFrom !== null ? null : studyCardPartsOf(values, shown, geometry, northDegrees)),
    [shown, values, viewFrom, geometry, northDegrees]);
  const card = useMemo((): StudyCard | null => (parts === null || values === null ? null : studyCardFromParts(parts, values, geometry, target)),
    [parts, target, geometry, values]);
  const viewParts = useMemo(() => (shown === null || seen === null ? null : viewStudyCardPartsOf(seen, geometry, northDegrees)),
    [shown, seen, geometry, northDegrees]);
  const viewCard = useMemo((): ViewStudyCard | null => {
    if (viewParts === null) return null;
    const made = viewStudyCardFromParts(viewParts, target);
    return selected?.state === "current" ? withFeatureNames(made, namesOfPicked(featuresPickedBy(selected.entry), viewFeatures)) : made;
  }, [viewParts, target, selected, viewFeatures]);
  // The points of the bar's first part. A study without any keeps all its colours: it has no button to turn the marks off with
  const counted = parts?.counted ?? viewParts?.counted ?? null;
  const largeShare = (parts === null ? viewParts?.cases.at(-1)?.loss : parts.loss)?.large ?? 0;
  const marked = useMemo(() => {
    const open = values?.values[OPEN_COLUMN];
    if (!largeLossShown || largeShare < SMALLEST_NAMED_SHARE || shown === null || open === undefined || counted === null) return null;
    return largeLossMarks(shown, open, counted);
  }, [largeLossShown, largeShare, shown, values, counted]);
  // The points of a view study without a figure (drawn grey) set no end of the colours
  const valued = useMemo(() => (shown === null ? null : values?.leftOut == null ? shown : valuesAt(shown, countedPoints(undefined, shown.length, values.leftOut))), [shown, values]);
  const highest = useMemo(() => (valued === null ? 0 : highestOf(valued)), [valued]);
  /** The default high end by value: the 99th percentile. */
  const defaultHigh = useMemo(() => (valued === null || valued.length === 0 ? 0
    : Number(percentile(Float32Array.from(valued).sort(), 0.99).toPrecision(6))), [valued]);

  // The colour range on the scale shown.
  const byShare = colourBy === "share";
  const shareRange = (selectedId !== null ? shareRanges[selectedId] : undefined) ?? FULL_SHARE;
  // A saved high end at or below the target (an earlier legend let the two meet) counts as none.
  const valueHigh = targetMax !== null && targetMax > (target ?? 0) ? targetMax : defaultHigh > (target ?? 0) ? defaultHigh : highest;
  const [low, high]: [number, number] = byShare ? shareRange : [target ?? 0, valueHigh];
  const scale: [number, number] = byShare ? FULL_SHARE : [0, Math.max(highest, valueHigh, target ?? 0)];

  const unit = values?.header.unit ?? "";
  const metricLabel = studies.metrics.find((metric) => metric.name === selected?.entry.metric)?.label ?? "";
  const label = seen === null ? metricLabel : `${metricLabel}, ${messages.viewpointLegend[seen.viewpoint]}`;
  const drawn = shownOnView && values !== null && shown !== null && selected !== null;
  // A saved end shows at once; it is saved once a gesture ends: TARGET_SAVE_DELAY_MILLISECONDS after the last change (a drag gives
  // one change, at its release; held or repeated keys many). The saves go one after another, so the service applies them in order.
  const latestStudies = useLatest(studies);
  const pendingSave = useRef<{ id: string; change: StudyChange; timer: ReturnType<typeof setTimeout> } | null>(null);
  const saves = useRef<Promise<unknown>>(Promise.resolve());
  const save = (id: string, sent: StudyChange) => {
    const done = () => setSaving((current) => (current?.id === id && current.change === sent ? null : current));
    saves.current = saves.current.then(() => latestStudies.current.update(id, sent)).then(done, (error: unknown) => {
      done();
      reportServiceProblem(error, onServiceProblem);
    });
  };
  const flushSave = () => {
    const pending = pendingSave.current;
    if (pending === null) return;
    clearTimeout(pending.timer);
    pendingSave.current = null;
    save(pending.id, pending.change);
  };
  const flushOnClose = useEffectEvent(() => flushSave());
  useEffect(() => () => flushOnClose(), []);         // an end still waiting is saved when the workspace closes
  const saveEnd = (key: "target" | "target_max", next: number | null) => {
    if (selectedId === null) return;
    if (pendingSave.current !== null && pendingSave.current.id !== selectedId) flushSave();
    const earlier = pendingSave.current?.id === selectedId ? pendingSave.current.change : {};
    if (pendingSave.current !== null) clearTimeout(pendingSave.current.timer);
    const merged: StudyChange = { ...earlier, [key]: next };
    setSaving({ id: selectedId, change: merged });
    pendingSave.current = { id: selectedId, change: merged, timer: setTimeout(flushSave, TARGET_SAVE_DELAY_MILLISECONDS) };
  };
  const setRangeEnd = (end: "low" | "high", next: number | null) => {
    if (selectedId === null) return;
    if (byShare) {
      const [shareLow, shareHigh] = shareRange;
      const range: [number, number] = end === "low" ? [next ?? FULL_SHARE[0], shareHigh] : [shareLow, next ?? FULL_SHARE[1]];
      setShareRanges((ranges) => ({ ...ranges, [selectedId]: range }));
      return;
    }
    saveEnd(end === "low" ? "target" : "target_max", next);
  };

  return {
    geometry, colourBy, setColourBy, largeLossShown, setLargeLossShown, shownOnView, setShownOnView, setRangeEnd,
    waitingForRun: active && running && hasResult && values === null,
    studyOutOfDate: active && shownOnView && selected?.state === "out_of_date",       // a hidden study shows no stamp
    skyDome: drawn && loadedSky?.id === selectedId ? loadedSky.dome : null,
    skyDomeMissing: drawn && loadedSky?.id === selectedId && loadedSky.dome === null && selected?.entry.metric !== "sun_hours" && viewFrom === null,
    skyDomeTitle,
    view: drawn ? { values, column, colourBy, range: [low, high], palette, unit, dimmed: selected.state === "out_of_date", marked } : null,
    legend: drawn && valued !== null && valued.length > 0 ? { label, unit, mode: colourBy, scale, low, high, palette, disabled: !byShare && editDisabled } : null,
    card: drawn ? card : null,
    viewCard: drawn ? viewCard : null,
    withoutResult: active && shownOnView && !running && selected !== null && !hasResult ? { reason: selected.state === "refused" ? selected.reason ?? null : null } : null,
    shareOffered,
  };
}
