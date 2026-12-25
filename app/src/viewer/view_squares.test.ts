// @vitest-environment node
import { expect, test } from "vitest";
import { extentOf, GRID, squareAt, squareRanges, squaresOfRectangle, stillSeenBandOf, withoutSquares, withSquares, type Square } from "./view_squares";

const sorted = (squares: readonly Square[]) => [...squares].sort((a, b) => a[0] - b[0] || a[1] - b[1]);

test("the grid is 180 columns by 38 rows of 2 degrees from -30 degrees", () => {
  expect(GRID).toEqual({ squareDeg: 2, columns: 180, rows: 38, bottomDeg: -30 });
});

test("a direction falls in its square; bearings wrap and altitudes outside the band have none", () => {
  expect(squareAt(0, 0)).toEqual([0, 15]);
  expect(squareAt(359.9, -0.1)).toEqual([179, 14]);
  expect(squareAt(-2, 0)).toEqual([179, 15]);
  expect(squareAt(10, 46)).toBeNull();
  expect(squareAt(10, -30.1)).toBeNull();
  expect(squareAt(10, -30)).toEqual([5, 0]);
  expect(squareAt(10, 45.9)).toEqual([5, 37]);
});

test("a square covers 2 degrees of bearing and of altitude", () => {
  expect(squareRanges([177, 14])).toEqual({ bearing: [354, 356], altitude: [-2, 0] });
});

test("a rectangle is rounded outward to the grid, across north when it ends before it starts", () => {
  const across = squaresOfRectangle(355, 3, -1, 1);
  expect(sorted(across)).toEqual(sorted([177, 178, 179, 0, 1].flatMap((column): Square[] => [[column, 14], [column, 15]])));
  expect(squaresOfRectangle(0, 360, 0, 2)).toHaveLength(180);
  expect(squaresOfRectangle(10, 400, 0, 2)).toHaveLength(180);
  expect(sorted(squaresOfRectangle(4, 8, 0, 2))).toEqual([[2, 15], [3, 15]]);
});

test("a rectangle is held to the altitudes of the grid", () => {
  expect(squaresOfRectangle(0, 2, -90, -40)).toEqual([]);
  expect(sorted(squaresOfRectangle(0, 2, 44, 90))).toEqual([[0, 37]]);
});

test("the extent of squares is the shorter way around, across north too", () => {
  const across = squaresOfRectangle(355, 3, -1, 1);
  expect(extentOf(across)).toEqual({ bearing: [354, 4], altitude: [-2, 2] });
  expect(extentOf([[5, 3]])).toEqual({ bearing: [10, 12], altitude: [-24, -22] });
  expect(extentOf(squaresOfRectangle(0, 360, 0, 2))).toEqual({ bearing: [0, 360], altitude: [0, 2] });
  expect(extentOf([])).toBeNull();
});

test("features do not overlap: giving squares to a feature gives it only the free ones, and another feature's squares stay with it", () => {
  const features = [{ id: 1, name: "Sea", squares: [[0, 0], [1, 0]] as [number, number][] }, { id: 2, name: "Hills", squares: [[5, 5]] as [number, number][] }];
  const given = withSquares(features, 2, [[1, 0], [6, 5], [6, 5]]);
  expect(given.map((feature) => ({ id: feature.id, squares: sorted(feature.squares ?? []) }))).toEqual([
    { id: 1, squares: [[0, 0], [1, 0]] },
    { id: 2, squares: [[5, 5], [6, 5]] },
  ]);
  expect(given[0].name).toBe("Sea");
  expect(features[1].squares).toHaveLength(1);
});

test("clearing squares takes them from the selected feature only", () => {
  const features = [{ id: 1, squares: [[0, 0], [1, 0]] as [number, number][] }, { id: 2, squares: [[9, 9]] as [number, number][] }];
  expect(withoutSquares(features, 2, [[1, 0], [9, 9]])).toEqual([{ id: 1, squares: [[0, 0], [1, 0]] }, { id: 2, squares: [] }]);
  expect(withoutSquares(features, 1, [[1, 0], [9, 9]])).toEqual([{ id: 1, squares: [[0, 0]] }, { id: 2, squares: [[9, 9]] }]);
});

test("a Views run's result becomes the features the band draws under Still seen and the share of each square, keyed column,row", () => {
  const { features, shades } = stillSeenBandOf({ features: [
    { feature_id: 2, name: "Sea", squares: [[100, 13], [101, 13]], still_seen: [0.8, null] },
    { feature_id: null, name: "Region 2", squares: [[5, 20]], still_seen: [0] },
  ] });
  expect(features.map(({ id, name, squares }) => [id, name, squares])).toEqual([[2, "Sea", [[100, 13], [101, 13]]], [-2, "Region 2", [[5, 20]]]]);
  expect([...shades]).toEqual([["100,13", 0.8], ["101,13", null], ["5,20", 0]]);
});
