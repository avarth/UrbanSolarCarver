// @vitest-environment node
import { expect, test } from "vitest";
import { modelViewOf, reportViewWords, sceneViewOf } from "./report_view";

const from = (x: number, y: number, z = 20) => ({ position: [100 + x, 200 + y, z] as [number, number, number], target: [100, 200, 0] as [number, number, number] });

test("a view is named by the side it is seen from, counted from the project's north", () => {
  expect(reportViewWords(from(-50, 50), 0)).toBe("From the north-west");
  expect(reportViewWords(from(0, 50), 0)).toBe("From the north");
  expect(reportViewWords(from(50, 0), 90)).toBe("From the north");           // north turned to +x
  expect(reportViewWords(from(1, 0, 500), 0)).toBe("From above");
  expect(reportViewWords(null, 0)).toBe("From the south-west");               // the app's first view
});

test("a view is stored in the model's coordinates and drawn in the scene's", () => {
  const view = { position: [1, 2, 3] as [number, number, number], target: [0, 0, 1] as [number, number, number] };
  expect(modelViewOf(view, [1000, 2000, 10])).toEqual({ position: [1001, 2002, 13], target: [1000, 2000, 11] });
  expect(sceneViewOf(modelViewOf(view, [1000, 2000, 10]), [1000, 2000, 10])).toEqual(view);
});
