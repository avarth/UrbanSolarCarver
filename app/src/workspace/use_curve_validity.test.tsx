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
  const validity = useCurveValidity(source);
  return <output data-curve-holds={String(validity.curveHolds)} data-earlier-as-carved={String(validity.earlierAsCarved)} />;
}

function show(source: CurveValiditySource) {
  rendered = renderForTest(<Probe source={source} />);
  return rendered;
}
const earlierAsCarved = () => rendered!.container.querySelector("output")!.dataset.earlierAsCarved;
const OUT_OF_DATE = { stages: { preprocessing: "current", thresholding: "out_of_date" }, carvingDimmed: true } as const;

test("a carving the service calls current was made after the criteria that are before it now", () => {
  show(sourceOf());
  expect(earlierAsCarved()).toBe("true");
  expect(rendered!.container.querySelector("output")!.dataset.curveHolds).toBe("true");
});

test("once an earlier criterion is switched off, or another is moved before it, the carving was made after other criteria", () => {
  const shown = show(sourceOf());
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, earlierCriteria: { ids: [], everyCarvingCurrent: true } })} />);
  expect(earlierAsCarved()).toBe("false");
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, earlierCriteria: { ids: ["3", "1"], everyCarvingCurrent: true } })} />);
  expect(earlierAsCarved()).toBe("false");
  // Put back as it was carved: the service calls the same carving current again
  shown.rerender(<Probe source={sourceOf()} />);
  expect(earlierAsCarved()).toBe("true");
});

test("it stays so while the criterion's own cutoff changed since the carving, and while its analysis is out of date", () => {
  const shown = show(sourceOf());
  // The cutoff was changed and stored, and nothing has carved it yet: that explains the carving being out of date
  shown.rerender(<Probe source={sourceOf({ ...OUT_OF_DATE, form: formWith({ threshold: { method: "cutoff", value: 3 } }) })} />);
  expect(earlierAsCarved()).toBe("true");
  shown.rerender(<Probe source={sourceOf({ stages: { preprocessing: "out_of_date", thresholding: "out_of_date" }, carvingDimmed: true })} />);
  expect(earlierAsCarved()).toBe("true");
});

test("a project opened with its carving out of date does not know what the carving was made after", () => {
  show(sourceOf(OUT_OF_DATE));
  expect(earlierAsCarved()).toBe("false");
});

test("a carving out of date for a reason the page did not see is not known to follow the same criteria", () => {
  const shown = show(sourceOf());
  shown.rerender(<Probe source={sourceOf(OUT_OF_DATE)} />);
  expect(earlierAsCarved()).toBe("false");
});
