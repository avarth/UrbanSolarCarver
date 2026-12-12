// The names of the steps of Envelope, of the sections of Inputs and of the four pipeline stages, and the states a stage and a step row can be in.

/** The steps of Envelope (spec 7.1): the criteria, then the envelope; the inputs are in Inputs, the files to take away in Outputs. */
export type StepName = "criteria" | "envelope_and_massing";
/** The sections of the Inputs workspace (design/workspace-modes.md, "Inputs"), in the order of its panel. */
export type InputsSection = "location" | "site" | "base_image" | "distant_features";
/**
 * Where a setting is changed: a step, the Inputs workspace's panel (the location), the project settings window (the settings every
 * criterion shares, opened from the top bar), the Develop workspace's panel, or the Outputs workspace's (the mesh format;
 * design/workspace-modes.md).
 */
export type SettingPlace = StepName | "inputs" | "project_settings" | "develop" | "outputs";
export type PipelineStage = "preprocessing" | "thresholding" | "exporting" | "massing";
export type StageState = "current" | "out_of_date" | "missing";
export type StepMark = "done" | "error" | "none";

/** The steps in the order of the accordion. */
export const STEP_NAMES: readonly StepName[] = ["criteria", "envelope_and_massing"];
/** The sections of Inputs in the order of its panel. */
export const INPUTS_SECTIONS: readonly InputsSection[] = ["location", "site", "base_image", "distant_features"];
