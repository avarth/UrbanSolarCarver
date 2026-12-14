// A setting to focus, asked for by a reason or link that names it (a run's failure, a save's refusal, the weather file notice): a
// criterion's setting is in its editor in the Criteria step, the location and the weather file in Inputs' Location, a massing setting
// in Develop, another shared one in the project settings window. Each is shown in the same
// render that asks for the focus, so its field is there when the focus moves to it. The criterion panel's open sections are kept here
// too, so they outlast the Criteria step while it is closed; a setting of the panel to focus opens the section that holds it first.
import { useEffect, useMemo, useState, type RefObject } from "react";
import { usePanelSections, type PanelSections } from "../criteria/PanelSection";
import { sectionOfSetting } from "../criteria/section_summaries";
import { placeOfSetting } from "../settings_form/SettingsStep";

interface SettingToFocusOptions {
  /** Envelope's panel, the Inputs, Develop and Outputs panels and the project settings window's content, searched for the setting's field. */
  panel: RefObject<HTMLElement | null>;
  developPanel: RefObject<HTMLElement | null>;
  inputsPanel: RefObject<HTMLElement | null>;
  outputsPanel: RefObject<HTMLElement | null>;
  settingsContent: RefObject<HTMLDivElement | null>;
  criterionKeys: ReadonlySet<string>;
  /** Shows the selected criterion's editor in the Criteria step. */
  showCriterionEditor: () => void;
  openProjectSettings: () => void;
  /** Switches to the Inputs workspace with its Location open, which holds the location and the weather file. */
  openInputs: () => void;
  /** Switches to the Outputs workspace, which holds the mesh format. */
  openOutputs: () => void;
  /** Switches to the Develop workspace, which holds the massing's settings (DevelopView opens the step that holds the one asked for). */
  openDevelop: () => void;
}

export interface SettingToFocus {
  /** The setting whose field takes the focus once drawn (SettingToFocusContext); null once it has. */
  settingToFocus: { name: string } | null;
  setSettingToFocus: (setting: { name: string } | null) => void;
  /** Shows the place of the setting called *settingName* and focuses its field. */
  focusSettingInPanel: (settingName: string) => void;
  panelSections: PanelSections;
}

export function useSettingToFocus(
  { panel, inputsPanel, developPanel, outputsPanel, settingsContent, criterionKeys, showCriterionEditor, openProjectSettings, openInputs, openOutputs,
    openDevelop }: SettingToFocusOptions,
): SettingToFocus {
  const [settingToFocus, setSettingToFocus] = useState<{ name: string } | null>(null);
  const focusSettingInPanel = (settingName: string) => {
    const place = placeOfSetting(settingName, criterionKeys);
    if (place === "criteria") showCriterionEditor();
    if (place === "project_settings") openProjectSettings();
    if (place === "inputs") openInputs();
    if (place === "outputs") openOutputs();
    if (place === "develop") openDevelop();
    setSettingToFocus({ name: settingName });
  };
  useEffect(() => {
    if (settingToFocus === null) return;
    // The input the field's label targets: the number field of a slider, the balance temperature's number of the balance widget.
    const selector = `[data-setting="${settingToFocus.name}"]`;
    const field = settingsContent.current?.querySelector<HTMLElement>(selector) ?? panel.current?.querySelector<HTMLElement>(selector)
      ?? inputsPanel.current?.querySelector<HTMLElement>(selector) ?? developPanel.current?.querySelector<HTMLElement>(selector)
      ?? outputsPanel.current?.querySelector<HTMLElement>(selector);
    const labelled = field?.dataset.inputId === undefined ? null : document.getElementById(field.dataset.inputId);
    // A field's input, or a box's button (the weather file's Import), not the (i) beside its title
    (labelled ?? field?.querySelector<HTMLElement>(":is(input:not([type=file]), select)") ?? field?.querySelector<HTMLElement>("button:not(.setting-info)"))?.focus();
    // The request is done: held, it would open the fold of a group drawn later that holds the same setting (SettingGroup), once.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- only after the focus, which needs the fields drawn: one render more per link
    setSettingToFocus(null);
  }, [settingToFocus, panel, inputsPanel, developPanel, outputsPanel, settingsContent]);
  // The criterion panel's open sections. A setting of the panel to focus opens the section that holds it first, in the same render.
  const openSectionRequest = useMemo(() => (settingToFocus === null || placeOfSetting(settingToFocus.name, criterionKeys) !== "criteria" ? null
    : { section: sectionOfSetting(settingToFocus.name) }), [settingToFocus, criterionKeys]);
  const panelSections = usePanelSections(openSectionRequest);
  return { settingToFocus, setSettingToFocus, focusSettingInPanel, panelSections };
}
