// @vitest-environment node
import { expect, test } from "vitest";
import { angleOfRatio, ratioOfAngle } from "./plane_ratio";

test("a ratio gives the angle whose tangent it is, to two decimals", () => {
  expect(angleOfRatio(1)).toBe(45);
  expect(angleOfRatio(1.5)).toBe(56.31);
  expect(angleOfRatio(2)).toBe(63.43);
  expect(angleOfRatio(0)).toBe(0);
});

test("an angle gives its ratio back, and a ratio typed with up to two decimals survives the round trip", () => {
  expect(ratioOfAngle(45)).toBe(1);
  expect(ratioOfAngle(56.31)).toBe(1.5);
  expect(ratioOfAngle(0)).toBe(0);
  for (let hundredths = 0; hundredths <= 400; hundredths += 1) {
    const ratio = hundredths / 100;
    expect(ratioOfAngle(angleOfRatio(ratio))).toBe(ratio);
  }
});

test("a vertical plane has no ratio", () => {
  expect(ratioOfAngle(90)).toBeNull();
});
