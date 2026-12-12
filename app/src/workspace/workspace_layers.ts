// The layers the 3D view of an open project shows by default (UX 8.2): for each step of Carve, for Simulate by the geometry the
// selected study stands on, for Develop and for Inspect; and the steps that draw the maximum volume solid rather than as a ghost.
// ProjectWorkspace picks among them for the workspace and step shown; the Layers menu changes what is shown from there.
import type { StepName } from "../stages";
import type { LayerName } from "../viewer/scene";
import type { StudyStand } from "../viewer/study_values";

/** The steps of Carve that draw the maximum volume solid; the others draw it as a ghost. */
export const STEPS_WITH_SOLID_MAX_VOLUME: readonly StepName[] = ["inputs"];

// The layers each step shows by default (UX 8.2); the later steps add their result layers. The carved voxels start hidden, as
// they cover the kept ones; the Layers menu shows them. Criteria shows what the Mode and Carving steps showed together, the maximum
// volume as a ghost. Envelope and massing shows the base volume (only listed with a base height), so the built mass reads against
// the level below which nothing is carved.
export const LAYERS_SHOWN_IN_STEP: Record<StepName, readonly LayerName[]> = {
  inputs: ["max_volume", "test_surfaces", "context", "terrain", "base_image"],
  criteria: ["max_volume", "test_surfaces", "context", "terrain", "base_image", "sun_path", "kept_voxels", "sky_dome"],
  envelope_and_massing: ["base_volume", "test_surfaces", "context", "terrain", "base_image", "envelope"],
};
// The layers Outputs shows by default: the envelope it offers, with the surroundings (the Export step's layers before Outputs).
export const LAYERS_SHOWN_IN_OUTPUTS: readonly LayerName[] = ["context", "terrain", "base_image", "envelope"];
// The layers Simulate shows by default, for each geometry its study values are shown on.
export const LAYERS_SHOWN_IN_SIMULATE: Record<StudyStand, readonly LayerName[]> = {
  none: ["max_volume", "context", "terrain", "base_image", "study_values"],     // the maximum volume as a ghost, so the site still reads
  max_volume: ["max_volume", "context", "terrain", "base_image", "study_values"],
  base_volume: ["base_volume", "context", "terrain", "base_image", "study_values"],
  envelope: ["envelope", "context", "terrain", "base_image", "study_values"],
  massing: ["building_massing", "context", "terrain", "base_image", "study_values"],
};
// The layers Develop shows by default: the building massing in the envelope, the maximum volume as a ghost, the surroundings.
// Develop draws the form, the room the envelope leaves (green) and what the envelope cuts from the form FAR asks (red); the
// maximum volume and the envelope are in the layer list, off, as the three together already fill the envelope.
export const LAYERS_SHOWN_IN_DEVELOP: readonly LayerName[] = ["context", "terrain", "base_image", "building_massing", "massing_room", "massing_received", "massing_outside"];
// The layers Inspect shows by default, besides the orientation of the test surfaces: the other inputs, the maximum volume as a ghost.
export const LAYERS_SHOWN_IN_INSPECT: readonly LayerName[] = ["max_volume", "context", "terrain", "base_image"];
