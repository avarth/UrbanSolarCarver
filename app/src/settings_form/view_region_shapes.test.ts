import { expect, test } from "vitest";
import { nextRegionColour, nextRegionName, outlineOfRectangle, rectangleOfOutline, REGION_COLOURS } from "./view_region_shapes";

test("a rectangle is four corners, bottom first", () => {
  expect(outlineOfRectangle({ from: 190, to: 260, bottom: -6, top: 0 }))
    .toEqual([[190, -6], [260, -6], [260, 0], [190, 0]]);
});
test("across north the bearings keep rising", () => {
  expect(outlineOfRectangle({ from: 350, to: 10, bottom: 0, top: 4 }))
    .toEqual([[350, 0], [370, 0], [370, 4], [350, 4]]);
});
test("a wide rectangle gets a corner at least every 90 degrees", () => {
  const outline = outlineOfRectangle({ from: 0, to: 270, bottom: 0, top: 5 });
  expect(outline).toEqual([[0, 0], [90, 0], [180, 0], [270, 0], [270, 5], [180, 5], [90, 5], [0, 5]]);
});
test.each([
  { from: 190, to: 260, bottom: -6, top: 0 },
  { from: 350, to: 10, bottom: 0, top: 4 },
  { from: 0, to: 270, bottom: 0, top: 5 },
  { from: 300, to: 200, bottom: -2, top: 8 },
  { from: 0, to: 90, bottom: 0, top: 5 },
  { from: 10, to: 190, bottom: 0, top: 5 },
  { from: 0.1, to: 90.3, bottom: -1.5, top: 2.25 },
])("a rectangle comes back from its outline: %o", (rectangle) => {
  expect(rectangleOfOutline(outlineOfRectangle(rectangle))).toEqual(rectangle);
});
test("another outline is not a rectangle", () => {
  expect(rectangleOfOutline([[100, 0], [110, 0], [105, 5]])).toBeNull();
  expect(rectangleOfOutline([[100, 0], [110, 1], [110, 5], [100, 5]])).toBeNull();
});
test("corners more than 180 degrees apart are not a rectangle", () => {
  expect(rectangleOfOutline([[0, 0], [200, 0], [200, 5], [0, 5]])).toBeNull();
});
test("an outline with the top edge first or falling bearings is not recognised", () => {
  expect(rectangleOfOutline([[100, 5], [110, 5], [110, 0], [100, 0]])).toBeNull();
  expect(rectangleOfOutline([[110, 0], [100, 0], [100, 5], [110, 5]])).toBeNull();
});
test("the next name and colour are the first not in use", () => {
  expect(nextRegionName(["Region 1", "Sea"])).toBe("Region 2");
  expect(nextRegionColour([REGION_COLOURS[0]])).toBe(REGION_COLOURS[1]);
  expect(nextRegionColour(REGION_COLOURS)).toBe(REGION_COLOURS[0]);
});
