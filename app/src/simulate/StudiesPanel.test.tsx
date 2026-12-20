import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { StudyWithState } from "../api_client/client";
import { addStyleSheetForTest, click, renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { StudiesPanel, type StudiesPanelProps } from "./StudiesPanel";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
});

function study(id: string, name: string, files: string[], state: StudyWithState["state"], reason: string | null = null,
               settings: Record<string, unknown> = {}): StudyWithState {
  return { entry: { id, name, named_by_user: false, colour: "#336699", metric: "sun_hours", settings, target: null, test_surface_files: files },
           state, reason, geometries: [] };
}

const STUDIES = [
  study("1", "Sun hours, 21 Dec", ["On facades", "windows.obj"], "current"),
  study("2", "Sky view factor", ["roofs.obj"], "not_run"),
  study("3", "Solar energy, 21 Jun", ["On facades"], "out_of_date"),
  study("4", "Overcast sky component", [], "refused", "Add study surfaces"),
];

function panelProps(overrides: Partial<StudiesPanelProps> = {}): StudiesPanelProps {
  return {
    studies: STUDIES, selectedId: "1", criteria: [], metrics: [], fileNames: { "On facades": "facades", "windows.obj": "windows" }, runDisabledReason: null, editDisabledReason: null, popoverStudyId: null,
    onSelect: () => {}, onToggleSettings: () => {}, onAdd: async () => null, onRun: () => {}, shownOnView: true, onShownOnViewChange: () => {}, ...overrides,
  };
}

const container = () => rendered!.container;
const rows = () => [...container().querySelectorAll<HTMLElement>(".study-row")];
const toggle = () => container().querySelector<HTMLButtonElement>(".studies-panel-toggle")!;
const button = (text: string) => [...container().querySelectorAll<HTMLButtonElement>("button")].find((found) => found.textContent === text);

test("a study's whole name shows on up to two lines, and on hover, not cut on one line", () => {
  const removeStyles = addStyleSheetForTest("src/simulate/simulate.css");
  try {
    rendered = renderForTest(<StudiesPanel {...panelProps()} />);
    const names = rows().map((row) => row.querySelector<HTMLElement>(".study-row-name")!);
    expect(names.map((name) => name.title)).toEqual(["Sun hours, 21 Dec", "Sky view factor", "Solar energy, 21 Jun", "Overcast sky component"]);
    const style = getComputedStyle(names[0]);
    expect(style.getPropertyValue("-webkit-line-clamp")).toBe("2");
    expect(style.whiteSpace).not.toBe("nowrap");
  } finally {
    removeStyles();
  }
});

test("a study row shows its files, Not run yet, Out of date or the reason it cannot run", () => {
  const onSelect = vi.fn();
  rendered = renderForTest(<StudiesPanel {...panelProps({ onSelect })} />);
  expect(rows().map((row) => row.querySelector(".study-row-name")!.textContent))
    .toEqual(["Sun hours, 21 Dec", "Sky view factor", "Solar energy, 21 Jun", "Overcast sky component"]);
  expect(rows().map((row) => row.querySelector(".study-row-line")!.textContent))
    .toEqual(["On facades and windows", "Not run yet", "Out of date", "Add study surfaces"]);
  expect(rows().map((row) => (row.querySelector<HTMLElement>(".study-row-swatch")!.style.background))).toEqual(Array(4).fill("rgb(51, 102, 153)"));
  expect(rows().map((row) => row.getAttribute("aria-current"))).toEqual(["true", null, null, null]);
  click(rows()[1].querySelector(".study-row-select")!);
  expect(onSelect).toHaveBeenCalledExactlyOnceWith("2");
});

test("the line of a current study names the surfaces it is of: its files by their shown names, the project's surfaces, then its geometry", () => {
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [
    study("1", "Sun hours, 21 Dec", ["On facades"], "current", null, { surfaces_from: ["context", "ground"] }),
    study("2", "Sky view factor", [], "current", null, { surfaces_from: ["terrain"] }),
    study("3", "Solar energy", [], "current", null, { geometry: "massing", sample_geometry: true, surfaces_from: ["context"] }),
    study("4", "Cooling sky", ["roofs.obj"], "current", null, { geometry: "none", sample_geometry: true }),
  ] })} />);
  expect(rows().map((row) => row.querySelector(".study-row-line")!.textContent))
    .toEqual(["On facades, the context and the ground", "On the terrain", "On the context and the massing", "On roofs.obj"]);
});

test("each row's settings button opens its popover, and says whether it is open", () => {
  const onToggleSettings = vi.fn();
  rendered = renderForTest(<StudiesPanel {...panelProps({ onToggleSettings, popoverStudyId: "2", popover: <div id="the-popover" /> })} />);
  const settingsButtons = rows().map((row) => row.querySelector<HTMLButtonElement>(".study-row-settings")!);
  expect(settingsButtons.map((button) => button.getAttribute("aria-label"))).toEqual([
    "Sun hours, 21 Dec settings", "Sky view factor settings", "Solar energy, 21 Jun settings", "Overcast sky component settings",
  ]);
  expect(settingsButtons.map((button) => button.getAttribute("aria-expanded"))).toEqual(["false", "true", "false", "false"]);
  expect(container().querySelector("#the-popover")).not.toBeNull();
  click(settingsButtons[0]);
  expect(onToggleSettings).toHaveBeenCalledExactlyOnceWith("1");
});

test("the panel collapses to an icon and opens again", () => {
  rendered = renderForTest(<StudiesPanel {...panelProps({ popoverStudyId: "1", popover: <div id="the-popover" /> })} />);
  expect(toggle().getAttribute("aria-expanded")).toBe("true");
  expect(toggle().getAttribute("aria-label")).toBe("Studies");
  expect(document.getElementById(toggle().getAttribute("aria-controls")!)).not.toBeNull();
  click(toggle());
  expect(toggle().getAttribute("aria-expanded")).toBe("false");
  expect(toggle().hasAttribute("aria-controls")).toBe(false);
  expect(rows()).toEqual([]);
  expect(container().querySelector("#the-popover")).toBeNull();
  expect(container().textContent).not.toContain("Add study");
  click(toggle());
  expect(toggle().getAttribute("aria-expanded")).toBe("true");
  expect(rows()).toHaveLength(4);
});

test("Run waits with its reason; Add study and the studies wait while a run of the project goes on", () => {
  rendered = renderForTest(<StudiesPanel {...panelProps({ runDisabledReason: "A carving run is in progress", editDisabledReason: "A carving run is in progress" })} />);
  const run = button("Run all (2)")!;
  expect(run.disabled).toBe(true);
  expect(button("Run selected")).toBeUndefined();
  expect(document.getElementById(run.getAttribute("aria-describedby")!)!.textContent).toBe("A carving run is in progress");
  const add = [...container().querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "Add study")!;
  expect(add.disabled).toBe(true);
});

test("Run all says how many studies it runs; Run selected runs the selected one alone when more than one needs a run", () => {
  const onRun = vi.fn();
  rendered = renderForTest(<StudiesPanel {...panelProps({ selectedId: "3", onRun })} />);
  click(button("Run all (2)")!);                         // the study not run yet and the one out of date
  expect(onRun).toHaveBeenLastCalledWith();
  click(button("Run selected")!);
  expect(onRun).toHaveBeenLastCalledWith("3");
  expect(onRun).toHaveBeenCalledTimes(2);
});

test("Run selected is not offered for a selected study that is up to date or cannot run, nor when Run all would run the same one", () => {
  rendered = renderForTest(<StudiesPanel {...panelProps({ selectedId: "1" })} />);
  expect(button("Run all (2)")).toBeDefined();
  expect(button("Run selected")).toBeUndefined();
  rendered.unmount();
  rendered = renderForTest(<StudiesPanel {...panelProps({ selectedId: "4" })} />);
  expect(button("Run selected")).toBeUndefined();
  rendered.unmount();
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: STUDIES.slice(0, 2), selectedId: "2" })} />);
  expect(button("Run all (1)")!.disabled).toBe(false);
  expect(button("Run selected")).toBeUndefined();
});

test("with one study the button reads Run; with nothing to run it waits and says why", () => {
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [STUDIES[1]], selectedId: "2" })} />);
  expect(button("Run")!.disabled).toBe(false);
  rendered.unmount();
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [STUDIES[0]] })} />);
  expect(button("Run")!.disabled).toBe(true);
  expect(document.getElementById(button("Run")!.getAttribute("aria-describedby")!)!.textContent).toBe("The study is up to date");
  rendered.unmount();
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [STUDIES[0], { ...STUDIES[0], entry: { ...STUDIES[0].entry, id: "9" } }] })} />);
  expect(document.getElementById(button("Run all")!.getAttribute("aria-describedby")!)!.textContent).toBe("Every study is up to date");
  rendered.unmount();
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [STUDIES[0], STUDIES[3]] })} />);
  expect(document.getElementById(button("Run all")!.getAttribute("aria-describedby")!)!.textContent).toBe("Nothing to run. 1 study cannot run yet. See the reason under its name.");
});

test("an Add study the service refuses says why", async () => {
  const onAdd = vi.fn(async () => "There is no criterion '9'.");
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [], criteria: [], metrics: [
    { group: "sky", name: "sky_view", label: "Sky view factor", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: {} },
  ], onAdd })} />);
  const add = [...container().querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "Add study")!;
  click(add);
  await act(async () => container().querySelector<HTMLButtonElement>('[role="menuitem"][aria-label="Sky"]')!.click());
  expect(onAdd).toHaveBeenCalledExactlyOnceWith({ metric: "sky_view" });
  expect(container().querySelector('[role="alert"]')!.textContent).toBe("There is no criterion '9'.");
});

test("each entry of the views asks for its kind of view study", async () => {
  const onAdd = vi.fn(async () => null);
  rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [], onAdd })} />);
  for (const [label, from] of [["From test surfaces", "surfaces"], ["From the new building", "building"]]) {
    click(button("Add study")!);
    click(container().querySelector<HTMLButtonElement>('[role="menuitem"][aria-label="Views"]')!);
    await act(async () => container().querySelector<HTMLButtonElement>(`[role="menuitem"][aria-label="${label}"]`)!.click());
    expect(onAdd).toHaveBeenLastCalledWith({ view_from: from });
  }
});

test("a refused study's reason wraps in its row and is the row line's title, so its last words are read; other lines stay on one line", () => {
  const reason = "The test surfaces are too far from the maximum volume to sample the sky. A spacing of 2 m or more fits.";
  const removeStyles = addStyleSheetForTest("src/simulate/simulate.css");
  try {
    rendered = renderForTest(<StudiesPanel {...panelProps({ studies: [study("1", "Sky view factor", [], "refused", reason), study("2", "Sun hours, 21 Dec", ["On facades"], "current")] })} />);
    const [refused, current] = [...container().querySelectorAll<HTMLElement>(".study-row-line")];
    expect(refused.textContent).toBe(reason);
    expect(refused.title).toBe(reason);
    expect(getComputedStyle(refused).whiteSpace).toBe("normal");
    expect(getComputedStyle(current).whiteSpace).toBe("nowrap");
    expect(current.title).toBe("On facades");
  } finally {
    removeStyles();
  }
});
