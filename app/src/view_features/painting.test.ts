import { expect, test } from "vitest";
import {
  boxSquares, countedLimitDeg, groundDistanceM, heldByOthers, history, restoreSquares, squaresBetween, squaresChanged, squaresOfFeatures, squareSeenFrom, strokeApplied,
} from "./painting";

const byKey = (squares: readonly (readonly [number, number])[]) => squares.map(([column, row]) => `${column},${row}`).sort();

test("a box takes the rows between its corners and the columns the shorter way around, across north", () => {
  const squares = boxSquares([178, 14], [1, 15]);
  expect(squares).toHaveLength(8);
  expect(byKey(squares)).toEqual(byKey([[178, 14], [179, 14], [0, 14], [1, 14], [178, 15], [179, 15], [0, 15], [1, 15]]));
  expect(byKey(boxSquares([1, 15], [178, 14]))).toEqual(byKey(squares));
  expect(boxSquares([5, 3], [5, 3])).toEqual([[5, 3]]);
  expect(byKey(boxSquares([10, 20], [12, 18]))).toEqual(byKey([[10, 18], [11, 18], [12, 18], [10, 19], [11, 19], [12, 19], [10, 20], [11, 20], [12, 20]]));
});

test("the squares between two squares join them without a gap, also across north", () => {
  expect(squaresBetween([0, 15], [3, 15])).toEqual([[0, 15], [1, 15], [2, 15], [3, 15]]);
  const across = squaresBetween([179, 15], [1, 17]);
  expect(across[0]).toEqual([179, 15]);
  expect(across.at(-1)).toEqual([1, 17]);
  expect(across.map(([column]) => column)).toEqual([179, 0, 1]);
  expect(squaresBetween([4, 4], [4, 4])).toEqual([[4, 4]]);
  expect(squaresBetween([4, 10], [4, 6])).toEqual([[4, 10], [4, 9], [4, 8], [4, 7], [4, 6]]);
});

test("the square in which the eye sees a place", () => {
  expect(squareSeenFrom([0, 0, 10], [0, 100, 10], 0)).toEqual([0, 15]);
  expect(squareSeenFrom([0, 0, 10], [0, 100, 0], 0)).toEqual([0, 12]);
  expect(squareSeenFrom([0, 0, 10], [100, 0, 10], 0)).toEqual([45, 15]);            // east
  expect(squareSeenFrom([0, 0, 10], [100, 0, 10], 90)).toEqual([0, 15]);            // north turned to +X
  expect(squareSeenFrom([0, 0, 10], [0, 1, 100], 0)).toBeNull();                    // above the band
  expect(squareSeenFrom([0, 0, 10], [0, 0, 10], 0)).toBeNull();                     // the eye itself
});

test("where a sight line meets the ground", () => {
  expect(groundDistanceM(20, -3)).toBeCloseTo(381.6, 1);
  expect(groundDistanceM(20, 0)).toBeNull();
  expect(groundDistanceM(20, 4)).toBeNull();
  expect(groundDistanceM(0, -3)).toBeNull();
  expect(groundDistanceM(-5, -3)).toBeNull();
});

test("the steepest altitude the highest test point counts for a feature that begins some way off at some level", () => {
  expect(countedLimitDeg(25, 0.5, 800)).toBeCloseTo(-1.754, 3);
  expect(countedLimitDeg(0, 0.5, 800)).toBeNull();
  expect(countedLimitDeg(0.5, 0.5, 800)).toBeNull();
});

test("history undoes and redoes in order and drops redo after a new push", () => {
  const steps = history<string>();
  expect(steps.canUndo()).toBe(false);
  expect(steps.undo()).toBeNull();
  steps.push("a");
  steps.push("b");
  expect(steps.undo()).toBe("b");
  expect(steps.undo()).toBe("a");
  expect(steps.canUndo()).toBe(false);
  expect(steps.redo()).toBe("a");
  expect(steps.canRedo()).toBe(true);
  steps.push("c");
  expect(steps.canRedo()).toBe(false);
  expect(steps.redo()).toBeNull();
  expect(steps.undo()).toBe("c");
  expect(steps.undo()).toBe("a");
  expect(steps.canUndo()).toBe(false);
});

test("history keeps the last steps up to its limit", () => {
  const steps = history<number>(2);
  [1, 2, 3].forEach((step) => steps.push(step));
  expect(steps.undo()).toBe(3);
  expect(steps.undo()).toBe(2);
  expect(steps.undo()).toBeNull();
});

const sea = { id: 1, name: "Sea", squares: [[0, 15], [1, 15]] as [number, number][] };
const hills = { id: 2, name: "Hills", squares: [[10, 16]] as [number, number][] };

test("a stroke gives the selected feature only the free squares, and takes squares from the selected feature only", () => {
  expect(strokeApplied([sea, hills], 2, { squares: [[1, 15], [2, 15]], clears: false })).toEqual([sea, { ...hills, squares: [[2, 15], [10, 16]] }]);
  expect(strokeApplied([sea, hills], 2, { squares: [[1, 15], [10, 16]], clears: true })).toEqual([sea, { ...hills, squares: [] }]);
});

test("a stroke over only other features' squares changes nothing", () => {
  expect(squaresChanged([sea, hills], strokeApplied([sea, hills], 2, { squares: [[0, 15], [1, 15]], clears: false }))).toBe(false);
  expect(squaresChanged([sea, hills], strokeApplied([sea, hills], 2, { squares: [[0, 15], [1, 15]], clears: true }))).toBe(false);
});

test("the squares a stroke leaves to other features: how many, and the names of those features", () => {
  const lake = { id: 3, name: "Lake", squares: [[20, 10]] as [number, number][] };
  expect(heldByOthers([sea, hills, lake], 2, [[0, 15], [1, 15], [1, 15], [5, 15], [10, 16]])).toEqual({ count: 2, names: ["Sea"] });
  expect(heldByOthers([sea, hills, lake], 2, [[20, 10], [0, 15]])).toEqual({ count: 2, names: ["Sea", "Lake"] });
  expect(heldByOthers([sea, hills, lake], 2, [[5, 15], [10, 16]])).toEqual({ count: 0, names: [] });
});

test("the squares of every feature are restored as they were, names kept and deleted features left out", () => {
  const before = squaresOfFeatures([sea, hills]);
  const later = [{ ...sea, name: "Ocean", squares: [] }, { id: 3, name: "Lake", squares: [[0, 15]] as [number, number][] }];
  expect(restoreSquares(later, before)).toEqual([{ ...sea, name: "Ocean" }, { id: 3, name: "Lake", squares: [] }]);
  expect(squaresChanged([sea, hills], [sea, hills])).toBe(false);
  expect(squaresChanged([sea, hills], [{ ...sea, squares: [[1, 15], [0, 15]] }, hills])).toBe(false);
  expect(squaresChanged([sea, hills], [{ ...sea, squares: [[0, 15]] }, hills])).toBe(true);
});
