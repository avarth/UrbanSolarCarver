import { expect, test } from "vitest";
import { featuresPickedBy, namesOfPicked, obstaclesBlockStudy } from "./study_features";

const FEATURES = [{ id: 1, name: "Sea", squares: [[1, 2]] }, { id: 2, name: "Hill", squares: [[3, 4]] }, { id: 3, name: "Not painted", squares: [] }];

test("the names follow the order of the picks, without a feature that has no squares or is gone", () => {
  expect(namesOfPicked([2, 3, 9, 1], FEATURES)).toEqual(["Hill", "Sea"]);
  expect(namesOfPicked(null, FEATURES)).toEqual([]);
});

test("only a study of distant features in view has picks", () => {
  expect(featuresPickedBy({ metric: "view_features", settings: { view_feature_ids: [2] } })).toEqual([2]);
  expect(featuresPickedBy({ metric: "view_features", settings: {} })).toEqual([]);
  expect(featuresPickedBy({ metric: "view_band", settings: { view_feature_ids: [2] } })).toBeNull();
  expect(featuresPickedBy(undefined)).toBeNull();
});

test("the features that block sun and sky block the studies of sun and sky and Sky exposure, not the other views", () => {
  expect(obstaclesBlockStudy(undefined)).toBe(true);
  expect(obstaclesBlockStudy({ metric: "sky_view" })).toBe(true);
  expect(obstaclesBlockStudy({ metric: "sky_exposure", view_from: "surfaces" })).toBe(true);
  expect(obstaclesBlockStudy({ metric: "view_band", view_from: "building" })).toBe(false);
});
