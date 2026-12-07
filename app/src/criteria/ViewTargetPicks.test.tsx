import { afterEach, expect, test, vi } from "vitest";
import type { InputFileInfo } from "../api_client/client";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { ViewLookAt, ViewTargetPicks, type ViewTargetPicksProps } from "./ViewTargetPicks";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const CHURCH: InputFileInfo = { name: "church.ply", triangle_count: 40, shown_name: "Church" };
const TOWER: InputFileInfo = { name: "tower.ply", triangle_count: 12 };
const WINDOWS: InputFileInfo = { name: "windows.ply", triangle_count: 8 };

function showTargets(overrides: Partial<ViewTargetPicksProps> = {}) {
  const props: ViewTargetPicksProps = {
    sets: [CHURCH, TOWER, WINDOWS], picked: [], testSurfaceFiles: [], onPick: vi.fn(), onOpenSite: vi.fn(), disabledReason: null, ...overrides,
  };
  rendered = renderForTest(<ViewTargetPicks {...props} />);
  return props;
}

const root = () => rendered!.container;
const switches = () => [...root().querySelectorAll<HTMLInputElement>('[role="switch"]')];

test("Look at has two choices, the pressed one is the criterion's, and the other one calls onChange", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<ViewLookAt lookAt="features" onChange={onChange} disabled={false} />);
  expect(root().textContent).toContain("Look at");
  const buttons = [...root().querySelectorAll("button")];
  expect(buttons.map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Distant features", "true"], ["Nearby landmarks", "false"]]);
  click(buttons[0]);
  expect(onChange).not.toHaveBeenCalled();
  click(buttons[1]);
  expect(onChange).toHaveBeenCalledExactlyOnceWith("targets");
});

test("the choice is off while the panel is", () => {
  rendered = renderForTest(<ViewLookAt lookAt="targets" onChange={() => {}} disabled />);
  expect([...root().querySelectorAll("button")].map((button) => button.disabled)).toEqual([true, true]);
});

test("the list has one switch per set, under the hint that says where to add a set, on for the picked ones", () => {
  showTargets({ picked: ["tower.ply"] });
  expect(root().querySelector(".input-box-hint")!.textContent).toBe("Add a set under Test surfaces with Import or From surroundings.");
  expect(switches().map((input) => [input.getAttribute("aria-label"), input.checked])).toEqual([
    ["Look at Church", false], ["Look at tower.ply", true], ["Look at windows.ply", false],
  ]);
});

test("a switch saves the files in the order of the list, not the order they were ticked", () => {
  const props = showTargets({ picked: ["windows.ply"] });
  click(switches()[0]);
  expect(props.onPick).toHaveBeenLastCalledWith(["church.ply", "windows.ply"]);
  rendered!.unmount();
  const second = showTargets({ picked: ["church.ply", "windows.ply"] });
  click(switches()[0]);
  expect(second.onPick).toHaveBeenLastCalledWith(["windows.ply"]);
});

test("a set that is a test surface of the criterion is off, and says why", () => {
  showTargets({ testSurfaceFiles: ["windows.ply"] });
  expect(switches().map((input) => input.disabled)).toEqual([false, false, true]);
  expect(root().textContent).toContain("Used as a test surface of this criterion");
});

test("without a pick the list says one is needed; with one it does not; a pick of a set the project no longer has does not count", () => {
  showTargets();
  expect(root().querySelector(".view-target-picks-needs")!.textContent).toBe("Pick at least one nearby landmark.");
  rendered!.unmount();
  showTargets({ picked: ["gone.ply"] });
  expect(root().querySelector(".view-target-picks-needs")).not.toBeNull();
  rendered!.unmount();
  showTargets({ picked: ["tower.ply"] });
  expect(root().querySelector(".view-target-picks-needs")).toBeNull();
});

test("a refused save is said under the list, and during a run the switches are off", () => {
  showTargets({ problem: "Church is not a surface set", disabledReason: "A run is in progress" });
  expect(root().querySelector('[role="alert"]')!.textContent).toBe("Church is not a surface set");
  expect(switches().every((input) => input.disabled)).toBe(true);
});
