import { afterEach, expect, test, vi } from "vitest";
import { click, renderForTest, type, type RenderedOverlay } from "../../viewer_overlays/render_for_test";
import { outlineOfRectangle, REGION_COLOURS } from "../view_region_shapes";
import { ViewRegions, type ViewRegion } from "./ViewRegions";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const SEA: ViewRegion = { name: "Sea", outline: [[190, -6], [260, -6], [260, 0], [190, 0]], starts_at_m: 400, colour: REGION_COLOURS[0] };
const TRIANGLE: ViewRegion = { name: "Hill", outline: [[100, 0], [110, 0], [105, 5]] };

function show(value: ViewRegion[], onRegions = vi.fn(), levelsUsed?: (number | null)[]) {
  rendered = renderForTest(<ViewRegions value={value} onRegions={onRegions} levelsUsed={levelsUsed} inputId="regions" labelId="regions-label"
                                        invalid={false} describedBy={undefined} disabled={false} />);
  return { onRegions, container: rendered.container };
}

const field = (container: HTMLElement, label: string, row = 0) =>
  container.querySelectorAll<HTMLInputElement>(`.view-region-row:nth-child(${row + 1}) input[aria-label='${label}']`)[0];

test("shows a rectangle as from, to, bottom and top", () => {
  const { container } = show([SEA]);
  expect(["From", "To", "Bottom", "Top", "Starts at"].map((label) => field(container, label).value)).toEqual(["190", "260", "-6", "0", "400"]);
  expect(field(container, "Name").value).toBe("Sea");
});

test("typing a bearing rewrites the outline", () => {
  const { container, onRegions } = show([SEA]);
  type(field(container, "From"), "200");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, outline: outlineOfRectangle({ from: 200, to: 260, bottom: -6, top: 0 }) }]);
});

test("a bearing outside 0 to 360 is brought into it", () => {
  const { container, onRegions } = show([SEA]);
  type(field(container, "From"), "-10");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, outline: outlineOfRectangle({ from: 350, to: 260, bottom: -6, top: 0 }) }]);
});

test("a rectangle across north shows as typed", () => {
  const { container } = show([{ name: "North", outline: [[350, 0], [370, 0], [370, 4], [350, 4]] }]);
  expect(field(container, "From").value).toBe("350");
  expect(field(container, "To").value).toBe("10");
});

test("another outline keeps its corners when its name changes", () => {
  const { container, onRegions } = show([TRIANGLE]);
  expect(container.textContent).toContain("Outline of 3 corners");
  expect(container.querySelector("input[aria-label='From']")).toBeNull();
  type(field(container, "Name"), "Ridge");
  expect(onRegions).toHaveBeenLastCalledWith([{ name: "Ridge", outline: TRIANGLE.outline }]);
});

test("adding a region gives the next name and colour", () => {
  const { container, onRegions } = show([SEA, { ...TRIANGLE, name: "Region 1" }]);
  click(container.querySelector<HTMLButtonElement>(".view-region-add")!);
  const sent = onRegions.mock.calls[0][0] as ViewRegion[];
  expect(sent).toHaveLength(3);
  expect(sent[2]).toEqual({ name: "Region 2", colour: REGION_COLOURS[1], outline: outlineOfRectangle({ from: 135, to: 225, bottom: 0, top: 10 }) });
});

test("the only region cannot be deleted, one of several can", () => {
  const { container, onRegions } = show([SEA]);
  const only = container.querySelector<HTMLButtonElement>("button[aria-label='Delete Sea']")!;
  expect(only.disabled).toBe(true);
  expect(container.querySelector(`#${only.getAttribute("aria-describedby")}`)!.textContent).toBe("A view criterion needs one region");
  rendered!.unmount();
  const several = show([SEA, TRIANGLE], onRegions);
  click(several.container.querySelector<HTMLButtonElement>("button[aria-label='Delete Sea']")!);
  expect(onRegions).toHaveBeenLastCalledWith([TRIANGLE]);
});

test("clearing starts at removes the key, and the level with it", () => {
  const { container, onRegions } = show([{ ...SEA, level_m: -2.5 }]);
  expect(field(container, "Level").value).toBe("-2.5");
  type(field(container, "Starts at"), "");
  const sent = (onRegions.mock.lastCall![0] as ViewRegion[])[0];
  expect("starts_at_m" in sent).toBe(false);
  expect("level_m" in sent).toBe(false);
});

test("the level shows only with starts at set, and its placeholder is the level of the last run", () => {
  const { container } = show([{ ...SEA, starts_at_m: null }, { ...SEA, name: "Bay" }], vi.fn(), [null, -3]);
  expect(container.querySelector("button[aria-label='Show the level of Sea']")).toBeNull();
  expect(field(container, "Level", 0)).toBeUndefined();
  click(container.querySelector<HTMLButtonElement>("button[aria-label='Show the level of Bay']")!);
  expect(field(container, "Level", 1).placeholder).toBe("-3");
});

test("an empty or reversed field sends nothing and says why", () => {
  const { container, onRegions } = show([SEA]);
  type(field(container, "Top"), "");
  expect(onRegions).not.toHaveBeenCalled();
  expect(field(container, "Top").getAttribute("aria-invalid")).toBe("true");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Fill in Top");
  type(field(container, "Top"), "-10");
  expect(onRegions).not.toHaveBeenCalled();
  expect(container.querySelector(".setting-error")!.textContent).toContain("Bottom must be below top");
  type(field(container, "Top"), "3");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, outline: outlineOfRectangle({ from: 190, to: 260, bottom: -6, top: 3 }) }]);
  expect(container.querySelector(".setting-error")).toBeNull();
});

test("a colour change keeps the region's other values", () => {
  const { container, onRegions } = show([SEA]);
  type(container.querySelector<HTMLInputElement>("input[type='color']")!, "#112233");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, colour: "#112233" }]);
});

test("a region without a colour shows the preset of its position in the list, and writes nothing", () => {
  const { container, onRegions } = show([{ ...SEA, colour: undefined }, { ...TRIANGLE }, { ...SEA, name: "Lake", colour: "#112233" }]);
  const swatches = [...container.querySelectorAll<HTMLInputElement>("input[type='color']")].map((swatch) => swatch.value);
  expect(swatches).toEqual([REGION_COLOURS[0], REGION_COLOURS[1], "#112233"]);
  expect(onRegions).not.toHaveBeenCalled();
});

test("From and To, Bottom and Top, then Starts at come in that order, with the level after Starts at", () => {
  const { container } = show([SEA]);
  const labels = () => [...container.querySelectorAll(".view-region-numbers .view-region-field-label")].map((label) => label.textContent);
  expect(labels()).toEqual(["From", "To", "Bottom", "Top", "Starts at"]);
  click(container.querySelector(".view-region-toggle")!);
  expect(labels()).toEqual(["From", "To", "Bottom", "Top", "Starts at", "Level"]);
  expect(container.querySelectorAll(".view-region-numbers")).toHaveLength(1);
});

test("an empty name or several empty numbers are named under the row", () => {
  const { container } = show([SEA]);
  type(field(container, "From"), "");
  type(field(container, "Bottom"), "");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Fill in From and Bottom");
  type(field(container, "Name"), "");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Name is empty");
});
