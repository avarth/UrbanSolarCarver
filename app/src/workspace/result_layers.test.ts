// @vitest-environment node
import { expect, test } from "vitest";
import type { StageState } from "../stages";
import { dimmedLayersOf } from "./result_layers";

const stages = (thresholding: StageState): Record<"preprocessing" | "thresholding" | "exporting" | "massing", StageState> =>
  ({ preprocessing: "current", thresholding, exporting: "current", massing: "current" });

test("the targets' layer is dimmed with the carving's other layers when thresholding is out of date, and not otherwise", () => {
  expect(dimmedLayersOf(null, stages("out_of_date"))).toEqual(expect.arrayContaining(["view_features", "view_targets", "kept_voxels"]));
  expect(dimmedLayersOf(null, stages("current"))).not.toContain("view_targets");
});
