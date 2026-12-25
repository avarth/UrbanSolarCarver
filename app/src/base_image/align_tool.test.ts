// @vitest-environment node
import { expect, test } from "vitest";
import { alignToolReducer, nextClick, promptOf, resultOf, startTool, type AlignToolEvent, type AlignToolState } from "./align_tool";
import { twoPointMatch, type Alignment } from "./alignment";

const size = { width: 200, height: 100 };
const alignment: Alignment = { centre_x: 1000, centre_y: 2000, metres_per_pixel: 0.5, turn_deg: 30 };

function run(state: AlignToolState, events: AlignToolEvent[]): AlignToolState {
  return events.reduce(alignToolReducer, state);
}

test("match takes image, model, image, model and gives the fitted alignment", () => {
  let state = startTool("match");
  const order = [];
  const events: AlignToolEvent[] = [
    { type: "image_click", pixel: [10, 20] },
    { type: "model_click", point: [1005, 2010] },
    { type: "image_click", pixel: [110, 20] },
    { type: "model_click", point: [1055, 2010] },
  ];
  for (const event of events) {
    order.push(nextClick(state));
    state = alignToolReducer(state, event);
  }
  order.push(nextClick(state));
  expect(order).toEqual(["image", "model", "image", "model", "done"]);
  expect(resultOf(state, alignment, size, 0)).toEqual(twoPointMatch(size, [[10, 20], [110, 20]], [[1005, 2010], [1055, 2010]]));
});

test("resultOf is null while the tool is not done", () => {
  const state = run(startTool("move"), [{ type: "image_click", pixel: [1, 1] }]);
  expect(resultOf(state, alignment, size, 0)).toBeNull();
});

test("a model click while an image click is due is ignored", () => {
  const state = run(startTool("match"), [{ type: "model_click", point: [1, 1] }]);
  expect(state.points).toEqual([]);
  expect(nextClick(state)).toBe("image");
});

test("a second image click on the first point is refused and not kept", () => {
  const state = run(startTool("scale"), [
    { type: "image_click", pixel: [10, 10] },
    { type: "image_click", pixel: [10.5, 10.5] },
  ]);
  expect(state.pixels.length).toBe(1);
  expect(state.refusal).toBe("The two points are too close. Click a point farther away.");
  const next = alignToolReducer(state, { type: "image_click", pixel: [50, 10] });
  expect(next.pixels.length).toBe(2);
  expect(next.refusal).toBeNull();
});

test("a second model click on the first point is refused and not kept", () => {
  const state = run(startTool("turn"), [
    { type: "turn_by", turnBy: "model_line" },
    { type: "image_click", pixel: [10, 10] },
    { type: "image_click", pixel: [50, 10] },
    { type: "model_click", point: [5, 5] },
    { type: "model_click", point: [5.001, 5] },
  ]);
  expect(state.points.length).toBe(1);
  expect(state.refusal).not.toBeNull();
});

test("scale waits for the typed length, and a length of 0 gives a refusal", () => {
  let state = run(startTool("scale"), [{ type: "image_click", pixel: [0, 0] }, { type: "image_click", pixel: [100, 0] }]);
  expect(nextClick(state)).toBe("typed");
  expect(resultOf(state, alignment, size, 0)).toBeNull();
  state = alignToolReducer(state, { type: "typed", value: 50 });
  expect(nextClick(state)).toBe("done");
  const result = resultOf(state, alignment, size, 0) as Alignment;
  expect(result.metres_per_pixel).toBeCloseTo(0.5);
  state = alignToolReducer(state, { type: "typed", value: 0 });
  expect(resultOf(state, alignment, size, 0)).toHaveProperty("refused");
});

test("turn by bearing takes two image clicks and a typed bearing", () => {
  let state = run(startTool("turn"), [{ type: "image_click", pixel: [0, 0] }, { type: "image_click", pixel: [100, 0] }]);
  expect(nextClick(state)).toBe("typed");
  state = alignToolReducer(state, { type: "typed", value: 90 });
  expect(resultOf(state, alignment, size, 0)).toHaveProperty("turn_deg");
});

test("turn by model line takes two model clicks instead of a bearing", () => {
  let state = run(startTool("turn"), [
    { type: "turn_by", turnBy: "model_line" },
    { type: "image_click", pixel: [0, 0] },
    { type: "image_click", pixel: [100, 0] },
  ]);
  expect(nextClick(state)).toBe("model");
  state = run(state, [{ type: "model_click", point: [0, 0] }, { type: "model_click", point: [10, 0] }]);
  expect(nextClick(state)).toBe("done");
  expect(resultOf(state, alignment, size, 0)).toHaveProperty("turn_deg");
});

test("move takes an image click and a model click and puts the pixel on the point", () => {
  const state = run(startTool("move"), [{ type: "image_click", pixel: [100, 50] }, { type: "model_click", point: [1234, 2345] }]);
  expect(nextClick(state)).toBe("done");
  const result = resultOf(state, alignment, size, 0) as Alignment;
  expect(result.centre_x).toBeCloseTo(1234);
  expect(result.centre_y).toBeCloseTo(2345);
});

test("step_back drops the last click, or the typed value first", () => {
  let state = run(startTool("match"), [{ type: "image_click", pixel: [1, 1] }, { type: "model_click", point: [5, 5] }]);
  state = alignToolReducer(state, { type: "step_back" });
  expect(state.points).toEqual([]);
  expect(state.pixels.length).toBe(1);
  expect(nextClick(state)).toBe("model");
  let scale = run(startTool("scale"), [{ type: "image_click", pixel: [0, 0] }, { type: "image_click", pixel: [9, 0] }, { type: "typed", value: 3 }]);
  scale = alignToolReducer(scale, { type: "step_back" });
  expect(scale.typed).toBeNull();
  expect(scale.pixels.length).toBe(2);
  scale = alignToolReducer(scale, { type: "step_back" });
  expect(scale.pixels.length).toBe(1);
  expect(alignToolReducer(startTool("move"), { type: "step_back" })).toEqual(startTool("move"));
});

test("promptOf names the click due, and the refusal after a refused click", () => {
  let state = startTool("match");
  expect(promptOf(state)).toBe("Click a point on the image");
  state = alignToolReducer(state, { type: "image_click", pixel: [1, 1] });
  expect(promptOf(state)).toBe("Click the same point on the model");
  const scale = run(startTool("scale"), [{ type: "image_click", pixel: [0, 0] }, { type: "image_click", pixel: [0, 0] }]);
  expect(promptOf(scale)).toBe("The two points are too close. Click a point farther away.");
});
