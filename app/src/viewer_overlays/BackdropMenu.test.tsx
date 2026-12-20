// The Backdrop button of the view's toolbar and its panel (design/backdrop-menu.md).
import { afterEach, expect, test, vi } from "vitest";
import { BackdropMenu, type BackdropRow } from "./BackdropMenu";
import { byRole, click, press, renderForTest, type, type RenderedOverlay } from "./render_for_test";

let rendered: RenderedOverlay | null = null;
afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

const ROWS: BackdropRow[] = [
  { name: "base_image", visible: true, unavailable: null, opacity: 0.8 },
  { name: "sky_dome", visible: false, unavailable: null, opacity: 0.6 },
  { name: "view_features", visible: true, unavailable: null, note: "Features are directions." },
];

function open(rows: BackdropRow[] = ROWS, handlers: Partial<Parameters<typeof BackdropMenu>[0]> = {}) {
  rendered = renderForTest(<BackdropMenu theme="light" rows={rows} onVisibleChange={() => {}} onOpacityChange={() => {}} {...handlers} />);
  const button = byRole<HTMLButtonElement>(rendered.container, "button", "Backdrop");
  click(button);
  return { container: rendered.container, button };
}
/** The check box of the row named *label*. */
const checkbox = (root: Element, label: string) => [...root.querySelectorAll("label")]
  .find((element) => element.querySelector(".viewer-layer-name")?.textContent === label)!.querySelector<HTMLInputElement>("input[type='checkbox']")!;
/** The slider whose accessible name is *label*. */
const slider = (root: Element, label: string) => root.querySelector<HTMLInputElement>(`input[type='range'][aria-label='${label}']`)!;
const panel = () => rendered!.container.querySelector<HTMLElement>(".viewer-backdrop-panel");

test("Backdrop opens a panel with the base image, the sky dome and the distant features, each shown or hidden by its check box", () => {
  const onVisibleChange = vi.fn();
  const { button } = open(ROWS, { onVisibleChange });
  expect(button.getAttribute("aria-expanded")).toBe("true");
  expect([...panel()!.querySelectorAll(".viewer-layer-name")].map((name) => name.textContent)).toEqual(["Base image", "Sky dome", "Distant features"]);
  expect([checkbox(panel()!, "Base image").checked, checkbox(panel()!, "Sky dome").checked, checkbox(panel()!, "Distant features").checked])
    .toEqual([true, false, true]);
  click(checkbox(panel()!, "Sky dome"));
  expect(onVisibleChange).toHaveBeenCalledWith("sky_dome", true);
});

test("the base image and the sky dome have a transparency slider, 0 to 100, that reports the opacity; the distant features have none", () => {
  const onOpacityChange = vi.fn();
  open(ROWS, { onOpacityChange });
  const base = slider(panel()!, "Base image transparency");
  const sky = slider(panel()!, "Sky dome transparency");
  expect([base.min, base.max, base.step, base.value]).toEqual(["0", "100", "5", "20"]);
  expect(sky.value).toBe("40");
  type(base, "35");
  expect(onOpacityChange).toHaveBeenCalledWith("base_image", 0.65);
  expect(panel()!.querySelectorAll("input[type='range']")).toHaveLength(2);
});

test("a row with nothing to show is greyed with its reason: no check box to change, no slider", () => {
  open([{ name: "base_image", visible: false, unavailable: "Add a base image in Inputs, under Base image.", opacity: 1 },
        { name: "sky_dome", visible: false, unavailable: "No sky dome in this view.", opacity: 0.6 },
        { name: "view_features", visible: false, unavailable: "No distant features yet." }]);
  expect(checkbox(panel()!, "Base image").disabled).toBe(true);
  expect(panel()!.querySelectorAll("input[type='range']")).toHaveLength(0);
  expect(panel()!.textContent).toContain("Add a base image in Inputs, under Base image.");
  expect(panel()!.textContent).toContain("No sky dome in this view.");
  expect(panel()!.textContent).toContain("No distant features yet.");
});

test("a locked row shows whether it is drawn, cannot be changed, and says why", () => {
  open([{ name: "view_features", visible: true, unavailable: null, locked: "Drawn while painting.", stillSeen: false }]);
  const box = checkbox(panel()!, "Distant features");
  expect([box.checked, box.disabled]).toEqual([true, true]);
  expect(panel()!.textContent).toContain("Drawn while painting.");
  expect(panel()!.querySelector(".viewer-band-shading")).toBeNull();
});

test("the distant features row has the Features | Still seen switch when a run offers it, and its note behind an i", () => {
  const onStillSeenChange = vi.fn();
  open([{ name: "view_features", visible: true, unavailable: null, note: "Features are directions.", stillSeen: false }], { onStillSeenChange });
  click(byRole(panel()!, "button", "View remaining"));
  expect(onStillSeenChange).toHaveBeenCalledWith(true);
  expect(panel()!.textContent).not.toContain("Features are directions.");
  click(byRole(panel()!, "button", "About Distant features"));
  expect(panel()!.textContent).toContain("Features are directions.");
});

test("the panel closes with Esc, which gives the focus back to the button, with a click outside it, and with the button", () => {
  const { button, container } = open();
  press(checkbox(panel()!, "Base image"), "Escape");
  expect(panel()).toBeNull();
  expect(document.activeElement).toBe(button);
  click(button);
  expect(panel()).not.toBeNull();
  click(checkbox(panel()!, "Base image"));
  expect(panel()).not.toBeNull();                 // a click inside keeps it open
  click(document.body);
  expect(panel()).toBeNull();
  click(button);
  click(button);
  expect(panel()).toBeNull();
  expect(container.querySelector("button")!.getAttribute("aria-expanded")).toBe("false");
});
