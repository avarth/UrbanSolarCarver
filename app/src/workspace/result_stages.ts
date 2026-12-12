// The pipeline stages the buttons of the result steps ask the service to produce (Run analysis, Update carving, Build envelope, Build
// massing, a mesh format change), the stages in the service's order, and the stages each criterion runs on its own. result_steps.tsx
// and the hooks it is made of share them.
import type { PipelineStage } from "../stages";

export const ANALYSIS_STAGES: PipelineStage[] = ["thresholding"];     // Run analysis: preprocessing is added when it is out of date
export const CARVING_STAGES: PipelineStage[] = ["thresholding"];
export const BUILD_STAGES: PipelineStage[] = ["exporting"];     // Build envelope, pinned in Criteria (Develop builds the massing)
// Build envelope and Build massing (R2 5): the massing reads the carving, not the envelope, so each runs its own stage. A mesh
// format change runs the envelope's.
export const ENVELOPE_STAGES: PipelineStage[] = ["exporting"];
export const MASSING_STAGES: PipelineStage[] = ["massing"];
// A mesh format change rebuilds every part that exists: the envelope (Envelope) and the massing (Develop).
export const FORMAT_STAGES: PipelineStage[] = ["exporting", "massing"];
export const PIPELINE_STAGES: readonly PipelineStage[] = ["preprocessing", "thresholding", "exporting", "massing"];
/** The stages each criterion runs on its own; exporting and massing read the whole chain. */
export const ANALYSIS_OF_CRITERION: readonly PipelineStage[] = ["preprocessing", "thresholding"];
