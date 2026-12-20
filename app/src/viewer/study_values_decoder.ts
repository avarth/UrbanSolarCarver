// Reading the per-point values of a study's last result as the service packs them (local_web_service/simulation.study_values,
// GET studies/{id}/values), all numbers little-endian: uint32 header length n; the header as UTF-8 JSON padded with spaces to a
// multiple of 4; float32 the four corners of each point's patch (x, y, z each, relative to the header's frame); float32 one value
// per point for each column, in the header's order. The patches are left out (header quads false) when the page asked with the
// points key of patches it holds: they are then taken from those.
// With covered in the header, a uint8 per point follows: 1 on ground the study's building stands on. With left_out (view studies),
// another: INSIDE_NEIGHBOR or FACES_AWAY for a point without a figure, else 0. A view study has its values twice: those from the surface,
// then with standing in the header those of a standing person, and after the marks a uint8 that is 1 on a surface too steep for one.
import { toLocal, type Point3 } from "./local_origin";

/** The marks of a view study's points without a figure: ground inside a neighbor, and a surface that faces none of the chosen features. */
export const INSIDE_NEIGHBOR = 1, FACES_AWAY = 2;

/** Mean shares of a distant feature in view, per column of the values; null without a point to take them over. */
export type MeansByColumn = Record<string, number> | null;

/** The mean share of a distant feature in view from each viewpoint: over the surfaces that suit it, and over all of them. */
export interface FeatureMeans {
  name: string;
  surface: { suitable: MeansByColumn; all: MeansByColumn };
  standing: { suitable: MeansByColumn; all: MeansByColumn };
}

/** The rules and tolerances a view study was computed with (solar_check._method), in meters and degrees. */
export interface ViewMethod {
  person_height_m: number;
  standing_max_slope_deg: number;
  sample_spacing_m: number;
  origin_offset_m: number;
  surface_tolerance_m: number | null;
  ray_length_m: number;
  roof_reach_m: number;
  ground_max_slope_deg: number;
  /** Faces whose normal is this close to straight down are not measured. */
  downward_within_deg: number;
  direction_count: number;
  feature_cell_deg: number | null;
  feature_cell_height_deg: number | null;
  lines_per_cell: number | null;
}

export interface StudyValuesHeader {
  frame: Point3;              // world coordinates the corners are relative to
  point_count: number;
  columns: string[];          // "open", then the study's geometry ("max_volume", "envelope" or "massing") unless it stands nothing
  unit: string;
  geometry?: string;                  // the geometry the result accounts for: "none", "max_volume", "envelope" or "massing"
  geometry_point_count?: number;      // how many of the points, the last ones, are on the faces of that geometry
  sun_day_step?: number;              // a quick sun hours result counted the sun on every that many days; 1 otherwise
  points_key?: string | null;         // what the points were made from; null for a result that does not record it
  quads?: boolean;                    // whether the patches follow the header (absent: they do)
  covered?: boolean;                  // whether the marks of the covered points follow the values (absent: they do not)
  left_out?: boolean;                 // whether the marks of the points without a figure follow (view studies)
  ground_on_terrain?: boolean;        // the study measured the ground, and that is the project's terrain
  view_from?: "surfaces" | "building" | null;     // the kind of a view study; absent for other studies
  below_horizon_open?: boolean;       // a view study: nothing in the project blocks the directions below the horizon
  on_neighbors?: boolean;             // a view study: surfaces that face up stand on a neighbor's roof
  features?: FeatureMeans[] | null;   // a view study of distant features
  standing?: boolean;                 // a view study: the values of a standing person and the steep marks are there
  // a view study: sloped points with no terrain or building under them, of those that suit a standing person and of all
  unsupported_slope_count?: { suitable: number; all: number } | null;
  method?: ViewMethod | null;         // a view study
}

/** Patches the page holds, with the points key they came with. */
export interface HeldPatches {
  pointsKey: string;
  quads: Float32Array;
}

/** The reply left the patches out, but the patches held are not those of its points (or none are held): ask again without a key. */
export class MissingPatchesError extends Error {}

export interface StudyValues {
  header: StudyValuesHeader;
  quads: Float32Array;        // point_count * 4 corners * 3
  values: Record<string, Float32Array>;
  /** 1 for each point on ground the study's building stands on, which its figures leave out; absent when the result has no marks. */
  covered?: Uint8Array;
  /** The mark of each point of a view study (INSIDE_NEIGHBOR, FACES_AWAY, or 0); absent for other studies. */
  leftOut?: Uint8Array;
  /** A view study: the values of a standing person (values has those from the surface), and 1 for each point too steep for one. */
  standing?: Record<string, Float32Array>;
  steep?: Uint8Array;
}

const LENGTH_FIELD_BYTES = 4;
const FLOAT_BYTES = 4;
const QUAD_FLOATS = 12;

export function decodeStudyValues(buffer: ArrayBuffer, held?: HeldPatches): StudyValues {
  const headerLength = new DataView(buffer).getUint32(0, true);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, LENGTH_FIELD_BYTES, headerLength))) as StudyValuesHeader;
  const count = header.point_count;
  let offset = LENGTH_FIELD_BYTES + headerLength;       // a multiple of 4: the header is padded
  let quads: Float32Array;
  if (header.quads === false) {
    if (held === undefined || held.pointsKey !== header.points_key || held.quads.length !== count * QUAD_FLOATS) throw new MissingPatchesError();
    quads = held.quads;
  } else {
    quads = new Float32Array(buffer, offset, count * QUAD_FLOATS);
    offset += count * QUAD_FLOATS * FLOAT_BYTES;
  }
  const readColumns = () => {
    const columns: Record<string, Float32Array> = {};
    for (const column of header.columns) {
      columns[column] = new Float32Array(buffer, offset, count);
      offset += count * FLOAT_BYTES;
    }
    return columns;
  };
  const readMarks = () => {
    offset += count;
    return new Uint8Array(buffer, offset - count, count);
  };
  const values = readColumns();
  const standing = header.standing === true ? { standing: readColumns() } : {};
  const covered = header.covered === true ? { covered: readMarks() } : {};
  const leftOut = header.left_out === true ? { leftOut: readMarks() } : {};
  return { header, quads, values, ...standing, ...covered, ...leftOut, ...(header.standing === true ? { steep: readMarks() } : {}) };
}

/** The four corners of each point's patch (in order around it), relative to the scene's local origin. */
export function patchCorners(studyValues: StudyValues, origin: Point3): Float32Array {
  const shift = toLocal(studyValues.header.frame, origin);       // float64 here, so the float32 positions are small numbers
  const { quads } = studyValues;
  const corners = new Float32Array(quads.length);
  for (let value = 0; value < quads.length; value += 3) {
    corners[value] = quads[value] + shift[0];
    corners[value + 1] = quads[value + 1] + shift[1];
    corners[value + 2] = quads[value + 2] + shift[2];
  }
  return corners;
}
