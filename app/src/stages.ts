// The names of the four steps of Design and of the four pipeline stages, and the states a stage and a step row can be in.

/** The steps of Carve (spec 7.1): the site's inputs, the criteria, then the envelope; the files to take away are in Outputs. */
export type StepName = "inputs" | "criteria" | "envelope_and_massing";
/**
 * Where a setting is changed: a step, the project settings window (the settings every criterion shares, opened from the top bar), the
 * Develop workspace's panel, or the Outputs workspace's (the mesh format; design/workspace-modes.md).
 */
export type SettingPlace = StepName | "project_settings" | "develop" | "outputs";
export type PipelineStage = "preprocessing" | "thresholding" | "exporting" | "massing";
export type StageState = "current" | "out_of_date" | "missing";
export type StepMark = "done" | "error" | "none";

/** The steps in the order of the accordion. */
export const STEP_NAMES: readonly StepName[] = ["inputs", "criteria", "envelope_and_massing"];
