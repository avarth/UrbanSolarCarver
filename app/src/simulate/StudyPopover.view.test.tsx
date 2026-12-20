// The settings of a view study in its popover: what each kind offers, and the distant features it looks for.
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { MetricInfo, StudyEntry } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { messages } from "../messages";
import { METRICS } from "../workspace/simulate_service_for_test";
import { StudyPopover } from "./StudyPopover";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const FEATURES = [{ id: 1, name: "Sea", colour: "#3366aa", squares: [[44, 15]] as [number, number][] }, { id: 2, name: "Hill", colour: "#446644", squares: [[90, 15]] as [number, number][] },
                  { id: 3, name: "Not painted", colour: "#444444", squares: [] }];

function open(entry: Partial<StudyEntry>, { metrics = METRICS, onChange = async () => null, steepShare = null }: { metrics?: MetricInfo[]; steepShare?: number | null; onChange?: (change: object) => Promise<null> } = {}) {
  const study = { entry: { id: "1", name: "Study", named_by_user: false, colour: "#336699", metric: "view_band", settings: {}, target: null, test_surface_files: [], ...entry },
                  state: "not_run" as const, reason: null, geometries: [], steep_share: steepShare };
  rendered = renderForTest(
    <StudyPopover id="p" study={study} metrics={metrics} storedFiles={[{ name: "facades.obj", triangle_count: 1 }]} hasSurroundings hasTerrain={false} envelopeBuilt massingBuilt
                  hasBaseVolume={false} carvingSpacing={1} person={{ height: 1.5, maxSlope: 20 }} disabledReason={null} viewFeatures={FEATURES} onChange={onChange} onUseFile={async () => null} onRemoveFile={async () => null}
                  onDuplicate={async () => null} onDelete={async () => null} onClose={() => {}} />);
}
const container = () => rendered!.container;
/** The text of the "i" beside *label*, opened and closed again. */
const tooltipOf = (label: string) => {
  const info = container().querySelector<HTMLButtonElement>(`.setting-info[aria-label="${messages.aboutSetting(label)}"]`)!;
  click(info);
  const text = container().querySelector('[role="tooltip"]')!.textContent!;
  click(info);
  return text;
};
const optionsOf = (select: number) => [...container().querySelectorAll("select")[select].options].map((option) => option.textContent!.replace(/\u00a0/g, " "));
const switches = () => [...container().querySelectorAll(".study-switch-row")].map((row) => [row.textContent, row.querySelector("input")!.checked]);

test("a study of test surfaces lists the view metrics, what stands on the site, and the surfaces it can measure, not the building", () => {
  open({ view_from: "surfaces" });
  expect(optionsOf(0)).toEqual(["Open view (%)", "Distant features in view (%)"]);
  expect(optionsOf(1)).toEqual(["30° above and below the horizon", "All directions"]);
  expect(tooltipOf("Metric")).toBe("View Percent: Horizontal 30-Degree Offset");
  expect(optionsOf(2)).toEqual(["Empty site", "Maximum volume", "Envelope", "Massing"]);
  expect(switches()).toEqual([["facades.obj", false], ["Context", false], ["Ground", false]]);
});

test("a study of the new building always has a geometry and measures nothing else", () => {
  open({ view_from: "building", settings: { geometry: "envelope", sample_geometry: true } });
  expect(optionsOf(2)).toEqual(["Maximum volume", "Envelope", "Massing"]);
  expect(switches()).toEqual([]);
  expect(container().textContent).not.toContain("Study surfaces");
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
  expect(option.textContent).toBe("Distant features in view, draw a distant feature first");
});

test("a study of the sky lists the metrics of the sky alone, with no viewpoint, and keeps its switches", () => {
  open({ metric: "sky_view" });
  expect(optionsOf(0)).toEqual(["Overcast sky component (%)", "Cooling sky (%)", "Sky view factor (%)"]);
  expect(container().querySelector(".viewpoint-switch")).toBeNull();
  expect(switches()).toEqual([["facades.obj", false], ["Context", false], ["Ground", false], ["Maximum volume", false]]);
});

test("the Range of Open view is another metric of the service, named Open view all the same", () => {
  const onChange = vi.fn(async () => null);
  open({ view_from: "surfaces", metric: "view_sphere" }, { onChange });
  const [metric, range] = [...container().querySelectorAll("select")];
  expect([metric.selectedOptions[0].textContent, range.value]).toEqual(["Open view (%)", "view_sphere"]);
  act(() => {
    range.value = "view_band";
    range.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ metric: "view_band" });
});

const pressed = () => [...container().querySelectorAll(".viewpoint-switch .segmented-switch button")].map((button) => button.getAttribute("aria-pressed"));

test("a new view study has neither viewpoint chosen, and says so", () => {
  const onChange = vi.fn(async () => null);
  open({ view_from: "surfaces", settings: {} }, { onChange, steepShare: 0.4 });
  expect(pressed()).toEqual(["false", "false"]);
  expect(container().querySelector(".study-viewpoint")!.textContent).toContain("Choose Standing person, or Facade or window, to run this study.");
  expect(container().querySelector(".view-warning")).toBeNull();
  expect(container().querySelector(".study-more-settings")!.textContent).not.toContain("person");
  click(container().querySelector<HTMLButtonElement>(".viewpoint-switch .segmented-switch button")!);
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ values: { viewpoint: "standing" } });
});

test("the tooltip of View from says the project's numbers, with no field nor text for them in the panel, and each viewpoint warns of its unsuitable share before the run", () => {
  open({ view_from: "surfaces", settings: { viewpoint: "standing" } }, { steepShare: 0.35 });
  expect(pressed()).toEqual(["true", "false"]);
  expect(tooltipOf("View from")).toContain("Current values: person height 1.5\u00a0m, slope limit 20°.");
  expect(container().querySelector(".study-viewpoint .study-field-note")).toBeNull();
  expect(container().querySelectorAll(".study-viewpoint .study-field")).toHaveLength(0);
  expect(container().querySelector(".view-warning")!.textContent).toContain("About 35\u00a0% of the area is excluded, because it is steeper than 20°");
  rendered!.unmount();
  const onChange = vi.fn(async () => null);
  open({ view_from: "surfaces", settings: { viewpoint: "surface" } }, { steepShare: 0.35, onChange });
  expect(container().querySelector(".view-warning")!.textContent).toContain("About 65\u00a0% of the area is excluded, because it is within 20° of horizontal");
  click(container().querySelector<HTMLInputElement>(".view-include input")!);
  expect(onChange).toHaveBeenCalledExactlyOnceWith({ values: { include_unsuitable: true } });
});

test("surfaces that all suit the viewpoint give no warning and nothing to include", () => {
  open({ view_from: "surfaces", settings: { viewpoint: "standing" } }, { steepShare: 0 });
  expect(container().querySelector(".view-warning")).toBeNull();
  expect(container().querySelector(".view-include")).toBeNull();
});

test("the surfaces come right after the metric, then where the view is taken from, the features, and the folded settings last", () => {
  open({ view_from: "surfaces", metric: "view_features", settings: { viewpoint: "standing", view_feature_ids: [1] } });
  const parts = [...container().querySelector(".study-popover")!.children].map((part) => part.querySelector(".study-files-title, .viewpoint-switch-label > span, summary, select, .study-duplicate, .study-name"))
    .map((part) => (part!.tagName === "SELECT" ? "Metric" : part!.tagName === "INPUT" ? "Name" : part!.textContent));
  expect(parts).toEqual(["Name", "Metric", "Study surfaces", "View from", "Distant features", "More settings", "Duplicate study"]);
});
