import { readFileSync } from "node:fs";
import { afterEach, expect, test, vi } from "vitest";
import { messages } from "../messages";
import { surfaceSetDrawingOf } from "../steps/surface_set_drawing";
import { pretendTheBrowserHasNoWebGl } from "../viewer/fake_scene_for_test";
import { AxisGizmo } from "./AxisGizmo";
import { Compass } from "./Compass";
import { LayersMenu } from "./LayersMenu";
import { Legend } from "./Legend";
import { ScaleBar } from "./ScaleBar";
import { ViewerPane, type ViewerPaneProps } from "./ViewerPane";
import { AppThemeProvider } from "../theme/app_theme";
import { ViewToolbar, rememberedGroundAid } from "./ViewToolbar";
import { addStyleSheetForTest, click, movePointer, renderForTest, type, type RenderedOverlay } from "./render_for_test";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  window.localStorage.clear();
  vi.restoreAllMocks();
});

test("the legend shows the kept voxel range, its note and the thinning", () => {
  rendered = renderForTest(<Legend theme="light" content={{ keptVoxels: { title: messages.scoreOfModeWithUnit("time-based", "m²·h"), cutoff: 1.5, unit: "m²·h", thinningStep: 3 } }} />);
  const text = rendered.container.textContent;
  expect(text).toContain("Shade each voxel casts, m²·h");
  expect(text).toContain("Kept voxels. Carved voxels score above 1.5\u00a0m²·h.");
  expect(text).toContain("Showing 1 of every 3 voxels");
});

test("a kept range of a single value reads 'All kept voxels' with the unit and draws no colour ramp", () => {
  const title = messages.scoreOfModeWithUnit("time-based", "m²·h");
  rendered = renderForTest(<Legend theme="light" content={{ keptVoxels: { title, cutoff: 0, unit: "m²·h", thinningStep: 1 } }} />);
  const text = rendered.container.textContent;
  expect(text).toContain("All kept voxels: 0\u00a0m²·h");
  expect(text).not.toContain("0 to 0");
  expect(rendered.container.querySelector(".viewer-legend-ramp")).toBeNull();
  expect(text).toContain("Kept voxels. Carved voxels score above 0\u00a0m²·h.");
});

test("the kept voxels of a weighted mode are named by what they block, in the unit of the scores", () => {
  rendered = renderForTest(<Legend theme="light" content={{ keptVoxels: { title: messages.scoreOfModeWithUnit("irradiance", "kWh"), cutoff: 0, unit: "kWh", thinningStep: 1 } }} />);
  expect(rendered.container.querySelector(".viewer-legend h3")!.textContent).toBe("Solar energy each voxel blocks, kWh");
  expect(rendered.container.querySelector(".viewer-legend-single-value")!.textContent).toBe("All kept voxels: 0\u00a0kWh");
  expect(messages.scoreOfModeWithUnit("daylight", "m²")).toBe("Overcast sky each voxel hides, m²");
  expect(messages.scoreOfModeWithUnit("radiative_cooling", "m²")).toBe("Night sky cooling each voxel hides, m²");
  expect(messages.scoreOfModeWithUnit("benefit", "kWh")).toBe("Useful solar heat each voxel blocks, kWh");
  expect(messages.scoreOfModeWithUnit(null, "")).toBe("Score of a voxel");
});

test("a kept range from 0 to a positive cutoff keeps the colour ramp", () => {
  rendered = renderForTest(<Legend theme="light" content={{ keptVoxels: { title: "Shading caused, m²·h", cutoff: 1.5, unit: "m²·h", thinningStep: 1 } }} />);
  expect(rendered.container.querySelector(".viewer-legend-ramp")).not.toBeNull();
  expect(rendered.container.textContent).not.toContain("All kept voxels");
});

test("the sun path swatch; the building massing has no legend", () => {
  rendered = renderForTest(<Legend theme="dark" content={{ sunPath: "Sun path, 21 Dec; sun at 10, 12 and 14\u00a0h" }} />);
  const text = rendered.container.textContent;
  expect(text).toContain("Sun path, 21 Dec; sun at 10, 12 and 14\u00a0h");
  expect(rendered.container.querySelector(".viewer-storey-swatch")).toBeNull();
  expect(rendered.container.querySelector("[data-viewport-theme='dark']")).not.toBeNull();
});

test("the legend of the carved-by-criterion layer says when the voxels drawn are thinned, and only then", () => {
  const criteria = [{ name: "Winter sun on facades", colour: "#4477aa" }];
  rendered = renderForTest(<Legend content={{ carvedByCriterion: { criteria, thinningStep: 3 } }} theme="light" />);
  expect(rendered.container.querySelector(".viewer-legend")!.textContent).toContain("Showing 1 of every 3 voxels");
  rendered.rerender(<Legend content={{ carvedByCriterion: { criteria, thinningStep: 1 } }} theme="light" />);
  expect(rendered.container.querySelector(".viewer-legend")!.textContent).not.toContain("Showing 1 of every");
});

test("the scale bar reads 0 to its length", () => {
  rendered = renderForTest(<ScaleBar theme="light" metresPerPixel={0.13} />);
  expect(rendered.container.textContent).toBe("0 to 20\u00a0m");
});

test("the compass shows the top view when clicked", () => {
  const onViewTop = vi.fn();
  rendered = renderForTest(<Compass theme="light" yawDegrees={30} northDegrees={20} onViewTop={onViewTop} />);
  click(rendered.container.querySelector("button")!);
  expect(onViewTop).toHaveBeenCalledOnce();
  expect(rendered.container.querySelector("button")!.getAttribute("aria-label")).toBe("Compass. Show the top view with north up");
});

test("the compass drawing fills the inside of its round border, so the ring and the needle sit on the button's centre", () => {
  const removeStyles = addStyleSheetForTest("src/viewer_overlays/overlays.css");
  try {
    rendered = renderForTest(<Compass theme="light" yawDegrees={0} northDegrees={0} onViewTop={() => {}} />);
    const button = rendered.container.querySelector<HTMLElement>(".viewer-compass")!;
    const drawing = getComputedStyle(button.querySelector("svg")!);
    expect(getComputedStyle(button).boxSizing).toBe("border-box");        // 100% is the inside of the 1 px border
    expect(drawing.width).toBe("100%");
    expect(drawing.height).toBe("100%");
  } finally {
    removeStyles();
  }
});

test("the compass needle has two halves of the same length about the centre: north solid, south light", () => {
  rendered = renderForTest(<Compass theme="light" yawDegrees={0} northDegrees={0} onViewTop={() => {}} />);
  const [north, south] = Array.from(rendered.container.querySelectorAll<SVGPathElement>(".viewer-compass-needle path"));
  const ends = (path: SVGPathElement) => (path.getAttribute("d")!.match(/-?\d+(\.\d+)?/g) ?? []).map(Number).filter((_, index) => index % 2 === 1);
  expect(Math.min(...ends(north)) + Math.max(...ends(south))).toBe(0);    // the north tip as far up as the south tip is down
  expect(Math.max(...ends(north)) + Math.min(...ends(south))).toBe(0);    // and the two halves meet at the centre
  expect(north.getAttribute("fill-opacity") ?? "1").toBe("1");
  expect(Number(south.getAttribute("fill-opacity"))).toBeLessThan(1);
});

test("the axis gizmo letters its axes in the ink of the overlay, not in the axis colours", () => {
  rendered = renderForTest(<AxisGizmo theme="light" yawDegrees={0} elevationDegrees={60} />);
  const letters = Array.from(rendered.container.querySelectorAll("text"));
  expect(letters.map((letter) => letter.textContent)).toEqual(["X", "Y", "Z"]);
  for (const letter of letters) expect(letter.getAttribute("fill")).toBe("currentColor");
});

test("the axis gizmo is drawn straight on the viewport, without a background, a border or a shadow, its letters outlined in the viewport colour", () => {
  const removeStyles = addStyleSheetForTest("src/viewer_overlays/overlays.css");
  try {
    for (const theme of ["light", "dark"] as const) {
      rendered = renderForTest(<AxisGizmo theme={theme} yawDegrees={0} elevationDegrees={60} />);
      const style = getComputedStyle(rendered.container.querySelector(".viewer-axis-gizmo")!);
      expect(style.backgroundColor).toMatch(/^(transparent|rgba\(0, 0, 0, 0\))$/);
      expect(style.backgroundImage).toMatch(/^(none|)$/);
      expect(style.borderTopStyle).toMatch(/^(none|)$/);
      expect(style.boxShadow).toBe("none");
      for (const letter of rendered.container.querySelectorAll("text")) {
        const letterStyle = getComputedStyle(letter);
        expect(letterStyle.getPropertyValue("stroke")).toBe(`var(--colour-viewport-${theme})`);
        expect(letterStyle.getPropertyValue("paint-order")).toBe("stroke");
      }
      rendered.unmount();
      rendered = null;
    }
  } finally {
    removeStyles();
  }
});

const TOOLBAR_CALLBACKS = { onFrameAll: () => {}, onTopView: () => {}, onGroundAidChange: () => {} };

test("the toolbar has three named buttons; the light or dark viewport is the app's theme, not a button here", () => {
  rendered = renderForTest(<ViewToolbar {...TOOLBAR_CALLBACKS} theme="dark" groundAid="grid" />);
  const names = Array.from(rendered.container.querySelectorAll("button")).map((button) => button.getAttribute("aria-label"));
  expect(names).toEqual(["Frame all", "Top view with north up", "Show the compass ring"]);
  expect(rendered.container.querySelector(".viewer-toolbar")!.getAttribute("data-viewport-theme")).toBe("dark");
});

test("the ground aid button names the aid it switches to, and the choice is remembered on this computer", () => {
  const onGroundAidChange = vi.fn();
  expect(rememberedGroundAid()).toBe("grid");          // nothing chosen yet: the ground grid
  const groundAidButton = () => rendered!.container.querySelector<HTMLButtonElement>(".viewer-ground-aid-button")!;
  const expected = [["off", "Show the ground grid", "grid"], ["grid", "Show the compass ring", "compass_ring"],
                    ["compass_ring", "Hide the compass ring", "off"]] as const;
  for (const [current, name, next] of expected) {
    rendered?.unmount();
    rendered = renderForTest(<ViewToolbar {...TOOLBAR_CALLBACKS} theme="light" groundAid={current} onGroundAidChange={onGroundAidChange} />);
    expect(groundAidButton().getAttribute("aria-label")).toBe(name);
    expect(groundAidButton().getAttribute("title")).toBe(name);
    click(groundAidButton());
    expect(onGroundAidChange).toHaveBeenLastCalledWith(next);
    expect(window.localStorage.getItem("usc.groundAid")).toBe(next);
    expect(rememberedGroundAid()).toBe(next);
  }
  window.localStorage.setItem("usc.groundAid", "something else");
  expect(rememberedGroundAid()).toBe("grid");
});

test("the remembered ground aid is the ground grid when this browser blocks its storage", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("storage is blocked"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("storage is blocked"); });
  try {
    expect(rememberedGroundAid()).toBe("grid");
    const onGroundAidChange = vi.fn();
    rendered = renderForTest(<ViewToolbar {...TOOLBAR_CALLBACKS} theme="light" groundAid="grid" onGroundAidChange={onGroundAidChange} />);
    click(rendered.container.querySelector(".viewer-ground-aid-button")!);
    expect(onGroundAidChange).toHaveBeenCalledWith("compass_ring");     // the choice lasts for this page
  } finally {
    vi.restoreAllMocks();
  }
});

test("the layers menu lists the layers that exist, with the missing-result note and the sky dome slider", () => {
  const onVisibleChange = vi.fn();
  rendered = renderForTest(
    <LayersMenu theme="light" skyDomeOpacity={0.6} baseImageOpacity={0.8} onBaseImageOpacityChange={() => {}} onVisibleChange={onVisibleChange} onSkyDomeOpacityChange={() => {}}
                entries={[{ name: "kept_voxels", available: true, visible: true }, { name: "sky_dome", available: true, visible: true },
                          { name: "envelope", available: false, visible: false }]} />);
  click(rendered.container.querySelector("button")!);
  const text = rendered.container.textContent;
  expect(text).toContain("Kept voxels");
  expect(text).toContain("No result for this stage: the last run stopped before it");
  expect(text).not.toContain("Massing");
  expect(rendered.container.querySelector("input[type='range']")).not.toBeNull();
  click(rendered.container.querySelector("input[type='checkbox']")!);
  expect(onVisibleChange).toHaveBeenCalledWith("kept_voxels", false);
});

test("a locked row shows its state, cannot be changed, says why and offers no Still seen switch or slider", () => {
  const onVisibleChange = vi.fn();
  rendered = renderForTest(
    <LayersMenu theme="light" skyDomeOpacity={0.6} baseImageOpacity={0.8} onBaseImageOpacityChange={() => {}} onVisibleChange={onVisibleChange} onSkyDomeOpacityChange={() => {}}
                entries={[{ name: "sky_dome", available: true, visible: false, locked: "Hidden while painting distant features" },
                          { name: "view_features", available: true, visible: true, stillSeen: false, note: "Features are directions", locked: "Drawn while painting" }]} />);
  click(rendered.container.querySelector("button")!);
  const [skyDome, band] = [...rendered.container.querySelectorAll<HTMLInputElement>("input[type='checkbox']")];
  expect(skyDome.checked).toBe(false);
  expect(skyDome.disabled).toBe(true);
  expect(band.checked).toBe(true);
  expect(band.disabled).toBe(true);
  const text = rendered.container.textContent;
  expect(text).toContain("Hidden while painting distant features");
  expect(text).toContain("Drawn while painting");
  expect(text).not.toContain("Features are directions");
  expect(rendered.container.querySelector("input[type='range']")).toBeNull();
  expect(rendered.container.querySelector(".viewer-band-shading")).toBeNull();
});

test("the base image row has an opacity slider from 0 to 100 that reports a fraction", () => {
  const onBaseImageOpacityChange = vi.fn();
  rendered = renderForTest(
    <LayersMenu theme="light" skyDomeOpacity={0.6} baseImageOpacity={0.8} onBaseImageOpacityChange={onBaseImageOpacityChange}
                onVisibleChange={() => {}} onSkyDomeOpacityChange={() => {}}
                entries={[{ name: "base_image", available: true, visible: true }]} />);
  click(rendered.container.querySelector("button")!);
  expect(rendered.container.textContent).toContain("Base image");
  const slider = rendered.container.querySelector<HTMLInputElement>("input[type='range']")!;
  expect([slider.min, slider.max, slider.step, slider.value]).toEqual(["0", "100", "5", "80"]);
  type(slider, "45");
  expect(onBaseImageOpacityChange).toHaveBeenCalledWith(0.45);
});

test("a layers menu entry with parts lists a check box for each, and reports a part's change with its id", () => {
  const onVisibleChange = vi.fn(), onPartVisibleChange = vi.fn();
  rendered = renderForTest(
    <LayersMenu theme="light" skyDomeOpacity={0.6} baseImageOpacity={0.8} onBaseImageOpacityChange={() => {}} onVisibleChange={onVisibleChange} onPartVisibleChange={onPartVisibleChange} onSkyDomeOpacityChange={() => {}}
                entries={[{ name: "test_surfaces", available: true, visible: true,
                            parts: [{ id: "a", label: "daylight", mark: null, title: "daylight", visible: true }, { id: "b", label: "pv", mark: null, title: "pv", visible: false }] }]} />);
  click(rendered.container.querySelector("button")!);
  const [parent, first, second] = [...rendered.container.querySelectorAll<HTMLLIElement>(".viewer-layers-panel li")];
  expect([first, second].map((item) => item.querySelector("label")!.textContent)).toEqual(["daylight", "pv"]);
  expect([first, second].map((item) => item.querySelector("input")!.checked)).toEqual([true, false]);
  expect(parent.contains(first)).toBe(true);          // the parts are a list inside the entry
  click(second.querySelector("input")!);
  expect(onPartVisibleChange).toHaveBeenCalledWith("test_surfaces", "b", true);
  click(parent.querySelector("input")!);
  expect(onVisibleChange).toHaveBeenCalledWith("test_surfaces", false);
});

test("a set's row shows its mark by kind and colour, and its use on hover", () => {
  const parts = [
    { id: "daylight.obj", label: "daylight", mark: { kind: "filled" as const, colour: "#4477aa" }, title: "daylight: test surface of Views", visible: true },
    { id: "church.obj", label: "church", mark: { kind: "hatched" as const, colour: "#4477aa" }, title: "church: view target of Views", visible: true },
    { id: "pv.obj", label: "pv", mark: { kind: "faint" as const, colour: "#56606a" }, title: "pv: not used by Views", visible: true },
    { id: "roofs.obj", label: "roofs", mark: null, title: "roofs", visible: true },
  ];
  rendered = renderForTest(menuWith([{ name: "test_surfaces", available: true, visible: true, parts }]));
  click(rendered.container.querySelector("button")!);
  const rows = [...rendered.container.querySelectorAll<HTMLLIElement>(".viewer-layer-parts li")];
  const marks = rows.map((row) => row.querySelector<HTMLElement>(".viewer-set-mark"));
  expect(marks.map((mark) => mark?.className ?? null)).toEqual(["viewer-set-mark viewer-set-mark-filled", "viewer-set-mark viewer-set-mark-hatched",
                                                                "viewer-set-mark viewer-set-mark-faint", null]);
  expect([marks[0]!.style.backgroundColor, marks[1]!.style.borderColor, marks[1]!.style.backgroundColor, marks[2]!.style.backgroundColor])
    .toEqual(["rgb(68, 119, 170)", "rgb(68, 119, 170)", "", "rgb(86, 96, 106)"]);
  expect(marks[1]!.style.backgroundImage).toContain("repeating-linear-gradient(135deg");     // a view target's mark is hatched, as the view draws it
  expect(marks[0]!.getAttribute("aria-hidden")).toBe("true");
  expect(rows.map((row) => row.querySelector("label")!.title)).toEqual(["daylight: test surface of Views", "church: view target of Views", "pv: not used by Views", "roofs"]);
  expect(rows.map((row) => row.querySelector("label")!.textContent)).toEqual(["daylight", "church", "pv", "roofs"]);
  // The use is also the check box's accessible description, as the mark is hidden from a screen reader
  const described = (row: Element) => document.getElementById(row.querySelector("input")!.getAttribute("aria-describedby")!)?.textContent;
  expect(rows.map(described)).toEqual(["daylight: test surface of Views", "church: view target of Views", "pv: not used by Views", "roofs"]);
});

const NO_CHANGE = () => {};
const menuWith = (entries: Parameters<typeof LayersMenu>[0]["entries"], changes: Partial<Parameters<typeof LayersMenu>[0]> = {}) =>
  <LayersMenu theme="light" skyDomeOpacity={0.6} baseImageOpacity={0.8} onBaseImageOpacityChange={NO_CHANGE} onVisibleChange={NO_CHANGE}
              onSkyDomeOpacityChange={NO_CHANGE} entries={entries} {...changes} />;
const TWO_SETS = [{ id: "a", label: "alatini_testSrfs_daylight", mark: { kind: "filled" as const, colour: "#4477aa" }, title: "alatini_testSrfs_daylight: test surface of Views", visible: true },
                  { id: "b", label: "alatini_testSrfs_pv", mark: null, title: "alatini_testSrfs_pv", visible: false }];

test("every name in the layers menu keeps to one line, the whole name on hover", () => {
  rendered = renderForTest(menuWith([{ name: "test_surfaces", available: true, visible: true, parts: TWO_SETS }, { name: "context", available: true, visible: true }]));
  click(rendered.container.querySelector("button")!);
  const names = [...rendered.container.querySelectorAll<HTMLElement>(".viewer-layer-name")];
  // A set's row shows its whole name in its tooltip, with its use
  const hoverText = (name: HTMLElement) => name.title || name.closest("label")!.title;
  expect(names.map((name) => [name.textContent, hoverText(name)])).toEqual([
    ["Surface sets", "Surface sets"], ["alatini_testSrfs_daylight", "alatini_testSrfs_daylight: test surface of Views"],
    ["alatini_testSrfs_pv", "alatini_testSrfs_pv"], ["Context", "Context"]]);
  const css = readFileSync("src/viewer_overlays/overlays.css", "utf8");
  expect(css).toMatch(/\.viewer-layer-name {[^}]*white-space: nowrap[^}]*text-overflow: ellipsis/);
});

test("the sets under Surface sets fold under a button beside the row, open at first", () => {
  rendered = renderForTest(menuWith([{ name: "test_surfaces", available: true, visible: true, parts: TWO_SETS }]));
  click(rendered.container.querySelector("button")!);
  const fold = rendered.container.querySelector<HTMLButtonElement>(".viewer-layer-fold")!;
  expect(fold.getAttribute("aria-label")).toBe("Surface sets, one by one");
  expect(fold.getAttribute("aria-expanded")).toBe("true");
  expect(rendered.container.querySelectorAll(".viewer-layer-parts li")).toHaveLength(2);
  click(fold);
  expect(fold.getAttribute("aria-expanded")).toBe("false");
  expect(rendered.container.querySelector(".viewer-layer-parts")).toBeNull();
  click(fold);
  expect(rendered.container.querySelectorAll(".viewer-layer-parts li")).toHaveLength(2);
});

test("a layer's note sits behind an (i) beside its name: in its title on hover, under the row while pressed", () => {
  rendered = renderForTest(menuWith([{ name: "view_features", available: true, visible: true, stillSeen: false, note: "Features are directions" }]));
  click(rendered.container.querySelector("button")!);
  const info = rendered.container.querySelector<HTMLButtonElement>(".viewer-layer-info")!;
  expect(info.getAttribute("aria-label")).toBe("About Distant features");
  expect(info.title).toBe("Features are directions");
  expect(info.getAttribute("aria-expanded")).toBe("false");
  expect(rendered.container.querySelector(".viewer-layer-note")).toBeNull();
  click(info);
  expect(info.getAttribute("aria-expanded")).toBe("true");
  expect(rendered.container.querySelector(".viewer-layer-note")!.textContent).toBe("Features are directions");
  expect(rendered.container.querySelector(".viewer-band-shading")).not.toBeNull();     // the switch stays on show
});

test("the (i) keeps its ring and the muted colour over the overlay's plain button style", () => {
  const removeStyles = addStyleSheetForTest("src/viewer_overlays/overlays.css");
  try {
    rendered = renderForTest(menuWith([{ name: "view_features", available: true, visible: true, note: "Features are directions" }]));
    click(rendered.container.querySelector("button")!);
    const style = getComputedStyle(rendered.container.querySelector(".viewer-layer-info")!);
    expect([style.borderTopStyle, style.borderTopWidth, style.color]).toEqual(["solid", "1px", "var(--colour-muted)"]);
  } finally {
    removeStyles();
  }
});

test("the sky dome and base image sliders sit on their row, named by their label", () => {
  rendered = renderForTest(menuWith([{ name: "sky_dome", available: true, visible: true }, { name: "base_image", available: true, visible: true }]));
  click(rendered.container.querySelector("button")!);
  const sliders = [...rendered.container.querySelectorAll<HTMLInputElement>("input[type='range']")];
  expect(sliders.map((slider) => [slider.getAttribute("aria-label"), slider.title])).toEqual([["Opacity", "Opacity"], ["Transparency", "Transparency"]]);   // in the layers' order
  for (const slider of sliders) expect(slider.closest(".viewer-layer-row")!.querySelector("input[type='checkbox']")).not.toBeNull();
});

test("the layers panel scrolls inside the room the column of the view leaves it", () => {
  const css = readFileSync("src/viewer_overlays/overlays.css", "utf8");
  expect(css).toMatch(/\.viewer-right-column {[^}]*display: flex[^}]*pointer-events: none/);
  expect(css).toMatch(/\.viewer-right-column > \* {[^}]*pointer-events: auto/);
  expect(css).toMatch(/\.viewer-layers-menu {[^}]*min-height: 0/);
  expect(css).toMatch(/\.viewer-layers-panel {[^}]*overflow-y: auto/);
});

test("the overlay styles take every colour from the tokens and keep the toolbar focus outline visible", () => {
  const overlaysCss = readFileSync("src/viewer_overlays/overlays.css", "utf8");
  expect(overlaysCss).not.toMatch(/#[0-9a-f]{3,6}\b|rgb\(/i);
  expect(overlaysCss).toMatch(/\.viewer-toolbar button {[^}]*outline-offset: -2px/);
});

const EMPTY_VIEW: ViewerPaneProps = {
  maxVolume: null, surfaceSets: surfaceSetDrawingOf([], null, new Set(), {}), sunPath: null, hemisphere: null, maxVolumeAppearance: "solid", shownByDefault: [], northDegrees: 0,
  framingRequest: 0, centreContent: null,
};

test("without WebGL (jsdom has none, like a remote desktop) the view says so, and the run progress and the run report still show", () => {
  pretendTheBrowserHasNoWebGl();
  rendered = renderForTest(<ViewerPane {...EMPTY_VIEW} runProgress={0.5} overlayContent={<div className="run-report-panel">Run report</div>} />);
  const unavailable = rendered.container.querySelector(".viewer-unavailable")!;
  expect(unavailable.textContent).toBe(messages.viewerNeedsWebGl);
  expect(unavailable.getAttribute("role")).toBe("status");
  expect(rendered.container.querySelector("canvas")).toBeNull();
  expect(rendered.container.querySelector("[role='progressbar']")!.getAttribute("aria-valuenow")).toBe("50");
  expect(rendered.container.querySelector(".run-report-panel")!.textContent).toBe("Run report");
  expect(rendered.container.querySelector(".viewer-toolbar")).toBeNull();      // no controls for a view that is not there
  expect(unavailable.textContent).toContain("for example over a remote desktop, or when the graphics card is blocked");
});

test("without WebGL the left pane (Distant features) still shows, beside the message", () => {
  pretendTheBrowserHasNoWebGl();
  rendered = renderForTest(<ViewerPane {...EMPTY_VIEW} leftPane={<aside className="test-left-pane">pane</aside>} />);
  expect(rendered.container.querySelector(".viewer-unavailable")).not.toBeNull();
  expect(rendered.container.querySelector(".viewer-pane .test-left-pane")).not.toBeNull();
});

test("the view is light or dark with the app's theme: the overlay content (Simulate's legend) is given the theme", () => {
  pretendTheBrowserHasNoWebGl();
  const overlayContent = (theme: string) => <div className="run-report-panel">{theme}</div>;
  rendered = renderForTest(<AppThemeProvider value="dark"><ViewerPane {...EMPTY_VIEW} overlayContent={overlayContent} /></AppThemeProvider>);
  expect(rendered.container.querySelector(".run-report-panel")!.textContent).toBe("dark");
  rendered.rerender(<AppThemeProvider value="light"><ViewerPane {...EMPTY_VIEW} overlayContent={overlayContent} /></AppThemeProvider>);
  expect(rendered.container.querySelector(".run-report-panel")!.textContent).toBe("light");
});

test("without WebGL the empty project's way to start (the hint, Add files, the examples) stays under the message", () => {
  pretendTheBrowserHasNoWebGl();
  const emptyState = <div className="viewer-empty-state"><p>{messages.noInputsYet}</p><button type="button">{messages.addFiles}</button></div>;
  rendered = renderForTest(<ViewerPane {...EMPTY_VIEW} centreContent={emptyState} />);
  const texts = [...rendered.container.querySelectorAll(".viewer-pane p, .viewer-pane button")].map((element) => element.textContent);
  expect(texts).toEqual([messages.viewerNeedsWebGl, messages.noInputsYet, messages.addFiles]);
});

test("pointing at a set's row in the Layers menu reports the part, and leaving it reports none", () => {
  const onPartPointed = vi.fn();
  rendered = renderForTest(menuWith([{ name: "test_surfaces", available: true, visible: true, parts: TWO_SETS }], { onPartPointed }));
  click(rendered.container.querySelector("button")!);
  const second = rendered.container.querySelectorAll(".viewer-layer-parts li")[1];
  movePointer(null, second);
  movePointer(second, null);
  expect(onPartPointed.mock.calls).toEqual([["test_surfaces", "b"], ["test_surfaces", null]]);
});
