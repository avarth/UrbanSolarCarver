// The Base image box of the Site step: the file, its size, the four numbers (Turn shown against north, Width beside Scale), the
// refusals of numbers that cannot place the image, and the removal's Undo. The state is a fake BaseImageState built here.
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { click, press, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { formattedNumber } from "../format_numbers";
import type { BaseImageInfo } from "../api_client/client";
import type { BaseImageState } from "../workspace/use_base_image";
import { widthMetres, withShownTurn, withWidthMetres, type Alignment, type ImageSize } from "./alignment";
import { BaseImageBox } from "./BaseImageBox";

const SIZE: ImageSize = { width: 1201, height: 833 };
const ALIGNMENT: Alignment = { centre_x: 12.5, centre_y: -4, metres_per_pixel: 0.05, turn_deg: 30 };
const INFO: BaseImageInfo = { file_name: "plan.png", width_px: 1201, height_px: 833, alignment: ALIGNMENT, opacity: 0.7, version: "1" };
const NORTH = 10;

function fakeState(changes: Partial<BaseImageState> = {}): BaseImageState {
  return {
    info: INFO, size: SIZE, alignment: ALIGNMENT, preview: null, showPreview: vi.fn(), layer: null, opacity: 0.7,
    add: vi.fn(async () => null), remove: vi.fn(async () => null), removal: null,
    apply: vi.fn(async () => null), reset: vi.fn(async () => null), setOpacity: vi.fn(),
    undo: vi.fn(), redo: vi.fn(), canUndo: false, canRedo: false,
    ...changes,
  };
}

let rendered: RenderedOverlay | null = null;
afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function show(state: BaseImageState, onUseImageNorth: () => void = () => {}, northDeg = NORTH) {
  const element = <BaseImageBox state={state} northDeg={northDeg} disabledReason={null} onStartTool={() => {}} onUseImageNorth={onUseImageNorth} />;
  if (rendered === null) rendered = renderForTest(element);
  else rendered.rerender(element);
  return rendered.container;
}

const field = (root: Element, label: string) => root.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
const button = (root: Element, text: string) => [...root.querySelectorAll("button")].find((candidate) => candidate.textContent === text) ?? null;

test("without an image only Add is offered", () => {
  const box = show(fakeState({ info: null, size: null, alignment: null }));
  expect(button(box, "Add")).not.toBeNull();
  expect(box.querySelectorAll("input[type='text']")).toHaveLength(0);
  expect(button(box, "Remove")).toBeNull();
  expect(box.querySelector<HTMLInputElement>("input[type='file']")!.accept).toBe("image/png,image/jpeg");
});

test("shows file name, size and the four numbers, the turn against north", () => {
  const box = show(fakeState());
  expect(box.textContent).toContain("plan.png");
  expect(box.textContent).toContain("1 201 × 833 px");
  expect(button(box, "Replace")).not.toBeNull();
  expect(button(box, "Remove")).not.toBeNull();
  expect(field(box, "Centre X")!.value).toBe("12.5");
  expect(field(box, "Centre Y")!.value).toBe("-4");
  expect(field(box, "Scale")!.value).toBe("0.05");
  expect(field(box, "Width")!.value).toBe(formattedNumber(widthMetres(ALIGNMENT, SIZE)));
  expect(field(box, "Turn")!.value).toBe("20");
  for (const tool of ["Match two points", "Scale", "Turn", "Move", "Reset", "Undo", "Redo"]) expect(button(box, tool)).not.toBeNull();
});

test("typing a width keeps the centre and turn and calls apply", async () => {
  const state = fakeState();
  const box = show(state);
  typeAndLeave(field(box, "Width")!, "120");
  await settle();
  expect(state.apply).toHaveBeenCalledWith(withWidthMetres(ALIGNMENT, SIZE, 120));
});

test("BaseImageBox refuses a zero scale", async () => {
  const state = fakeState();
  const box = show(state);
  typeAndLeave(field(box, "Scale")!, "0");
  await settle();
  expect(box.querySelector("[role='alert']")!.textContent).toBe("The scale must be a number above zero.");
  type(field(box, "Scale")!, "-1");
  press(field(box, "Scale")!, "Enter");
  await settle();
  expect(box.querySelector("[role='alert']")!.textContent).toBe("The scale must be a number above zero.");
  expect(state.apply).not.toHaveBeenCalled();
});

test("BaseImageBox refuses a zero width", async () => {
  const state = fakeState();
  const box = show(state);
  typeAndLeave(field(box, "Width")!, "0");
  await settle();
  expect(box.querySelector("[role='alert']")!.textContent).toBe("The width must be a number above zero.");
  typeAndLeave(field(box, "Width")!, "wide");
  await settle();
  expect(box.querySelector("[role='alert']")!.textContent).toBe("The width must be a number above zero.");
  expect(state.apply).not.toHaveBeenCalled();
});

test("a typed turn of 540 applies 180 shown", async () => {
  const state = fakeState();
  const box = show(state);
  type(field(box, "Turn")!, "540");
  press(field(box, "Turn")!, "Enter");
  await settle();
  expect(state.apply).toHaveBeenCalledWith(withShownTurn(ALIGNMENT, 180, NORTH));
});

test("Enter then leaving the field before the reply applies once", async () => {
  const state = fakeState({ apply: vi.fn(() => new Promise<string | null>(() => {})) });     // the service has not answered
  const box = show(state);
  type(field(box, "Centre X")!, "20");
  press(field(box, "Centre X")!, "Enter");
  act(() => field(box, "Centre X")!.dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  expect(state.apply).toHaveBeenCalledOnce();
  expect(state.apply).toHaveBeenCalledWith({ ...ALIGNMENT, centre_x: 20 });
});

test("Remove then Undo calls removal.undo", async () => {
  const state = fakeState();
  let box = show(state);
  click(button(box, "Remove")!);
  await settle();
  expect(state.remove).toHaveBeenCalledOnce();
  const undo = vi.fn(async () => null);
  box = show(fakeState({ info: null, size: null, alignment: null, removal: { name: "plan.png", undo } }));
  expect(box.textContent).toContain("Removed plan.png.");
  click(button(box, "Undo")!);
  await settle();
  expect(undo).toHaveBeenCalledOnce();
});

const northButton = (root: Element) => button(root, "Use the image's north");

test("the north line shows only for an aligned image whose turn is not 0", () => {
  expect(northButton(show(fakeState()))).not.toBeNull();                                  // turn 30 against north 10: shown 20
  expect(northButton(show(fakeState(), () => {}, 30))).toBeNull();                        // shown turn 0
  expect(northButton(show(fakeState(), () => {}, 30.04))).toBeNull();                     // under 0.05 degrees
  expect(northButton(show(fakeState(), () => {}, 29.9))).not.toBeNull();                  // shown 0.1
  expect(northButton(show(fakeState({ alignment: null })))).toBeNull();
  expect(northButton(show(fakeState({ info: null, size: null, alignment: null })))).toBeNull();
});

test("Use the image's north asks first and Change north calls onUseImageNorth", () => {
  const onUseImageNorth = vi.fn();
  const box = show(fakeState(), onUseImageNorth);
  click(northButton(box)!);
  expect(box.textContent).toContain("North becomes 30° (now 10°). Results that use north go out of date.");
  expect(onUseImageNorth).not.toHaveBeenCalled();
  click(button(box, "Cancel")!);
  expect(box.textContent).not.toContain("North becomes");
  expect(onUseImageNorth).not.toHaveBeenCalled();
  click(northButton(box)!);
  click(button(box, "Change north")!);
  expect(onUseImageNorth).toHaveBeenCalledTimes(1);
  expect(box.textContent).not.toContain("North becomes");
});

test("the question names north from the image rounded to 2 decimals, and 0 where rounding reaches 360", () => {
  const near360: Alignment = { ...ALIGNMENT, turn_deg: -0.001 };
  const box = show(fakeState({ alignment: near360 }), () => {}, 5);
  click(northButton(box)!);
  expect(box.textContent).toContain("North becomes 0° (now 5°).");
});
