// The world map of the Location group: a click places the location, a drag and the wheel move and zoom the map without placing
// one, and "Use this location" hands the point over.
import { act } from "react";
import { afterEach, expect, test } from "vitest";
import type { CityRow } from "../api_client/client";
import { citiesFromRows } from "../settings_form/city_search";
import { byRole, click, press, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { MAP_HEIGHT, MAP_WIDTH, type MapPoint } from "./world_map";
import { WorldMapDialog } from "./WorldMapDialog";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const ROWS: CityRow[] = [
  ["Athens", "Greece", 37.99, 23.73, 2, 3242000, []],
  ["Patra", "Greece", 38.23, 21.73, 2, 163360, ["Patras"]],
  ["Sydney", "Australia", -33.87, 151.21, 10, 4630000, []],
];
const CITIES = citiesFromRows(ROWS);
// A square around Greece: enough of an outline for the map to draw
const OUTLINE = [[20, 35, 27, 35, 27, 42, 20, 42, 20, 35]];
const ATHENS: MapPoint = { latitude: 37.98, longitude: 23.73 };

interface Opened {
  container: HTMLElement;
  used: MapPoint[];
  closed: { count: number };
}

function open(current: MapPoint | null, { cities = CITIES, outline = OUTLINE as number[][] | null, outlineFailed = false } = {}): Opened {
  const used: MapPoint[] = [];
  const closed = { count: 0 };
  rendered = renderForTest(
    <WorldMapDialog outline={outline} outlineFailed={outlineFailed} cities={cities} current={current} onUse={(point) => used.push(point)}
                    onClose={() => { closed.count += 1; }} />);
  return { container: rendered.container, used, closed };
}

const mapOf = (container: HTMLElement) => container.querySelector<SVGSVGElement>("svg.world-map")!;
const pointLine = (container: HTMLElement) => container.querySelector(".world-map-point")!.textContent;
const useButton = (container: HTMLElement) => byRole<HTMLButtonElement>(container, "button", "Use this location");

// jsdom gives the SVG no size, so the picture's units are the pointer's own (WorldMapDialog.placeOf).
function mouse(target: Element, kind: "mousedown" | "mousemove" | "mouseup", x: number, y: number): void {
  act(() => {
    target.dispatchEvent(new MouseEvent(kind, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 }));
  });
}

function clickMapAt(container: HTMLElement, x: number, y: number): void {
  mouse(mapOf(container), "mousedown", x, y);
  mouse(mapOf(container), "mouseup", x, y);
}

function wheel(container: HTMLElement, deltaY: number, x: number, y: number): boolean {
  const event = new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY, clientX: x, clientY: y });
  act(() => {
    mapOf(container).dispatchEvent(event);
  });
  return event.defaultPrevented;
}

test("on the whole world a click places the location at the coordinates under it", () => {
  const { container, used } = open(null);
  expect(pointLine(container)).toBe("No location placed yet.");
  expect(useButton(container).disabled).toBe(true);
  // The whole world at 2 pixels a degree: 30 degrees east and 40 north of the middle
  clickMapAt(container, MAP_WIDTH / 2 + 60, MAP_HEIGHT / 2 - 80);
  expect(pointLine(container)).toBe("40.00° N, 30.00° E");
  click(useButton(container));
  expect(used).toEqual([{ latitude: 40, longitude: 30 }]);
});

test("the map opens around the location set now and names the listed city near a placed point", () => {
  const { container, used } = open(ATHENS);
  expect(container.querySelector(".world-map-current")).not.toBeNull();
  // 16 pixels a degree around Athens: 32 pixels to the left is 2 degrees west, 4 pixels up a quarter degree north
  clickMapAt(container, MAP_WIDTH / 2 - 32, MAP_HEIGHT / 2 - 4);
  expect(pointLine(container)).toBe("38.23° N, 21.73° E · 0 km from Patra, Greece");
  click(useButton(container));
  expect(used).toEqual([{ latitude: 38.23, longitude: 21.73 }]);
});

test("the listed cities are drawn once the map is close enough", () => {
  const far = open(null);
  expect(far.container.querySelectorAll(".world-map-city")).toHaveLength(0);
  rendered!.unmount();
  const near = open(ATHENS);
  const names = [...near.container.querySelectorAll(".world-map-city text")].map((label) => label.textContent);
  expect(names).toEqual(["Athens", "Patra"]);       // Sydney is not in view
});

test("a drag moves the map and places nothing", () => {
  const { container } = open(ATHENS);
  const map = mapOf(container);
  const transformBefore = map.querySelector("g")!.getAttribute("transform");
  mouse(map, "mousedown", 300, 200);
  mouse(map, "mousemove", 340, 200);
  mouse(map, "mouseup", 340, 200);
  expect(map.querySelector("g")!.getAttribute("transform")).not.toBe(transformBefore);
  expect(pointLine(container)).toBe("No location placed yet.");
});

test("the wheel zooms the map and does not scroll the window", () => {
  const { container } = open(null);
  const scaleOf = () => /scale\(([\d.]+)\)/.exec(mapOf(container).querySelector("g")!.getAttribute("transform")!)![1];
  expect(scaleOf()).toBe("2");
  expect(wheel(container, -100, 400, 100)).toBe(true);
  expect(scaleOf()).toBe("2.5");
  click(byRole(container, "button", "Zoom in"));
  expect(scaleOf()).toBe("5");
  click(byRole(container, "button", "Zoom out"));
  click(byRole(container, "button", "Whole world"));
  expect(scaleOf()).toBe("2");
});

test("Zoom in closes in on the placed location", () => {
  const { container } = open(null);
  clickMapAt(container, MAP_WIDTH / 2 + 48, MAP_HEIGHT / 2 - 76);      // 24 E, 38 N on the whole world
  for (let times = 0; times < 4; times += 1) click(byRole(container, "button", "Zoom in"));
  // 32 pixels a degree: the cross is at the middle of the picture
  const cross = container.querySelector(".world-map-picked line")!;
  expect(Number(cross.getAttribute("y1"))).toBeCloseTo(MAP_HEIGHT / 2, 6);
  expect((Number(cross.getAttribute("x1")) + Number(cross.getAttribute("x2"))) / 2).toBeCloseTo(MAP_WIDTH / 2, 6);
});

test("from the keyboard: the arrows move the map, Enter places the location at its centre", () => {
  const { container } = open(ATHENS);
  press(mapOf(container), "Enter");
  expect(pointLine(container)).toContain("37.98° N, 23.73° E");
  press(mapOf(container), "ArrowRight");      // 40 pixels at 16 a degree: 2.5 degrees east
  press(mapOf(container), "Enter");
  expect(pointLine(container)).toContain("37.98° N, 26.23° E");
});

test("Cancel and × close the map without a location; the map says when its outline is not here", () => {
  const { container, used, closed } = open(null, { outline: null });
  expect(container.querySelector(".world-map-waiting")!.textContent).toBe("Reading the map…");
  click(byRole(container, "button", "Cancel"));
  click(byRole(container, "button", "Close the map"));
  expect(closed.count).toBe(2);
  expect(used).toEqual([]);
  rendered!.unmount();
  const failed = open(null, { outline: null, outlineFailed: true });
  expect(failed.container.querySelector(".world-map-waiting")!.textContent).toBe("The map could not be read. Enter the coordinates.");
});
