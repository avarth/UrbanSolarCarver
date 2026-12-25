// @vitest-environment node
import { expect, test } from "vitest";
import { layersShownInDevelop } from "./workspace_layers";

test("Develop shows the envelope until a massing is built, then the massing in its place", () => {
  expect(layersShownInDevelop(false)).toContain("envelope");
  expect(layersShownInDevelop(false)).toContain("context");
  expect(layersShownInDevelop(true)).not.toContain("envelope");
  expect(layersShownInDevelop(true)).toContain("building_massing");
});
