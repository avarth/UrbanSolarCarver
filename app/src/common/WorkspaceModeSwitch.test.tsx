import { expect, test } from "vitest";
import { renderForTest } from "../viewer_overlays/render_for_test";
import { WorkspaceModeSwitch } from "./WorkspaceModeSwitch";

test("the workspaces read Inputs, Envelope, Develop, Simulate, Outputs, the one in use pressed", () => {
  const rendered = renderForTest(<WorkspaceModeSwitch mode="develop" onChange={() => {}} />);
  const buttons = [...rendered.container.querySelectorAll("button")];
  expect(buttons.map((button) => button.textContent)).toEqual(["Inputs", "Envelope", "Develop", "Simulate", "Outputs"]);
  expect(buttons.filter((button) => button.getAttribute("aria-pressed") === "true").map((button) => button.textContent)).toEqual(["Develop"]);
  rendered.unmount();
});

test("the check of the geometry is part of Inputs: Inputs is pressed, and pressing it asks to change mode", () => {
  const changes: string[] = [];
  const rendered = renderForTest(<WorkspaceModeSwitch mode="inspect" onChange={(mode) => changes.push(mode)} />);
  const buttons = [...rendered.container.querySelectorAll("button")];
  expect(buttons.filter((button) => button.getAttribute("aria-pressed") === "true").map((button) => button.textContent)).toEqual(["Inputs"]);
  buttons[0].click();
  expect(changes).toEqual(["inputs"]);
  rendered.unmount();
});

test("a mode with settings to fix shows the red mark and says how many; the others do not", () => {
  const rendered = renderForTest(<WorkspaceModeSwitch mode="design" onChange={() => {}} settingsToFix={{ outputs: 1, develop: 0 }} />);
  const outputs = [...rendered.container.querySelectorAll("button")].find((button) => button.textContent!.startsWith("Outputs"))!;
  expect(outputs.querySelector(".step-mark-error")!.textContent).toBe("!");
  expect(outputs.getAttribute("aria-label")).toBe("Outputs, 1 setting to fix");
  expect(rendered.container.querySelectorAll(".step-mark-error")).toHaveLength(1);
  expect([...rendered.container.querySelectorAll("button")].filter((button) => button.hasAttribute("aria-label"))).toEqual([outputs]);
  rendered.unmount();
});
