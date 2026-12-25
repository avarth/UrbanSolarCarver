// @vitest-environment node
import { expect, test } from "vitest";
import { volumeFiguresOf } from "./volume_figures";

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

test("counts that do not fit each other give no figures, never a part below 0", () => {
  // More voxels received than the maximum volume holds: the maximum is another carving's (the criteria were reordered since)
  expect(volumeFiguresOf({ voxels_kept: 700, slope_limit_extra_voxels_removed: 0 }, 1000, 700)).toBeNull();
  // More voxels kept, or taken by the slope limit, than were received
  expect(volumeFiguresOf({ voxels_kept: 120, slope_limit_extra_voxels_removed: 0 }, 100, 200)).toBeNull();
  expect(volumeFiguresOf({ voxels_kept: 60, slope_limit_extra_voxels_removed: 50 }, 100, 200)).toBeNull();
});
