// @vitest-environment node
import { expect, test } from "vitest";
import { studyPaletteColour, valuePaletteOf } from "./study_palettes";

/** The lightness of a colour in OKLab, 0 to 1. */
function lightnessOf(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2104542553 * Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) + 0.793617785 * Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    - 0.0040720468 * Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
}

test("values are coloured in magma, and a view study's in the sky palette", () => {
  expect(valuePaletteOf(null)).toBe("magma");
  expect(valuePaletteOf(undefined)).toBe("magma");
  expect(valuePaletteOf("surfaces")).toBe("sky");
  expect(valuePaletteOf("building")).toBe("sky");
});

test("the sky palette gets lighter in even steps from a blocked view to an open one, and stays blue", () => {
  const colours = Array.from({ length: 256 }, (_, index) => studyPaletteColour("sky", (index + 0.5) / 256));
  const lightness = colours.map(lightnessOf);
  const steps = lightness.slice(1).map((each, index) => each - lightness[index]);
  expect(lightness[0]).toBeLessThan(0.25);
  expect(lightness[255]).toBeGreaterThan(0.9);
  expect(Math.min(...steps)).toBeGreaterThan(0);
  expect(Math.max(...steps)).toBeLessThan(0.006);
  for (const colour of colours) expect(parseInt(colour.slice(5, 7), 16)).toBeGreaterThan(parseInt(colour.slice(1, 3), 16));
});
