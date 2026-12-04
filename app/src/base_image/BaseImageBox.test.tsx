// The Base image panel: the file, its size, the numbers (Rotate shown against north, Width beside Scale), the
// refusals of numbers that cannot place the image, and the removal's Undo. The state is a fake BaseImageState built here.
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { click, press, renderForTest, settle, type, typeAndLeave, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { BaseImageInfo } from "../api_client/client";
import type { BaseImageState } from "../workspace/use_base_image";
import { withShownTurn, withWidthMetres, type Alignment, type ImageSize } from "./alignment";
import { BaseImageBox } from "./BaseImageBox";

const SIZE: ImageSize = { width: 1201, height: 833 };
const ALIGNMENT: Alignment = { centre_x: 12.5, centre_y: -4, metres_per_pixel: 0.05, turn_deg: 30 };
const INFO: BaseImageInfo = { file_name: "plan.png", width_px: 1201, height_px: 833, alignment: ALIGNMENT, opacity: 0.7, version: "1" };
const NORTH = 10;

function fakeState(changes: Partial<BaseImageState> = {}): BaseImageState {
  return {
    info: INFO, size: SIZE, decodeProblem: null, alignment: ALIGNMENT, preview: null, showPreview: vi.fn(), layer: null, bitmap: null, opacity: 0.7,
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

function show(state: BaseImageState, onUseImageNorth: () => void = () => {}, northDeg = NORTH, onClose: () => void = () => {}) {
  const element = <BaseImageBox state={state} northDeg={northDeg} disabledReason={null} onStartTool={() => {}} onUseImageNorth={onUseImageNorth} onClose={onClose} />;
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

test("shows file name, size and the numbers, the rotation against north", () => {
  const box = show(fakeState());
  expect(box.textContent).toContain("plan.png");
  expect(box.textContent).toContain("1 201 × 833 px");
  expect(button(box, "Replace")).not.toBeNull();
  expect(button(box, "Remove")).not.toBeNull();
  expect(field(box, "Centre X")!.value).toBe("12.50");
  expect(field(box, "Centre Y")!.value).toBe("-4.00");
  expect(field(box, "Scale")!.value).toBe("0.05");
  expect(field(box, "Width")!.value).toBe("60.05");
  expect(field(box, "Rotate")!.value).toBe("20");
  for (const tool of ["Match two points", "Scale", "Rotate", "Move", "Reset", "Undo", "Redo"]) expect(button(box, tool)).not.toBeNull();
});

test("the header names the panel and its close button closes it", () => {
  const onClose = vi.fn();
  const box = show(fakeState(), () => {}, NORTH, onClose);
  expect(box.querySelector("h2")!.textContent).toBe("Base image");
  click(box.querySelector("button[aria-label='Close the base image panel']")!);
  expect(onClose).toHaveBeenCalledTimes(1);
});

test("a value shown with grouped digits can be edited and committed", async () => {
  const state = fakeState();
  const box = show(state);
  const centre = field(box, "Centre X")!;
  type(centre, "1 200");                 // as other programs and the pasted text group a number
  press(centre, "Enter");
  await settle();
  expect(state.apply).toHaveBeenLastCalledWith({ ...ALIGNMENT, centre_x: 1200 });
  type(centre, "1 300,5");
  press(centre, "Enter");
  await settle();
  expect(state.apply).toHaveBeenLastCalledWith({ ...ALIGNMENT, centre_x: 1300.5 });
  expect(box.querySelector("[role='alert']")).toBeNull();
});

test("coordinates of a projected system show to the centimetre without digit groups", () => {
  const box = show(fakeState({ alignment: { ...ALIGNMENT, centre_x: 412345.6, centre_y: 4198765.432 } }));
  expect(field(box, "Centre X")!.value).toBe("412345.60");
  expect(field(box, "Centre Y")!.value).toBe("4198765.43");
});

test("the size shown is the decoded one, and the stored one before it is known", () => {
  expect(show(fakeState({ size: { width: 833, height: 1201 } })).textContent).toContain("833 × 1 201 px");
  expect(show(fakeState({ size: null, alignment: null })).textContent).toContain("1 201 × 833 px");
});

test("an image the browser cannot decode says so", () => {
  const box = show(fakeState({ size: null, alignment: null, decodeProblem: "The browser could not read this image. Save it again as PNG or JPEG and replace it." }));
  expect(box.querySelector("[role='alert']")!.textContent).toBe("The browser could not read this image. Save it again as PNG or JPEG and replace it.");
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
  type(field(box, "Rotate")!, "540");
  press(field(box, "Rotate")!, "Enter");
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
