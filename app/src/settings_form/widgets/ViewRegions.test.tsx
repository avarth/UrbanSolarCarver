import { act } from "react";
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
  // The second region has no colour of its own and shows the preset of its position (REGION_COLOURS[1]): the new one takes the next.
  expect(sent[2]).toEqual({ name: "Region 2", colour: REGION_COLOURS[2], outline: outlineOfRectangle({ from: 135, to: 225, bottom: 0, top: 10 }) });
});

test("the only region cannot be deleted, one of several can", () => {
  const { container, onRegions } = show([SEA]);
  const only = container.querySelector<HTMLButtonElement>("button[aria-label='Delete Sea']")!;
  expect(only.disabled).toBe(true);
  expect(container.querySelector(`#${only.getAttribute("aria-describedby")}`)!.textContent).toBe("A view criterion needs at least one region");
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

test("the level shows beside starts at whenever starts at is set, with no button to reveal it, and its placeholder is the level of the last run", () => {
  const { container } = show([{ ...SEA, starts_at_m: null }, { ...SEA, name: "Bay" }], vi.fn(), [null, -3]);
  expect(container.querySelector(".view-region-toggle")).toBeNull();
  expect(field(container, "Level", 0)).toBeUndefined();
  expect(field(container, "Level", 1).placeholder).toBe("-3");
});

test("the level of the last run is shown with the app's number formatting", () => {
  const { container } = show([{ ...SEA }], vi.fn(), [12.337999999523163]);
  expect(field(container, "Level").placeholder).toBe("12.34");
});

test("Starts at and Level each have an \"i\" help that opens by keyboard focus, with the plain words", () => {
  const { container } = show([SEA]);
  const infoButtons = [...container.querySelectorAll<HTMLButtonElement>(".view-region-numbers .setting-info")];
  expect(infoButtons.map((button) => button.getAttribute("aria-label"))).toEqual(["About starts at", "About level"]);
  expect(container.querySelector("[role='tooltip']")).toBeNull();
  act(() => infoButtons[0].focus());
  expect(container.querySelector("[role='tooltip']")!.textContent).toContain("Sight lines that land on the ground before that distance do not count.");
  act(() => infoButtons[1].focus());
  expect(container.querySelector("[role='tooltip']")!.textContent).toContain("the water level of the sea. Empty: the lowest ground of the model.");
  expect(container.querySelector(".view-region-field[title]")).toBeNull();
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

test("From and To, Bottom and Top, then Starts at come in that order, with the level after Starts at while it is set", () => {
  const { container } = show([SEA, { ...SEA, name: "Bay", starts_at_m: undefined }]);
  const labels = (row: number) => [...container.querySelectorAll(`.view-region-row:nth-child(${row}) .view-region-numbers .view-region-field-label`)].map((label) => label.textContent);
  expect(labels(1)).toEqual(["From", "To", "Bottom", "Top", "Starts at", "Level"]);
  expect(labels(2)).toEqual(["From", "To", "Bottom", "Top", "Starts at"]);
});

test("a region is built with its keys in the order the service returns them", () => {
  const { container, onRegions } = show([{ ...SEA, level_m: 3 }]);
  type(container.querySelector<HTMLInputElement>("input[type='color']")!, "#112233");
  expect(Object.keys((onRegions.mock.lastCall![0] as ViewRegion[])[0])).toEqual(["name", "outline", "starts_at_m", "level_m", "colour"]);
  type(field(container, "From"), "200");
  expect(Object.keys((onRegions.mock.lastCall![0] as ViewRegion[])[0])).toEqual(["name", "outline", "starts_at_m", "level_m", "colour"]);
  rendered!.unmount();
  const added = show([SEA], onRegions);
  click(added.container.querySelector<HTMLButtonElement>(".view-region-add")!);
  expect(Object.keys((onRegions.mock.lastCall![0] as ViewRegion[])[1])).toEqual(["name", "outline", "colour"]);
});

test("adding a region to a first region that has no colour gives one that differs from the preset the first shows", () => {
  const { container, onRegions } = show([{ name: "Region 1", outline: SEA.outline }]);
  const shown = container.querySelector<HTMLInputElement>("input[type='color']")!.value;
  click(container.querySelector<HTMLButtonElement>(".view-region-add")!);
  const added = (onRegions.mock.lastCall![0] as ViewRegion[])[1];
  expect(added.colour).not.toBe(shown);
  expect(added.colour).toBe(REGION_COLOURS[1]);
});

test("a starts at of 0 or below is refused in place, in plain words, and nothing is sent", () => {
  const { container, onRegions } = show([SEA]);
  type(field(container, "Starts at"), "0");
  expect(onRegions).not.toHaveBeenCalled();
  expect(field(container, "Starts at").getAttribute("aria-invalid")).toBe("true");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Starts at must be above 0; leave it empty for none");
  type(field(container, "Starts at"), "-5");
  expect(onRegions).not.toHaveBeenCalled();
  type(field(container, "Starts at"), "250");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, starts_at_m: 250 }]);
  expect(container.querySelector(".setting-error")).toBeNull();
});

test("a starts at of 0 on a region of another outline is refused too", () => {
  const { container, onRegions } = show([{ ...TRIANGLE, starts_at_m: 10 }]);
  type(field(container, "Starts at"), "0");
  expect(onRegions).not.toHaveBeenCalled();
  expect(container.querySelector(".setting-error")!.textContent).toContain("Starts at must be above 0");
});

test("From 0 and To 360 are the whole horizon; the same number twice is still refused", () => {
  const { container, onRegions } = show([{ ...SEA, outline: outlineOfRectangle({ from: 0, to: 90, bottom: -6, top: 0 }) }]);
  type(field(container, "To"), "360");
  expect(onRegions).toHaveBeenLastCalledWith([{ ...SEA, outline: outlineOfRectangle({ from: 0, to: 360, bottom: -6, top: 0 }) }]);
  expect(container.querySelector(".setting-error")).toBeNull();
  rendered!.unmount();
  const whole = show([{ ...SEA, outline: outlineOfRectangle({ from: 0, to: 360, bottom: -6, top: 0 }) }]);
  expect([field(whole.container, "From").value, field(whole.container, "To").value]).toEqual(["0", "360"]);
  type(field(whole.container, "To"), "0");
  expect(whole.container.querySelector(".setting-error")!.textContent).toContain("From and to must be different numbers");
});

test("an empty name or several empty numbers are named under the row", () => {
  const { container } = show([SEA]);
  type(field(container, "From"), "");
  type(field(container, "Bottom"), "");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Fill in From and Bottom");
  type(field(container, "Name"), "");
  expect(container.querySelector(".setting-error")!.textContent).toBe("Name is empty");
});
