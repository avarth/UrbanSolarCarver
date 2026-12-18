// The band of a Simulate study that looks for distant features: the features it picks, whatever the shown criterion does.
import * as THREE from "three";
import { afterEach, expect, test } from "vitest";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useViewBand } from "./use_workspace_view_features";
import type { ViewFeaturesHook } from "../view_features/use_view_features";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const feature = (id: number, name: string, blocks = false) => ({ id, name, colour: "#336699", squares: [[id, 15]] as [number, number][], blocks_sun_and_sky: blocks });

function bandOf(studyFeatures: number[] | null, blocks = false) {
  let found: ReturnType<typeof useViewBand> | undefined;
  const viewFeatures = { features: [feature(1, "Sea"), feature(2, "Hill", blocks)], eyeHeightM: 10 } as unknown as ViewFeaturesHook;
  const maxVolume = new THREE.BoxGeometry(10, 10, 10);
  function Probe() {
    found = useViewBand({ mode: "view", workspaceMode: "simulate", looksAtTargets: false, viewFeaturesOpen: false, maxVolume, testSurfaces: null, contextGeometry: null,
                          sceneSphere: { centre: [0, 0, 0], radius: 50 }, viewFeatures, pickedFeatures: [], bandActiveId: undefined, viewSquares: null, bandRequested: false, criterionId: "1", studyFeatures });
    return null;
  }
  rendered = renderForTest(<Probe />);
  return found!.viewBand;
}

test("the picked features are drawn and the others fainter, also when another one blocks sun and sky", () => {
  const band = bandOf([1], true)!;
  expect(band.features.map(({ name }) => name)).toEqual(["Sea"]);
  expect(band.unpicked.map(({ name }) => name)).toEqual(["Hill"]);
  expect("ofObstacles" in band || "startsHidden" in band).toBe(false);
});

test("a study of another metric leaves the band on request", () => {
  expect(bandOf(null)).toBeNull();
});
