// The viewpoint of a view study. Its result holds every point seen from both: from the eyes of a person standing on the surface, in every
// direction, and from the surface itself (a facade or window), in the directions in front of it. seenFrom gives the values as the 3D view,
// the result card and the report read them from one of the two, so switching needs no run. The surfaces that do not suit the viewpoint
// (too steep for a person, or too flat for a facade) are marked UNSUITABLE, drawn grey and left out of the figures, unless they are included.
import { FACES_AWAY, INSIDE_NEIGHBOR, type StudyValues } from "./study_values_decoder";

export type Viewpoint = "standing" | "surface";
export const VIEWPOINTS: readonly Viewpoint[] = ["standing", "surface"];

/** The mark of a point whose surface does not suit the viewpoint, beside INSIDE_NEIGHBOR and FACES_AWAY. */
export const UNSUITABLE = 3;

/** The study settings of the viewpoint, and the engine's defaults of the two numbers (check_settings.py). */
export const VIEWPOINT_SETTING = "viewpoint", INCLUDE_UNSUITABLE = "include_unsuitable";
export const PERSON_HEIGHT = "person_height_m", STANDING_SLOPE = "standing_max_slope_deg";
export const VIEW_SETTINGS: readonly string[] = [VIEWPOINT_SETTING, INCLUDE_UNSUITABLE, PERSON_HEIGHT, STANDING_SLOPE];
export const DEFAULT_PERSON_HEIGHT = 1.5, DEFAULT_STANDING_SLOPE = 20;

/** The viewpoint chosen in a study's settings; null until the user picks one. */
export function viewpointOf(settings: Record<string, unknown> | undefined): Viewpoint | null {
  return VIEWPOINTS.find((each) => each === settings?.[VIEWPOINT_SETTING]) ?? null;
}

/** Whether a surface suits *viewpoint*: a level one a standing person, a steep one a facade or window. */
export const suits = (viewpoint: Viewpoint, steep: boolean): boolean => steep === (viewpoint === "surface");

/** What a chosen viewpoint shows of a result: the values from it, the marks of the points without a figure, the mean views of the
 *  distant features from it, and which one it is. */
export interface SeenValues extends StudyValues {
  viewpoint: Viewpoint;
  /** The surfaces that do not suit the viewpoint are in the figures. */
  included: boolean;
}

/** *values* as the settings of their study show them; null until a viewpoint is chosen, and for a result from before there were two. */
export function seenWith(values: StudyValues, settings: Record<string, unknown> | undefined): SeenValues | null {
  const viewpoint = viewpointOf(settings);
  return viewpoint === null || values.standing === undefined ? null : seenFrom(values, viewpoint, settings?.[INCLUDE_UNSUITABLE] === true);
}

export function seenFrom(values: StudyValues, viewpoint: Viewpoint, included: boolean): SeenValues {
  const { header, steep, leftOut } = values;
  const marks = new Uint8Array(header.point_count);
  for (let point = 0; point < marks.length; point++) {
    const mark = leftOut?.[point] ?? 0;
    if (mark === INSIDE_NEIGHBOR) marks[point] = mark;
    else if (!included && steep !== undefined && !suits(viewpoint, steep[point] === 1)) marks[point] = UNSUITABLE;
    else if (mark === FACES_AWAY && viewpoint === "surface") marks[point] = mark;
  }
  return { ...values, values: viewpoint === "standing" ? values.standing ?? values.values : values.values, leftOut: marks, viewpoint, included };
}
