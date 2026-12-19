import { afterEach, expect, test, vi } from "vitest";
import type { ViewFeatureJson } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ViewFeaturePicks, type ViewFeaturePicksProps } from "./ViewFeaturePicks";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const SEA: ViewFeatureJson = { id: 3, name: "Sea", colour: "#3d85c6", squares: [[100, 12], [101, 12], [100, 13]], blocks_sun_and_sky: false };
const HILLS: ViewFeatureJson = { id: 5, name: "Hills", colour: "#81b29a", squares: [[10, 20]], blocks_sun_and_sky: false };
const EMPTY: ViewFeatureJson = { id: 8, name: "Park", colour: "#f2cc8f", squares: [], blocks_sun_and_sky: false };

function show(overrides: Partial<ViewFeaturePicksProps> = {}) {
  const props: ViewFeaturePicksProps = { features: [SEA, HILLS, EMPTY], loaded: true, picked: [], onPick: vi.fn(), onDraw: vi.fn(), disabled: false, ...overrides };
  rendered = renderForTest(<ViewFeaturePicks {...props} />);
  return props;
}

const ticks = () => [...rendered!.container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
const button = () => [...rendered!.container.querySelectorAll("button")].find((candidate) => ["Edit in Inputs", "Draw in Inputs"].includes(candidate.textContent!))!;

test("a tick for each feature, with its colour, its name and its number of squares; a feature without squares says nothing is painted", () => {
  show({ picked: [5] });
  expect(rendered!.container.querySelector(".view-feature-picks-heading")!.textContent).toBe("Features to keep in view");
  const rows = [...rendered!.container.querySelectorAll<HTMLElement>(".view-feature-pick")];
  expect(rows.map((row) => row.textContent)).toEqual(["Sea3 squares", "Hills1 square", "Parknothing painted yet"]);
  expect(rows.map((row) => row.querySelector<HTMLElement>(".feature-swatch")!.style.background)).toEqual(["rgb(61, 133, 198)", "rgb(129, 178, 154)", "rgb(242, 204, 143)"]);
  expect(ticks().map((tick) => [tick.getAttribute("aria-label"), tick.checked])).toEqual([["Keep Sea in view", false], ["Keep Hills in view", true], ["Keep Park in view", false]]);
});

test("ticking saves the ids in the order of the list, not the order they were ticked", () => {
  const props = show({ picked: [5] });
  click(ticks()[0]);
  expect(props.onPick).toHaveBeenLastCalledWith([3, 5]);
  rendered!.unmount();
  const second = show({ picked: [3, 5] });
  click(ticks()[1]);
  expect(second.onPick).toHaveBeenLastCalledWith([3]);
});

test("a pick of a feature the project no longer has is dropped from what a tick saves", () => {
  const props = show({ picked: [99, 5] });
  click(ticks()[0]);
  expect(props.onPick).toHaveBeenLastCalledWith([3, 5]);
});

test("the button Edit in Inputs opens the Distant features section", () => {
  const props = show();
  click(button());
  expect(props.onDraw).toHaveBeenCalledOnce();
});

test("without features the list is one line and the button", () => {
  show({ features: [] });
  expect(rendered!.container.querySelector(".view-feature-picks-empty")!.textContent).toBe("No distant features yet.");
  expect(ticks()).toEqual([]);
  expect(button()).toBeDefined();
  expect(rendered!.container.textContent).not.toContain("Pick at least one");
});

test("before the features have been read the list says nothing about there being none", () => {
  show({ features: [], loaded: false });
  expect(rendered!.container.textContent).not.toContain("No distant features yet.");
});

test("the list says in one line when no picked feature has squares, and stops saying it when one does", () => {
  show({ picked: [8] });
  expect(rendered!.container.querySelector(".view-feature-picks-needs")!.textContent).toBe("Pick at least one feature with painted squares.");
  rendered!.unmount();
  show({ picked: [] });
  expect(rendered!.container.querySelector(".view-feature-picks-needs")).not.toBeNull();
  rendered!.unmount();
  show({ picked: [8, 3] });
  expect(rendered!.container.querySelector(".view-feature-picks-needs")).toBeNull();
});

test("a row gives a feature's name and squares, and no level", () => {
  show({ picked: [3] });
  const rows = [...rendered!.container.querySelectorAll<HTMLElement>(".view-feature-pick")];
  expect(rows.map((row) => row.textContent)).toEqual(["Sea3 squares", "Hills1 square", "Parknothing painted yet"]);
  expect(rendered!.container.textContent).not.toMatch(/level/i);
});

test("while the criterion cannot be changed the ticks are disabled and the button still opens the window", () => {
  const props = show({ disabled: true });
  expect(ticks().every((tick) => tick.disabled)).toBe(true);
  click(button());
  expect(props.onDraw).toHaveBeenCalledOnce();
});

test("the list is a group named by its heading", () => {
  show();
  const group = rendered!.container.querySelector('[role="group"]')!;
  expect(document.getElementById(group.getAttribute("aria-labelledby")!)!.textContent).toBe("Features to keep in view");
});

test("a problem is said in one line under the list, also before the features have been read", () => {
  show({ problem: "There is no distant feature numbered 9." });
  expect(rendered!.container.querySelector('[role="alert"]')!.textContent).toBe("There is no distant feature numbered 9.");
  rendered!.unmount();
  show({ features: [], loaded: false, problem: "The distant features could not be loaded." });
  expect(rendered!.container.querySelector('[role="alert"]')!.textContent).toBe("The distant features could not be loaded.");
  expect(rendered!.container.textContent).not.toContain("No distant features yet.");
  rendered!.unmount();
  show();
  expect(rendered!.container.querySelector('[role="alert"]')).toBeNull();
});
