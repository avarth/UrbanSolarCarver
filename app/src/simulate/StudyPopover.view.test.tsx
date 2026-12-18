// The settings of a view study in its popover: what each kind offers, and the distant features it looks for.
import { afterEach, expect, test, vi } from "vitest";
import type { MetricInfo, StudyEntry } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { METRICS } from "../workspace/simulate_service_for_test";
import { StudyPopover } from "./StudyPopover";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const FEATURES = [{ id: 1, name: "Sea", colour: "#3366aa", squares: [[44, 15]] as [number, number][] }, { id: 2, name: "Hill", colour: "#446644", squares: [[90, 15]] as [number, number][] },
                  { id: 3, name: "Not painted", colour: "#444444", squares: [] }];

function open(entry: Partial<StudyEntry>, { metrics = METRICS, onChange = async () => null }: { metrics?: MetricInfo[]; onChange?: (change: object) => Promise<null> } = {}) {
  const study = { entry: { id: "1", name: "Study", named_by_user: false, colour: "#336699", metric: "view_band", settings: {}, target: null, test_surface_files: [], ...entry },
                  state: "not_run" as const, reason: null, geometries: [] };
  rendered = renderForTest(
    <StudyPopover id="p" study={study} metrics={metrics} storedFiles={[{ name: "facades.obj", triangle_count: 1 }]} hasSurroundings hasTerrain={false} envelopeBuilt massingBuilt
                  hasBaseVolume={false} carvingSpacing={1} disabledReason={null} viewFeatures={FEATURES} onChange={onChange} onUseFile={async () => null} onRemoveFile={async () => null}
                  onDuplicate={async () => null} onDelete={async () => null} onClose={() => {}} />);
}
const container = () => rendered!.container;
const optionsOf = (select: number) => [...container().querySelectorAll("select")[select].options].map((option) => option.textContent!.replace(/\u00a0/g, " "));
const switches = () => [...container().querySelectorAll(".study-switch-row")].map((row) => [row.textContent, row.querySelector("input")!.checked]);

test("a study of test surfaces lists the view metrics, what stands on the site, and the surfaces it can measure, not the building", () => {
  open({ view_from: "surfaces" });
  expect(optionsOf(0)).toEqual(["Open view, 30° band (%)", "Distant features in view (%)"]);
  expect(container().querySelector(".study-field-note")!.textContent).toBe("View Percent: Horizontal 30-Degree Offset");
  expect(optionsOf(1)).toEqual(["Nothing", "Maximum volume", "Envelope", "Massing"]);
  expect(switches()).toEqual([["Context", false], ["Ground", false], ["facades.obj", false]]);
});

test("a study of the new building always has a geometry and measures nothing else", () => {
  open({ view_from: "building", settings: { geometry: "envelope", sample_geometry: true } });
  expect(optionsOf(1)).toEqual(["Maximum volume", "Envelope", "Massing"]);
  expect(switches()).toEqual([]);
  expect(container().textContent).not.toContain("Measure on");
});

test("distant features in view has a switch for each painted feature", () => {
  const onChange = vi.fn(async () => null);
  open({ view_from: "building", metric: "view_features", settings: { geometry: "envelope", sample_geometry: true, view_feature_ids: [2] } }, { onChange });
  expect(switches()).toEqual([["Sea", false], ["Hill", true]]);
  click(container().querySelector<HTMLInputElement>(".study-switch-row input")!);
  expect(onChange).toHaveBeenCalledWith({ values: { view_feature_ids: [1, 2] } });
  expect(container().querySelector(".study-more-settings")!.textContent).not.toContain("view_feature_ids");
});

test("without a painted feature the metric is greyed and says what to do", () => {
  open({ view_from: "surfaces" }, { metrics: METRICS.map((metric) => (metric.name === "view_features" ? { ...metric, available: false } : metric)) });
  const option = container().querySelectorAll("select")[0].options[1];
  expect(option.disabled).toBe(true);
  expect(option.textContent).toBe("Distant features in view, paint a distant feature first");
});

test("a sun and sky study lists no view metric and keeps its switches", () => {
  open({ metric: "sky_view" });
  expect(optionsOf(0)).toHaveLength(6);
  expect(optionsOf(0).join()).not.toContain("Open view");
  expect(switches()[0]).toEqual(["Maximum volume", false]);
});
