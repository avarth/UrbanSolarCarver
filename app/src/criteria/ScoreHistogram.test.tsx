import { afterEach, expect, test, vi } from "vitest";
import { byRole, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ScoreHistogram, type ScoreHistogramProps } from "./ScoreHistogram";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function show(props: Partial<ScoreHistogramProps> = {}) {
  rendered = renderForTest(
    <ScoreHistogram comparedScores={Float32Array.from([0, 1, 5, 9.6])} kept={Uint8Array.from([1, 1, 0, 0])} cutoff={1.5} carvingCutoff={1.5}
                    cutoffIsPreview={false} axisTitle="Overcast sky each voxel hides, m²" unit="m²" cutoffValueText={(cutoff) => `${cutoff} m²`}
                    slopeLimitVoxelsRemoved={0} {...props} />);
  return rendered.container;
}

test("the cutoff of a histogram that cannot be moved is a mark, not a slider", () => {
  const container = show();
  expect(container.querySelector('[role="slider"], .histogram-cutoff-handle')).toBeNull();
  expect(container.querySelector(".histogram-cutoff")).not.toBeNull();
  expect(container.querySelector(".histogram-cutoff-label")!.textContent).toBe("1.5");
  expect(container.querySelector("svg")!.getAttribute("aria-description")).toContain("1.5\u00a0m²");
});

test("a cutoff that can be moved keeps its slider while it is disabled", () => {
  const container = show({ cutoffDisabled: true, onCutoffMove: vi.fn(), onCutoffRelease: vi.fn() });
  expect(byRole(container, "slider", "Cutoff").getAttribute("aria-disabled")).toBe("true");
});
