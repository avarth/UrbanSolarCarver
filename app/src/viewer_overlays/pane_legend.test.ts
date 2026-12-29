// @vitest-environment node
import { expect, test } from "vitest";
import type { LayerName } from "../viewer/scene";
import { legendOf } from "./pane_legend";
import { NO_VIEWER_RESULTS, type ViewerResults } from "./viewer_pane_types";

type Sources = Parameters<typeof legendOf>[0];
const legendWith = (shown: LayerName[], results: Partial<ViewerResults>, changes: Partial<Sources> = {}) => legendOf({
  isShown: (name) => shown.includes(name), results: { ...NO_VIEWER_RESULTS, ...results }, voxelScale: null, sunPath: null, skyDomeTitle: undefined, mode: "daylight",
  analysisCurrent: true, showsStillSeen: false, criteria: [], thinningStep: 1, namesMassing: false, ...changes,
});

const SKY_DOME = { directions: [[0, 0, 1], [0, 1, 0.2]], solid_angles: [0.1, 0.1], weights: [0.2, 1.4] } as ViewerResults["skyDome"];
const SCORE_POINTS = {
  header: { origin: [0, 0, 0], shape: [1, 1, 1], voxel_size: 1, mode: "view", scores_kind: "violation_count", weight_unit: "", score_unit: "m²", score_min: 0,
            score_max: 12, compared_score_max: 12, occupied_count: 1, point_count: 1, thinning_step: 3, has_mask: true, has_compared_scores: true },
  indices: Uint32Array.from([0]), scores: Float32Array.from([0.5]), kept: Uint8Array.from([1]), comparedScores: Float32Array.from([5]),
} as ViewerResults["scorePoints"];

test("a layer that is not on screen has no part in the legend", () => {
  const legend = legendWith([], { skyDome: SKY_DOME, scorePoints: SCORE_POINTS }, { voxelScale: { heights: false, cutoff: 12, oneColour: false } });
  expect(legend).toEqual({ viewStillSeen: false });
});

test("the kept voxels are in the score's unit, or in metres under Whole view", () => {
  const unitOf = (heights: boolean) => legendWith(["kept_voxels"], { scorePoints: SCORE_POINTS }, { voxelScale: { heights, cutoff: 12, oneColour: false } }).keptVoxels;
  expect([unitOf(false)!.unit, unitOf(true)!.unit]).toEqual(["m²", "m"]);
  expect(unitOf(true)!.title).toBe("Highest test point each voxel blocks, m");
  expect(unitOf(false)!.thinningStep).toBe(3);
});

test("the sky dome names the mode it was made in, and none when that is not known", () => {
  const titleOf = (results: Partial<ViewerResults>, changes: Partial<Sources> = {}) => legendWith(["sky_dome"], { skyDome: SKY_DOME, ...results }, changes).skyDome!.title;
  const daylight = titleOf({});
  expect(daylight).toBe("Share of the overcast sky in each patch");
  expect(titleOf({}, { analysisCurrent: false })).toBe("Sky patch weight");
  expect(titleOf({ scorePoints: SCORE_POINTS })).not.toBe(daylight);
  expect(titleOf({}, { skyDomeTitle: "Sky of the study" })).toBe("Sky of the study");
});

test("the massing's parts are named only in Develop, those on screen", () => {
  expect(legendWith(["building_massing"], {}).massing).toBeUndefined();
  expect(legendWith(["building_massing", "massing_room"], {}, { namesMassing: true }).massing).toEqual({ form: true, room: true, received: false, outside: false });
});
