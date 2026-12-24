import { afterEach, expect, test } from "vitest";
import type { RunSummary } from "../api_client/client";
import { SERVICE_SCHEMA, serviceModes } from "../api_client/service_data_for_test";
import { initialFormState } from "../settings_form/form_state";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useCurveValidity, type CurveValiditySource } from "./use_curve_validity";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const CARVING: NonNullable<RunSummary["carving"]> = {
  threshold_value: 0, voxels_occupied: 700, voxels_kept: 400, voxels_removed: 300, retention_pct: 57.1,
  carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: 0, performance_measure_missing: false,
};
const SUMMARY: RunSummary = { carving: CARVING, envelope: null, massing: null, criteria: [], chain: null };

/** A Sun hours criterion's form as the project stores it, with *settings* of its own. */
function formWith(settings: Record<string, unknown> = {}) {
  return initialFormState({ schema: SERVICE_SCHEMA, modes: serviceModes("time-based"), settings: { mode: "time-based", ...settings }, gridPlan: null });
}

/** The second criterion of a chain, a Sun hours one, with its carving up to date after criterion "1". */
function sourceOf(overrides: Partial<CurveValiditySource> = {}): CurveValiditySource {
  return {
    criterionId: "2", form: formWith(),
    summary: SUMMARY, carving: CARVING, record: null, stages: { preprocessing: "current", thresholding: "current" }, carvingDimmed: false,
    earlierCriteria: { ids: ["1"], everyCarvingCurrent: true }, baseHeights: "", ...overrides,
  };
}

function Probe({ source }: { source: CurveValiditySource }) {
  return <output data-curve-holds={String(useCurveValidity(source))} />;
}

function show(source: CurveValiditySource) {
  rendered = renderForTest(<Probe source={source} />);
  return rendered;
}
const curveHolds = () => rendered!.container.querySelector("output")!.dataset.curveHolds;
const OUT_OF_DATE = { stages: { preprocessing: "current", thresholding: "out_of_date" }, carvingDimmed: true } as const;

test("the curve of a carving the service calls current holds", () => {
  show(sourceOf());
  expect(curveHolds()).toBe("true");
});

test("once an earlier criterion is switched off, or another is moved before it, the curve no longer holds", () => {
  const shown = show(sourceOf());
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, earlierCriteria: { ids: [], everyCarvingCurrent: true } })} />);
  expect(curveHolds()).toBe("false");
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, earlierCriteria: { ids: ["3", "1"], everyCarvingCurrent: true } })} />);
  expect(curveHolds()).toBe("false");
  // Put back as it was carved: the service calls the same carving current again
  shown.rerender(<Probe source={sourceOf()} />);
  expect(curveHolds()).toBe("true");
});

test("it holds while only the criterion's own cutoff changed since the carving, and not while its analysis is out of date", () => {
  const shown = show(sourceOf());
  // The cutoff was changed and stored, and nothing has carved it yet: that explains the carving being out of date
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, form: formWith({ threshold: { method: "cutoff", value: 3 } }) })} />);
  expect(curveHolds()).toBe("true");
  shown.rerender(<Probe source={sourceOf({ stages: { preprocessing: "out_of_date", thresholding: "out_of_date" }, carvingDimmed: true })} />);
  expect(curveHolds()).toBe("false");
});

test("a project opened with its carving out of date does not know why, so the curve does not hold", () => {
  show(sourceOf(OUT_OF_DATE));
  expect(curveHolds()).toBe("false");
});

test("the curve of a carving out of date for a reason the page did not see does not hold", () => {
  const shown = show(sourceOf());
  shown.rerender(<Probe source={sourceOf(OUT_OF_DATE)} />);
  expect(curveHolds()).toBe("false");
});
