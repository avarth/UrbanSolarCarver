// A criterion's panel (spec 7.1, 7.2), in three folded sections (PanelSection): Test surfaces (SurfaceSetSwitches), Settings (the criterion's mode by name, a note on it,
// the weather box and the values reset by the mode, then the analysis settings that are criterion keys, SettingsStep) and Carving rule
// (CarvingStep, put together in result_steps.tsx). Run analysis is in the bar pinned under the steps
// (CriteriaRunBar). The shared settings are in the project settings window (ProjectSettingsDialog). The open sections are the workspace's (usePanelSections); a section opens
// when something it shows appears: no test surfaces or the weather box (of a criterion that is on), a field with an
// error of the criterion's save, or the values reset. A criterion just selected shows them all as new. A criterion
// that is off needs neither test surfaces nor a weather file, and its closed Carving rule reads Off. The notice of a new weather file
// is under the Settings header, open or closed. In Solar heating, Settings starts with Which hours count: Cold hours (the balance
// temperature rule) or Energy-weighted, which hides the balance temperature and shows the typical building's box, whose Edit
// building opens its window (TypicalBuildingSheet). In Views, Settings starts with View from, then the tick list of the project's view features
// (ViewFeaturePicks), whose Draw features button opens the window where they are made, under Look at (ViewLookAt): Distant features or
// Targets, whose tick list is the project's surface sets (ViewTargetPicks). A set cannot be a target and a test surface of the same criterion.
import { useEffectEvent, useId, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import type { InputFileInfo, ViewLookAt as ViewLookAtChoice } from "../api_client/client";
import { inSentence, listedWithAnd, messages } from "../messages";
import { plainModeName } from "../modes";
import type { ColdPeriodState, Hemisphere } from "../settings_form/analysis_period";
import { shownValue, type FormState } from "../settings_form/form_state";
import { BALANCE_TEMPERATURE_FIELDS, settingView } from "../settings_form/presentation";
import { SettingField } from "../settings_form/SettingField";
import { SettingTooltip } from "../settings_form/SettingTooltip";
import { useDialogRequest } from "../common/dialogs";
import { SettingsStep, WeatherChangeRegion, type WeatherChangeNoticeContent } from "../settings_form/SettingsStep";
import { PanelSection, type PanelSections } from "./PanelSection";
import { SurfaceSetSwitches } from "./SurfaceSetSwitches";
import { ViewFeaturePicks, type ViewFeaturePicksProps } from "./ViewFeaturePicks";
import { ViewLookAt, ViewTargetPicks } from "./ViewTargetPicks";
import { TypicalBuildingBox, TypicalBuildingSheet } from "./TypicalBuildingSheet";
import type { TypicalBuildingHook } from "./use_typical_building";
import {
  carvingRuleSummary, criterionSettingsSummary, PANEL_SECTIONS, settingsToFixBySection, testSurfacesSummary, type PanelSectionId,
} from "./section_summaries";
import { StandingPersonNote } from "../common/StandingPersonNote";
import { standingPersonOf, VIEWPOINT_SETTING } from "../viewer/viewpoint";
import "../theme/panels.css";

export interface CriterionPanelProps extends PanelSections {
  /** The criterion's test surface files, with their triangle counts. */
  testSurfaces: InputFileInfo[];
  /** Whether the chain uses the criterion; while it is off it needs no test surfaces nor weather file. Absent: true. */
  criterionOn?: boolean;
  /** The files of the test surfaces the 3D view cannot draw. */
  testSurfaceDrawingProblems?: string[];
  /** The project's surface sets, each with a switch (design/test-surfaces-on-context.md). */
  surfaceSets: InputFileInfo[];
  /** Switches a set on or off for the criterion; resolves with the reason it could not, or null. */
  onToggleTestSurface: (fileName: string, on: boolean) => Promise<string | null>;
  /** Opens the Site section, where the sets are added. */
  onOpenSite: () => void;
  /** Opens Project settings, which holds the numbers said under View from. */
  onOpenProjectSettings: () => void;
  /** The settings the panel shows: the criterion's, with the shared ones they are read with. */
  form: FormState;
  /** The messages of the criterion's last save that name no setting. */
  stepErrors: readonly string[];
  criterionKeys: ReadonlySet<string>;
  onChange: (values: Record<string, unknown>) => void;
  /** Why the criterion cannot be changed now (a run is in progress); null when it can. */
  disabledReason: string | null;
  /** The weather box under the tiles, when the criterion's mode needs a weather file the project lacks. */
  weatherDropZone: ReactNode;
  inputRoles?: readonly string[];
  coldPeriod?: ColdPeriodState | null;
  hemisphere?: Hemisphere;
  weatherChangeNotice?: WeatherChangeNoticeContent | null;
  /** The criterion's carving rule, or why it waits for an analysis. */
  carvingRule: ReactNode;
  /** The tick list of a Views criterion's features; absent: none is shown. */
  viewFeatures?: ViewFeaturePicksProps;
  /** What a Views criterion looks at and its targets; absent: no Look at is shown, the features only. */
  viewTargets?: ViewTargetsProps;
  /** The unit of the mode's scores, for a cutoff in the carving rule's summary; absent: none. */
  scoreUnit?: string;
  /** Which hours count and the typical building, shown in Solar heating; absent: neither is shown. */
  hoursCounted?: HoursCountedProps;
}

export interface ViewTargetsProps {
  lookAt: ViewLookAtChoice;
  onLookAt: (lookAt: ViewLookAtChoice) => void;
  /** The file names of the surface sets the criterion picks as targets (kept while it looks at distant features). */
  picked: readonly string[];
  /** Saves the picks: the files of the ticked sets in the order of the project's sets. */
  onPick: (files: string[]) => void;
  /** One line under the list: why the last pick was refused; absent: none. */
  problem?: string | null;
}

export interface HoursCountedProps {
  /** The criterion counts its hours by the typical building (Energy-weighted), not by the cold hours rule. */
  energyWeighted: boolean;
  /** Saves Which hours count; resolves with why it was refused, or null. */
  onChange: (energyWeighted: boolean) => Promise<string | null>;
  building: TypicalBuildingHook;
  hasWeatherFile: boolean;
}

const CHOICES = [false, true] as const;
const BALANCE_TEMPERATURE: readonly string[] = BALANCE_TEMPERATURE_FIELDS;

interface WhichHoursCountProps {
  hoursCounted: HoursCountedProps;
  disabled: boolean;
  sheetOpen: boolean;
  sheetId: string;
  onToggleSheet: () => void;
  editButton: RefObject<HTMLButtonElement | null>;
}

/** The two-way switch of Solar heating, Cold hours or Energy-weighted, and under it, energy-weighted, the typical building's box. */
function WhichHoursCount({ hoursCounted, disabled, sheetOpen, sheetId, onToggleSheet, editButton }: WhichHoursCountProps) {
  const labelId = useId();
  const { problem, send } = useDialogRequest(() => {});
  const { energyWeighted } = hoursCounted;
  return (
    <div className="setting-field hours-counted" data-setting="energy_weighted">
      <div className="setting-label-row">
        <span id={labelId} className="setting-label">{messages.whichHoursCount}</span>
        <SettingTooltip settingLabel={messages.whichHoursCount} help={messages.whichHoursCountHelp} />
      </div>
      <div className="segmented-switch" role="group" aria-labelledby={labelId}>
        {CHOICES.map((choice) => (
          <button key={String(choice)} type="button" aria-pressed={energyWeighted === choice} disabled={disabled}
                  onClick={() => { if (choice !== energyWeighted) void send(() => hoursCounted.onChange(choice)); }}>
            {messages.whichHoursCountChoices[choice ? "energy_weighted" : "cold_hours"]}
          </button>
        ))}
      </div>
      {problem !== null && <p className="setting-error" role="alert">{problem}</p>}
      {energyWeighted && (
        <TypicalBuildingBox building={hoursCounted.building} sheetOpen={sheetOpen} sheetId={sheetId} onToggleSheet={onToggleSheet} editButton={editButton} />
      )}
    </div>
  );
}

const EXPERIMENTAL_MODE = "radiative_cooling";

/** "Steepest slope of the envelope and voxel size are back to their defaults: ..." */
function valuesResetText({ settings, mode }: { settings: string[]; mode: string }): string {
  const labels = settings.map((name, index) => (index === 0 ? settingView(name, mode).label : inSentence(settingView(name, mode).label)));
  return messages.valuesResetForMode(listedWithAnd(labels), labels.length, plainModeName(mode));
}

export function CriterionPanel(props: CriterionPanelProps) {
  const { form, criterionKeys, onChange, disabledReason, openSections, onOpenSections } = props;
  // Which hours count, in Solar heating; energy-weighted, the balance temperature is not read, and is not shown, counted or summed up.
  const hoursCounted = form.mode === "benefit" ? props.hoursCounted : undefined;
  const energyWeighted = hoursCounted?.energyWeighted ?? false;
  const readKeys = energyWeighted ? new Set([...criterionKeys].filter((name) => !BALANCE_TEMPERATURE.includes(name))) : criterionKeys;
  const toFix = settingsToFixBySection({ fieldErrors: form.fieldErrors, stepErrors: props.stepErrors }, readKeys);
  const criterionOn = props.criterionOn ?? true;
  const needsWeatherFile = criterionOn && props.weatherDropZone !== null && props.weatherDropZone !== undefined && props.weatherDropZone !== false;
  // What a section has to fix: its summary is in the warning colour.
  const problems: Record<PanelSectionId, boolean> = {
    test_surfaces: criterionOn && props.testSurfaces.length === 0,
    settings: needsWeatherFile || toFix.settings !== undefined,
    carving: toFix.carving !== undefined,
  };
  const viewFeatures = form.mode === "view" ? props.viewFeatures : undefined;
  const viewTargets = form.mode === "view" ? props.viewTargets : undefined;
  const looksAtTargets = viewTargets?.lookAt === "targets";
  const pickedFeatureNames = looksAtTargets ? props.surfaceSets.filter((set) => viewTargets.picked.includes(set.name)).map((set) => set.shown_name ?? set.name)
    : viewFeatures === undefined ? [] : viewFeatures.features.filter((feature) => viewFeatures.picked.includes(feature.id)).map((feature) => feature.name);
  // A target is not a test surface of the same criterion, also while it looks at distant features: the picks are kept
  const usedAsTarget = Object.fromEntries((viewTargets?.picked ?? []).map((fileName) => [fileName, messages.viewTargetPicks.usedAsTarget]));
  const valuesReset = (form.valuesResetByModeChange?.settings.length ?? 0) > 0;
  const [sheetOpen, setSheetOpen] = useState(false);
  // Cold hours (or another mode) ends the sheet; Energy-weighted again does not bring it back.
  if (sheetOpen && !energyWeighted) setSheetOpen(false);
  const sheetId = useId();
  const editButton = useRef<HTMLButtonElement>(null);
  const closeSheet = () => {
    setSheetOpen(false);
    editButton.current?.focus();
  };
  // A section opens when something it shows appears, before the page is drawn; the user may close it again.
  const calling = PANEL_SECTIONS.filter((id) => problems[id] || (id === "settings" && valuesReset));
  const calledBefore = useRef<ReadonlySet<PanelSectionId>>(new Set());
  const openAppeared = useEffectEvent(() => {
    const appeared = calling.filter((id) => !calledBefore.current.has(id));
    calledBefore.current = new Set(calling);
    if (appeared.length > 0) onOpenSections(appeared);
  });
  const callingKey = calling.join(" ");
  useLayoutEffect(() => openAppeared(), [callingKey]);

  const summaries: Record<PanelSectionId, string> = {
    test_surfaces: testSurfacesSummary(props.testSurfaces.map((file) => file.shown_name ?? file.name)),
    settings: needsWeatherFile ? messages.needsWeatherFileSummary
      : energyWeighted ? messages.energyWeightedSummary(criterionSettingsSummary(form, readKeys)) : criterionSettingsSummary(form, readKeys, pickedFeatureNames),
    carving: criterionOn ? carvingRuleSummary(form, props.scoreUnit) : messages.criterionOff,
  };
  // A closed section with settings to fix says how many, as a step row does.
  const section = (id: PanelSectionId, children: ReactNode, alwaysShown?: ReactNode) => {
    const settingsToFix = toFix[id];
    return (
      <PanelSection id={id} title={messages.panelSectionTitles[id]} open={openSections.has(id)} onToggle={() => props.onToggleSection(id)}
                    summary={settingsToFix === undefined ? summaries[id] : messages.settingsToFix(settingsToFix)} problem={problems[id]}
                    alwaysShown={alwaysShown}>
        {children}
      </PanelSection>
    );
  };
  return (
    <div className="criterion-panel">
      {section("test_surfaces", (
        <SurfaceSetSwitches sets={props.surfaceSets} chosen={props.testSurfaces.map((file) => file.name)} mode={form.mode}
                            onToggle={props.onToggleTestSurface} onOpenSite={props.onOpenSite} disabledReason={disabledReason}
                            drawingProblems={props.testSurfaceDrawingProblems} blockedSets={usedAsTarget} />
      ))}
      {section("settings", (
        <>
          <p className="mode-step-note">{messages.criterionModeLine(plainModeName(form.mode))}</p>
          {form.mode === EXPERIMENTAL_MODE && <p className="mode-step-note">{messages.radiativeCoolingIsExperimental(plainModeName(form.mode))}</p>}
          {form.valuesResetByModeChange !== null && valuesReset && (
            <p className="step-reason mode-values-reset" role="status">{valuesResetText(form.valuesResetByModeChange)}</p>
          )}
          {props.weatherDropZone}
          {hoursCounted !== undefined && (
            <WhichHoursCount hoursCounted={hoursCounted} disabled={disabledReason !== null} sheetOpen={sheetOpen} sheetId={sheetId}
                             onToggleSheet={() => setSheetOpen((open) => !open)} editButton={editButton} />
          )}
          {form.mode === "view" && <SettingField view={settingView(VIEWPOINT_SETTING, form.mode)} form={form} onChange={onChange} disabled={disabledReason !== null} />}
          {form.mode === "view" && <StandingPersonNote viewpoint={shownValue(form, VIEWPOINT_SETTING) === "standing" ? "standing" : "surface"}
                                                       person={standingPersonOf((name) => shownValue(form, name))} onChangeInProjectSettings={props.onOpenProjectSettings} />}
          {viewTargets !== undefined && <ViewLookAt lookAt={viewTargets.lookAt} onChange={viewTargets.onLookAt} disabled={disabledReason !== null} />}
          {viewFeatures !== undefined && !looksAtTargets && <ViewFeaturePicks {...viewFeatures} />}
          {viewTargets !== undefined && looksAtTargets && (
            <ViewTargetPicks sets={props.surfaceSets} picked={viewTargets.picked} testSurfaceFiles={props.testSurfaces.map((file) => file.name)}
                             onPick={viewTargets.onPick} onOpenSite={props.onOpenSite} disabledReason={disabledReason} problem={viewTargets.problem} />
          )}
          <SettingsStep form={form} stepErrors={props.stepErrors} onChange={onChange} disabledReason={disabledReason} inputRoles={props.inputRoles}
                        coldPeriod={energyWeighted ? null : props.coldPeriod} hemisphere={props.hemisphere}
                        settingShown={(name) => readKeys.has(name) && name !== VIEWPOINT_SETTING}
                        showsDisabledReason={false} />
        </>
      ), (
        <WeatherChangeRegion notice={props.weatherChangeNotice ?? null} form={form} onChange={onChange} disabled={disabledReason !== null} />
      ))}
      {section("carving", <div className="criterion-carving">{props.carvingRule}</div>)}
      {hoursCounted !== undefined && sheetOpen && (
        <TypicalBuildingSheet id={sheetId} building={hoursCounted.building} includesHarm={shownValue(form, "include_harm") === true}
                              hasWeatherFile={hoursCounted.hasWeatherFile} disabledReason={disabledReason} onClose={closeSheet} />
      )}
    </div>
  );
}
