import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act } from "react";
import { click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { FloatingWindow } from "./FloatingWindow";

let rendered: RenderedOverlay | null = null;
const KEY = "usc.test.floatingWindow";
beforeEach(() => {
  window.localStorage.clear();
  Object.defineProperty(window, "innerWidth", { value: 1200, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: 800, configurable: true });
});
afterEach(() => { rendered?.unmount(); rendered = null; window.localStorage.clear(); });

function mount(onClose: () => void = () => {}) {
  rendered = renderForTest(<FloatingWindow title="Features" onClose={onClose} storageKey={KEY} initial={{ width: 600, height: 400 }}><p>Inside</p></FloatingWindow>);
  return rendered.container;
}
const windowOf = (container: HTMLElement) => container.querySelector<HTMLElement>(".floating-window")!;
const placeOf = (element: HTMLElement) => ({ left: parseFloat(element.style.left), top: parseFloat(element.style.top), width: parseFloat(element.style.width), height: parseFloat(element.style.height) });

function pointer(target: EventTarget, type: string, x: number, y: number) {
  act(() => { target.dispatchEvent(new MouseEvent(type, { clientX: x, clientY: y, bubbles: true, cancelable: true, button: 0 })); });
}
function dragFrom(target: Element, from: [number, number], to: [number, number]) {
  pointer(target, "pointerdown", ...from);
  pointer(window, "pointermove", ...to);
  pointer(window, "pointerup", ...to);
}

test("it is a dialog that is not modal and holds what it is given", () => {
  const container = mount();
  const dialog = container.querySelector("[role=dialog]")!;
  expect(dialog.hasAttribute("aria-modal")).toBe(false);
  expect(dialog.getAttribute("aria-labelledby")).toBe(container.querySelector("h2")!.id);
  expect(container.textContent).toContain("Inside");
  expect(placeOf(windowOf(container))).toMatchObject({ width: 600, height: 400 });
});

test("dragging the title bar moves it, and it cannot leave the browser window", () => {
  const container = mount();
  const before = placeOf(windowOf(container));
  const bar = container.querySelector(".floating-window-title-bar")!;
  dragFrom(bar, [500, 80], [440, 130]);
  expect(placeOf(windowOf(container))).toMatchObject({ left: before.left - 60, top: before.top + 50 });
  dragFrom(bar, [440, 130], [-5000, 5000]);
  expect(placeOf(windowOf(container))).toMatchObject({ left: 0, top: 800 - 400 });
  dragFrom(bar, [0, 0], [9000, -9000]);
  expect(placeOf(windowOf(container))).toMatchObject({ left: 1200 - 600, top: 0 });
});

test("the lower right corner resizes it, within the browser window and above a smallest size", () => {
  const container = mount();
  const before = placeOf(windowOf(container));
  const corner = container.querySelector(".floating-window-resize")!;
  dragFrom(corner, [700, 500], [720, 540]);
  expect(placeOf(windowOf(container))).toMatchObject({ width: 620, height: 440, left: before.left, top: before.top });
  dragFrom(corner, [700, 500], [9000, 9000]);
  expect(placeOf(windowOf(container))).toMatchObject({ width: 1200 - before.left, height: 800 - before.top });
  dragFrom(corner, [700, 500], [-9000, -9000]);
  expect(placeOf(windowOf(container))).toMatchObject({ width: 360, height: 240 });
});

test("Escape leaves it open and the close button closes it", () => {
  const onClose = vi.fn();
  const container = mount(onClose);
  act(() => { container.querySelector("p")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(onClose).not.toHaveBeenCalled();
  click(container.querySelector<HTMLButtonElement>("button[aria-label=Close]")!);
  expect(onClose).toHaveBeenCalledTimes(1);
});

test("the place and size are kept in the browser and used the next time", () => {
  let container = mount();
  dragFrom(container.querySelector(".floating-window-title-bar")!, [500, 80], [300, 180]);
  const moved = placeOf(windowOf(container));
  rendered!.unmount();
  container = mount();
  expect(placeOf(windowOf(container))).toEqual(moved);
});

test("a stored place the browser window no longer holds is pulled back in, and blocked storage is not a problem", () => {
  window.localStorage.setItem(KEY, JSON.stringify({ x: 5000, y: 5000, width: 600, height: 400 }));
  expect(placeOf(windowOf(mount()))).toMatchObject({ left: 600, top: 400 });
  rendered!.unmount();
  const blocked = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
  const setBlocked = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
  const container = mount();
  dragFrom(container.querySelector(".floating-window-title-bar")!, [500, 80], [400, 80]);
  expect(placeOf(windowOf(container)).width).toBe(600);
  blocked.mockRestore();
  setBlocked.mockRestore();
});
