import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import type { HealthReply, MoveProjectsReply, ProjectsFolderReply } from "../api_client/client";
import { click, renderForTest, type, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import type { ProjectActions } from "./ProjectMenu";
import { exampleTitleOf, newestFirst, StartScreen, type ProjectsFolderChange } from "./StartScreen";

let rendered: RenderedOverlay | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.unstubAllGlobals();
});

const WARMING_UP: HealthReply = { version: "1.4.0", warm_up: { state: "running" } };
const PROJECTS = [
  { name: "Older", created: "2026-10-01T09:00:00", modified: "2026-10-02T09:00:00", mode: "time-based" },
  { name: "Newer", created: "2026-10-01T09:00:00", modified: "2026-10-16T14:05:00", mode: "irradiance" },
];
const EXAMPLES = [{ name: "new_building", title: "New building among neighbors", modes: ["irradiance", "daylight"], needs_weather_file: true, description: "A plot of about 18 by 17 m." }];
const FOLDER: ProjectsFolderReply = { path: "D:\\USC projects", source: "default", can_change: true, folders_not_listed: [] };
const NO_ACTIONS: ProjectActions = {
  openFolder: async () => null, rename: async () => null, delete: async () => null, resetToExample: async () => null,
};

function startScreen(health: HealthReply | null, handlers: Partial<Parameters<typeof StartScreen>[0]> = {}) {
  return (
    <StartScreen accessToken="token" health={health} projects={PROJECTS} examples={EXAMPLES} projectsFolder={FOLDER} activeRunProject={null} projectActions={NO_ACTIONS}
                 onCreateProject={async () => null} onOpenProject={async () => null} onTryExample={async () => null}
                 onChangeProjectsFolder={async () => ({ status: "cancelled" })} onMoveProjects={async () => ({ moved: [], problems: [] })} onShowAbout={() => {}} {...handlers} />
  );
}

const folderLine = () => rendered!.container.querySelector<HTMLElement>(".start-projects-folder")!;
const changeFolderButton = () => [...folderLine().querySelectorAll("button")].find((button) => button.textContent === "Change folder");

async function changeFolderTo(outcome: ProjectsFolderChange) {
  const onChangeProjectsFolder = vi.fn(async () => outcome);
  rendered = renderForTest(startScreen(WARMING_UP, { onChangeProjectsFolder }));
  await act(async () => click(changeFolderButton()!));
  expect(onChangeProjectsFolder).toHaveBeenCalledOnce();
}

test("while the GPU warms up, the device notice has the spinner, Preparing the GPU and the warm-up line", () => {
  rendered = renderForTest(startScreen(WARMING_UP));
  const card = rendered.container.querySelector(".start-device-card")!;
  expect(card.querySelector(".spinner")).not.toBeNull();
  expect(card.textContent).toBe("Preparing the GPU. You can open a project and add files now. The run buttons wait until the GPU is ready.");
  expect(rendered.container.querySelector(".start-footer")!.textContent).toBe("Version 1.4.0About");     // the device line waits for the warm-up
});

test("the page heading is Projects; the version is in the footer, not under the heading", () => {
  rendered = renderForTest(startScreen({ version: "1.4.0", warm_up: { state: "ready", device_name: "NVIDIA RTX 4070" } }));
  expect(rendered.container.querySelector("h1")!.textContent).toBe("Projects");
  expect([...rendered.container.querySelectorAll(".start-section")].some((part) => part.textContent!.includes("Version"))).toBe(false);
  expect(rendered.container.querySelector(".start-footer")!.textContent).toBe("Version 1.4.0AboutNVIDIA RTX 4070");
});

test("About beside the version in the footer asks for the About dialog", () => {
  const onShowAbout = vi.fn();
  rendered = renderForTest(startScreen(WARMING_UP, { onShowAbout }));
  const about = [...rendered.container.querySelectorAll<HTMLButtonElement>(".start-footer button")].find((button) => button.textContent === "About")!;
  click(about);
  expect(onShowAbout).toHaveBeenCalledOnce();
});

test("after the warm-up the footer's device line names the GPU, the CPU, or the engine's reason", () => {
  rendered = renderForTest(startScreen({ version: "1.4.0", warm_up: { state: "ready", device_name: "NVIDIA RTX 4070" } }));
  expect(rendered.container.querySelector(".start-device-line")!.textContent).toBe("NVIDIA RTX 4070");     // the top bar says GPU ready
  rendered.rerender(startScreen({ version: "1.4.0", warm_up: { state: "ready" } }));
  expect(rendered.container.querySelector(".start-device-line")).toBeNull();
  rendered.rerender(startScreen({ version: "1.4.0", warm_up: { state: "cpu", cuda_available: false } }));
  expect(rendered.container.querySelector(".start-device-line")!.textContent).toBe("No CUDA-enabled GPU found. USC runs on the CPU, which is slower.");
  rendered.rerender(startScreen({ version: "1.4.0", warm_up: { state: "cpu", cuda_available: true } }));      // usc ui --device cpu
  expect(rendered.container.querySelector(".start-device-line")!.textContent).toBe("CPU mode, chosen at launch.");
  rendered.rerender(startScreen({ version: "1.4.0", warm_up: { state: "failed", problem: "Warp cannot run. Repair the environment with `python setup_env.py`." } }));
  expect(rendered.container.querySelector(".start-device-line")!.textContent).toContain("setup_env.py");
});

const section = (at: number) => rendered!.container.querySelectorAll<HTMLElement>(".start-section")[at];
const projectNames = () => [...section(0).querySelectorAll(".start-choice-name")].map((name) => name.textContent);
const newProjectButton = () => rendered!.container.querySelector<HTMLButtonElement>(".start-new-project")!;
const dialog = () => rendered!.container.querySelector<HTMLElement>('[role="dialog"]');
const submitDialog = () => act(async () => {
  dialog()!.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
});

test("the projects as tiles, newest first, then the examples with their criteria and what they need; the description is behind the i", () => {
  rendered = renderForTest(startScreen(WARMING_UP));
  expect([...rendered.container.querySelectorAll("h1, h2")].map((heading) => heading.textContent)).toEqual(["Projects", "Examples"]);
  expect(projectNames()).toEqual(["Newer", "Older"]);
  expect(section(0).querySelector(".start-choice-detail")!.textContent).toBe("16 Oct 2026, 14:05");
  expect(section(0).querySelector<HTMLElement>(".start-projects-folder-line")!.title).toBe(FOLDER.path);
  const example = section(1).querySelector(".start-tile")!;
  expect([...example.querySelectorAll(".start-choice-text > span")].map((line) => line.textContent)).toEqual(
    ["New building among neighbors", "Solar energy, Daylight", "Needs an EPW weather file"]);
  expect(example.textContent).not.toContain("A plot of about");
  click(example.querySelector(".setting-info")!);
  expect(example.querySelector('[role="tooltip"]')!.textContent).toBe("A plot of about 18 by 17 m.");
});

test("the five newest projects show first, the newest large; Show all shows the rest and Show fewer hides them again", () => {
  const many = Array.from({ length: 10 }, (_, day) => ({ ...PROJECTS[0], name: `Plot ${day + 1}`, modified: `2026-10-${10 + day}T09:00:00` }));
  rendered = renderForTest(startScreen(WARMING_UP, { projects: many }));
  const showAll = () => rendered!.container.querySelector<HTMLButtonElement>(".start-show-all")!;
  expect(projectNames()).toEqual(["Plot 10", "Plot 9", "Plot 8", "Plot 7", "Plot 6"]);
  expect([0, 1].map((at) => section(at).querySelector(".start-tiles-first-large") !== null)).toEqual([true, false]);
  expect(showAll().textContent).toBe("Show all 10");
  click(showAll());
  expect(projectNames()).toHaveLength(10);
  expect(showAll().textContent).toBe("Show fewer");
  click(showAll());
  expect(projectNames()).toHaveLength(5);
  rendered.rerender(startScreen(WARMING_UP));
  expect(rendered.container.querySelector(".start-show-all")).toBeNull();
});

test("a tile shows the project's own picture, else its example's, else a drawing; each is asked for with the token", async () => {
  const asked: [string, string | null][] = [];
  vi.stubGlobal("fetch", vi.fn(async (address: string, options: { headers: Headers }) => {
    asked.push([address, options.headers.get("X-USC-Token")]);
    return address.includes("broken") ? new Response("", { status: 404 }) : new Response(new Blob(["jpeg"]));
  }));
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => `blob:${asked.length}` }));
  const row = { ...PROJECTS[0] };
  rendered = renderForTest(startScreen(WARMING_UP, {
    projects: [{ ...row, name: "Own", picture: "aa11", example: "new_building" }, { ...row, name: "From example", example: "new_building" },
               { ...row, name: "New" }, { ...row, name: "broken", picture: "bb22" }],
    examples: [{ ...EXAMPLES[0], picture: "cc33" }],
  }));
  await act(async () => { await new Promise((resolve) => { setTimeout(resolve, 0); }); });
  expect(asked.map(([address]) => address).sort()).toEqual(
    ["/api/examples/new_building/picture?v=cc33", "/api/examples/new_building/picture?v=cc33", "/api/projects/Own/picture?v=aa11", "/api/projects/broken/picture?v=bb22"]);
  expect(asked.every(([, token]) => token === "token")).toBe(true);
  expect([...section(0).querySelectorAll(".start-tile")].map((tile) => tile.querySelector("img") !== null)).toEqual([true, true, false, false]);
  expect(section(0).querySelectorAll(".start-tile-picture svg")).toHaveLength(2);
});

test("without projects a line says how to begin, and the examples follow", () => {
  rendered = renderForTest(startScreen(WARMING_UP, { projects: [] }));
  expect(section(0).textContent).toContain("No projects yet. Start a new one, or open an example.");
  expect(section(1).querySelectorAll(".start-tile")).toHaveLength(1);
});

test("New project asks for a name in a window; a refusal is shown under the field, and Cancel gives the focus back", async () => {
  const onCreateProject = vi.fn(async () => "A project named 'Plot 7' already exists.");
  rendered = renderForTest(startScreen(WARMING_UP, { onCreateProject }));
  expect(dialog()).toBeNull();
  click(newProjectButton());
  const field = dialog()!.querySelector("input")!;
  expect(document.activeElement).toBe(field);
  type(field, "Plot/7");
  await submitDialog();
  expect(onCreateProject).not.toHaveBeenCalled();       // a name the service would refuse is not sent
  expect(dialog()!.querySelector('[role="alert"]')!.textContent).toContain("Use up to 64 letters");
  type(field, " Plot 7 ");
  await submitDialog();
  expect(onCreateProject).toHaveBeenCalledWith("Plot 7");
  expect(dialog()!.querySelector('[role="alert"]')!.textContent).toBe("A project named 'Plot 7' already exists.");
  click([...dialog()!.querySelectorAll("button")].find((button) => button.textContent === "Cancel")!);
  expect(dialog()).toBeNull();
  expect(document.activeElement).toBe(newProjectButton());
});

test("choosing an example or a project opens it", async () => {
  const onTryExample = vi.fn(async () => null);
  const onOpenProject = vi.fn(async () => null);
  rendered = renderForTest(startScreen(WARMING_UP, { onTryExample, onOpenProject }));
  await act(async () => click(section(1).querySelector(".start-choice")!));
  expect(onTryExample).toHaveBeenCalledWith(EXAMPLES[0]);
  await act(async () => click(section(0).querySelector(".start-choice")!));
  expect(onOpenProject).toHaveBeenCalledWith("Newer");
  expect(newestFirst(PROJECTS).map((project) => project.name)).toEqual(["Newer", "Older"]);
});

test("the projects folder is shown under the projects, with Change folder", () => {
  rendered = renderForTest(startScreen(WARMING_UP));
  expect(section(0).querySelector(".start-projects-folder")!.textContent).toContain("Projects folder: D:\\USC projects");
  expect(changeFolderButton()).toBeDefined();
});

test("a changed folder or a cancelled picker shows no problem", async () => {
  await changeFolderTo({ status: "changed", path: FOLDER.path });
  expect(folderLine().querySelector('[role="alert"]')).toBeNull();
  rendered!.unmount();
  await changeFolderTo({ status: "cancelled" });
  expect(folderLine().querySelector('[role="alert"]')).toBeNull();
  expect(folderLine().querySelector('[role="status"]')).toBeNull();     // the hint about the picker window is gone too
});

test("a folder picker that cannot open says why and names the way that always works", async () => {
  await changeFolderTo({ status: "unavailable", problem: "There is no display to show the folder picker on." });
  expect(folderLine().querySelector('[role="alert"]')!.textContent)
    .toBe("There is no display to show the folder picker on. To use another folder, start USC with usc ui --projects-folder <folder>.");
  expect(folderLine().querySelector('[role="alert"] code')!.textContent).toBe("usc ui --projects-folder <folder>");
});

test("a refused change shows the service's reason", async () => {
  await changeFolderTo({ status: "refused", reason: "The folder picker is already open on this computer." });
  expect(folderLine().querySelector('[role="alert"]')!.textContent).toBe("The folder picker is already open on this computer.");
});

test("while the picker is open, the button waits and the page says where the picker is", async () => {
  let answer: (outcome: ProjectsFolderChange) => void = () => {};
  rendered = renderForTest(startScreen(WARMING_UP, { onChangeProjectsFolder: () => new Promise((resolve) => { answer = resolve; }) }));
  click(changeFolderButton()!);
  expect(changeFolderButton()!.disabled).toBe(true);
  expect(folderLine().querySelector('[role="status"]')!.textContent).toBe("Choose a folder in the window that opened on this computer. It may be behind the browser.");
  await act(async () => answer({ status: "cancelled" }));
  expect(changeFolderButton()!.disabled).toBe(false);
});

const NEW_FOLDER: ProjectsFolderReply = { path: "E:\\Work", source: "preference", can_change: true, folders_not_listed: [] };
const buttonIn = (part: Element, label: string) => [...part.querySelectorAll("button")].find((button) => button.textContent === label);
const moveDialog = () => rendered!.container.querySelector('[role="dialog"]');

/** The start screen after its two projects stayed behind in D:\USC projects. */
async function changeToNewFolder(onMoveProjects: () => Promise<MoveProjectsReply | string>) {
  const handlers = { onChangeProjectsFolder: async () => ({ status: "changed", path: NEW_FOLDER.path }) as const, onMoveProjects };
  rendered = renderForTest(startScreen(WARMING_UP, handlers));
  await act(async () => click(changeFolderButton()!));
  rendered.rerender(startScreen(WARMING_UP, { ...handlers, projects: [], projectsFolder: NEW_FOLDER }));
}

test("once the folder has changed, a window asks whether the projects move along; leaving them keeps the line that says where they are", async () => {
  const onMoveProjects = vi.fn(async () => ({ moved: [], problems: [] }));
  await changeToNewFolder(onMoveProjects);
  expect(moveDialog()!.textContent).toContain("Your 2 projects are still in the earlier folder.FromD:\\USC projectsToE:\\Work");
  await act(async () => click(buttonIn(moveDialog()!, "Leave them there")!));
  expect(moveDialog()).toBeNull();
  expect(onMoveProjects).not.toHaveBeenCalled();
  expect(folderLine().textContent).toContain("Your 2 projects are still in D:\\USC projects.");
  await act(async () => click(buttonIn(folderLine(), "Move them here")!));
  expect(moveDialog()).not.toBeNull();
});

test("moved projects are counted, and one that stayed is named with the reason and can be tried again", async () => {
  await changeToNewFolder(async () => ({ moved: ["Newer"], problems: [{ name: "Older", reason: "The new folder has a project of this name." }] }));
  await act(async () => click(buttonIn(moveDialog()!, "Move 2 projects")!));
  expect(moveDialog()).toBeNull();
  expect(folderLine().textContent).toContain("1 project moved.");
  expect(folderLine().textContent).toContain("Older: The new folder has a project of this name.");
  expect(buttonIn(folderLine(), "Move it here")).toBeDefined();
});

test("a refused move keeps the window open with the reason; all moved leaves nothing to move", async () => {
  const answers: (MoveProjectsReply | string)[] = ["A run is active.", { moved: ["Newer", "Older"], problems: [] }];
  await changeToNewFolder(async () => answers.shift()!);
  await act(async () => click(buttonIn(moveDialog()!, "Move 2 projects")!));
  expect(moveDialog()!.querySelector('[role="alert"]')!.textContent).toBe("A run is active.");
  await act(async () => click(buttonIn(moveDialog()!, "Move 2 projects")!));
  expect(moveDialog()).toBeNull();
  expect(folderLine().textContent).toContain("2 projects moved.");
  expect(folderLine().textContent).not.toContain("still in");
});

test("nothing is asked when the same folder is chosen again, or when the earlier one had no projects", async () => {
  await changeFolderTo({ status: "changed", path: FOLDER.path });
  expect(moveDialog()).toBeNull();
  rendered!.unmount();
  rendered = renderForTest(startScreen(WARMING_UP, { projects: [], onChangeProjectsFolder: async () => ({ status: "changed", path: NEW_FOLDER.path }) }));
  await act(async () => click(changeFolderButton()!));
  expect(moveDialog()).toBeNull();
  expect(folderLine().textContent).not.toContain("still in");
});

test("a folder given with --projects-folder can be changed too; during a run the button is hidden and the line says why", () => {
  rendered = renderForTest(startScreen(WARMING_UP, { projectsFolder: { path: "D:\\USC projects", source: "command_line", can_change: true, folders_not_listed: [] } }));
  expect(changeFolderButton()).toBeDefined();
  expect(folderLine().textContent).not.toContain("--projects-folder");
  rendered.rerender(startScreen(WARMING_UP, { projectsFolder: { path: "D:\\USC projects", source: "preference", can_change: false, folders_not_listed: [] } }));
  expect(changeFolderButton()).toBeUndefined();
  expect(folderLine().textContent).toContain("The projects folder can be changed once the run has ended.");
});

test("a project folder that is not listed because of its name is named, with the names that are allowed", () => {
  rendered = renderForTest(startScreen(WARMING_UP));
  expect(folderLine().textContent).not.toContain("not shown");
  rendered.rerender(startScreen(WARMING_UP, { projectsFolder: { ...FOLDER, folders_not_listed: ["Plot, version 2.1"] } }));
  expect(folderLine().textContent).toContain("The project folder \"Plot, version 2.1\" is not shown because of its name. Rename the folder to see it here. "
    + "Use up to 64 letters, numbers, spaces, hyphens, underscores or brackets, starting with a letter or number.");
  rendered.rerender(startScreen(WARMING_UP, { projectsFolder: { ...FOLDER, folders_not_listed: ["a.b", "c.d"] } }));
  expect(folderLine().textContent).toContain("These project folders are not shown because of their names: \"a.b\", \"c.d\". Rename them to see them here. ");
});

test("each project has its menu; the run of a project makes its own menu wait, not the others'", () => {
  rendered = renderForTest(startScreen(WARMING_UP, { activeRunProject: "older" }));
  const card = section(0);
  const menuButtons = [...card.querySelectorAll<HTMLButtonElement>(".project-menu-button")];
  expect(menuButtons.map((button) => button.getAttribute("aria-label"))).toEqual(["Actions for Newer", "Actions for Older"]);
  click(menuButtons[1]);
  expect(card.querySelector('[role="menuitem"][aria-disabled="true"]')).not.toBeNull();
  click(menuButtons[1]);
  click(menuButtons[0]);
  expect(card.querySelector('[role="menuitem"][aria-disabled="true"]')).toBeNull();
});

test("while the folder picker is open, every choice of the start screen waits, described by the line about the picker", async () => {
  let answer: (outcome: ProjectsFolderChange) => void = () => {};
  rendered = renderForTest(startScreen(WARMING_UP, { onChangeProjectsFolder: () => new Promise((resolve) => { answer = resolve; }) }));
  click(changeFolderButton()!);
  const pickerLineId = folderLine().querySelector('[role="status"]')!.id;
  const waiting = [
    ...rendered.container.querySelectorAll<HTMLButtonElement>(".start-choice"),
    ...rendered.container.querySelectorAll<HTMLButtonElement>(".project-menu-button"),
    newProjectButton(),
  ];
  expect(waiting).toHaveLength(2 + 1 + 2 + 1);       // two projects, one example, two menus, New project
  for (const button of waiting) {
    expect(button.disabled).toBe(true);
    expect(button.getAttribute("aria-describedby")).toBe(pickerLineId);
  }
  await act(async () => answer({ status: "cancelled" }));
  expect(waiting.every((button) => !button.disabled)).toBe(true);
});

test("after a rename the focus goes to the renamed project's menu once the list shows it", async () => {
  const projectActions: ProjectActions = { ...NO_ACTIONS, rename: vi.fn(async () => null) };
  rendered = renderForTest(startScreen(WARMING_UP, { projectActions }));
  const menuOf = (name: string) => rendered!.container.querySelector<HTMLButtonElement>(`[aria-label="Actions for ${name}"]`);
  click(menuOf("Older")!);
  click([...rendered.container.querySelectorAll('[role="menuitem"]')].find((item) => item.textContent === "Rename")!);
  const dialogField = rendered.container.querySelector<HTMLInputElement>('[role="dialog"] input')!;
  type(dialogField, "Oldest");
  await act(async () => {
    rendered!.container.querySelector('[role="dialog"] form')!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  rendered.rerender(startScreen(WARMING_UP, { projectActions, projects: [PROJECTS[1], { ...PROJECTS[0], name: "Oldest" }] }));
  expect(document.activeElement).toBe(menuOf("Oldest"));
});

test("after a delete the focus goes to the page heading once the project is gone from the list", async () => {
  const projectActions: ProjectActions = { ...NO_ACTIONS, delete: vi.fn(async () => null) };
  rendered = renderForTest(startScreen(WARMING_UP, { projectActions }));
  click(rendered.container.querySelector('[aria-label="Actions for Older"]')!);
  click([...rendered.container.querySelectorAll('[role="menuitem"]')].find((item) => item.textContent === "Delete")!);
  const dialogField = rendered.container.querySelector<HTMLInputElement>('[role="dialog"] input')!;
  type(dialogField, "Older");
  await act(async () => {
    rendered!.container.querySelector('[role="dialog"] form')!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  rendered.rerender(startScreen(WARMING_UP, { projectActions, projects: [PROJECTS[1]] }));
  expect(document.activeElement).toBe(rendered.container.querySelector("h1"));
});

test("Reset to the example is offered only once the examples are read, and names the example by its title", () => {
  const fromExample = [{ ...PROJECTS[1], example: "new_building" }];
  rendered = renderForTest(startScreen(WARMING_UP, { projects: fromExample, examples: null }));
  const menuItems = () => [...rendered!.container.querySelectorAll('[role="menuitem"]')].map((item) => item.textContent);
  click(rendered.container.querySelector(".project-menu-button")!);
  expect(menuItems()).not.toContain("Reset to the example");
  click(rendered.container.querySelector(".project-menu-button")!);
  expect(exampleTitleOf("new_building", null)).toBeNull();
  expect(exampleTitleOf("unknown_example", EXAMPLES)).toBeNull();
  expect(exampleTitleOf("new_building", EXAMPLES)).toBe("New building among neighbors");
  rendered.rerender(startScreen(WARMING_UP, { projects: fromExample }));
  click(rendered.container.querySelector(".project-menu-button")!);
  expect(menuItems()).toContain("Reset to the example");
});

test("a rename the next list does not show gives up on the focus: a later list does not take it from where the user is", async () => {
  const projectActions: ProjectActions = { ...NO_ACTIONS, rename: vi.fn(async () => null) };
  rendered = renderForTest(startScreen(WARMING_UP, { projectActions }));
  const menuOf = (name: string) => rendered!.container.querySelector<HTMLButtonElement>(`[aria-label="Actions for ${name}"]`);
  click(menuOf("Older")!);
  click([...rendered.container.querySelectorAll('[role="menuitem"]')].find((item) => item.textContent === "Rename")!);
  const dialogField = rendered.container.querySelector<HTMLInputElement>('[role="dialog"] input')!;
  type(dialogField, "Oldest");
  await act(async () => {
    rendered!.container.querySelector('[role="dialog"] form')!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  rendered.rerender(startScreen(WARMING_UP, { projectActions, projects: [...PROJECTS] }));
  newProjectButton().focus();
  rendered.rerender(startScreen(WARMING_UP, { projectActions, projects: [PROJECTS[1], { ...PROJECTS[0], name: "Oldest" }] }));
  expect(document.activeElement).toBe(newProjectButton());
});
