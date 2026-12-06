import { expect, test } from "vitest";
import type { Square } from "../viewer/view_squares";
import { obstacleNote } from "./obstacle_note";

const rows = (...list: number[]): Square[] => list.map((row, column) => [column, row]);

test("no squares gives no note", () => {
  expect(obstacleNote([])).toBeNull();
});

test("squares in rows 0 to 14 only lie below the horizon", () => {
  expect(obstacleNote(rows(0, 7, 14))).toBe("Below the horizon, so it blocks nothing.");
});

test("a highest square in row 15 tops out at 2 degrees, row 17 at 6 degrees", () => {
  expect(obstacleNote(rows(3, 15))).toBe("Only 2° high, so it blocks little sun.");
  expect(obstacleNote(rows(17, 2))).toBe("Only 6° high, so it blocks little sun.");
});

test("a highest square in row 18 or above gives no note", () => {
  expect(obstacleNote(rows(18))).toBeNull();
  expect(obstacleNote(rows(15, 40))).toBeNull();
});
