// @vitest-environment node
import { expect, test } from "vitest";
import {
  coordinatesAt, draggedBy, isInView, LEAST_SCALE, locationAt, MAP_HEIGHT, MAP_WIDTH, MOST_SCALE, openingView, outlinePath, positionOf,
  viewInsideTheWorld, WHOLE_WORLD, zoomedAbout,
} from "./world_map";

test("the whole world fills the picture: its corners are the poles at the date line", () => {
  expect(coordinatesAt(WHOLE_WORLD, 0, 0)).toEqual({ longitude: -180, latitude: 90 });
  expect(coordinatesAt(WHOLE_WORLD, MAP_WIDTH, MAP_HEIGHT)).toEqual({ longitude: 180, latitude: -90 });
  expect(coordinatesAt(WHOLE_WORLD, MAP_WIDTH / 2, MAP_HEIGHT / 2)).toEqual({ longitude: 0, latitude: 0 });
});

test("a click gives coordinates to two decimals, at any zoom", () => {
  // Athens at 37.98 N, 23.73 E: where it is drawn, a click gives it back
  for (const scale of [LEAST_SCALE, 16, MOST_SCALE]) {
    const view = viewInsideTheWorld({ centreLatitude: 38, centreLongitude: 24, scale });
    const { x, y } = positionOf(view, { latitude: 37.98, longitude: 23.73 });
    const clicked = locationAt(view, x, y)!;
    // a pixel is 1 / scale degrees: the click is right to within half a pixel and the rounding
    expect(Math.abs(clicked.latitude - 37.98)).toBeLessThanOrEqual(0.011);
    expect(Math.abs(clicked.longitude - 23.73)).toBeLessThanOrEqual(0.011);
    expect(Number.isInteger(Math.round(clicked.latitude * 100))).toBe(true);
  }
  expect(locationAt(WHOLE_WORLD, 360.3, 180.2)).toEqual({ latitude: -0.1, longitude: 0.15 });
});

test("the view never leaves the world, and the scale stays in its limits", () => {
  expect(viewInsideTheWorld({ centreLatitude: 80, centreLongitude: 170, scale: 1 })).toEqual(WHOLE_WORLD);
  const closeToThePole = viewInsideTheWorld({ centreLatitude: 89, centreLongitude: 179, scale: 16 });
  expect(coordinatesAt(closeToThePole, MAP_WIDTH, 0)).toEqual({ longitude: 180, latitude: 90 });
  expect(viewInsideTheWorld({ centreLatitude: 0, centreLongitude: 0, scale: 9999 }).scale).toBe(MOST_SCALE);
});

test("zooming keeps the place under the pointer where it is", () => {
  const before = viewInsideTheWorld({ centreLatitude: 38, centreLongitude: 24, scale: 16 });
  const under = coordinatesAt(before, 500, 100);
  const after = zoomedAbout(before, 500, 100, 2);
  expect(after.scale).toBe(32);
  expect(coordinatesAt(after, 500, 100).longitude).toBeCloseTo(under.longitude, 9);
  expect(coordinatesAt(after, 500, 100).latitude).toBeCloseTo(under.latitude, 9);
  expect(zoomedAbout(WHOLE_WORLD, 100, 100, 0.5)).toEqual(WHOLE_WORLD);        // no farther out than the whole world
});

test("dragging moves the map with the pointer", () => {
  const before = viewInsideTheWorld({ centreLatitude: 38, centreLongitude: 24, scale: 16 });
  const after = draggedBy(before, 32, -16);      // to the right and up: the middle is now farther west and south
  expect(after.centreLongitude).toBe(22);
  expect(after.centreLatitude).toBe(37);
});

test("the map opens around the location, or on the whole world", () => {
  expect(openingView(null)).toEqual(WHOLE_WORLD);
  const view = openingView({ latitude: 37.98, longitude: 23.73 });
  expect(view.scale).toBe(16);
  expect(isInView(view, { latitude: 37.98, longitude: 23.73 })).toBe(true);
  expect(isInView(view, { latitude: -33.87, longitude: 151.21 })).toBe(false);
});

test("the outline is one path with north up", () => {
  expect(outlinePath([[0, 0, 10, 0, 10, 20, 0, 0], [5, -5, 6, -5, 6, -6, 5, -5]]))
    .toBe("M0 0L10 0L10 -20L0 0ZM5 5L6 5L6 6L5 5Z");
});
