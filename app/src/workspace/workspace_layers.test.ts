// @vitest-environment node
import { expect, test } from "vitest";
import { LAYERS_SHOWN_IN_SIMULATE, layersShownInDevelop } from "./workspace_layers";

test("Develop shows the envelope until a massing is built, then the massing in its place", () => {
  expect(layersShownInDevelop(false)).toContain("envelope");
  expect(layersShownInDevelop(false)).toContain("context");
  expect(layersShownInDevelop(true)).not.toContain("envelope");
  expect(layersShownInDevelop(true)).toContain("building_massing");
});

test("a study of the massing shows the floors received from other sites, which it traces too", () => {
  expect(LAYERS_SHOWN_IN_SIMULATE.massing).toContain("massing_received");
  expect(LAYERS_SHOWN_IN_SIMULATE.envelope).not.toContain("massing_received");
});
