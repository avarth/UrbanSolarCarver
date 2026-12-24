import { expect, test } from "vitest";
import { volumeFiguresOf } from "./volume_figures";

// The voxels of the maximum volume of the example "Tower beside a park".
const MAXIMUM = 324064;
const rounded = (share: number) => Number(share.toFixed(4));

test("the tower's Daylight: 28.0 % of the maximum volume, 76.6 % of what it received", () => {
  // The third criterion received 118 494 voxels and kept 90 748; its slope limit took every voxel it removed.
  const figures = volumeFiguresOf({ voxels_kept: 90748, slope_limit_extra_voxels_removed: 27746 }, 118494, MAXIMUM)!;
  expect(rounded(figures.volume)).toBe(0.28);
  expect(rounded(figures.volumeOfReceived)).toBe(0.7658);
  const { kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria } = figures.parts;
  expect([kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria].map(rounded)).toEqual([0.28, 0, 0.0856, 0.6344]);
  expect(kept + removedByRule + removedBySlopeLimit + removedByEarlierCriteria).toBeCloseTo(1, 12);
});

test("a first criterion has no part of earlier criteria", () => {
  const figures = volumeFiguresOf({ voxels_kept: 226445, slope_limit_extra_voxels_removed: 0 }, MAXIMUM, MAXIMUM)!;
  expect(rounded(figures.volume)).toBe(0.6988);
  expect(figures.volumeOfReceived).toBe(figures.volume);
  const { kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria } = figures.parts;
  expect([kept, removedByRule, removedBySlopeLimit, removedByEarlierCriteria].map(rounded)).toEqual([0.6988, 0.3012, 0, 0]);
});

test("the rule's part is what the criterion removed other than by its slope limit", () => {
  const figures = volumeFiguresOf({ voxels_kept: 60, slope_limit_extra_voxels_removed: 10 }, 100, 200)!;
  expect(figures.parts).toEqual({ kept: 0.3, removedByRule: 0.15, removedBySlopeLimit: 0.05, removedByEarlierCriteria: 0.5 });
});

test("no figures without the counts", () => {
  const carving = { voxels_kept: 60, slope_limit_extra_voxels_removed: 0 };
  expect(volumeFiguresOf(carving, null, 200)).toBeNull();
  expect(volumeFiguresOf(carving, 100, null)).toBeNull();
  expect(volumeFiguresOf(carving, 100, 0)).toBeNull();
  expect(volumeFiguresOf(carving, 0, 200)).toBeNull();
});
